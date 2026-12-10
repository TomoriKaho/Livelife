"""Account authorization, lifecycle and shared budget regressions through real routes."""

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import select
from test_agent import ACCOUNT_ID, make_api_app, settings

from app.db.models import AgentSession, AgentUserUsage, User, UserSession
from app.services.accounts.auth import (
    TEST_USER_ID,
    get_test_user,
    password_hash,
    token_digest,
)
from app.services.accounts.auth import (
    create_session as login_session,
)
from app.services.agent.service import (
    AgentError,
    begin_request,
    close_session,
    create_session,
    finish_request,
    get_quota,
)


@pytest.fixture
def anyio_backend():
    return "asyncio"


def add_account(factory):
    with factory() as db:
        user = User(
            id=uuid4(),
            email=f"{uuid4().hex}@stu.pku.edu.cn",
            password_hash=password_hash("test-only-password"),
            created_at=datetime.now(UTC),
        )
        db.add(user)
        db.flush()
        token, _ = login_session(db, user, False)
        return user.id, token


def headers(token="account-test-token", conversation=None):
    result = {"Authorization": f"Bearer {token}"}
    if conversation:
        result["X-Agent-Session"] = conversation
    return result


async def protected_requests(client, credential, conversation):
    auth = headers(credential, conversation)
    return [
        await client.get("/agent/quota", headers=auth),
        await client.post("/agent/sessions", headers=auth),
        await client.get("/agent/sessions/current", headers=auth),
        await client.post(
            "/agent/messages/stream",
            headers=auth,
            json={"content": "hello", "client_request_id": str(uuid4())},
        ),
        await client.post(
            f"/agent/messages/{uuid4()}/rating", headers=auth, json={"rating": "like"}
        ),
        await client.post("/agent/sessions/close", headers=auth),
    ]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "kind", ["missing", "forged", "expired", "revoked", "deleted", "test", "old-agent"]
)
async def test_all_agent_routes_require_real_current_account(tmp_path, monkeypatch, kind):
    app, database = make_api_app(tmp_path, monkeypatch, model=True)
    calls = []

    async def unexpected(*args, **kwargs):
        calls.append(True)
        yield "forbidden", None

    monkeypatch.setattr("app.api.agent.router.stream_completion", unexpected)
    try:
        factory = database.session_factory
        config = settings()
        conversation = create_session(factory, config, "test", user_id=ACCOUNT_ID)
        credential = "account-test-token"
        expected = 401
        with factory() as db, db.begin():
            login = db.scalar(select(UserSession))
            if kind == "expired":
                login.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            elif kind == "revoked":
                login.revoked_at = datetime.now(UTC)
            elif kind == "deleted":
                db.delete(db.get(User, ACCOUNT_ID))
        if kind == "test":
            monkeypatch.setenv("AUTH_TEST_LOGIN_ENABLED", "true")
            with factory() as db:
                credential, _ = login_session(db, get_test_user(db), False)
            expected = 403  # Even opt-in local test users never get model privileges.
        elif kind == "forged":
            credential = "forged"
        elif kind == "missing":
            credential = ""
        elif kind == "old-agent":
            credential = conversation["session_token"]
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            results = await protected_requests(client, credential, conversation["session_token"])
        assert [r.status_code for r in results] == [expected] * 6
        assert calls == []
        with factory() as db:
            assert db.get(AgentSession, conversation["session_id"]).messages == []
    finally:
        database.close()


@pytest.mark.anyio
async def test_ownership_legacy_and_legitimate_flow(tmp_path, monkeypatch):
    app, database = make_api_app(tmp_path, monkeypatch)
    try:
        _, other_token = add_account(database.session_factory)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            created = await client.post(
                "/agent/sessions", headers=headers(), json={"user_id": str(uuid4())}
            )
            assert created.status_code == 201
            conversation = created.json()["session_token"]
            own = headers(conversation=conversation)
            forbidden = await protected_requests(client, other_token, conversation)
            assert [r.status_code for r in forbidden] == [200, 201, 401, 401, 401, 401]
            assert (await client.get("/agent/sessions/current", headers=own)).json()[
                "messages"
            ] == []
            response = await client.post(
                "/agent/messages/stream",
                headers=own,
                json={"content": "hello", "client_request_id": str(uuid4())},
            )
            assert "event: done" in response.text
            history = (await client.get("/agent/sessions/current", headers=own)).json()["messages"]
            message_id = history[-1]["id"]
            assert (
                await client.post(
                    f"/agent/messages/{message_id}/rating", headers=own, json={"rating": "like"}
                )
            ).status_code == 204
            assert (await client.post("/agent/sessions/close", headers=own)).status_code == 204
            # Simulate an anonymous pre-upgrade row (NULL owner), never adopt it.
            legacy = (await client.post("/agent/sessions", headers=headers())).json()
            with database.session_factory() as db, db.begin():
                row = db.get(AgentSession, UUID(legacy["session_id"]))
                row.user_id = None
            assert (
                await client.get(
                    "/agent/sessions/current", headers=headers(conversation=legacy["session_token"])
                )
            ).status_code == 401
    finally:
        database.close()


@pytest.mark.anyio
async def test_default_blank_login_and_old_test_login_are_disabled(tmp_path, monkeypatch):
    app, database = make_api_app(tmp_path, monkeypatch)
    try:
        monkeypatch.setenv("AUTH_TEST_LOGIN_ENABLED", "true")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            test = (await client.post("/auth/login", json={"email": "", "password": ""})).json()
            monkeypatch.delenv("AUTH_TEST_LOGIN_ENABLED")
            assert (
                await client.post("/auth/login", json={"email": "", "password": ""})
            ).status_code == 403
            assert (
                await client.get("/auth/me", headers=headers(test["access_token"]))
            ).status_code == 401
            assert (
                await client.post("/agent/sessions", headers=headers(test["access_token"]))
            ).status_code == 401
            assert test["user"]["id"] == str(TEST_USER_ID)
    finally:
        database.close()


@pytest.mark.anyio
@pytest.mark.parametrize("change", ["logout", "expire", "delete", "password_reset"])
async def test_stream_revocation_stops_upstream_and_settles_budget(tmp_path, monkeypatch, change):
    app, database = make_api_app(tmp_path, monkeypatch, model=True)
    ended = []
    user_id, account = add_account(database.session_factory)
    reset_codes = []
    if change == "password_reset":
        monkeypatch.setattr(
            "app.services.accounts.auth.send_verification_email",
            lambda email, code, purpose: reset_codes.append(code),
        )

    async def completion(*args, **kwargs):
        try:
            yield "first", None
            if change == "password_reset":
                with database.session_factory() as db:
                    email = db.get(User, user_id).email
                assert (
                    await client.post("/auth/password-reset/codes", json={"email": email})
                ).status_code == 202
                assert (
                    await client.post(
                        "/auth/password-reset",
                        json={
                            "email": email,
                            "code": reset_codes[0],
                            "new_password": "test-reset-password",
                        },
                    )
                ).status_code == 204
            else:
                revoke()
            # The monitor must stop an upstream that stalls without another chunk.
            await asyncio.sleep(3)
            yield "must-not-leak", None
        finally:
            ended.append(True)

    def revoke():
        with database.session_factory() as db, db.begin():
            record = db.scalar(
                select(UserSession).where(UserSession.token_hash == token_digest(account))
            )
            if change == "logout":
                record.revoked_at = datetime.now(UTC)
            elif change == "expire":
                record.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            else:
                db.delete(db.get(User, user_id))

    monkeypatch.setattr("app.api.agent.router.stream_completion", completion)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            created = (await client.post("/agent/sessions", headers=headers(account))).json()
            response = await client.post(
                "/agent/messages/stream",
                headers=headers(account, created["session_token"]),
                json={"content": "hello", "client_request_id": str(uuid4())},
            )
            assert "first" in response.text
            assert "must-not-leak" not in response.text
            assert "authentication_required" in response.text
            assert "event: done" not in response.text
            assert ended == [True]
            assert (
                await client.get(
                    "/agent/sessions/current", headers=headers(account, created["session_token"])
                )
            ).status_code == 401
        with database.session_factory() as db:
            usage = db.get(AgentUserUsage, user_id)
            if usage:
                assert usage.active_request_id is None
                assert usage.tokens_reserved == 0
                assert usage.tokens_used > 0
    finally:
        database.close()


@pytest.mark.anyio
@pytest.mark.parametrize("keep_stream", [True, False])
async def test_password_change_preserves_current_agent_and_cancels_other_stream(
    tmp_path, monkeypatch, keep_stream
):
    app, database = make_api_app(tmp_path, monkeypatch, model=True)
    user_id, account = add_account(database.session_factory)
    with database.session_factory() as db:
        other, _ = login_session(db, db.get(User, user_id), False)
    changer = account if keep_stream else other
    ended = []

    async def completion(*args, **kwargs):
        try:
            yield "first", None
            changed = await client.post(
                "/auth/password",
                headers=headers(changer),
                json={
                    "current_password": "test-only-password",
                    "new_password": "test-updated-password",
                },
            )
            assert changed.status_code == 204
            if not keep_stream:
                # The guard must close a stalled provider without waiting for a chunk.
                await asyncio.sleep(3)
            yield "after-password-change", None
        finally:
            ended.append(True)

    monkeypatch.setattr("app.api.agent.router.stream_completion", completion)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            created = (await client.post("/agent/sessions", headers=headers(account))).json()
            response = await client.post(
                "/agent/messages/stream",
                headers=headers(account, created["session_token"]),
                json={"content": "retain history", "client_request_id": str(uuid4())},
            )
            assert "first" in response.text
            if keep_stream:
                assert "after-password-change" in response.text and "event: done" in response.text
                assert "authentication_required" not in response.text
            else:
                assert "after-password-change" not in response.text
                assert (
                    "authentication_required" in response.text
                    and "event: done" not in response.text
                )
            assert ended == [True]
            assert (await client.get("/auth/me", headers=headers(changer))).status_code == 200
            old = other if keep_stream else account
            assert (await client.get("/auth/me", headers=headers(old))).status_code == 401
            history = await client.get(
                "/agent/sessions/current", headers=headers(changer, created["session_token"])
            )
            assert history.status_code == 200 and "retain history" in history.text
        with database.session_factory() as db:
            assert db.get(AgentSession, UUID(created["session_id"])) is not None
            usage = db.get(AgentUserUsage, user_id)
            assert usage.active_request_id is None and usage.tokens_reserved == 0
    finally:
        database.close()


def test_budget_rate_and_active_request_follow_user_across_sessions(tmp_path, monkeypatch):
    _, database = make_api_app(tmp_path, monkeypatch)
    factory = database.session_factory
    config = settings(
        llm_base_url="https://example.test",
        llm_api_key="test",
        llm_model="test",
        daily_token_quota=1000,
        requests_per_minute=2,
    )
    try:
        first = create_session(factory, config, "one", user_id=ACCOUNT_ID)
        second = create_session(factory, config, "two", user_id=ACCOUNT_ID)

        def begin(conversation):
            return begin_request(
                factory,
                config,
                token=conversation["session_token"],
                user_id=ACCOUNT_ID,
                content="hello",
                client_request_id=uuid4(),
                ip="three",
            )

        state = begin(first)
        with pytest.raises(AgentError, match="user_request_in_progress"):
            begin(second)
        with pytest.raises(AgentError, match="user_request_in_progress"):
            close_session(factory, config, first["session_token"], user_id=ACCOUNT_ID)
        kwargs = dict(
            token=first["session_token"],
            user_id=ACCOUNT_ID,
            request_id=state["assistant_message"]["request_id"],
            answer="hello",
            status="completed",
            input_tokens=900,
            output_tokens=0,
            estimated_usage=False,
        )
        finish_request(factory, config, **kwargs)
        finish_request(factory, config, **kwargs)  # No double debit.
        close_session(factory, config, first["session_token"], user_id=ACCOUNT_ID)
        with pytest.raises(AgentError, match="token_quota_exceeded"):
            begin(second)
        with factory() as db:
            assert db.get(AgentUserUsage, ACCOUNT_ID).tokens_used == 900
        another_id, _ = add_account(factory)
        other = create_session(factory, config, "four", user_id=another_id)
        begin_request(
            factory,
            config,
            token=other["session_token"],
            user_id=another_id,
            content="hello",
            client_request_id=uuid4(),
            ip="five",
        )
    finally:
        database.close()


def test_user_rate_limit_and_expired_lease_cannot_reset_budget(tmp_path, monkeypatch):
    _, database = make_api_app(tmp_path, monkeypatch)
    factory = database.session_factory
    config = settings(requests_per_minute=1)
    try:
        first = create_session(factory, config, "one", user_id=ACCOUNT_ID)
        second = create_session(factory, config, "two", user_id=ACCOUNT_ID)
        state = begin_request(
            factory,
            config,
            token=first["session_token"],
            user_id=ACCOUNT_ID,
            content="hello",
            client_request_id=uuid4(),
            ip="three",
        )
        finish_request(
            factory,
            config,
            token=first["session_token"],
            user_id=ACCOUNT_ID,
            request_id=state["assistant_message"]["request_id"],
            answer="ok",
            status="completed",
            input_tokens=1,
            output_tokens=1,
            estimated_usage=False,
        )
        with pytest.raises(AgentError, match="user_rate_limited"):
            begin_request(
                factory,
                config,
                token=second["session_token"],
                user_id=ACCOUNT_ID,
                content="hello",
                client_request_id=uuid4(),
                ip="four",
            )
        with factory() as db, db.begin():
            usage = db.get(AgentUserUsage, ACCOUNT_ID)
            usage.request_window_start -= timedelta(minutes=2)
            usage.usage_day -= timedelta(days=1)
            usage.tokens_used = 500
            usage.tokens_reserved = 700
            usage.active_request_id = str(uuid4())
            usage.active_request_expires_at = datetime.now(UTC) - timedelta(seconds=1)
        state = begin_request(
            factory,
            config,
            token=second["session_token"],
            user_id=ACCOUNT_ID,
            content="hello",
            client_request_id=uuid4(),
            ip="five",
        )
        with factory() as db:
            usage = db.get(AgentUserUsage, ACCOUNT_ID)
            assert usage.tokens_used == 700
            assert usage.usage_day == datetime.now(UTC).date()
    finally:
        database.close()


@pytest.mark.anyio
async def test_revocation_before_first_event_blocks_replay_and_new_model(tmp_path, monkeypatch):
    from starlette.requests import Request

    from app.api.agent.router import send_message
    from app.services.agent.schemas import SendMessageRequest

    app, database = make_api_app(tmp_path, monkeypatch, model=True)
    calls = []

    async def completion(*args, **kwargs):
        calls.append(True)
        yield "answer", None

    monkeypatch.setattr("app.api.agent.router.stream_completion", completion)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            for replay in (False, True):
                user_id, token = add_account(database.session_factory)
                created = (await client.post("/agent/sessions", headers=headers(token))).json()
                request_id = str(uuid4())
                if replay:
                    result = await client.post(
                        "/agent/messages/stream",
                        headers=headers(token, created["session_token"]),
                        json={"content": "hello", "client_request_id": request_id},
                    )
                    assert "event: done" in result.text
                with database.session_factory() as db:
                    user = db.get(User, user_id)
                request = Request(
                    {
                        "type": "http",
                        "app": app,
                        "client": ("test", 1),
                        "headers": [
                            (b"authorization", f"Bearer {token}".encode()),
                            (b"x-agent-session", created["session_token"].encode()),
                        ],
                    }
                )
                response = await send_message(
                    request, SendMessageRequest(content="hello", client_request_id=request_id), user
                )
                assert (
                    await client.post("/auth/logout", headers=headers(token))
                ).status_code == 204
                count = len(calls)
                body = "".join([part async for part in response.body_iterator])
                assert "authentication_required" in body
                assert "answer" not in body
                assert len(calls) == count
                with database.session_factory() as db:
                    usage = db.get(AgentUserUsage, user_id)
                    assert usage.active_request_id is None
                    assert usage.tokens_reserved == 0
    finally:
        database.close()


@pytest.mark.anyio
async def test_account_deletion_removes_conversations_and_usage(tmp_path, monkeypatch):
    app, database = make_api_app(tmp_path, monkeypatch)
    user_id, token = add_account(database.session_factory)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            created = (await client.post("/agent/sessions", headers=headers(token))).json()
            await client.post(
                "/agent/messages/stream",
                headers=headers(token, created["session_token"]),
                json={"content": "hello", "client_request_id": str(uuid4())},
            )
            rejected = await client.request(
                "DELETE", "/auth/me", headers=headers(token), json={"password": "wrong"}
            )
            assert rejected.status_code == 400
            assert (
                await client.get(
                    "/agent/sessions/current", headers=headers(token, created["session_token"])
                )
            ).status_code == 200
            deleted = await client.request(
                "DELETE",
                "/auth/me",
                headers=headers(token),
                json={"password": "test-only-password"},
            )
            assert deleted.status_code == 204
            assert (await client.post("/agent/sessions", headers=headers(token))).status_code == 401
        with database.session_factory() as db:
            assert db.get(AgentUserUsage, user_id) is None
            assert db.scalar(select(AgentSession).where(AgentSession.user_id == user_id)) is None
    finally:
        database.close()


def test_postgres_concurrent_sessions_share_one_active_budget(request, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from test_agent import seed_account

    from app.db.local import local_database

    if not request.config.getoption("--local-postgres"):
        pytest.skip("Use --local-postgres with the local-db dependency group")
    with local_database(tmp_path / "postgres") as url:
        engine = create_engine(url)
        factory = sessionmaker(engine, expire_on_commit=False)
        try:
            seed_account(factory)
            config = settings(
                llm_base_url="https://example.test", llm_api_key="test", llm_model="test"
            )
            conversations = [
                create_session(factory, config, str(i), user_id=ACCOUNT_ID) for i in range(2)
            ]
            barrier = Barrier(2)

            def start(conversation):
                barrier.wait(timeout=5)
                try:
                    return begin_request(
                        factory,
                        config,
                        token=conversation["session_token"],
                        user_id=ACCOUNT_ID,
                        content="hello",
                        client_request_id=uuid4(),
                        ip="test",
                    )
                except AgentError as error:
                    return error.code

            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(start, conversations))
            assert sum(isinstance(item, dict) for item in outcomes) == 1
            assert "user_request_in_progress" in outcomes
            with factory() as db:
                usage = db.get(AgentUserUsage, ACCOUNT_ID)
                assert usage.request_count == 1
                assert usage.tokens_reserved > 0
                snapshot = get_quota(factory, config, user_id=ACCOUNT_ID)
                assert snapshot["reserved"] == usage.tokens_reserved
                assert snapshot["remaining"] == config.daily_token_quota - usage.tokens_reserved
        finally:
            engine.dispose()


@pytest.mark.anyio
async def test_idle_model_stream_sends_keepalives_until_its_first_delta(tmp_path, monkeypatch):
    app, database = make_api_app(tmp_path, monkeypatch, model=True)
    release_model = asyncio.Event()
    calls = 0
    heartbeats = 0

    async def slow_completion(*args, **kwargs):
        nonlocal calls
        calls += 1
        await release_model.wait()
        yield "最终回答", None

    # Observe actual response chunks before httpx buffers them into a finished response.
    async def observed_app(scope, receive, send):
        async def observe(message):
            nonlocal heartbeats
            await send(message)
            if message.get("body") == b": keep-alive\n\n":
                heartbeats += 1
                if heartbeats == 2:
                    release_model.set()

        await app(scope, receive, observe)

    monkeypatch.setattr("app.api.agent.router.SSE_HEARTBEAT_SECONDS", 0.1)
    monkeypatch.setattr("app.api.agent.router.stream_completion", slow_completion)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=observed_app), base_url="http://test"
        ) as client:
            sid = (await client.post("/agent/sessions", headers=headers())).json()["session_id"]
            async with asyncio.timeout(8):
                response = await client.post(
                    f"/agent/sessions/{sid}/messages/stream",
                    headers=headers(),
                    json={"content": "hello", "client_request_id": str(uuid4())},
                )
            assert response.status_code == 200
            assert calls == 1 and heartbeats == 2
            assert response.text.index(": keep-alive") < response.text.index("event: delta")
            assert "event: done" in response.text
            messages = (await client.get(f"/agent/sessions/{sid}", headers=headers())).json()[
                "messages"
            ]
            assert len(messages) == 2
            assert messages[1]["status"] == "completed" and messages[1]["content"] == "最终回答"
    finally:
        database.close()


@pytest.mark.anyio
async def test_continuously_producing_model_obeys_total_deadline(tmp_path, monkeypatch):
    from dataclasses import replace

    from app.core.config import get_agent_settings

    app, database = make_api_app(tmp_path, monkeypatch, model=True)
    config = replace(get_agent_settings(), llm_timeout_seconds=0.1)
    monkeypatch.setattr("app.api.agent.router.get_agent_settings", lambda: config)
    closed = []

    async def endless(*args, **kwargs):
        assert database.engine.pool.checkedout() == 0
        try:
            while True:
                await asyncio.sleep(0.01)
                yield "tick", None
        finally:
            closed.append(True)

    monkeypatch.setattr("app.api.agent.router.stream_completion", endless)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            created = (await client.post("/agent/sessions", headers=headers())).json()
            async with asyncio.timeout(2):
                response = await client.post(
                    "/agent/messages/stream",
                    headers=headers(conversation=created["session_token"]),
                    json={"content": "hello", "client_request_id": str(uuid4())},
                )
            assert "tick" in response.text
            assert "model_timeout" in response.text
            assert "event: done" not in response.text
            assert closed == [True]
            history = (
                await client.get(
                    "/agent/sessions/current",
                    headers=headers(conversation=created["session_token"]),
                )
            ).json()
            assert history["messages"][-1]["status"] == "failed"
        with database.session_factory() as db:
            usage = db.get(AgentUserUsage, ACCOUNT_ID)
            assert usage.active_request_id is None
            assert usage.tokens_reserved == 0
            assert usage.tokens_used > 0
    finally:
        database.close()


def test_postgres_delete_and_finalize_have_consistent_lock_order(request, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event, local

    from fastapi import Response
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker

    from app.api.accounts.router import delete_account
    from app.db.local import local_database
    from app.schemas.accounts import AccountDeletionRequest

    if not request.config.getoption("--local-postgres"):
        pytest.skip("Use --local-postgres with the local-db dependency group")
    with local_database(tmp_path / "postgres") as url:
        engine = create_engine(url)
        factory = sessionmaker(engine, expire_on_commit=False)
        usage_locked, deletion_started = Event(), Event()
        thread = local()
        try:
            user_id, _ = add_account(factory)
            config = settings()
            conversation = create_session(factory, config, "test", user_id=user_id)
            state = begin_request(
                factory,
                config,
                token=conversation["session_token"],
                user_id=user_id,
                content="hello",
                client_request_id=uuid4(),
                ip="test",
            )

            @event.listens_for(engine, "after_cursor_execute")
            def hold_usage(_conn, _cursor, statement, _parameters, _context, _many):
                if (
                    getattr(thread, "role", None) == "finish"
                    and "FROM agent_user_usage" in statement
                ):
                    usage_locked.set()
                    assert deletion_started.wait(5)

            @event.listens_for(engine, "before_cursor_execute")
            def start_delete(_conn, _cursor, statement, _parameters, _context, _many):
                if (
                    getattr(thread, "role", None) == "delete"
                    and "DELETE FROM agent_user_usage" in statement
                ):
                    deletion_started.set()

            def finalize():
                thread.role = "finish"
                finish_request(
                    factory,
                    config,
                    token=conversation["session_token"],
                    user_id=user_id,
                    request_id=state["assistant_message"]["request_id"],
                    answer="ok",
                    status="completed",
                    input_tokens=2,
                    output_tokens=1,
                    estimated_usage=False,
                )

            def remove():
                thread.role = "delete"
                assert usage_locked.wait(5)
                with factory() as db:
                    return delete_account(
                        AccountDeletionRequest(password="test-only-password"),
                        Response(),
                        db,
                        db.get(User, user_id),
                    ).status_code

            with ThreadPoolExecutor(max_workers=2) as pool:
                finishing, deleting = pool.submit(finalize), pool.submit(remove)
                assert deleting.result(timeout=10) == 204
                finishing.result(timeout=10)
            with factory() as db:
                assert db.get(User, user_id) is None
                assert db.get(AgentUserUsage, user_id) is None
                assert (
                    db.scalar(select(AgentSession).where(AgentSession.user_id == user_id)) is None
                )
        finally:
            usage_locked.set()
            deletion_started.set()
            engine.dispose()


@pytest.mark.anyio
async def test_stalled_downstream_does_not_hold_model_past_deadline(tmp_path, monkeypatch):
    from dataclasses import replace

    from starlette.requests import Request

    from app.api.agent.router import send_message
    from app.core.config import get_agent_settings
    from app.services.agent.schemas import SendMessageRequest

    app, database = make_api_app(tmp_path, monkeypatch, model=True)
    config = replace(get_agent_settings(), llm_timeout_seconds=0.1)
    monkeypatch.setattr("app.api.agent.router.get_agent_settings", lambda: config)
    closed = []

    async def completion(*args, **kwargs):
        try:
            yield "first", None
            await asyncio.sleep(10)
        finally:
            closed.append(True)

    monkeypatch.setattr("app.api.agent.router.stream_completion", completion)
    try:
        created = create_session(database.session_factory, config, "test", user_id=ACCOUNT_ID)
        with database.session_factory() as db:
            user = db.get(User, ACCOUNT_ID)
        request = Request(
            {
                "type": "http",
                "app": app,
                "client": ("test", 1),
                "headers": [
                    (b"authorization", b"Bearer account-test-token"),
                    (b"x-agent-session", created["session_token"].encode()),
                ],
            }
        )
        response = await send_message(
            request, SendMessageRequest(content="hello", client_request_id=uuid4()), user
        )
        iterator = response.body_iterator
        assert "message_start" in await anext(iterator)
        assert "first" in await anext(iterator)
        await asyncio.sleep(0.25)  # Client stops reading after the first delta.
        assert closed == [True]
        with database.session_factory() as db:
            assert db.get(AgentUserUsage, ACCOUNT_ID).active_request_id is None
        assert "model_timeout" in await anext(iterator)
        await iterator.aclose()
    finally:
        database.close()


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["keyword", "hybrid"])
@pytest.mark.parametrize(
    ("code", "reset", "seconds"),
    [
        ("user_rate_limited", "2026-12-31T23:59:00+00:00", 2),
        ("token_quota_exceeded", "2027-01-01T00:00:00+00:00", 62),
        ("ip_rate_limited", "2027-01-01T00:00:00+00:00", 62),
    ],
)
async def test_limit_response_matches_utc_window(tmp_path, monkeypatch, mode, code, reset, seconds):
    now = datetime(2026, 12, 31, 23, 58, 58, 700000, tzinfo=UTC)

    clock = Mock(wraps=datetime)
    clock.now.return_value = now

    app, database = make_api_app(tmp_path, monkeypatch, model=True)
    monkeypatch.setattr("app.services.agent.service.datetime", clock)
    monkeypatch.setenv("RETRIEVAL_MODE", mode)
    monkeypatch.setenv("AGENT_RATE_REQUESTS_PER_WINDOW", "1")
    monkeypatch.setenv("AGENT_IP_REQUESTS_PER_HOUR", "1" if code == "ip_rate_limited" else "30")
    monkeypatch.setenv("AGENT_DAILY_TOKEN_QUOTA", "10000")
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test", headers=headers()
        ) as client:
            created = await client.post("/agent/sessions")
            assert created.status_code == 201
            with database.session_factory() as db, db.begin():
                db.add(
                    AgentUserUsage(
                        user_id=ACCOUNT_ID,
                        usage_day=now.date(),
                        tokens_used=10000 if code == "token_quota_exceeded" else 0,
                        request_window_start=now.replace(second=0, microsecond=0),
                        request_count=int(code == "user_rate_limited"),
                    )
                )
            path = f"/agent/sessions/{created.json()['session_id']}/messages/stream"
            result = await client.post(
                path, json={"content": "hello", "client_request_id": str(uuid4())}
            )
            assert result.status_code == 429
            assert result.json() == {"detail": {"code": code, "reset_at": reset}}
            assert int(result.headers["Retry-After"]) == seconds
            if code == "ip_rate_limited":
                limited = await client.post("/agent/sessions")
                assert limited.json() == result.json()
                assert limited.headers["Retry-After"] == result.headers["Retry-After"]
    finally:
        database.close()


@pytest.mark.anyio
async def test_quota_is_one_read_only_owner_snapshot_across_utc_midnight(tmp_path, monkeypatch):
    now = datetime(2026, 12, 31, 23, 59, tzinfo=UTC)
    clock = Mock(wraps=datetime)
    clock.now.return_value = now
    app, database = make_api_app(tmp_path, monkeypatch)
    monkeypatch.setattr("app.services.agent.service.datetime", clock)
    monkeypatch.setenv("AGENT_DAILY_TOKEN_QUOTA", "1000")
    try:
        factory = database.session_factory
        other_id, other_token = add_account(factory)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test", headers=headers()
        ) as client:
            first = await client.get("/agent/quota")
            assert first.status_code == 200
            assert first.headers["cache-control"] == "no-store"
            assert first.json() == {
                "limit": 1000,
                "used": 0,
                "reserved": 0,
                "remaining": 1000,
                "reset_at": "2027-01-01T00:00:00Z",
            }
            with factory() as db, db.begin():
                assert db.get(AgentUserUsage, ACCOUNT_ID) is None
                db.add(
                    AgentUserUsage(
                        user_id=ACCOUNT_ID,
                        usage_day=now.date(),
                        request_window_start=now,
                        tokens_used=950,
                        tokens_reserved=75,
                        active_request_id="live",
                        active_request_expires_at=now + timedelta(minutes=2),
                    )
                )
            assert (await client.get("/agent/quota")).json()["remaining"] == 0
            other = await client.get(
                f"/agent/quota?user_id={ACCOUNT_ID}", headers=headers(other_token)
            )
            assert other.json() == first.json()
            for minutes in (1, 3):
                clock.now.return_value = now + timedelta(minutes=minutes)
                reads = await asyncio.gather(*(client.get("/agent/quota") for _ in range(3)))
                for response in reads:
                    assert response.json() == {
                        "limit": 1000,
                        "used": 0,
                        "reserved": 75,
                        "remaining": 925,
                        "reset_at": "2027-01-02T00:00:00Z",
                    }
            with factory() as db:
                usage = db.get(AgentUserUsage, ACCOUNT_ID)
                assert (usage.tokens_used, usage.tokens_reserved, usage.usage_day) == (
                    950,
                    75,
                    now.date(),
                )
                assert usage.active_request_id == "live"
                assert db.get(AgentUserUsage, other_id) is None
    finally:
        database.close()
