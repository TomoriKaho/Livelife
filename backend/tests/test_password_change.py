"""Password changes must revalidate facts read before an account lock."""

import asyncio
from datetime import timedelta
from threading import Barrier, Event
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import event, select
from sqlalchemy.orm import Session
from test_accounts import client as client_fixture
from test_accounts import database as database_fixture

from app.api.accounts.router import bearer, change_password, get_current_user
from app.db.dependencies import get_session
from app.db.models.accounts import User, UserSession
from app.db.models.agent import AgentMessage, AgentSession
from app.db.models.favorite import ActivityFavorite
from app.db.models.feedback import FeedbackEvent, UserFeedback
from app.db.models.profile import UserInterest, UserProfile
from app.db.session import Database
from app.main import app
from app.schemas.accounts import PasswordChangeRequest
from app.services.accounts.auth import (
    create_session,
    password_hash,
    token_digest,
    utcnow,
    verify_password,
)

OLD_PASSWORD = "test-old-password"
NEW_PASSWORD = "test-new-password"
client = client_fixture
database = database_fixture


def account_sessions(database):
    with database.session_factory() as session:
        user = User(
            id=uuid4(),
            email="password-test@pku.edu.cn",
            password_hash=password_hash(OLD_PASSWORD),
            created_at=utcnow(),
        )
        session.add(user)
        first, _ = create_session(session, user, False)
        second, _ = create_session(session, user, False)
        return user.id, first, second


@pytest.mark.anyio
@pytest.mark.parametrize("same_session", [True, False])
async def test_password_change_rechecks_stale_dependency(client, database, same_session):
    identity, first, second = account_sessions(database)
    with database.session_factory() as stale:
        user = stale.get(User, identity)
        result = await client.post(
            "/auth/password",
            headers={"Authorization": f"Bearer {first if same_session else second}"},
            json={"current_password": OLD_PASSWORD, "new_password": NEW_PASSWORD},
        )
        assert result.status_code == 204
        with pytest.raises(HTTPException) as error:
            change_password(
                PasswordChangeRequest(
                    current_password=OLD_PASSWORD, new_password="test-late-password"
                ),
                Response(),
                HTTPAuthorizationCredentials(scheme="Bearer", credentials=first),
                stale,
                user,
            )
        assert error.value.status_code == (400 if same_session else 401)
        if not same_session:
            assert error.value.headers == {"WWW-Authenticate": "Bearer"}


@pytest.fixture
def postgres_database(request, tmp_path, monkeypatch):
    if not request.config.getoption("--local-postgres"):
        pytest.skip("Use --local-postgres for real password-change locking")
    from app.db.local import local_database

    with local_database(tmp_path / "postgres") as url:
        database = Database(url)
        monkeypatch.setattr(app.state, "database", database)
        try:
            yield database
        finally:
            database.close()


@pytest.mark.anyio
@pytest.mark.parametrize("same_session", [True, False])
async def test_concurrent_password_changes_keep_one_current_session(
    postgres_database, monkeypatch, same_session
):
    _, first, second = account_sessions(postgres_database)
    gate = Barrier(2)

    def read_before_lock(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
        session: Session = Depends(get_session),
    ):
        user = get_current_user(request, credentials, session)
        gate.wait(timeout=15)
        return user

    monkeypatch.setitem(app.dependency_overrides, get_current_user, read_before_lock)
    tokens = [first, first if same_session else second]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        results = await asyncio.gather(
            *[
                client.post(
                    "/auth/password",
                    headers={"Authorization": f"Bearer {token}"},
                    json={
                        "current_password": OLD_PASSWORD,
                        "new_password": f"test-new-password-{index}",
                    },
                )
                for index, token in enumerate(tokens)
            ]
        )
        assert sorted(response.status_code for response in results) == [
            204,
            400 if same_session else 401,
        ]
        # The override only coordinates those first two requests.
        monkeypatch.delitem(app.dependency_overrides, get_current_user)
        statuses = [
            (await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})).status_code
            for token in [first, second]
        ]
        assert sorted(statuses) == [200, 401]


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["missing", "forged", "expired", "revoked"])
async def test_password_change_rejects_invalid_credentials(client, database, kind):
    identity, first, second = account_sessions(database)
    if kind in {"expired", "revoked"}:
        with database.session_factory.begin() as session:
            record = session.scalar(
                select(UserSession).where(UserSession.token_hash == token_digest(first))
            )
            if kind == "expired":
                record.expires_at = utcnow() - timedelta(seconds=1)
            else:
                record.revoked_at = utcnow()
    headers = (
        {}
        if kind == "missing"
        else {"Authorization": f"Bearer {'forged' if kind == 'forged' else first}"}
    )
    response = await client.post(
        "/auth/password",
        headers=headers,
        json={"current_password": OLD_PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert OLD_PASSWORD not in response.text and NEW_PASSWORD not in response.text
    with database.session_factory() as session:
        assert verify_password(OLD_PASSWORD, session.get(User, identity).password_hash)
    assert (
        await client.get("/auth/me", headers={"Authorization": f"Bearer {second}"})
    ).status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize("extra", ["user_id", "email"])
async def test_password_change_rejects_client_account_selection(client, database, extra):
    identity, first, _ = account_sessions(database)
    response = await client.post(
        "/auth/password",
        headers={"Authorization": f"Bearer {first}"},
        json={"current_password": OLD_PASSWORD, "new_password": NEW_PASSWORD, extra: str(uuid4())},
    )
    assert response.status_code == 422
    with database.session_factory() as session:
        assert verify_password(OLD_PASSWORD, session.get(User, identity).password_hash)


@pytest.mark.anyio
@pytest.mark.parametrize("new_password", ["p@7", "x" * 129, OLD_PASSWORD])
async def test_password_validation_never_echoes_passwords(client, database, new_password, caplog):
    _, first, second = account_sessions(database)
    response = await client.post(
        "/auth/password",
        headers={"Authorization": f"Bearer {first}"},
        json={"current_password": OLD_PASSWORD, "new_password": new_password},
    )
    assert response.status_code == 422
    assert OLD_PASSWORD not in response.text and new_password not in response.text
    assert OLD_PASSWORD not in caplog.text and new_password not in caplog.text
    for token in [first, second]:
        assert (
            await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
        ).status_code == 200


@pytest.mark.anyio
@pytest.mark.parametrize("table", ["users", "user_sessions"])
async def test_password_and_revocation_rollback_together(database, table):
    identity, first, second = account_sessions(database)

    def fail_revocation(connection, cursor, statement, parameters, context, executemany):
        if statement.startswith(f"UPDATE {table} "):
            raise RuntimeError("Injected revocation failure")

    event.listen(database.engine, "before_cursor_execute", fail_revocation)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        ) as client:
            response = await client.post(
                "/auth/password",
                headers={"Authorization": f"Bearer {first}"},
                json={"current_password": OLD_PASSWORD, "new_password": NEW_PASSWORD},
            )
            assert response.status_code == 500
    finally:
        event.remove(database.engine, "before_cursor_execute", fail_revocation)
    with database.session_factory() as session:
        assert verify_password(OLD_PASSWORD, session.get(User, identity).password_hash)
        assert all(row.revoked_at is None for row in session.scalars(select(UserSession)))


@pytest.mark.anyio
async def test_password_change_preserves_business_history(client, database):
    identity, first, _ = account_sessions(database)
    now, conversation, feedback = utcnow(), uuid4(), uuid4()
    with database.session_factory.begin() as session:
        session.add_all(
            [
                UserProfile(
                    user_id=identity, display_name="测试用户", bio="测试简介", updated_at=now
                ),
                ActivityFavorite(
                    user_id=identity,
                    information_id=uuid4(),
                    title="测试活动",
                    platform="wechat",
                    created_at=now,
                ),
                AgentSession(
                    id=conversation,
                    user_id=identity,
                    token_hash="test-history-only",
                    title="保留对话",
                    created_at=now,
                    last_seen_at=now,
                    request_window_start=now,
                    usage_day=now.date(),
                ),
                UserFeedback(
                    id=feedback,
                    user_id=identity,
                    client_request_id=uuid4(),
                    content="测试反馈",
                    submitted_at=now,
                    status="processing",
                    version=1,
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                UserInterest(user_id=identity, tag="music"),
                AgentMessage(
                    id=uuid4(),
                    session_id=conversation,
                    sequence=1,
                    payload={"role": "user", "content": "保留消息"},
                ),
                FeedbackEvent(
                    id=uuid4(),
                    feedback_id=feedback,
                    created_at=now,
                    actor="test-maintainer",
                    reason="测试处理记录",
                    from_status="pending",
                    to_status="processing",
                    version=1,
                ),
            ]
        )
    models = [
        UserProfile,
        UserInterest,
        ActivityFavorite,
        AgentSession,
        AgentMessage,
        UserFeedback,
        FeedbackEvent,
    ]

    def snapshot():
        with database.engine.connect() as connection:
            return [
                list(connection.execute(select(model.__table__)).mappings()) for model in models
            ]

    before = snapshot()
    assert all(before)
    assert (
        await client.post(
            "/auth/password",
            headers={"Authorization": f"Bearer {first}"},
            json={"current_password": OLD_PASSWORD, "new_password": NEW_PASSWORD},
        )
    ).status_code == 204
    assert snapshot() == before


@pytest.mark.anyio
async def test_login_verified_before_password_change_is_not_resurrected(postgres_database):
    _, first, _ = account_sessions(postgres_database)
    verified, release = Event(), Event()

    def pause_session_creation(*args, **kwargs):
        verified.set()
        if not release.wait(timeout=10):
            raise RuntimeError("Login test gate timed out")
        return create_session(*args, **kwargs)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        with patch("app.api.accounts.router.create_session", side_effect=pause_session_creation):
            login = asyncio.create_task(
                client.post(
                    "/auth/login",
                    json={"email": "password-test@pku.edu.cn", "password": OLD_PASSWORD},
                )
            )
            assert await asyncio.to_thread(verified.wait, 5)
            change = asyncio.create_task(
                client.post(
                    "/auth/password",
                    headers={"Authorization": f"Bearer {first}"},
                    json={"current_password": OLD_PASSWORD, "new_password": NEW_PASSWORD},
                )
            )
            try:
                # Login still holds the account lock until its token is committed.
                with pytest.raises(TimeoutError):
                    await asyncio.wait_for(asyncio.shield(change), timeout=0.3)
            finally:
                release.set()
                logged_in, changed = await asyncio.gather(login, change)
        assert logged_in.status_code == 200 and changed.status_code == 204
        assert (
            await client.get(
                "/auth/me", headers={"Authorization": f"Bearer {logged_in.json()['access_token']}"}
            )
        ).status_code == 401
        assert (
            await client.get("/auth/me", headers={"Authorization": f"Bearer {first}"})
        ).status_code == 200


def test_password_change_documents_error_contract():
    responses = app.openapi()["paths"]["/auth/password"]["post"]["responses"]
    assert {"204", "400", "401", "422", "503"} <= set(responses)


@pytest.mark.anyio
async def test_password_change_needs_database(client, monkeypatch):
    monkeypatch.setattr(app.state, "database", Database(None))
    response = await client.post(
        "/auth/password", json={"current_password": OLD_PASSWORD, "new_password": NEW_PASSWORD}
    )
    assert response.status_code == 503


@pytest.mark.anyio
async def test_builtin_account_has_no_password_to_change(client, monkeypatch):
    monkeypatch.setenv("AUTH_TEST_LOGIN_ENABLED", "true")
    token = (await client.post("/auth/login", json={"email": "", "password": ""})).json()[
        "access_token"
    ]
    response = await client.post(
        "/auth/password",
        headers={"Authorization": f"Bearer {token}"},
        json={"current_password": OLD_PASSWORD, "new_password": NEW_PASSWORD},
    )
    assert response.status_code == 400
    assert (
        await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    ).status_code == 200
