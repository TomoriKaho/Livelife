"""Controlled authentication abuse tests, exclusively against isolated databases."""

import asyncio
from datetime import timedelta
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import event, text
from sqlalchemy.exc import OperationalError
from test_article_feed import database as database_fixture
from test_favorites import client as client_fixture
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.api.accounts import router as routes
from app.db.models import AuthAttemptBucket, User
from app.db.session import Database
from app.main import app, create_app
from app.services.accounts import throttle
from app.services.accounts.auth import create_session, password_hash, utcnow

database = database_fixture
client = client_fixture


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def clock(monkeypatch):
    value = [utcnow()]
    monkeypatch.setattr(throttle, "now", lambda _session: value[0])
    return value


def seed(database):
    password = uuid4().hex
    with database.session_factory() as session:
        user = User(
            id=uuid4(),
            email=f"{uuid4().hex}@pku.edu.cn",
            password_hash=password_hash(password),
            created_at=utcnow(),
        )
        session.add(user)
        token, _ = create_session(session, user, False)
        return user.email, password, {"Authorization": f"Bearer {token}"}


@pytest.mark.anyio
async def test_account_cooldown_progresses_recovers_and_matches_missing_users(
    database, client, clock, monkeypatch
):
    email, password, _ = seed(database)
    for address in (email, "missing@pku.edu.cn"):
        for _ in range(5):
            response = await client.post(
                "/auth/login", json={"email": address.upper(), "password": "wrong"}
            )
            assert response.status_code == 401
        with database.session_factory() as session:
            before = session.get(
                AuthAttemptBucket, throttle.key("login:account", address)
            ).blocked_until
        with monkeypatch.context() as patch:
            patch.setattr(
                routes,
                "verify_password",
                lambda *_: pytest.fail("Limited requests hashed a password"),
            )
            response = await client.post(
                "/auth/login", json={"email": address, "password": password}
            )
            assert response.status_code == 429 and response.headers["retry-after"] == "30"
            assert response.json() == {
                "detail": "Too many authentication attempts; try again later"
            }
        with database.session_factory() as session:
            assert (
                session.get(AuthAttemptBucket, throttle.key("login:account", address)).blocked_until
                == before
            )
    clock[0] += timedelta(seconds=30)
    assert (
        await client.post("/auth/login", json={"email": email, "password": "wrong"})
    ).status_code == 401
    response = await client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 429 and response.headers["retry-after"] == "60"
    clock[0] += timedelta(seconds=60)
    assert (
        await client.post("/auth/login", json={"email": email, "password": password})
    ).status_code == 200
    with database.session_factory() as session:
        assert session.get(AuthAttemptBucket, throttle.key("login:account", email)).attempts == 0
    clock[0] += timedelta(minutes=15)
    assert (
        await client.post("/auth/login", json={"email": "missing@pku.edu.cn", "password": "wrong"})
    ).status_code == 401


@pytest.mark.anyio
async def test_source_windows_cannot_be_bypassed_by_rotating_emails_or_headers(
    database, client, clock, monkeypatch
):
    calls = []
    monkeypatch.setattr(routes, "verify_password", lambda *_: calls.append(1) or False)
    for minute in range(4):
        for index in range(30):
            response = await client.post(
                "/auth/login",
                json={"email": f"m{minute}n{index}@pku.edu.cn", "password": "wrong"},
                headers={
                    "X-Forwarded-For": f"198.51.100.{index + 1}",
                    "X-Real-IP": f"203.0.113.{index + 1}",
                },
            )
            assert response.status_code == 401
        response = await client.post(
            "/auth/login", json={"email": "extra@pku.edu.cn", "password": "wrong"}
        )
        assert response.status_code == 429
        clock[0] += timedelta(minutes=1)
    assert len(calls) == 120
    assert (
        await client.post("/auth/login", json={"email": "extra@pku.edu.cn", "password": "wrong"})
    ).status_code == 429
    assert len(calls) == 120
    clock[0] += timedelta(minutes=11)
    assert (
        await client.post("/auth/login", json={"email": "extra@pku.edu.cn", "password": "wrong"})
    ).status_code == 401


@pytest.mark.anyio
async def test_test_entry_counts_source_and_password_changes_have_separate_failures(
    database, client, clock, monkeypatch
):
    email, password, headers = seed(database)
    body = {"current_password": "wrong", "new_password": uuid4().hex}
    for _ in range(5):
        assert (await client.post("/auth/password", headers=headers, json=body)).status_code == 400
    body["current_password"] = password
    assert (await client.post("/auth/password", headers=headers, json=body)).status_code == 429
    assert (
        await client.post("/auth/login", json={"email": email, "password": password})
    ).status_code == 200
    clock[0] += timedelta(seconds=30)
    assert (await client.post("/auth/password", headers=headers, json=body)).status_code == 204
    monkeypatch.setenv("AUTH_TEST_LOGIN_ENABLED", "true")
    clock[0] += timedelta(minutes=15)
    for _ in range(30):
        assert (
            await client.post("/auth/login", json={"email": "", "password": ""})
        ).status_code == 200
    assert (await client.post("/auth/login", json={"email": "", "password": ""})).status_code == 429


@pytest.mark.anyio
async def test_protection_storage_failure_is_closed_before_hashing(database, client, monkeypatch):
    with database.engine.begin() as connection:
        connection.execute(text("DROP TABLE auth_attempt_buckets"))
    monkeypatch.setattr(
        routes, "verify_password", lambda *_: pytest.fail("Unavailable guard allowed hashing")
    )
    response = await client.post(
        "/auth/login", json={"email": "missing@pku.edu.cn", "password": "wrong"}
    )
    assert response.status_code == 503


@pytest.mark.anyio
async def test_interrupted_verification_keeps_source_reservation(database, monkeypatch):
    email, _, _ = seed(database)

    def interrupted(*_):
        raise RuntimeError("synthetic verification interruption")

    monkeypatch.setattr(routes, "verify_password", interrupted)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
        base_url="http://test",
    ) as api:
        response = await api.post("/auth/login", json={"email": email, "password": "wrong"})
    assert response.status_code == 500
    with database.session_factory() as session:
        assert (
            session.get(AuthAttemptBucket, throttle.key("login:source", "127.0.0.1")).attempts == 1
        )
        # The incomplete account transaction is rolled back; no successful login is reported.
        assert session.get(AuthAttemptBucket, throttle.key("login:account", email)) is None


@pytest.mark.anyio
async def test_failure_counter_write_fault_is_closed_and_recoverable(database, client, monkeypatch):
    email, _, _ = seed(database)
    account_key = throttle.key("login:account", email)
    monkeypatch.setattr(routes, "verify_password", lambda *_: False)
    # Seed the bucket before injecting the account-outcome storage fault.
    assert (
        await client.post("/auth/login", json={"email": email, "password": "wrong"})
    ).status_code == 401

    def fail_account_update(_conn, _cursor, statement, parameters, _context, _many):
        if statement.startswith("UPDATE auth_attempt_buckets") and account_key in str(parameters):
            raise OperationalError("synthetic counter failure", {}, Exception("synthetic"))

    event.listen(database.engine, "before_cursor_execute", fail_account_update)
    try:
        response = await client.post("/auth/login", json={"email": email, "password": "wrong"})
        assert response.status_code == 503
    finally:
        event.remove(database.engine, "before_cursor_execute", fail_account_update)
    with database.session_factory() as session:
        assert (
            session.get(AuthAttemptBucket, throttle.key("login:source", "127.0.0.1")).attempts == 2
        )
        assert session.get(AuthAttemptBucket, account_key).attempts == 1
    assert (
        await client.post("/auth/login", json={"email": email, "password": "wrong"})
    ).status_code == 401
    with database.session_factory() as session:
        assert session.get(AuthAttemptBucket, account_key).attempts == 2


@pytest.mark.anyio
async def test_trusted_proxy_resolution_is_used_without_parsing_arbitrary_headers(
    database, monkeypatch
):
    monkeypatch.setattr(routes, "verify_password", lambda *_: False)
    proxy = ProxyHeadersMiddleware(app, trusted_hosts=["127.0.0.1"])
    for peer, expected in (("127.0.0.1", "198.51.100.1"), ("203.0.113.2", "203.0.113.2")):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=proxy, client=(peer, 4567)), base_url="http://test"
        ) as api:
            await api.post(
                "/auth/login",
                json={"email": f"{uuid4().hex}@pku.edu.cn", "password": "wrong"},
                headers={"X-Forwarded-For": "192.0.2.8, 198.51.100.1"},
            )
        with database.session_factory() as session:
            assert (
                session.get(AuthAttemptBucket, throttle.key("login:source", expected)).attempts == 1
            )


@pytest.mark.anyio
async def test_independent_postgres_instances_serialize_failures_before_expensive_verification(
    database, monkeypatch
):
    if database.engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL row-lock concurrency test")
    email, _, _ = seed(database)
    calls = []
    monkeypatch.setattr(routes, "verify_password", lambda *_: calls.append(1) or False)
    other = Database(database.engine.url)
    first, second = create_app(), create_app()
    first.state.database, second.state.database = database, other
    try:
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=first), base_url="http://first"
            ) as a,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=second), base_url="http://second"
            ) as b,
        ):
            results = await asyncio.wait_for(
                asyncio.gather(
                    *[
                        (a if i % 2 else b).post(
                            "/auth/login", json={"email": email, "password": "wrong"}
                        )
                        for i in range(12)
                    ]
                ),
                20,
            )
        assert [r.status_code for r in results].count(401) == 5
        assert [r.status_code for r in results].count(429) == 7
        assert len(calls) == 5
        with database.session_factory() as session:
            assert (
                session.get(AuthAttemptBucket, throttle.key("login:account", email)).attempts == 5
            )
        with database.session_factory.begin() as session:
            row = session.get(AuthAttemptBucket, throttle.key("login:source", "127.0.0.1"))
            row.attempts, row.short_attempts = 118, 28
        calls.clear()
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=first), base_url="http://first"
            ) as a,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=second), base_url="http://second"
            ) as b,
        ):
            results = await asyncio.wait_for(
                asyncio.gather(
                    *[
                        (a if i % 2 else b).post(
                            "/auth/login",
                            json={"email": f"{uuid4().hex}@pku.edu.cn", "password": "wrong"},
                        )
                        for i in range(12)
                    ]
                ),
                20,
            )
        assert [r.status_code for r in results].count(401) == 2
        assert [r.status_code for r in results].count(429) == 10
        assert len(calls) == 2
    finally:
        other.close()
