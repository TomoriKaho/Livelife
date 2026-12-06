"""Persistent consent, evidence-driven ranking and revocable reminder plans."""

import json
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from test_favorites import account
from test_favorites import client as client_fixture
from test_favorites import database as database_fixture

from app.db.models import (
    ContentClassification,
    InformationRecord,
    ProcessingJob,
    UserNotice,
    UserPreference,
)
from app.schemas.information import InformationInput
from app.schemas.preferences import PreferencesPatch
from app.services.content.aggregation import InformationAggregator
from app.services.content.processing.model import Limits, ModelFailure
from app.services.favorites.service import remove_favorite, save_favorite
from app.services.notifications.service import inbox, quiet_delivery, reminder_plan, sync_notices
from app.services.preferences.service import update_preferences
from app.services.recommendations.classification import (
    InterestModel,
    classify,
)
from app.services.recommendations.service import recommend

database = database_fixture
client = client_fixture


@pytest.fixture
def anyio_backend():
    return "asyncio"


def seed(db, **kwargs):
    now = datetime.now(UTC)
    values = dict(
        platform="test",
        source_id=str(uuid4()),
        title="天文学讲座",
        content="天文学讲座，面向全校开放。",
        fetched_at=now,
        activity_start_at=now + timedelta(hours=2),
    )
    values.update(kwargs)
    with db.session_factory() as session:
        return InformationAggregator(session).ingest([InformationInput(**values)])[0]


class Model(InterestModel):
    configured = True
    identity = "fixture|interests"
    name = "fixture"
    timeout = 2
    limits = Limits(requests_per_minute=100)

    def __init__(self):
        self.output = {
            "tags": [{"tag": "lecture", "quote": "天文学讲座"}],
            "summary_quote": "天文学讲座",
        }
        self.calls = 0

    async def extract(self, source):
        self.calls += 1
        return json.dumps(self.output, ensure_ascii=False), {"total_tokens": 20}


@pytest.mark.anyio
async def test_preferences_auth_atomic_interests_account_isolation_and_deletion(database, client):
    owner, headers = account(database)
    other, other_headers = account(database)
    assert (await client.get("/preferences/me")).status_code == 401
    defaults = (await client.get("/preferences/me", headers=headers)).json()
    assert defaults["identity"] == "unspecified" and defaults["reminders"] is False
    result = await client.patch(
        "/preferences/me",
        headers=headers,
        json={
            "identity": "postgraduate",
            "interests": ["lecture"],
            "reminders": True,
            "quiet": True,
            "onboarding_completed": True,
        },
    )
    assert result.status_code == 200, result.text
    assert (await client.get("/profile/me", headers=headers)).json()["interests"] == ["lecture"]
    assert (await client.get("/preferences/me", headers=other_headers)).json() == defaults
    assert (
        await client.patch(
            "/preferences/me", headers=headers, json={"personalized": False, "interests": ["ai"]}
        )
    ).status_code == 422
    assert (await client.get("/preferences/me", headers=headers)).json()["personalized"] is True
    for value in ({"gender": "private"}, {"identity": None}, {"quiet": "true"}):
        assert (
            await client.patch("/preferences/me", headers=headers, json=value)
        ).status_code == 422
    response = await client.request(
        "DELETE", "/auth/me", headers=headers, json={"password": "test-password-100"}
    )
    assert response.status_code == 204
    with database.session_factory() as session:
        assert session.get(UserPreference, owner) is None
    assert (await client.get("/preferences/me", headers=other_headers)).status_code == 200


@pytest.mark.anyio
async def test_recommendations_reuse_agent_jobs_and_deterministic_consent(database, client):
    owner, headers = account(database)
    item = seed(database)
    model = Model()
    with database.session_factory() as session:
        row = session.get(InformationRecord, item.id)
        assert await classify(database.session_factory, row, model) == "published"
        assert await classify(database.session_factory, row, model) == "published"
    assert model.calls == 1
    with database.session_factory() as session:
        update_preferences(session, owner, PreferencesPatch(interests=["lecture"]))
        result = recommend(session, owner)
        assert result["items"][0]["evidence"][0]["quote"] == "天文学讲座"
        assert "学术讲座" in result["items"][0]["reasons"][0]
        update_preferences(
            session, owner, PreferencesPatch(use_interests=False, use_identity=False)
        )
        assert recommend(session, owner)["mode"] == "general"
        assert recommend(session, owner)["items"][0]["evidence"] == []
        update_preferences(session, owner, PreferencesPatch(personalized=False))
        assert recommend(session, owner)["mode"] == "general"
    assert (await client.get("/recommendations")).status_code == 200
    assert (await client.get("/recommendations", headers=headers)).status_code == 200
    assert (
        await client.get("/recommendations", headers={"Authorization": "Bearer invalid"})
    ).status_code == 401
    assert (await client.get("/recommendations?latitude=39")).status_code == 422
    with database.session_factory() as session:
        row = session.get(InformationRecord, item.id)
        row.content += "内容已更新。"
        session.commit()
        result = recommend(session, owner)
        assert result["degraded"] and result["items"][0]["classification"] == "general"
        row.activity_status = "cancelled"
        session.commit()
        assert recommend(session, owner)["items"] == []


@pytest.mark.anyio
async def test_invalid_model_evidence_is_audited_and_never_used(database):
    item = seed(database)
    model = Model()
    model.output["tags"][0]["quote"] = "不存在的原文证据"
    with database.session_factory() as session:
        row = session.get(InformationRecord, item.id)
        assert await classify(database.session_factory, row, model) == "failed"
        assert await classify(database.session_factory, row, model) == "failed_cached"
        assert session.get(ContentClassification, item.id) is None
        assert session.scalar(select(ProcessingJob)).error == "invalid_output_or_evidence"
        assert recommend(session)["degraded"]


@pytest.mark.anyio
async def test_transient_classification_retry_observes_cooldown_and_shared_attempt_limits(database):
    item = seed(database)

    class Recovering(Model):
        failing = True

        async def extract(self, source):
            if self.failing:
                self.calls += 1
                raise ModelFailure("model_unavailable")
            return await super().extract(source)

    model = Recovering()
    with database.session_factory() as session:
        row = session.get(InformationRecord, item.id)
        assert await classify(database.session_factory, row, model) == "failed"
        assert await classify(database.session_factory, row, model) == "failed_cached"
        assert model.calls == 1
        job = session.scalar(select(ProcessingJob))
        job.updated_at = datetime.now(UTC) - timedelta(seconds=61)
        session.commit()
        model.failing = False
        assert await classify(database.session_factory, row, model) == "published"
        assert model.calls == 2


@pytest.mark.anyio
async def test_closed_interest_consent_removes_old_notification_reasons(database):
    owner, _ = account(database)
    item = seed(database)
    with database.session_factory() as session:
        await classify(database.session_factory, session.get(InformationRecord, item.id), Model())
        update_preferences(
            session, owner, PreferencesPatch(interests=["lecture"], recommendations=True)
        )
        sync_notices(session, owner)
        assert "学术讲座" in inbox(session, owner)["items"][0]["body"]
        update_preferences(session, owner, PreferencesPatch(use_interests=False))
        assert "学术讲座" not in inbox(session, owner)["items"][0]["body"]
        update_preferences(session, owner, PreferencesPatch(personalized=False))
        assert inbox(session, owner)["items"] == []


@pytest.mark.anyio
async def test_explore_interleaves_discovery_with_stable_pagination(database):
    owner, _ = account(database)
    matched = [seed(database) for _ in range(5)]
    other = [seed(database, title="校园新信息", content="校园新信息。") for _ in range(2)]
    matched_ids, other_ids = {str(row.id) for row in matched}, {str(row.id) for row in other}
    with database.session_factory() as session:
        for row in matched:
            await classify(
                database.session_factory, session.get(InformationRecord, row.id), Model()
            )
        update_preferences(session, owner, PreferencesPatch(interests=["lecture"]))
        initial = recommend(session, owner)["items"]
        assert {item["id"] for item in initial[:5]} == matched_ids
        update_preferences(session, owner, PreferencesPatch(direction="explore"))
        result = recommend(session, owner)["items"]
        assert result[0]["id"] in matched_ids and result[1]["id"] in matched_ids
        assert result[2]["id"] in other_ids and result[5]["id"] in other_ids
        assert "新发现" in result[2]["reasons"][0]
        paged = []
        for offset in range(0, 7, 2):
            paged += recommend(session, owner, limit=2, offset=offset)["items"]
        assert [item["id"] for item in result] == [item["id"] for item in paged]
        update_preferences(session, owner, PreferencesPatch(use_interests=False))
        assert all(
            "新发现" not in "；".join(item["reasons"])
            for item in recommend(session, owner)["items"]
        )


def test_due_plan_preserves_delayed_alarm_but_still_revokes_cancellation(database):
    owner, _ = account(database)
    now = datetime.now(UTC)
    item = seed(database, activity_start_at=now + timedelta(hours=2))
    with database.session_factory() as session:
        update_preferences(session, owner, PreferencesPatch(reminders=True))
        save_favorite(session, owner, item.id)
        original = sync_notices(session, owner, now=now)["items"]
        due = datetime.fromisoformat(original[0]["at"]) + timedelta(seconds=30)
        assert sync_notices(session, owner, now=due)["items"] == original
        session.get(InformationRecord, item.id).activity_status = "cancelled"
        session.commit()
        assert sync_notices(session, owner, now=due)["items"] == []


def test_reminder_quiet_hours_precision_changes_and_unfavorite(database):
    owner, _ = account(database)
    now = datetime(2026, 12, 6, 13, tzinfo=UTC)  # Beijing 21:00
    item = seed(database, activity_start_at=now + timedelta(hours=3))
    unknown = seed(database, activity_start_at=None, activity_date=now.date())
    with database.session_factory() as session:
        update_preferences(session, owner, PreferencesPatch(reminders=True, quiet=False))
        save_favorite(session, owner, item.id)
        save_favorite(session, owner, unknown.id)
        a = reminder_plan(session, owner, now=now)
        session.commit()
        b = reminder_plan(session, owner, now=now)
        session.commit()
        assert len(a["items"]) == 1 and a["items"][0]["id"] == b["items"][0]["id"]
        update_preferences(session, owner, PreferencesPatch(quiet=True))
        assert reminder_plan(session, owner, now=now)["items"] == []
        session.commit()
        update_preferences(session, owner, PreferencesPatch(quiet=False))
        row = session.get(InformationRecord, item.id)
        row.activity_status, row.activity_revision = "rescheduled", 1
        row.activity_start_at = now + timedelta(hours=4)
        session.commit()
        c = sync_notices(session, owner, now=now)
        assert c["items"][0]["revision"] == 1
        assert c["items"][0]["id"] == a["items"][0]["id"]
        assert inbox(session, owner, now=now)["items"][0]["kind"] == "change"
        row.activity_status, row.activity_revision = "cancelled", 2
        session.commit()
        assert sync_notices(session, owner, now=now)["items"] == []
        assert "取消" in inbox(session, owner, now=now)["items"][0]["body"]
        remove_favorite(session, owner, item.id)
        assert reminder_plan(session, owner, now=now)["items"] == []
        session.commit()
        count = session.scalar(select(func.count()).select_from(UserNotice))
        sync_notices(session, owner, now=now)
        assert session.scalar(select(func.count()).select_from(UserNotice)) == count
    assert quiet_delivery(datetime(2026, 12, 6, 15, tzinfo=UTC), True) == datetime(
        2026, 12, 7, 0, tzinfo=UTC
    )


@pytest.mark.anyio
async def test_inbox_owner_read_and_preference_enforcement(database, client):
    owner, headers = account(database)
    _, other_headers = account(database)
    item = seed(database)
    with database.session_factory() as session:
        update_preferences(session, owner, PreferencesPatch(reminders=True))
        save_favorite(session, owner, item.id)
        row = session.get(InformationRecord, item.id)
        row.activity_revision, row.activity_status = 1, "relocated"
        session.commit()
    assert (await client.post("/notifications/sync", headers=headers)).status_code == 200
    result = await client.get("/notifications", headers=headers)
    assert result.status_code == 200
    notice_id = result.json()["items"][0]["id"]
    assert (
        await client.put(f"/notifications/{notice_id}/read", headers=other_headers)
    ).status_code == 404
    assert (
        await client.put(f"/notifications/{notice_id}/read", headers=headers)
    ).status_code == 204
    assert (await client.get("/notifications", headers=headers)).json()["unread"] == 0
    assert (
        await client.patch("/preferences/me", headers=headers, json={"reminders": False})
    ).status_code == 200
    assert (await client.get("/notifications/reminder-plan", headers=headers)).json()["items"] == []
