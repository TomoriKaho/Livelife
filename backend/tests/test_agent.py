from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID, uuid4

import httpx
import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import AgentSettings
from app.db.models import AgentSession, InformationRecord, MapPlaceRecord, User, UserSession
from app.db.session import Database
from app.main import create_app
from app.services.accounts.auth import token_digest
from app.services.agent.llm import AgentModelError, stream_completion
from app.services.agent.retrieval import search_information
from app.services.agent.service import (
    AgentError,
    begin_request,
    close_session,
    create_session,
    finish_request,
    get_history,
)

ACCOUNT_ID = UUID("792a54e4-3aad-407d-b65f-1fc4b75d0101")


def seed_account(factory):
    now = datetime.now(UTC)
    with factory() as db, db.begin():
        db.add(
            User(
                id=ACCOUNT_ID,
                email="agent-test@stu.pku.edu.cn",
                password_hash="!unused",
                created_at=now,
            )
        )
        db.flush()
        db.add(
            UserSession(
                id=uuid4(),
                user_id=ACCOUNT_ID,
                token_hash=token_digest("account-test-token"),
                created_at=now,
                expires_at=now + timedelta(days=1),
            )
        )


BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def sessions(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = create_engine(f"sqlite+pysqlite:///{(tmp_path / 'agent.db').as_posix()}")
    config = Config(str(BACKEND / "alembic.ini"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    try:
        factory = sessionmaker(engine, expire_on_commit=False)
        seed_account(factory)
        yield factory
    finally:
        engine.dispose()


def settings(**changes) -> AgentSettings:
    values = {
        "session_secret": "a-local-test-secret-that-is-not-used-in-production",
        "llm_base_url": "",
        "llm_api_key": "",
        "llm_model": "",
        "llm_timeout_seconds": 10,
        "max_output_tokens": 128,
        "max_message_chars": 40,
        "max_context_chars": 1000,
        "requests_per_minute": 5,
        "ip_requests_per_hour": 30,
        "daily_token_quota": 1000,
    }
    values.update(changes)
    return AgentSettings(**values)


def make_information(session: Session, *, title: str, content: str, published_at=None) -> None:
    now = datetime.now(UTC)
    session.add(
        InformationRecord(
            id=uuid4(),
            platform="public",
            source_id=title,
            source_url="https://example.test/source",
            title=title,
            content=content,
            raw_content=content,
            raw_payload={},
            fetched_at=now,
            first_fetched_at=now,
            processed_at=now,
            published_at=published_at,
            activity_location=None,
            activity_start_at=None,
            activity_end_at=None,
            registration_deadline_at=None,
        )
    )


def make_api_app(tmp_path: Path, monkeypatch, *, model: bool = False) -> tuple[FastAPI, Database]:
    monkeypatch.setenv("AGENT_SESSION_SECRET", "test-only-session-hmac-secret")
    if model:
        monkeypatch.setenv("AGENT_LLM_BASE_URL", "https://llm.example.test/v1")
        monkeypatch.setenv("AGENT_LLM_API_KEY", "test-key")
        monkeypatch.setenv("AGENT_LLM_MODEL", "test-model")
    else:
        monkeypatch.delenv("AGENT_LLM_BASE_URL", raising=False)
        monkeypatch.delenv("AGENT_LLM_API_KEY", raising=False)
        monkeypatch.delenv("AGENT_LLM_MODEL", raising=False)
    app = create_app()
    database = Database(f"sqlite+pysqlite:///{(tmp_path / 'api.db').as_posix()}")
    app.state.database = database
    config = Config(str(BACKEND / "alembic.ini"))
    with database.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    seed_account(database.session_factory)
    return app, database


def test_session_token_is_hashed_and_history_is_private(sessions):
    config = settings()
    first = create_session(sessions, config, "127.0.0.1", user_id=ACCOUNT_ID)
    second = create_session(sessions, config, "127.0.0.1", user_id=ACCOUNT_ID)

    assert first["session_token"] != second["session_token"]
    with sessions() as session, session.begin():
        stored = session.scalar(select(AgentSession).where(AgentSession.id == first["session_id"]))
        assert first["session_token"] not in stored.token_hash
        stored.messages = [
            {
                "id": str(uuid4()),
                "role": "user",
                "content": "仅属于首个会话",
                "status": "completed",
                "citations": [],
                "created_at": datetime.now(UTC).isoformat(),
            }
        ]
    assert (
        get_history(sessions, config, first["session_token"], user_id=ACCOUNT_ID)["messages"][0][
            "content"
        ]
        == "仅属于首个会话"
    )
    assert (
        get_history(sessions, config, second["session_token"], user_id=ACCOUNT_ID)["messages"] == []
    )


def test_request_length_rate_limit_and_active_lease(sessions):
    config = settings(requests_per_minute=1, max_message_chars=10)
    created = create_session(sessions, config, "127.0.0.1", user_id=ACCOUNT_ID)
    with pytest.raises(AgentError, match="message_too_long"):
        state = begin_request(
            sessions,
            config,
            token=created["session_token"],
            user_id=ACCOUNT_ID,
            content="x" * 11,
            client_request_id=uuid4(),
            ip="127.0.0.1",
        )

    request_id = uuid4()
    state = begin_request(
        sessions,
        config,
        token=created["session_token"],
        user_id=ACCOUNT_ID,
        content="问题",
        client_request_id=request_id,
        ip="127.0.0.1",
    )
    with pytest.raises(AgentError, match="user_request_in_progress"):
        state = begin_request(
            sessions,
            config,
            token=created["session_token"],
            user_id=ACCOUNT_ID,
            content="另一个问题",
            client_request_id=uuid4(),
            ip="127.0.0.1",
        )
    finish_request(
        sessions,
        config,
        token=created["session_token"],
        user_id=ACCOUNT_ID,
        request_id=state["assistant_message"]["request_id"],
        answer="无资料",
        status="completed",
        input_tokens=0,
        output_tokens=0,
        estimated_usage=True,
    )
    with pytest.raises(AgentError, match="user_rate_limited"):
        state = begin_request(
            sessions,
            config,
            token=created["session_token"],
            user_id=ACCOUNT_ID,
            content="第三问",
            client_request_id=uuid4(),
            ip="127.0.0.1",
        )


def test_ip_limit_is_shared_across_sessions(sessions):
    config = settings(ip_requests_per_hour=3)
    first = create_session(sessions, config, "127.0.0.1", user_id=ACCOUNT_ID)
    second = create_session(sessions, config, "127.0.0.1", user_id=ACCOUNT_ID)
    request_id = uuid4()
    state = begin_request(
        sessions,
        config,
        token=first["session_token"],
        user_id=ACCOUNT_ID,
        content="问题",
        client_request_id=request_id,
        ip="127.0.0.1",
    )
    finish_request(
        sessions,
        config,
        token=first["session_token"],
        user_id=ACCOUNT_ID,
        request_id=state["assistant_message"]["request_id"],
        answer="无资料",
        status="completed",
        input_tokens=0,
        output_tokens=0,
        estimated_usage=True,
    )
    with pytest.raises(AgentError, match="ip_rate_limited"):
        state = begin_request(
            sessions,
            config,
            token=second["session_token"],
            user_id=ACCOUNT_ID,
            content="问题",
            client_request_id=uuid4(),
            ip="127.0.0.1",
        )


def test_chinese_information_retrieval_prefers_title_matches(sessions):
    with sessions() as session, session.begin():
        make_information(session, title="百讲活动安排", content="百周年纪念讲堂活动。")
        make_information(session, title="其他校园消息", content="百讲附近的校园信息。")
    with sessions() as session:
        results = search_information(session, "百讲活动")
    # A nearby mention without activity evidence no longer passes lexical coverage.
    assert len(results) == 1
    assert results[0].title == "百讲活动安排"
    assert results[0].citation(1)["source_url"] == "https://example.test/source"


def test_follow_up_retrieval_uses_history_as_query_hint(sessions, monkeypatch):
    config = settings()
    created = create_session(sessions, config, "127.0.0.1", user_id=ACCOUNT_ID)
    first_id = uuid4()
    state = begin_request(
        sessions,
        config,
        token=created["session_token"],
        user_id=ACCOUNT_ID,
        content="二教101现在上什么课？",
        client_request_id=first_id,
        ip="127.0.0.1",
    )
    finish_request(
        sessions,
        config,
        token=created["session_token"],
        user_id=ACCOUNT_ID,
        request_id=state["assistant_message"]["request_id"],
        answer="公开资料显示，二教101有《数据结构》课程。",
        status="completed",
        input_tokens=1,
        output_tokens=1,
        estimated_usage=False,
    )
    captured = {}

    def fake_search(_session, query, **kwargs):
        captured["query"] = query
        return ()

    monkeypatch.setattr("app.services.agent.service.search_information", fake_search)
    state = begin_request(
        sessions,
        config,
        token=created["session_token"],
        user_id=ACCOUNT_ID,
        content="这个课的老师是什么？",
        client_request_id=uuid4(),
        ip="127.0.0.1",
    )
    assert "数据结构" in captured["query"]
    assert "这个课的老师是什么" in captured["query"]


class _FakeStreamResponse:
    def __init__(self, lines=(), *, status_code=200, enter_error=None):
        self.lines = lines
        self.status_code = status_code
        self.enter_error = enter_error

    async def __aenter__(self):
        if self.enter_error:
            raise self.enter_error
        return self

    async def __aexit__(self, *_args):
        return None

    async def aiter_lines(self):
        for line in self.lines:
            yield line


class _FakeAsyncClient:
    def __init__(self, response):
        self.response = response
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_args):
        return None

    def stream(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        return self.response


@pytest.mark.anyio
@pytest.mark.parametrize("effort", ["", "high"])
async def test_model_stream_parses_text_and_usage(monkeypatch, effort):
    fake = _FakeAsyncClient(
        _FakeStreamResponse(
            [
                'data: {"choices":[{"delta":{"content":"你好"}}]}',
                'data: {"choices":[{"delta":{"content":"，校园"}}]}',
                'data: {"choices":[],"usage":{"prompt_tokens":-2,"completion_tokens":2}}',
                'data: {"choices":[],"usage":{"prompt_tokens":true,"completion_tokens":2}}',
                'data: {"choices":[],"usage":{"prompt_tokens":3,"completion_tokens":2}}',
                "data: [DONE]",
            ]
        )
    )
    monkeypatch.setattr("app.services.agent.llm.httpx.AsyncClient", lambda **_kwargs: fake)

    values = [
        value
        async for value in stream_completion(
            settings(
                llm_base_url="https://llm.example.test/v1",
                llm_api_key="test-key",
                llm_model="test-model",
                llm_reasoning_effort=effort,
            ),
            history=[],
            sources=(),
        )
    ]

    assert values == [
        ("你好", None),
        ("，校园", None),
        (None, {"input_tokens": 3, "output_tokens": 2}),
    ]
    assert fake.calls[0][0:2] == ("POST", "https://llm.example.test/v1/chat/completions")
    assert fake.calls[0][2]["json"]["stream"] is True
    payload = fake.calls[0][2]["json"]
    if effort:
        assert payload["reasoning_effort"] == "high"
        assert payload["max_completion_tokens"] == settings().max_output_tokens
        assert "max_tokens" not in payload
        assert "temperature" not in payload
    else:
        assert payload["max_tokens"] == settings().max_output_tokens
        assert payload["temperature"] == 0.2
        assert "reasoning_effort" not in payload
    system_prompt = payload["messages"][0]["content"]
    assert "校园信息助手" in system_prompt
    assert "历史对话只帮助理解上下文" in system_prompt
    assert "实时课表" in system_prompt


@pytest.mark.anyio
async def test_model_stream_sanitizes_timeout_and_http_failure(monkeypatch):
    timeout_client = _FakeAsyncClient(
        _FakeStreamResponse(enter_error=httpx.ReadTimeout("timed out"))
    )
    monkeypatch.setattr(
        "app.services.agent.llm.httpx.AsyncClient", lambda **_kwargs: timeout_client
    )
    with pytest.raises(AgentModelError, match="model_timeout"):
        async for _ in stream_completion(
            settings(llm_base_url="https://llm.example.test", llm_api_key="key", llm_model="m"),
            history=[],
            sources=(),
        ):
            pass

    failure_client = _FakeAsyncClient(_FakeStreamResponse(status_code=502))
    monkeypatch.setattr(
        "app.services.agent.llm.httpx.AsyncClient", lambda **_kwargs: failure_client
    )
    with pytest.raises(AgentModelError, match="model_unavailable"):
        async for _ in stream_completion(
            settings(llm_base_url="https://llm.example.test", llm_api_key="key", llm_model="m"),
            history=[],
            sources=(),
        ):
            pass


def test_close_session_deletes_only_that_session(sessions):
    config = settings()
    first = create_session(sessions, config, "127.0.0.1", user_id=ACCOUNT_ID)
    second = create_session(sessions, config, "127.0.0.1", user_id=ACCOUNT_ID)
    close_session(sessions, config, first["session_token"], user_id=ACCOUNT_ID)
    with pytest.raises(AgentError, match="invalid_session"):
        get_history(sessions, config, first["session_token"], user_id=ACCOUNT_ID)
    assert (
        get_history(sessions, config, second["session_token"], user_id=ACCOUNT_ID)["messages"] == []
    )


def test_expired_session_is_removed_on_access(sessions):
    config = settings()
    created = create_session(sessions, config, "127.0.0.1", user_id=ACCOUNT_ID)
    with sessions() as session, session.begin():
        row = session.scalar(select(AgentSession).where(AgentSession.id == created["session_id"]))
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)

    with pytest.raises(AgentError, match="session_expired"):
        get_history(sessions, config, created["session_token"], user_id=ACCOUNT_ID)


@pytest.mark.anyio
async def test_http_session_and_no_source_sse_flow(tmp_path, monkeypatch):
    app, database = make_api_app(tmp_path, monkeypatch)
    try:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer account-test-token"},
        ) as client:
            created = await client.post("/agent/sessions")
            assert created.status_code == 201
            session = created.json()
            headers = {"X-Agent-Session": session["session_token"]}
            response = await client.post(
                "/agent/messages/stream",
                headers=headers,
                json={"content": "没有资料的问题", "client_request_id": str(uuid4())},
            )
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            assert "event: delta" in response.text
            assert "我目前没有找到足够的公开资料来回答这个问题。" in response.text
            assert "event: done" in response.text

            current = await client.get("/agent/sessions/current", headers=headers)
            assert current.status_code == 200
            messages = current.json()["messages"]
            assert [message["role"] for message in messages] == ["user", "assistant"]
            assert messages[-1]["status"] == "completed"
            assert messages[-1]["citations"] == []
    finally:
        database.close()


@pytest.mark.anyio
async def test_http_model_sse_persists_citations_and_usage(tmp_path, monkeypatch):
    app, database = make_api_app(tmp_path, monkeypatch, model=True)
    try:
        with database.session_factory() as session, session.begin():
            make_information(session, title="百讲活动安排", content="今天有公开讲座。")
            session.flush()
            event = session.scalar(select(InformationRecord))
            event.place = MapPlaceRecord(
                id="library",
                name="图书馆",
                latitude=39.99,
                longitude=116.31,
                building_id="r3249649",
            )
            event.activity_start_at = datetime.now(UTC)
            event_id = str(event.id)

        async def fake_completion(_settings, *, history, sources):
            assert history[-1]["role"] == "user"
            assert sources[0].title == "百讲活动安排"
            yield "今天有", None
            yield "公开讲座。", None
            yield None, {"input_tokens": 12, "output_tokens": 5}

        monkeypatch.setattr("app.api.agent.router.stream_completion", fake_completion)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer account-test-token"},
        ) as client:
            created = await client.post("/agent/sessions")
            headers = {"X-Agent-Session": created.json()["session_token"]}
            request_id = str(uuid4())
            response = await client.post(
                "/agent/messages/stream",
                headers=headers,
                json={"content": "百讲活动", "client_request_id": request_id},
            )
            assert response.status_code == 200
            assert "event: citation" in response.text
            assert '"text":"今天有"' in response.text
            assert '"input_tokens":12' in response.text
            assert "event: done" in response.text

            current = await client.get("/agent/sessions/current", headers=headers)
            assistant = current.json()["messages"][-1]
            assert assistant["status"] == "completed"
            assert assistant["content"] == "今天有公开讲座。"
            assert assistant["usage"] == {
                "input_tokens": 12,
                "output_tokens": 5,
                "estimated": False,
            }
            citation = assistant["citations"][0]
            assert citation["title"] == "百讲活动安排"
            assert citation["information_id"] == event_id
            assert citation["resource_type"] == "activity"
            assert citation["map_building_id"] == "r3249649"
            assert '"resource_type":"activity"' in response.text
            detail_path = f"/content/activities/{event_id}"
            assert (await client.get(detail_path)).json()["information"]["id"] == event_id
            with database.session_factory.begin() as db:
                event = db.get(InformationRecord, UUID(event_id))
                event.title = "讲座改期"
                event.activity_status = "rescheduled"
            latest = (await client.get(detail_path)).json()["information"]
            assert (latest["title"], latest["activity_status"]) == ("讲座改期", "rescheduled")
            with database.session_factory.begin() as db:
                db.get(InformationRecord, UUID(event_id)).available = False
            assert (await client.get(detail_path)).status_code == 404
            history = await client.get(f"/agent/sessions/{created.json()['session_id']}")
            assert history.json()["messages"][-1]["citations"] == [citation]
            replay = await client.post(
                "/agent/messages/stream",
                headers=headers,
                json={"content": "百讲活动", "client_request_id": request_id},
            )
            assert '"resource_type":"activity"' in replay.text
            assert f'"information_id":"{event_id}"' in replay.text
    finally:
        database.close()


@pytest.mark.anyio
async def test_http_model_failure_emits_retryable_error_and_marks_message_failed(
    tmp_path, monkeypatch
):
    app, database = make_api_app(tmp_path, monkeypatch, model=True)
    try:
        with database.session_factory() as session, session.begin():
            make_information(session, title="百讲活动安排", content="今天有公开讲座。")

        async def broken_completion(*_args, **_kwargs):
            raise AgentModelError("model_timeout")
            yield  # pragma: no cover

        monkeypatch.setattr("app.api.agent.router.stream_completion", broken_completion)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer account-test-token"},
        ) as client:
            created = await client.post("/agent/sessions")
            headers = {"X-Agent-Session": created.json()["session_token"]}
            response = await client.post(
                "/agent/messages/stream",
                headers=headers,
                json={"content": "百讲活动", "client_request_id": str(uuid4())},
            )
            assert response.status_code == 200
            assert '"code":"model_timeout"' in response.text
            assert '"retryable":true' in response.text
            assert "event: done" not in response.text

            current = await client.get("/agent/sessions/current", headers=headers)
            assert current.json()["messages"][-1]["status"] == "failed"
    finally:
        database.close()


@pytest.mark.anyio
@pytest.mark.parametrize("provider_usage", [False, True])
async def test_usage_matches_sent_context_not_discarded_history(monkeypatch, provider_usage):
    import importlib

    from starlette.requests import Request

    from app.services.agent.schemas import SendMessageRequest

    router = importlib.import_module("app.api.agent.router")
    config = settings(
        llm_base_url="https://llm.example.test/v1",
        llm_api_key="test",
        llm_model="test",
        max_context_chars=350,
    )
    payloads, usages = [], []
    monkeypatch.setattr(router, "_factory", lambda _request: MagicMock())
    monkeypatch.setattr(router, "authenticated_user", lambda *args: SimpleNamespace(id=ACCOUNT_ID))
    monkeypatch.setattr(router, "get_agent_settings", lambda: config)
    monkeypatch.setattr(router, "finish_request", lambda *args, **kw: usages.append(kw))
    for count in (12, 40):
        state = {
            "duplicate": False,
            "sources": (),
            "history": [
                {"role": "user" if i % 2 == 0 else "assistant", "content": "x" * 100}
                for i in range(count)
            ],
            "assistant_message": {"id": "a", "request_id": "b", "citations": []},
        }
        monkeypatch.setattr(router, "begin_request", lambda *args, **kw: state)
        lines = ['data: {"choices":[{"delta":{"content":"hello"}}]}']
        if provider_usage:
            lines.append('data: {"usage":{"prompt_tokens":17,"completion_tokens":3}}')
        lines.append("data: [DONE]")
        fake = _FakeAsyncClient(_FakeStreamResponse(lines))
        monkeypatch.setattr("app.services.agent.llm.httpx.AsyncClient", lambda **kw: fake)
        request = Request(
            {
                "type": "http",
                "headers": [(b"authorization", b"Bearer test"), (b"x-agent-session", b"test")],
                "client": ("127.0.0.1", 1),
            }
        )
        response = await router.send_message(
            request,
            SendMessageRequest(content="x" * 100, client_request_id=uuid4()),
            SimpleNamespace(id=ACCOUNT_ID),
        )
        events = [event async for event in response.body_iterator]
        assert any("event: done" in event for event in events)
        payloads.append(fake.calls[0][2]["json"])
    assert payloads[0] == payloads[1]
    usages = [u for u in usages if u["status"] == "completed"]
    expected = sum(len(m["content"]) for m in payloads[0]["messages"]) // 4
    history_messages = [
        m for m in payloads[0]["messages"][1:] if not m["content"].startswith("<public_records>")
    ]
    assert sum(len(m["content"]) for m in history_messages) == 350
    assert [u["input_tokens"] for u in usages] == [17 if provider_usage else expected] * 2
    assert all(u["estimated_usage"] is not provider_usage for u in usages)


def test_reservation_uses_same_bounded_context_as_model(sessions):
    from app.services.agent.llm import completion_messages

    config = settings(
        llm_base_url="https://llm.example.test/v1",
        llm_api_key="test-key",
        llm_model="test-model",
        max_context_chars=10,
    )
    created = create_session(sessions, config, "127.0.0.1", user_id=ACCOUNT_ID)
    with sessions() as session, session.begin():
        make_information(session, title="课程", content="课程" * 100)
    state = begin_request(
        sessions,
        config,
        token=created["session_token"],
        user_id=ACCOUNT_ID,
        content="课程是什么",
        client_request_id=uuid4(),
        ip="127.0.0.1",
    )
    assert state["sources"]
    messages = completion_messages(config, history=state["history"], sources=state["sources"])
    assert (
        state["estimate"]
        == sum(len(m["content"]) for m in messages) // 4 + config.max_output_tokens
    )


def test_reasoning_configuration_rejects_invalid_value(monkeypatch):
    from app.core.config import get_agent_settings

    monkeypatch.setenv("AGENT_LLM_REASONING_EFFORT", "high")
    assert get_agent_settings().llm_reasoning_effort == "high"
    monkeypatch.setenv("AGENT_LLM_REASONING_EFFORT", "invalid-secret-value")
    with pytest.raises(RuntimeError, match="^AGENT_LLM_REASONING_EFFORT is invalid$"):
        get_agent_settings()


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("lines", "expected_chunks", "expected_code"),
    [
        (
            [
                'data: {"choices":[{"delta":{"content":"前半句"},"finish_reason":null}]}',
                'data: {"choices":[{"delta":{"content":"但未正常结束"}}]}',
            ],
            [("前半句", None), ("但未正常结束", None)],
            "model_incomplete_stream",
        ),
        (
            [
                'data: {"choices":[{"delta":{"content":"达到长度上限"},"finish_reason":"length"}]}',
                'data: {"choices":[],"usage":{"prompt_tokens":14,"completion_tokens":8}}',
                "data: [DONE]",
            ],
            [("达到长度上限", None), (None, {"input_tokens": 14, "output_tokens": 8})],
            "model_length_limit",
        ),
        (
            [
                'data: {"choices":[{"delta":{"content":"部分输出"},'
                '"finish_reason":"content_filter"}]}',
                "data: [DONE]",
            ],
            [("部分输出", None)],
            "model_content_filtered",
        ),
        (
            [
                'data: {"choices":[{"delta":{"content":"先发一点"}}]}',
                'data: {"error":{"message":"upstream aborted"}}',
                "data: [DONE]",
            ],
            [("先发一点", None)],
            "model_unavailable",
        ),
    ],
)
async def test_model_stream_rejects_eof_and_abnormal_finish_reasons(
    monkeypatch, lines, expected_chunks, expected_code
):
    fake = _FakeAsyncClient(_FakeStreamResponse(lines))
    monkeypatch.setattr("app.services.agent.llm.httpx.AsyncClient", lambda **_kwargs: fake)

    seen = []
    with pytest.raises(AgentModelError, match=f"^{expected_code}$"):
        async for item in stream_completion(
            settings(
                llm_base_url="https://llm.example.test/v1",
                llm_api_key="test-key",
                llm_model="test-model",
            ),
            history=[],
            sources=(),
        ):
            seen.append(item)

    assert seen == expected_chunks


@pytest.mark.anyio
async def test_http_partial_eof_and_length_truncation_never_mark_completed(tmp_path, monkeypatch):
    from app.db.models import AgentUserUsage

    app, database = make_api_app(tmp_path, monkeypatch, model=True)
    try:
        with database.session_factory() as session, session.begin():
            make_information(session, title="百讲活动安排", content="今晚七点有交响音乐会。")

        scripted_streams = [
            [
                'data: {"choices":[{"delta":{"content":"今晚七点有"}}]}',
                # Fault injection: EOF without [DONE] and without network exception.
            ],
            [
                'data: {"choices":[{"delta":{"content":"音乐会曲目包括"},'
                '"finish_reason":"length"}]}',
                'data: {"choices":[],"usage":{"prompt_tokens":40,"completion_tokens":16}}',
                "data: [DONE]",
            ],
        ]

        def fake_client(**_kwargs):
            return _FakeAsyncClient(_FakeStreamResponse(scripted_streams.pop(0)))

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer account-test-token"},
        ) as client:
            monkeypatch.setattr("app.services.agent.llm.httpx.AsyncClient", fake_client)
            created = (await client.post("/agent/sessions")).json()
            sid = created["session_id"]

            eof_res = await client.post(
                f"/agent/sessions/{sid}/messages/stream",
                json={"content": "百讲活动", "client_request_id": str(uuid4())},
            )
            assert eof_res.status_code == 200
            assert '"text":"今晚七点有"' in eof_res.text
            assert '"code":"model_incomplete_stream"' in eof_res.text
            assert "event: done" not in eof_res.text

            restored = (await client.get(f"/agent/sessions/{sid}")).json()
            eof_msg = restored["messages"][-1]
            assert eof_msg["status"] == "failed"
            assert eof_msg["error_code"] == "model_incomplete_stream"
            assert eof_msg["content"] == "今晚七点有"
            assert eof_msg["citations"][0]["title"] == "百讲活动安排"
            rate_res = await client.post(
                f"/agent/sessions/{sid}/messages/{eof_msg['id']}/rating",
                json={"rating": "like"},
            )
            assert rate_res.status_code == 404

            length_res = await client.post(
                f"/agent/sessions/{sid}/messages/stream",
                json={"content": "百讲活动", "client_request_id": str(uuid4())},
            )
            assert length_res.status_code == 200
            assert '"code":"model_length_limit"' in length_res.text
            assert "event: done" not in length_res.text

            restored_after = (await client.get(f"/agent/sessions/{sid}")).json()
            length_msg = restored_after["messages"][-1]
            assert length_msg["status"] == "failed"
            assert length_msg["error_code"] == "model_length_limit"
            assert length_msg["content"] == "音乐会曲目包括"

        with database.session_factory() as db:
            usage = db.get(AgentUserUsage, ACCOUNT_ID)
            assert usage is not None
            assert usage.active_request_id is None
            assert usage.tokens_reserved == 0
            assert usage.tokens_used > 0
    finally:
        database.close()


@pytest.mark.anyio
async def test_retry_replays_completed_once_and_recovers_failed_or_cancelled_in_place(
    tmp_path, monkeypatch
):
    from app.db.models import AgentMessage, AgentUserUsage

    app, database = make_api_app(tmp_path, monkeypatch, model=True)
    try:
        with database.session_factory() as session, session.begin():
            make_information(session, title="图书馆讲座", content="周五下午有古籍修复讲座。")

        upstream_calls = 0
        fail_first_attempt = False

        def fake_client(**_kwargs):
            nonlocal upstream_calls, fail_first_attempt
            upstream_calls += 1
            if fail_first_attempt:
                fail_first_attempt = False
                return _FakeAsyncClient(
                    _FakeStreamResponse(['data: {"choices":[{"delta":{"content":"半截断流"}}]}'])
                )
            return _FakeAsyncClient(
                _FakeStreamResponse(
                    [
                        'data: {"choices":[{"delta":{"content":"周五下午有古籍修复讲座 [S1]。"},'
                        '"finish_reason":"stop"}]}',
                        'data: {"choices":[],"usage":{"prompt_tokens":20,"completion_tokens":10}}',
                        "data: [DONE]",
                    ]
                )
            )

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"Authorization": "Bearer account-test-token"},
        ) as client:
            monkeypatch.setattr("app.services.agent.llm.httpx.AsyncClient", fake_client)
            created = (await client.post("/agent/sessions")).json()
            sid = created["session_id"]

            # 1) Backend completed, client lost terminal event and retries with same ID.
            cid_completed = str(uuid4())
            first = await client.post(
                f"/agent/sessions/{sid}/messages/stream",
                json={"content": "图书馆讲座", "client_request_id": cid_completed},
            )
            assert "event: done" in first.text
            assert upstream_calls == 1
            with database.session_factory() as db:
                tokens_after_first = db.get(AgentUserUsage, ACCOUNT_ID).tokens_used
                assert tokens_after_first == 30
            quota = (await client.get("/agent/quota")).json()
            assert (quota["used"], quota["reserved"]) == (30, 0)

            replayed = await client.post(
                f"/agent/sessions/{sid}/messages/stream",
                json={"content": "图书馆讲座", "client_request_id": cid_completed},
            )
            assert replayed.status_code == 200
            assert "event: citation" in replayed.text
            assert "周五下午有古籍修复讲座 [S1]。" in replayed.text
            assert "event: done" in replayed.text
            assert upstream_calls == 1  # Zero extra model calls on replay!
            assert (await client.get("/agent/quota")).json() == quota
            assert '"input_tokens":20,"output_tokens":10,"estimated":false' in replayed.text
            with database.session_factory() as db:
                assert db.get(AgentUserUsage, ACCOUNT_ID).tokens_used == tokens_after_first

            conflict = await client.post(
                f"/agent/sessions/{sid}/messages/stream",
                json={"content": "篡改后的不同问题", "client_request_id": cid_completed},
            )
            assert conflict.status_code == 409
            assert conflict.json()["detail"]["code"] == "request_conflict"

            # 2) Failed attempt followed by retry with same client_request_id recovers in place.
            cid_failed = str(uuid4())
            fail_first_attempt = True
            broken = await client.post(
                f"/agent/sessions/{sid}/messages/stream",
                json={"content": "图书馆讲座几点", "client_request_id": cid_failed},
            )
            assert '"code":"model_incomplete_stream"' in broken.text
            assert upstream_calls == 2

            before_retry = (await client.get(f"/agent/sessions/{sid}")).json()["messages"]
            assert len(before_retry) == 4
            assert before_retry[-1]["status"] == "failed"
            assert before_retry[-1]["usage"] is None
            failed_user_id = before_retry[-2]["id"]
            failed_assistant_id = before_retry[-1]["id"]

            recovered = await client.post(
                f"/agent/sessions/{sid}/messages/stream",
                json={"content": "图书馆讲座几点", "client_request_id": cid_failed},
            )
            assert recovered.status_code == 200
            assert "event: done" in recovered.text
            assert upstream_calls == 3

            after_retry = (await client.get(f"/agent/sessions/{sid}")).json()["messages"]
            assert len(after_retry) == 4  # Updated in place, no duplicate messages!
            assert after_retry[-2]["id"] == failed_user_id
            assert after_retry[-2]["client_request_id"] == cid_failed
            assert after_retry[-1]["id"] == failed_assistant_id
            assert after_retry[-1]["status"] == "completed"
            assert after_retry[-1]["error_code"] is None
            assert after_retry[-1]["content"] == "周五下午有古籍修复讲座 [S1]。"

            # 3) Pending returns 409; cancelled also recovers in place.
            with database.session_factory() as db, db.begin():
                assistant_row = db.get(AgentMessage, UUID(failed_assistant_id))
                assistant_row.payload = {**assistant_row.payload, "status": "pending"}
            in_flight = await client.post(
                f"/agent/sessions/{sid}/messages/stream",
                json={"content": "图书馆讲座几点", "client_request_id": cid_failed},
            )
            assert in_flight.status_code == 409
            assert in_flight.json()["detail"]["code"] == "request_in_progress"
            assert upstream_calls == 3

            with database.session_factory() as db, db.begin():
                assistant_row = db.get(AgentMessage, UUID(failed_assistant_id))
                assistant_row.payload = {**assistant_row.payload, "status": "cancelled"}
            from_cancelled = await client.post(
                f"/agent/sessions/{sid}/messages/stream",
                json={"content": "图书馆讲座几点", "client_request_id": cid_failed},
            )
            assert from_cancelled.status_code == 200
            assert "event: done" in from_cancelled.text
            assert upstream_calls == 4
    finally:
        database.close()
