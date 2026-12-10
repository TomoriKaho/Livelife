import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import aclosing
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials

from app.api.accounts.router import bearer, get_current_user
from app.core.config import get_agent_settings
from app.db.models.accounts import User
from app.db.session import Database
from app.services.accounts.auth import TEST_USER_ID, authenticated_user
from app.services.agent.citations import CitationStream
from app.services.agent.llm import (
    AgentModelError,
    FullTextRequest,
    estimate_input_tokens,
    stream_completion,
)
from app.services.agent.schemas import (
    AgentLimitResponse,
    AgentQuotaResponse,
    AgentRatingRequest,
    ConversationResponse,
    CreateSessionResponse,
    PinSessionRequest,
    SendMessageRequest,
    SessionListResponse,
    SessionResponse,
    SessionSummary,
)
from app.services.agent.service import (
    AgentError,
    begin_fulltext_round,
    begin_request,
    close_session,
    create_session,
    finish_request,
    get_conversation,
    get_history,
    get_quota,
    list_sessions,
    pin_session,
    rate_message,
)


def _agent_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
) -> User:
    # Do not keep the auth dependency's read transaction/connection for the
    # lifetime of SSE; each subsequent stream check opens a short transaction.
    with _factory(request)() as session:
        user = get_current_user(request, credentials, session)
        if user.id == TEST_USER_ID:
            raise HTTPException(status_code=403, detail={"code": "verified_account_required"})
        return user


router = APIRouter(prefix="/agent", tags=["agent"])

# Keep idle streams below the preview gateway's 30-second upstream read timeout.
SSE_HEARTBEAT_SECONDS = 10


def _factory(request: Request):
    database: Database = request.app.state.database
    if database.session_factory is None:
        raise HTTPException(status_code=503, detail={"code": "database_not_configured"})
    return database.session_factory


def _token(request: Request) -> str:
    token = str(request.path_params.get("session_id") or request.headers.get("x-agent-session", ""))
    if not token.strip():
        raise HTTPException(status_code=401, detail={"code": "session_token_required"})
    return token.strip()


_LIMIT_RESPONSES = {
    429: {
        "model": AgentLimitResponse,
        "description": "Request, concurrency or token limit reached",
        "headers": {
            "Retry-After": {"description": "Seconds before retry", "schema": {"type": "integer"}}
        },
    }
}


def _raise_agent_error(error: AgentError) -> None:
    headers = {"Retry-After": str(error.retry_after)} if error.retry_after is not None else None
    detail = {"code": error.code}
    if error.reset_at is not None:
        detail["reset_at"] = error.reset_at.isoformat()
    raise HTTPException(
        status_code=error.status_code,
        detail=detail,
        headers=headers,
    ) from error


def _sse(event: str, data: dict) -> str:
    return (
        f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"
    )


def _completed_usage(message: dict) -> dict | None:
    if message.get("role") != "assistant" or message.get("status") != "completed":
        return None
    inputs, outputs = message.get("input_tokens"), message.get("output_tokens")
    estimated = message.get("estimated_usage")
    if type(inputs) is not int or inputs < 0 or type(outputs) is not int or outputs < 0:
        return None
    if not isinstance(estimated, bool):
        return None
    return {"input_tokens": inputs, "output_tokens": outputs, "estimated": estimated}


def _public_message(message: dict) -> dict:
    return {
        "id": message["id"],
        "role": message["role"],
        "content": message["content"],
        "status": message["status"],
        "error_code": message.get("error_code"),
        "citations": message.get("citations", []),
        "rating": message.get("rating"),
        "usage": _completed_usage(message),
        "created_at": message["created_at"],
        "client_request_id": message.get("client_request_id"),
        "request_id": message.get("request_id"),
        "completed_at": message.get("completed_at"),
    }


@router.get("/quota", response_model=AgentQuotaResponse)
def account_quota(request: Request, response: Response, user: User = Depends(_agent_user)):
    response.headers["Cache-Control"] = "no-store"
    return get_quota(_factory(request), get_agent_settings(), user_id=user.id)


@router.post(
    "/sessions",
    response_model=CreateSessionResponse,
    status_code=status.HTTP_201_CREATED,
    responses=_LIMIT_RESPONSES,
)
def new_session(request: Request, user: User = Depends(_agent_user)):
    try:
        return create_session(
            _factory(request), get_agent_settings(), _client_ip(request), user_id=user.id
        )
    except AgentError as error:
        _raise_agent_error(error)


@router.get("/sessions/current", response_model=SessionResponse)
def current_session(request: Request, user: User = Depends(_agent_user)):
    try:
        result = get_history(
            _factory(request), get_agent_settings(), _token(request), user_id=user.id
        )
        result["messages"] = [_public_message(message) for message in result["messages"]]
        return result
    except AgentError as error:
        _raise_agent_error(error)


@router.post("/sessions/close", status_code=status.HTTP_204_NO_CONTENT)
def end_session(request: Request, user: User = Depends(_agent_user)):
    try:
        close_session(_factory(request), get_agent_settings(), _token(request), user_id=user.id)
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except AgentError as error:
        _raise_agent_error(error)


@router.post("/messages/{message_id}/rating", status_code=status.HTTP_204_NO_CONTENT)
def submit_rating(
    message_id: UUID,
    payload: AgentRatingRequest,
    request: Request,
    user: User = Depends(_agent_user),
):
    if payload.rating not in {None, "like", "dislike"}:
        raise HTTPException(status_code=422, detail={"code": "invalid_rating"})
    try:
        rate_message(
            _factory(request),
            get_agent_settings(),
            token=_token(request),
            user_id=user.id,
            message_id=message_id,
            rating=payload.rating,
        )
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    except AgentError as error:
        _raise_agent_error(error)


def _client_ip(request: Request) -> str:
    # Uvicorn's ProxyHeadersMiddleware only trusts forwarded headers from its
    # configured proxy addresses. Never parse X-Forwarded-For directly here.
    return request.client.host if request.client else "unknown"


@router.post("/messages/stream", responses=_LIMIT_RESPONSES)
async def send_message(
    request: Request, payload: SendMessageRequest, user: User = Depends(_agent_user)
):
    factory = _factory(request)
    settings = get_agent_settings()
    token = _token(request)
    try:
        state = begin_request(
            factory,
            settings,
            token=token,
            user_id=user.id,
            content=payload.content,
            client_request_id=payload.client_request_id,
            ip=_client_ip(request),
            browsing_campus=payload.browsing_campus,
            location=payload.location.model_dump() if payload.location else None,
        )
    except AgentError as error:
        _raise_agent_error(error)

    timed_out = False

    async def events() -> AsyncIterator[str]:
        if state["duplicate"]:
            _, assistant = state["messages"]
            yield _sse(
                "message_start",
                {"message_id": assistant["id"], "request_id": assistant.get("request_id")},
            )
            for citation in assistant.get("citations", []):
                yield _sse("citation", citation)
            if assistant.get("content"):
                yield _sse("delta", {"text": assistant["content"]})
            usage = _completed_usage(assistant)
            if usage is not None:
                yield _sse("usage", usage)
            yield _sse("done", {"message_id": assistant["id"], "status": "completed"})
            return

        assistant = state["assistant_message"]
        request_id = assistant["request_id"]
        answer = ""
        input_tokens = 0
        output_tokens = 0
        estimated = True
        finalized = False
        yield _sse("message_start", {"message_id": assistant["id"], "request_id": request_id})
        citations = []
        cited_ranks = set()
        try:
            sources = state["sources"]
            if not sources and not settings.llm_configured:
                answer = "我目前没有找到足够的公开资料来回答这个问题。"
                yield _sse("delta", {"text": answer})
            elif not settings.llm_configured:
                raise AgentModelError("model_not_configured")
            else:
                estimated = False
                for round_number in (1, 2):
                    options = {} if round_number == 1 else {"allow_fulltext": False}
                    fulltext = None
                    usage = None
                    evidence = CitationStream(sources, prefix=answer)
                    round_chars = 0
                    try:
                        async with aclosing(
                            stream_completion(
                                settings, history=state["history"], sources=sources, **options
                            )
                        ) as completion:
                            async for item, reported_usage in completion:
                                if reported_usage is not None:
                                    usage = reported_usage
                                if isinstance(item, FullTextRequest):
                                    fulltext = item
                                elif item:
                                    round_chars += len(item)
                                    delta, used = evidence.feed(item)
                                    answer += delta
                                    new_cards = []
                                    for source in used:
                                        if source.rank not in cited_ranks:
                                            cited_ranks.add(source.rank)
                                            new_cards.append(source.citation(source.rank))
                                    citations.extend(new_cards)
                                    if delta:
                                        yield _sse("delta", {"text": delta})
                                    for card in new_cards:
                                        yield _sse("citation", card)
                            trailing, _ = evidence.feed("", final=True)
                            if trailing:
                                answer += trailing
                                yield _sse("delta", {"text": trailing})
                    finally:
                        if usage is None:
                            estimated = True
                            input_tokens += estimate_input_tokens(
                                settings, history=state["history"], sources=sources, **options
                            )
                            output_tokens += (
                                round_chars + (len(str(fulltext.ranks)) if fulltext else 0)
                            ) // 4
                        else:
                            input_tokens += usage["input_tokens"]
                            output_tokens += usage["output_tokens"]
                    if fulltext is None:
                        break
                    if not still_authenticated():
                        raise AgentError("authentication_required", 401)
                    sources = begin_fulltext_round(
                        factory, settings, state, fulltext.ranks, input_tokens + output_tokens
                    )
                    if answer:
                        answer += "\n\n"
                        yield _sse("delta", {"text": "\n\n"})
                    if not sources:
                        notice = "目前无法读取所需的公开资料来核实这个问题。"
                        answer += notice
                        yield _sse("delta", {"text": notice})
                        break
                if not answer.strip():
                    raise AgentModelError("model_empty_response")

            finish_request(
                factory,
                settings,
                token=token,
                user_id=user.id,
                request_id=request_id,
                answer=answer,
                citations=citations,
                status="completed",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                estimated_usage=estimated,
            )
            finalized = True
            yield _sse(
                "usage",
                {
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "estimated": estimated,
                },
            )
            yield _sse("done", {"message_id": assistant["id"], "status": "completed"})
        except (AgentModelError, AgentError) as error:
            code = error.code if isinstance(error, AgentError) else str(error)
            finish_request(
                factory,
                settings,
                token=token,
                user_id=user.id,
                request_id=request_id,
                answer=answer,
                citations=citations,
                status="failed",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                estimated_usage=estimated,
                error_code=code,
            )
            finalized = True
            yield _sse("error", {"code": code, "retryable": code != "authentication_required"})
        except asyncio.CancelledError:
            raise
        except Exception:
            finish_request(
                factory,
                settings,
                token=token,
                user_id=user.id,
                request_id=request_id,
                answer=answer,
                citations=citations,
                status="failed",
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                estimated_usage=True,
                error_code="agent_internal_error",
            )
            finalized = True
            yield _sse("error", {"code": "agent_internal_error", "retryable": True})
        finally:
            if not finalized:
                try:
                    finish_request(
                        factory,
                        settings,
                        token=token,
                        user_id=user.id,
                        request_id=request_id,
                        answer=answer,
                        citations=citations,
                        status="failed" if timed_out else "cancelled",
                        input_tokens=input_tokens,
                        output_tokens=output_tokens,
                        estimated_usage=True,
                        error_code="model_timeout" if timed_out else None,
                    )
                except Exception:
                    pass

    account_token = request.headers.get("authorization", "").partition(" ")[2].strip()

    def still_authenticated() -> bool:
        with factory() as db:
            current = authenticated_user(db, account_token)
            return current is not None and current.id == user.id and current.id != TEST_USER_ID

    async def guarded_events() -> AsyncIterator[str]:
        nonlocal timed_out
        loop = asyncio.get_running_loop()
        last_write = loop.time()
        deadline = last_write + settings.llm_timeout_seconds
        stream = events()
        pending = None

        def settle_cancelled() -> None:
            if not state["duplicate"]:
                finish_request(
                    factory,
                    settings,
                    token=token,
                    user_id=user.id,
                    request_id=state["assistant_message"]["request_id"],
                    answer="",
                    status="failed" if timed_out else "cancelled",
                    input_tokens=0,
                    output_tokens=0,
                    estimated_usage=True,
                    error_code="model_timeout" if timed_out else None,
                )

        async def deadline_watchdog() -> None:
            nonlocal timed_out
            await asyncio.sleep(settings.llm_timeout_seconds)
            timed_out = True
            # Independent of downstream reads: a stalled client must not keep
            # the provider connection alive beyond the concurrency lease.
            if pending is not None:
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
            await stream.aclose()
            settle_cancelled()

        watchdog = asyncio.create_task(deadline_watchdog())
        try:
            while True:
                remaining = deadline - loop.time()
                if timed_out or remaining <= 0:
                    timed_out = True
                    yield _sse("error", {"code": "model_timeout", "retryable": True})
                    return
                if not still_authenticated():
                    yield _sse("error", {"code": "authentication_required", "retryable": False})
                    return
                if pending is None:
                    pending = asyncio.create_task(anext(stream))
                done, _ = await asyncio.wait({pending}, timeout=min(1, remaining))
                if timed_out:
                    continue
                if not done and loop.time() - last_write < SSE_HEARTBEAT_SECONDS:
                    continue
                if not still_authenticated():
                    yield _sse("error", {"code": "authentication_required", "retryable": False})
                    return
                last_write = loop.time()
                if not done:
                    # SSE comments keep the connection open without advancing the model iterator.
                    yield ": keep-alive\n\n"
                    continue
                try:
                    event = pending.result()
                except StopAsyncIteration:
                    return
                pending = None
                if event.startswith(("event: done\n", "event: error\n")):
                    watchdog.cancel()
                yield event
        finally:
            if not timed_out:
                watchdog.cancel()
            await asyncio.gather(watchdog, return_exceptions=True)
            if pending is not None:
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
            await stream.aclose()
            # Covers revocation/disconnect before the generator entered its try.
            settle_cancelled()

    return StreamingResponse(
        guarded_events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/sessions", response_model=SessionListResponse)
def conversations(
    request: Request,
    query: str = Query("", max_length=200),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0, le=100000),
    user: User = Depends(_agent_user),
):
    return list_sessions(
        _factory(request), user_id=user.id, query=query, limit=limit, offset=offset
    )


@router.get("/sessions/{session_id}", response_model=ConversationResponse)
def conversation(
    session_id: UUID,
    request: Request,
    limit: int = Query(50, ge=1, le=100),
    before: int | None = Query(None, ge=1),
    user: User = Depends(_agent_user),
):
    try:
        result = get_conversation(
            _factory(request),
            get_agent_settings(),
            session_id,
            user_id=user.id,
            limit=limit,
            before=before,
        )
        result["messages"] = [_public_message(message) for message in result["messages"]]
        return result
    except AgentError as error:
        _raise_agent_error(error)


@router.delete("/sessions/{session_id}", status_code=204)
def delete_conversation(session_id: UUID, request: Request, user: User = Depends(_agent_user)):
    return end_session(request, user)


@router.patch("/sessions/{session_id}", response_model=SessionSummary)
def pin_conversation(
    session_id: UUID,
    payload: PinSessionRequest,
    request: Request,
    user: User = Depends(_agent_user),
):
    try:
        return pin_session(
            _factory(request),
            get_agent_settings(),
            session_id,
            user_id=user.id,
            is_pinned=payload.is_pinned,
        )
    except AgentError as error:
        _raise_agent_error(error)


@router.post("/sessions/{session_id}/messages/stream", responses=_LIMIT_RESPONSES)
async def conversation_stream(
    session_id: UUID,
    request: Request,
    payload: SendMessageRequest,
    user: User = Depends(_agent_user),
):
    return await send_message(request, payload, user)


@router.post("/sessions/{session_id}/messages/{message_id}/rating", status_code=204)
def conversation_rating(
    session_id: UUID,
    message_id: UUID,
    payload: AgentRatingRequest,
    request: Request,
    user: User = Depends(_agent_user),
):
    return submit_rating(message_id, payload, request, user)
