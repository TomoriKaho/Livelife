from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.models.accounts import EmailVerificationCode
from app.db.session import Database
from app.main import app
from app.services.accounts.auth import CODE_PURPOSE_PASSWORD_RESET, code_digest, utcnow

BACKEND = Path(__file__).resolve().parents[1]
EMAIL = "student@pku.edu.cn"
TEST_CODE = "123456"
PASSWORD = "StrongPassword123"
NEW_PASSWORD = "AnotherPassword456"


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Database]:
    engine = create_engine(f"sqlite+pysqlite:///{(tmp_path / 'password_reset.db').as_posix()}")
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


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _register(client: httpx.AsyncClient, database: Database, email: str = EMAIL) -> dict:
    with patch("app.services.accounts.auth.send_verification_email"):
        response = await client.post("/auth/email-codes", json={"email": email})
    assert response.status_code == 202
    with database.session_factory() as session:
        record = session.scalar(
            select(EmailVerificationCode)
            .where(EmailVerificationCode.email == email)
            .order_by(EmailVerificationCode.created_at.desc())
        )
        assert record is not None
        record.code_hash = code_digest(TEST_CODE, record.salt)
        session.commit()
    registered = await client.post(
        "/auth/register",
        json={"email": email, "code": TEST_CODE, "password": PASSWORD},
    )
    assert registered.status_code == 201
    return registered.json()


async def _request_reset_code(
    client: httpx.AsyncClient, database: Database, email: str = EMAIL
) -> None:
    with patch("app.services.accounts.auth.send_verification_email") as send:
        response = await client.post("/auth/password-reset/codes", json={"email": email})
    assert response.status_code == 202
    send.assert_called_once()
    with database.session_factory() as session:
        record = session.scalar(
            select(EmailVerificationCode)
            .where(
                EmailVerificationCode.email == email,
                EmailVerificationCode.purpose == CODE_PURPOSE_PASSWORD_RESET,
            )
            .order_by(EmailVerificationCode.created_at.desc())
        )
        assert record is not None
        record.code_hash = code_digest(TEST_CODE, record.salt)
        session.commit()


@pytest.mark.anyio
async def test_reset_codes_have_identical_delivery_for_registered_and_unknown_addresses(
    client: httpx.AsyncClient, database: Database
) -> None:
    with patch("app.services.accounts.auth.send_verification_email") as send:
        unknown = await client.post(
            "/auth/password-reset/codes", json={"email": "nobody@pku.edu.cn"}
        )
    assert unknown.status_code == 202
    send.assert_called_once()
    unknown_code = send.call_args.args[1]
    assert "123456" not in unknown.text
    assert (
        await client.post(
            "/auth/password-reset",
            json={"email": "nobody@pku.edu.cn", "code": unknown_code, "new_password": NEW_PASSWORD},
        )
    ).status_code == 400
    assert (
        await client.post(
            "/auth/register",
            json={"email": "nobody@pku.edu.cn", "code": unknown_code, "password": NEW_PASSWORD},
        )
    ).status_code == 400
    with database.session_factory() as session:
        assert session.scalar(select(EmailVerificationCode)).purpose == CODE_PURPOSE_PASSWORD_RESET

    assert (
        await client.post("/auth/password-reset/codes", json={"email": "person@example.com"})
    ).status_code == 422

    await _register(client, database)
    with patch("app.services.accounts.auth.send_verification_email") as send:
        mixed_case = await client.post(
            "/auth/password-reset/codes", json={"email": "Student@PKU.edu.cn"}
        )
    assert mixed_case.status_code == 202
    send.assert_called_once()
    with database.session_factory() as session:
        record = session.scalar(
            select(EmailVerificationCode).where(
                EmailVerificationCode.purpose == CODE_PURPOSE_PASSWORD_RESET,
                EmailVerificationCode.email == EMAIL,
            )
        )
        assert record is not None
        assert record.email == EMAIL
        assert record.consumed_at is None


@pytest.mark.anyio
async def test_password_reset_updates_password_and_revokes_all_sessions(
    client: httpx.AsyncClient, database: Database
) -> None:
    registered = await _register(client, database)
    first = await client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD})
    second = await client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD})
    assert first.status_code == second.status_code == 200
    await _request_reset_code(client, database)

    reset = await client.post(
        "/auth/password-reset",
        json={"email": EMAIL, "code": TEST_CODE, "new_password": NEW_PASSWORD},
    )
    assert reset.status_code == 204
    for token in (
        registered["access_token"],
        first.json()["access_token"],
        second.json()["access_token"],
    ):
        assert (await client.get("/auth/me", headers=_headers(token))).status_code == 401
    assert (
        await client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD})
    ).status_code == 401
    assert (
        await client.post("/auth/login", json={"email": EMAIL, "password": NEW_PASSWORD})
    ).status_code == 200
    assert (
        await client.post(
            "/auth/password-reset",
            json={"email": EMAIL, "code": TEST_CODE, "new_password": "ThirdPassword789"},
        )
    ).status_code == 400
    assert (
        await client.post(
            "/auth/password-reset",
            json={"email": "nobody@pku.edu.cn", "code": TEST_CODE, "new_password": NEW_PASSWORD},
        )
    ).status_code == 400


@pytest.mark.anyio
async def test_reset_separates_purposes_limits_attempts_and_validates(
    client: httpx.AsyncClient, database: Database
) -> None:
    await _register(client, database)
    with database.session_factory() as session:
        salt = "00" * 16
        session.add(
            EmailVerificationCode(
                id=uuid4(),
                email=EMAIL,
                code_hash=code_digest(TEST_CODE, salt),
                salt=salt,
                created_at=utcnow(),
                expires_at=utcnow() + timedelta(minutes=10),
                attempts=0,
                purpose="register",
            )
        )
        session.commit()
    assert (
        await client.post(
            "/auth/password-reset",
            json={"email": EMAIL, "code": TEST_CODE, "new_password": NEW_PASSWORD},
        )
    ).status_code == 400
    assert (
        await client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD})
    ).status_code == 200

    await _request_reset_code(client, database)
    for _ in range(5):
        assert (
            await client.post(
                "/auth/password-reset",
                json={"email": EMAIL, "code": "000000", "new_password": NEW_PASSWORD},
            )
        ).status_code == 400
    with database.session_factory() as session:
        record = session.scalar(
            select(EmailVerificationCode)
            .where(EmailVerificationCode.purpose == CODE_PURPOSE_PASSWORD_RESET)
            .order_by(EmailVerificationCode.created_at.desc())
        )
        assert record is not None
        assert record.attempts == 5
    assert (
        await client.post(
            "/auth/password-reset",
            json={"email": EMAIL, "code": TEST_CODE, "new_password": NEW_PASSWORD},
        )
    ).status_code == 400
    assert (
        await client.post(
            "/auth/password-reset",
            json={"email": EMAIL, "code": TEST_CODE, "new_password": "short"},
        )
    ).status_code == 422
    assert (
        await client.post(
            "/auth/password-reset",
            json={
                "email": EMAIL,
                "code": TEST_CODE,
                "new_password": NEW_PASSWORD,
                "user_id": str(uuid4()),
            },
        )
    ).status_code == 422


@pytest.mark.anyio
async def test_mail_failures_cannot_enumerate_accounts(client, database):
    await _register(client, database)
    with patch(
        "app.services.accounts.auth.send_verification_email",
        side_effect=RuntimeError("Mail unavailable"),
    ) as send:
        responses = [
            await client.post("/auth/password-reset/codes", json={"email": email})
            for email in [EMAIL, "unknown@pku.edu.cn"]
        ]
    assert send.call_count == 2
    assert responses[0].status_code == responses[1].status_code == 503
    assert responses[0].json() == responses[1].json()
    with database.session_factory() as session:
        assert all(
            row.consumed_at
            for row in session.scalars(
                select(EmailVerificationCode).where(
                    EmailVerificationCode.purpose == CODE_PURPOSE_PASSWORD_RESET
                )
            )
        )


@pytest.mark.anyio
async def test_resend_invalidates_previous_reset_code(client, database):
    await _register(client, database)
    await _request_reset_code(client, database)
    with database.session_factory.begin() as session:
        old = session.scalar(
            select(EmailVerificationCode).where(
                EmailVerificationCode.purpose == CODE_PURPOSE_PASSWORD_RESET
            )
        )
        old.created_at = utcnow() - timedelta(seconds=61)
    with (
        patch("app.services.accounts.auth.send_verification_email"),
        patch("app.services.accounts.auth.secrets.randbelow", return_value=654321),
    ):
        assert (
            await client.post("/auth/password-reset/codes", json={"email": EMAIL})
        ).status_code == 202
    assert (
        await client.post(
            "/auth/password-reset",
            json={"email": EMAIL, "code": TEST_CODE, "new_password": NEW_PASSWORD},
        )
    ).status_code == 400
    assert (
        await client.post(
            "/auth/password-reset",
            json={"email": EMAIL, "code": "654321", "new_password": NEW_PASSWORD},
        )
    ).status_code == 204


@pytest.mark.anyio
async def test_success_invalidates_legacy_active_reset_codes(client, database):
    await _register(client, database)
    await _request_reset_code(client, database)
    with database.session_factory.begin() as session:
        salt = "22" * 16
        session.add(
            EmailVerificationCode(
                id=uuid4(),
                email=EMAIL,
                purpose=CODE_PURPOSE_PASSWORD_RESET,
                code_hash=code_digest("654321", salt),
                salt=salt,
                created_at=utcnow() - timedelta(seconds=61),
                expires_at=utcnow() + timedelta(minutes=5),
                attempts=0,
            )
        )
    assert (
        await client.post(
            "/auth/password-reset",
            json={"email": EMAIL, "code": TEST_CODE, "new_password": NEW_PASSWORD},
        )
    ).status_code == 204
    assert (
        await client.post(
            "/auth/password-reset",
            json={"email": EMAIL, "code": "654321", "new_password": PASSWORD},
        )
    ).status_code == 400


@pytest.mark.anyio
async def test_late_mail_failure_only_consumes_its_own_code(client, database):
    from app.services.accounts.auth import issue_code

    await _register(client, database)

    def fail_after_resend(email, code, purpose):
        with database.session_factory.begin() as session:
            record = session.scalar(
                select(EmailVerificationCode).where(
                    EmailVerificationCode.purpose == CODE_PURPOSE_PASSWORD_RESET
                )
            )
            record.created_at = utcnow() - timedelta(seconds=61)
        with (
            patch("app.services.accounts.auth.send_verification_email"),
            database.session_factory() as session,
        ):
            issue_code(session, email, purpose)
        raise RuntimeError("Delayed transport failure")

    with patch("app.services.accounts.auth.send_verification_email", side_effect=fail_after_resend):
        response = await client.post("/auth/password-reset/codes", json={"email": EMAIL})
    assert response.status_code == 503
    with database.session_factory() as session:
        records = session.scalars(
            select(EmailVerificationCode)
            .where(EmailVerificationCode.purpose == CODE_PURPOSE_PASSWORD_RESET)
            .order_by(EmailVerificationCode.created_at)
        ).all()
        assert (
            len(records) == 2
            and records[0].consumed_at is not None
            and records[1].consumed_at is None
        )


@pytest.mark.parametrize("prior", [0, 4])
def test_postgres_concurrent_code_issuance_respects_limits(tmp_path, request, prior):
    if not request.config.getoption("--local-postgres"):
        pytest.skip("Use --local-postgres for issuance serialization")
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.db.local import local_database
    from app.services.accounts.auth import issue_code

    with local_database(tmp_path / "issue-postgres") as url:
        engine = create_engine(url)
        factory = sessionmaker(engine, expire_on_commit=False)
        try:
            with factory.begin() as session:
                for index in range(prior):
                    session.add(
                        EmailVerificationCode(
                            id=uuid4(),
                            email=EMAIL,
                            purpose=CODE_PURPOSE_PASSWORD_RESET,
                            code_hash="unused",
                            salt="00" * 16,
                            created_at=utcnow() - timedelta(minutes=index + 2),
                            expires_at=utcnow() + timedelta(minutes=10),
                            attempts=0,
                        )
                    )
            gate = Barrier(2)

            def attempt():
                with factory() as session:
                    gate.wait(timeout=10)
                    return issue_code(session, EMAIL, CODE_PURPOSE_PASSWORD_RESET)

            with (
                patch("app.services.accounts.auth.send_verification_email") as send,
                ThreadPoolExecutor(max_workers=2) as pool,
            ):
                assert sorted(pool.map(lambda _: attempt(), range(2))) == [False, True]
                assert send.call_count == 1
            with factory() as session:
                assert len(session.scalars(select(EmailVerificationCode)).all()) == prior + 1
        finally:
            engine.dispose()


def test_real_postgres_concurrent_reset_consumes_code_once(
    tmp_path: Path, request: pytest.FixtureRequest
) -> None:
    if not request.config.getoption("--local-postgres"):
        pytest.skip("Use --local-postgres for the real reset row-lock validation")
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from fastapi import HTTPException
    from fastapi import Response as FastAPIResponse

    from app.api.accounts.router import reset_password
    from app.db.local import local_database
    from app.db.models.accounts import User, UserSession
    from app.schemas.accounts import PasswordResetRequest
    from app.services.accounts.auth import password_hash, token_digest, verify_password

    with local_database(tmp_path / "reset-postgres") as url:
        engine = create_engine(url, connect_args={"options": "-c lock_timeout=15000"})
        factory = sessionmaker(engine, expire_on_commit=False)
        try:
            now = utcnow()
            user_id = uuid4()
            salt = "11" * 16
            tokens = [f"concurrent-reset-{index}" for index in range(2)]
            with factory() as session:
                session.add(
                    User(
                        id=user_id,
                        email=EMAIL,
                        password_hash=password_hash(PASSWORD),
                        created_at=now,
                    )
                )
                session.add(
                    EmailVerificationCode(
                        id=uuid4(),
                        email=EMAIL,
                        code_hash=code_digest(TEST_CODE, salt),
                        salt=salt,
                        created_at=now,
                        expires_at=now + timedelta(minutes=10),
                        attempts=0,
                        purpose=CODE_PURPOSE_PASSWORD_RESET,
                    )
                )
                for token in tokens:
                    session.add(
                        UserSession(
                            id=uuid4(),
                            user_id=user_id,
                            token_hash=token_digest(token),
                            created_at=now,
                            expires_at=now + timedelta(days=1),
                        )
                    )
                session.commit()

            barrier = Barrier(2)

            def attempt() -> int:
                # Independent sessions: the account row lock, not the ORM cache,
                # decides which reset consumes the code.
                session = factory()
                try:
                    barrier.wait(timeout=10)
                    response = FastAPIResponse()
                    reset_password(
                        PasswordResetRequest(
                            email=EMAIL,
                            code=TEST_CODE,
                            new_password=NEW_PASSWORD,
                        ),
                        response,
                        session,
                    )
                    return response.status_code
                except HTTPException as exc:
                    session.rollback()
                    return exc.status_code
                finally:
                    session.close()

            with ThreadPoolExecutor(max_workers=2) as pool:
                statuses = sorted(pool.map(lambda _: attempt(), range(2)))
            assert statuses == [204, 400]

            with factory() as session:
                user = session.get(User, user_id)
                assert user is not None
                assert verify_password(NEW_PASSWORD, user.password_hash)
                assert not verify_password(PASSWORD, user.password_hash)
                sessions = session.scalars(
                    select(UserSession).where(UserSession.user_id == user_id)
                ).all()
                assert len(sessions) == len(tokens)
                assert all(record.revoked_at is not None for record in sessions)
                record = session.scalar(
                    select(EmailVerificationCode).where(
                        EmailVerificationCode.email == EMAIL,
                        EmailVerificationCode.purpose == CODE_PURPOSE_PASSWORD_RESET,
                    )
                )
                assert record is not None
                assert record.consumed_at is not None
                assert record.attempts == 0
        finally:
            engine.dispose()


@pytest.mark.anyio
async def test_reset_code_delivery_failure_is_reported_and_code_unusable(
    client: httpx.AsyncClient, database: Database
) -> None:
    await _register(client, database)
    with patch("app.services.accounts.auth.send_verification_email") as send:
        send.side_effect = RuntimeError("smtp is down")
        response = await client.post("/auth/password-reset/codes", json={"email": EMAIL})
    assert response.status_code == 503
    assert "123456" not in response.text
    with database.session_factory() as session:
        records = session.scalars(
            select(EmailVerificationCode).where(
                EmailVerificationCode.email == EMAIL,
                EmailVerificationCode.purpose == CODE_PURPOSE_PASSWORD_RESET,
            )
        ).all()
        assert records
        # 投递失败后验证码必须已作废，不能留下可用的重置凭据。
        assert all(record.consumed_at is not None for record in records)


@pytest.mark.anyio
async def test_password_reset_preserves_business_history(
    client: httpx.AsyncClient, database: Database
) -> None:
    from uuid import UUID

    from app.db.models.agent import AgentMessage, AgentSession
    from app.db.models.favorite import ActivityFavorite
    from app.db.models.feedback import FeedbackEvent, UserFeedback
    from app.db.models.profile import UserInterest, UserProfile

    registered = await _register(client, database)
    identity = UUID(registered["user"]["id"])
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
                    token_hash="test-reset-history",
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

    def snapshot() -> list:
        with database.engine.connect() as connection:
            return [
                list(connection.execute(select(model.__table__)).mappings()) for model in models
            ]

    before = snapshot()
    assert all(before)
    await _request_reset_code(client, database)
    assert (
        await client.post(
            "/auth/password-reset",
            json={"email": EMAIL, "code": TEST_CODE, "new_password": NEW_PASSWORD},
        )
    ).status_code == 204
    # 重置只撤销会话与更新密码，不能删除资料、收藏、对话或反馈历史。
    assert snapshot() == before


def test_password_reset_documents_error_contract() -> None:
    paths = app.openapi()["paths"]
    assert {"204", "400", "422", "503"} <= set(paths["/auth/password-reset"]["post"]["responses"])
    assert {"202", "422"} <= set(paths["/auth/password-reset/codes"]["post"]["responses"])
