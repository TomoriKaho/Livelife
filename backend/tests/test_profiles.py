"""个人资料接口测试：使用账户模块签发的真实会话令牌。"""

from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db.models.accounts import User
from app.db.session import Database
from app.main import app
from app.services.accounts.auth import create_session, utcnow

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Database]:
    engine = create_engine(f"sqlite+pysqlite:///{(tmp_path / 'profiles.db').as_posix()}")
    config = Config(str(BACKEND / "alembic.ini"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    database = Database.__new__(Database)
    database.engine = engine
    database.session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(app.state, "database", database)
    yield database
    database.close()


@pytest.fixture
async def client(database: Database) -> Iterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as value:
        yield value


def auth_headers(database: Database) -> dict[str, str]:
    """创建独立普通用户并签发真实会话令牌。"""

    with database.session_factory() as session:
        user = User(
            id=uuid4(),
            email="profile-test@stu.pku.edu.cn",
            password_hash="!unused",
            created_at=utcnow(),
        )
        session.add(user)
        session.flush()
        token, _expires_in = create_session(session, user, False)
    return {"Authorization": f"Bearer {token}"}


def second_user_headers(database: Database) -> dict[str, str]:
    """另建一个普通用户，用于验证资料按用户隔离。"""

    with database.session_factory() as session:
        other = User(
            id=uuid4(),
            email="other@pku.edu.cn",
            password_hash="!test-account-no-password",
            created_at=utcnow(),
        )
        session.add(other)
        token, _expires_in = create_session(session, other, False)
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.anyio
async def test_interest_catalog_is_public(client: httpx.AsyncClient) -> None:
    response = await client.get("/profile/interests")

    assert response.status_code == 200
    assert {"tag": "sport", "label": "体育运动"} in response.json()


@pytest.mark.anyio
async def test_profile_requires_bearer_token(client: httpx.AsyncClient) -> None:
    response = await client.get("/profile/me")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.anyio
async def test_profile_is_created_then_updated(
    client: httpx.AsyncClient, database: Database
) -> None:
    headers = auth_headers(database)
    first = await client.get("/profile/me", headers=headers)
    assert first.status_code == 200
    assert first.json() == {"display_name": "", "bio": "", "interests": [], "avatar_id": "student"}
    assert first.headers["cache-control"] == "no-store"

    updated = await client.patch(
        "/profile/me",
        headers=headers,
        json={"display_name": " 小燕 ", "bio": " 常去图书馆 ", "interests": ["film", "sport"]},
    )
    assert updated.status_code == 200
    assert updated.json() == {
        "avatar_id": "student",
        "display_name": "小燕",
        "bio": "常去图书馆",
        "interests": ["sport", "film"],
    }

    again = await client.get("/profile/me", headers=headers)
    assert again.json() == updated.json()


@pytest.mark.anyio
async def test_profiles_are_isolated_between_users(
    client: httpx.AsyncClient, database: Database
) -> None:
    mine = auth_headers(database)
    assert (
        await client.patch("/profile/me", headers=mine, json={"display_name": "甲"})
    ).status_code == 200

    theirs = second_user_headers(database)
    assert (await client.get("/profile/me", headers=theirs)).json()["display_name"] == ""
    assert (await client.get("/profile/me", headers=mine)).json()["display_name"] == "甲"


@pytest.mark.anyio
async def test_unknown_and_duplicate_tags_are_rejected(
    client: httpx.AsyncClient, database: Database
) -> None:
    headers = auth_headers(database)
    unknown = await client.patch("/profile/me", headers=headers, json={"interests": ["astrology"]})
    assert unknown.status_code == 400

    duplicated = await client.patch(
        "/profile/me", headers=headers, json={"interests": ["sport", "sport"]}
    )
    assert duplicated.status_code == 400


@pytest.mark.anyio
async def test_update_rejects_out_of_range_values(
    client: httpx.AsyncClient, database: Database
) -> None:
    headers = auth_headers(database)
    too_many = await client.patch(
        "/profile/me", headers=headers, json={"interests": ["sport"] * 11}
    )
    assert too_many.status_code == 422

    long_name = await client.patch("/profile/me", headers=headers, json={"display_name": "名" * 33})
    assert long_name.status_code == 422

    blank_name = await client.patch("/profile/me", headers=headers, json={"display_name": "   "})
    assert blank_name.status_code == 422

    long_bio = await client.patch("/profile/me", headers=headers, json={"bio": "字" * 201})
    assert long_bio.status_code == 422


@pytest.mark.anyio
async def test_profile_reports_missing_database(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app.state, "database", Database(None))

    response = await client.get("/profile/me")

    assert response.status_code == 503
    assert response.json() == {"detail": "Database is not configured"}


@pytest.mark.anyio
async def test_avatar_persistence_isolation_and_validation(client, database):
    headers = auth_headers(database)
    for avatar in ("star", "leaf", "student"):
        saved = await client.patch(
            "/profile/me",
            headers=headers,
            json={"avatar_id": avatar, "display_name": "燕", "bio": "简介"},
        )
        assert saved.status_code == 200
        assert saved.json()["avatar_id"] == avatar
        assert (await client.get("/profile/me", headers=headers)).json() == saved.json()
    await client.patch("/profile/me", headers=headers, json={"avatar_id": "leaf"})
    # A fresh token for the same owner sees the persisted selection.
    from sqlalchemy import select

    with database.session_factory() as session:
        user = session.scalar(select(User).where(User.email == "profile-test@stu.pku.edu.cn"))
        token, _ = create_session(session, user, False)
    another = {"Authorization": f"Bearer {token}"}
    assert (await client.get("/profile/me", headers=another)).json()["avatar_id"] == "leaf"
    other = second_user_headers(database)
    assert (await client.get("/profile/me", headers=other)).json()["avatar_id"] == "student"
    for invalid in (None, "", "https://example.org/a.png", "custom", 3):
        response = await client.patch(
            "/profile/me", headers=headers, json={"avatar_id": invalid, "bio": "不应写入"}
        )
        assert response.status_code == 422
    # Old clients omitting the field must preserve it, including interest-only writes.
    result = await client.patch(
        "/profile/me", headers=headers, json={"bio": "新简介", "interests": ["film"]}
    )
    assert result.json()["avatar_id"] == "leaf" and result.json()["display_name"] == "燕"
    assert result.json()["bio"] == "新简介"
    assert (await client.get("/profile/me", headers=other)).json()["bio"] == ""
    from app.db.models.profile import UserProfile

    with database.session_factory.begin() as session:
        session.get(UserProfile, user.id).avatar_id = "unknown-old-value"
    assert (await client.get("/profile/me", headers=headers)).json()["avatar_id"] == "student"
    from app.services.accounts.auth import password_hash

    password = uuid4().hex
    with database.session_factory.begin() as session:
        session.get(User, user.id).password_hash = password_hash(password)
    saved = await client.patch("/profile/me", headers=headers, json={"avatar_id": "star"})
    assert (await client.post("/auth/logout", headers=headers)).status_code == 204
    assert (await client.get("/profile/me", headers=headers)).status_code == 401
    login = await client.post("/auth/login", json={"email": user.email, "password": password})
    assert login.status_code == 200
    restored = await client.get(
        "/profile/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"}
    )
    assert restored.json() == saved.json()
    assert (await client.get("/profile/me", headers=another)).json() == saved.json()


@pytest.fixture(params=["sqlite", "postgresql"])
def migration_engine(request, tmp_path):
    from contextlib import ExitStack

    from sqlalchemy.engine import make_url

    with ExitStack() as stack:
        if request.param == "postgresql":
            if not request.config.getoption("--local-postgres"):
                pytest.skip("requires --local-postgres")
            from pgembed import get_server

            server = stack.enter_context(
                get_server(tmp_path / "avatar-postgres", cleanup_mode="stop")
            )
            url = make_url(server.get_uri()).set(drivername="postgresql+psycopg")
        else:
            url = f"sqlite+pysqlite:///{tmp_path / 'old-profile.db'}"
        engine = create_engine(url)
        try:
            yield engine
        finally:
            engine.dispose()


def test_avatar_migration_preserves_old_profiles_and_defaults(migration_engine):
    from sqlalchemy import text

    engine = migration_engine
    config = Config(str(BACKEND / "alembic.ini"))
    try:
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "0016_article_feed")
            user_id = uuid4().hex
            connection.execute(
                text(
                    "INSERT INTO users (id,email,password_hash,created_at) "
                    "VALUES (:id,'old@pku.edu.cn','!test',CURRENT_TIMESTAMP)"
                ),
                {"id": user_id},
            )
            connection.execute(
                text(
                    "INSERT INTO user_profiles (user_id,display_name,bio,updated_at) "
                    "VALUES (:id,'旧昵称','旧简介',CURRENT_TIMESTAMP)"
                ),
                {"id": user_id},
            )
            command.upgrade(config, "head")
            assert connection.execute(
                text("SELECT display_name,bio,avatar_id FROM user_profiles")
            ).one() == ("旧昵称", "旧简介", "student")
            command.downgrade(config, "0016_article_feed")
            assert connection.execute(text("SELECT display_name,bio FROM user_profiles")).one() == (
                "旧昵称",
                "旧简介",
            )
    finally:
        engine.dispose()
