from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.exc import OperationalError
from test_article_feed import database as database_fixture
from test_favorites import client as client_fixture
from test_feedback import PASSWORD, account, payload

from app.db.models import FeedbackEvent, UserFeedback
from app.services.feedback.__main__ import execute, parser
from app.services.feedback.service import FeedbackError, change_status

database = database_fixture
client = client_fixture


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_owned_history_detail_progress_and_private_audit(database, client):
    _, headers = account(database)
    _, other = account(database)
    receipt = (await client.post("/feedback", headers=headers, json=payload())).json()
    target = receipt["id"]
    detail = (await client.get(f"/feedback/{target}", headers=headers)).json()
    assert set(detail) == {"id", "submitted_at", "content", "status", "public_note", "updated_at"}
    assert detail["public_note"] is None and detail["updated_at"] is None
    assert detail["id"] == target and detail["submitted_at"] == receipt["submitted_at"]
    args = parser().parse_args(
        [
            "set-status",
            target,
            "processing",
            "--version",
            "1",
            "--actor",
            "private-operator",
            "--reason",
            "private-diagnostic",
            "--public-note",
            "正在核实你报告的问题",
        ]
    )
    assert execute(args, database)["changed"]
    response = await client.get(f"/feedback/{target}", headers=headers)
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["public_note"] == "正在核实你报告的问题"
    assert response.json()["status"] == "processing" and response.json()["updated_at"]
    assert "private-operator" not in response.text and "private-diagnostic" not in response.text
    page = (await client.get("/feedback", headers=headers)).json()
    assert page["items"] == [response.json()] and page["next_offset"] is None
    assert (await client.get("/feedback", headers=other)).json()["items"] == []
    foreign = await client.get(f"/feedback/{target}", headers=other)
    missing = await client.get(f"/feedback/{uuid4()}", headers=other)
    assert foreign.status_code == missing.status_code == 404 and foreign.json() == missing.json()
    assert foreign.headers["cache-control"] == "no-store"
    assert (await client.get(f"/feedback/{target}")).status_code == 401


@pytest.mark.anyio
async def test_pagination_relogin_revocation_and_deletion(database, client):
    _, headers = account(database)
    ids = []
    for _ in range(3):
        ids.append((await client.post("/feedback", headers=headers, json=payload())).json()["id"])
    a = (await client.get("/feedback?limit=2", headers=headers)).json()
    b = (await client.get("/feedback?limit=2&offset=2", headers=headers)).json()
    assert a["next_offset"] == 2 and b["next_offset"] is None
    assert {r["id"] for r in a["items"] + b["items"]} == set(ids)
    for query in ("limit=0", "limit=51", "offset=-1"):
        invalid = await client.get(f"/feedback?{query}", headers=headers)
        assert invalid.status_code == 422 and invalid.headers["cache-control"] == "no-store"
    email = (await client.get("/auth/me", headers=headers)).json()["email"]
    assert (await client.post("/auth/logout", headers=headers)).status_code == 204
    assert (await client.get("/feedback", headers=headers)).status_code == 401
    login = (await client.post("/auth/login", json={"email": email, "password": PASSWORD})).json()
    headers = {"Authorization": f"Bearer {login['access_token']}"}
    assert len((await client.get("/feedback", headers=headers)).json()["items"]) == 3
    assert (
        await client.request("DELETE", "/auth/me", headers=headers, json={"password": PASSWORD})
    ).status_code == 204
    assert (await client.get(f"/feedback/{ids[0]}", headers=headers)).status_code == 401
    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(UserFeedback)) == 0
        assert session.scalar(select(func.count()).select_from(FeedbackEvent)) == 0


@pytest.mark.anyio
async def test_public_note_updates_are_versioned_and_stale_identity_maps_cannot_overwrite(
    database, client
):
    _, headers = account(database)
    target = UUID((await client.post("/feedback", headers=headers, json=payload())).json()["id"])
    with database.session_factory() as stale:
        old = stale.get(UserFeedback, target)
        with database.session_factory() as session:
            assert change_status(
                session,
                target,
                "resolved",
                actor="internal",
                reason="diagnostic",
                version=1,
                public_note="已修复",
            )
        with pytest.raises(FeedbackError) as conflict:
            change_status(
                stale, target, "processing", actor="internal", reason="stale", version=old.version
            )
        assert conflict.value.status == 409
    with database.session_factory() as session:
        assert change_status(
            session,
            target,
            "resolved",
            actor="internal",
            reason="补充说明",
            version=2,
            public_note="已修复，请更新",
        )
        assert not change_status(
            session, target, "resolved", actor="internal", reason="no change", version=3
        )
        assert change_status(
            session, target, "processing", actor="internal", reason="reopen", version=3
        )
    row = (await client.get(f"/feedback/{target}", headers=headers)).json()
    assert row["status"] == "processing" and row["public_note"] is None
    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(FeedbackEvent)) == 3
        for note in ("x" * 1001, "\x00"):
            with pytest.raises(FeedbackError) as invalid:
                change_status(
                    session,
                    target,
                    "processing",
                    actor="internal",
                    reason="invalid",
                    version=4,
                    public_note=note,
                )
            assert invalid.value.status == 422


@pytest.mark.anyio
async def test_read_failure_and_validation_never_expose_private_input(database, client):
    _, headers = account(database)
    target = (await client.post("/feedback", headers=headers, json=payload())).json()["id"]
    invalid = await client.get("/feedback/invalid-private-identifier", headers=headers)
    assert invalid.status_code == 422 and invalid.headers["cache-control"] == "no-store"
    assert "invalid-private-identifier" not in invalid.text

    def fail_read(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("SELECT") and "FROM user_feedback" in statement:
            raise OperationalError("private SQL marker", {}, Exception("private diagnostic"))

    event.listen(database.engine, "before_cursor_execute", fail_read)
    try:
        for path in ("/feedback", f"/feedback/{target}"):
            response = await client.get(path, headers=headers)
            assert response.status_code == 503
            assert response.headers["cache-control"] == "no-store"
            assert response.json() == {"detail": "Feedback persistence unavailable"}
    finally:
        event.remove(database.engine, "before_cursor_execute", fail_read)
    assert (await client.get(f"/feedback/{target}", headers=headers)).status_code == 200


@pytest.mark.anyio
async def test_public_note_and_audit_rollback_together(database, client):
    _, headers = account(database)
    target = UUID((await client.post("/feedback", headers=headers, json=payload())).json()["id"])

    def fail_audit(_connection, _cursor, statement, _parameters, _context, _many):
        if statement.startswith("INSERT INTO feedback_events"):
            raise OperationalError("synthetic storage fault", {}, Exception("synthetic"))

    event.listen(database.engine, "before_cursor_execute", fail_audit)
    try:
        with database.session_factory() as session, pytest.raises(OperationalError):
            change_status(
                session,
                target,
                "resolved",
                actor="internal",
                reason="private reason",
                version=1,
                public_note="不应发布",
            )
    finally:
        event.remove(database.engine, "before_cursor_execute", fail_audit)
    with database.session_factory() as session:
        row = session.get(UserFeedback, target)
        assert row.status == "pending" and row.public_note is None and row.updated_at is None
        assert row.version == 1
        assert session.scalar(select(func.count()).select_from(FeedbackEvent)) == 0
        assert change_status(
            session,
            target,
            "resolved",
            actor="internal",
            reason="retry",
            version=1,
            public_note="已处理",
        )
    assert (await client.get(f"/feedback/{target}", headers=headers)).json()[
        "public_note"
    ] == "已处理"
