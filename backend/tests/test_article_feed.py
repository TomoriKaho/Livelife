"""Public evidence/versioning and account-owned article bookmarks."""

import asyncio
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete, func, select
from sqlalchemy.engine import make_url
from test_favorites import BACKEND, account, migrate
from test_favorites import client as client_fixture
from test_personalization import Model

from app.db.models import (
    ArticleFavorite,
    ContentClassification,
    ContentProcessingLink,
    InformationRecord,
    ProcessingJob,
)
from app.db.session import Database
from app.main import app
from app.schemas.information import InformationInput
from app.services.content.aggregation import InformationAggregator
from app.services.recommendations.classification import classify
from app.services.recommendations.service import recommend
from app.services.recommendations.worker import run_once

client = client_fixture


@pytest.fixture(params=["sqlite", "postgresql"])
def database(request, tmp_path, monkeypatch):
    with ExitStack() as stack:
        if request.param == "postgresql":
            if not request.config.getoption("--local-postgres"):
                pytest.skip("requires --local-postgres")
            from pgembed import get_server

            server = stack.enter_context(
                get_server(tmp_path / "article-postgres", cleanup_mode="stop")
            )
            url = (
                make_url(server.get_uri())
                .set(drivername="postgresql+psycopg")
                .render_as_string(hide_password=False)
            )
        else:
            url = f"sqlite+pysqlite:///{(tmp_path / 'articles.db').as_posix()}"
        db = Database(url)
        migrate(db.engine)
        monkeypatch.setattr(app.state, "database", db)
        try:
            yield db
        finally:
            db.close()


@pytest.fixture
def anyio_backend():
    return "asyncio"


def seed(db, **values):
    data = dict(
        platform="test",
        source_id=str(uuid4()),
        title="天文学讲座",
        content="天文学讲座，面向全校开放。",
        fetched_at=datetime.now(UTC),
        source_url="https://example.org/article",
    )
    data.update(values)
    with db.session_factory() as session:
        return InformationAggregator(session).ingest([InformationInput(**data)])[0]


@pytest.mark.anyio
async def test_public_labels_evidence_and_update_invalidation(database, client):
    rows = [seed(database) for _ in range(3)]
    for row in rows:
        with database.session_factory() as session:
            await classify(
                database.session_factory, session.get(InformationRecord, row.id), Model()
            )
    page = (await client.get("/content/articles?tag=lecture&limit=2")).json()
    second = (await client.get("/content/articles?tag=lecture&offset=2&limit=2")).json()
    assert page["next_offset"] == 2 and second["next_offset"] is None
    assert {r["id"] for r in page["items"] + second["items"]} == {str(r.id) for r in rows}
    for item in page["items"]:
        p = item["processing"]
        assert p["state"] == "ready" and p["job_id"] and p["version"] == "campus-interests-v1"
        assert p["tags"] == [{"tag": "lecture", "label": "学术讲座", "quote": "天文学讲座"}]
    with database.session_factory() as session:
        row = session.get(InformationRecord, rows[0].id)
        row.content = "原文已变更，暂无分类依据。"
        session.commit()
    all_items = (await client.get("/content/articles")).json()["items"]
    stale = next(r for r in all_items if r["id"] == str(rows[0].id))
    assert stale["processing"]["state"] == "stale"
    assert stale["processing"]["summary_quote"] is None and stale["processing"]["tags"] == []
    assert len((await client.get("/content/articles?tag=lecture")).json()["items"]) == 2
    assert (await client.get("/content/articles?tag=custom")).status_code == 422
    with database.session_factory() as session:
        row = session.get(InformationRecord, rows[0].id)
        row.content = "天文学讲座，更新后的介绍。"
        session.commit()
    await run_once(database.session_factory, model=Model())
    assert len((await client.get("/content/articles?tag=lecture")).json()["items"]) == 3


@pytest.mark.anyio
async def test_pending_processing_is_readable_and_retry_reuses_jobs(database, client):
    item = seed(database)
    started, finish = asyncio.Event(), asyncio.Event()

    class Slow(Model):
        async def extract(self, source):
            started.set()
            await finish.wait()
            return await super().extract(source)

    model = Slow()
    with database.session_factory() as session:
        task = asyncio.create_task(
            classify(database.session_factory, session.get(InformationRecord, item.id), model)
        )
        await started.wait()
        try:
            entry = (await client.get("/content/articles")).json()["items"][0]
            assert entry["processing"]["state"] == "processing" and entry["excerpt"]
        finally:
            finish.set()
            await task
        await classify(database.session_factory, session.get(InformationRecord, item.id), model)
        assert model.calls == 1
        assert session.scalar(select(func.count()).select_from(ProcessingJob)) == 1


@pytest.mark.anyio
async def test_processing_failures_unmatched_and_old_article_worker(database, client):
    old = seed(database, fetched_at=datetime.now(UTC) - timedelta(days=100))
    result = await run_once(database.session_factory, model=Model())
    assert result["classification"]["published"] == 1
    item = (await client.get("/content/articles")).json()["items"][0]
    assert item["id"] == str(old.id) and item["processing"]["state"] == "ready"
    unknown = seed(database)
    model = Model()
    model.output["tags"] = []
    with database.session_factory() as session:
        await classify(database.session_factory, session.get(InformationRecord, unknown.id), model)
    invalid = seed(database)
    model = Model()
    model.output["summary_quote"] = "不存在的依据"
    with database.session_factory() as session:
        await classify(database.session_factory, session.get(InformationRecord, invalid.id), model)
    items = {r["id"]: r for r in (await client.get("/content/articles")).json()["items"]}
    assert items[str(unknown.id)]["processing"]["state"] == "unmatched"
    assert items[str(invalid.id)]["processing"]["state"] == "ambiguous"
    assert items[str(invalid.id)]["processing"]["summary_quote"] is None
    assert items[str(invalid.id)]["excerpt"]  # Basic reading never waits for a model.


@pytest.mark.anyio
async def test_worker_classifies_readable_sources_without_recommending_cancelled_events(
    database,
    client,
):
    articles = [seed(database), seed(database)]
    activity = seed(database)
    hidden, demo = seed(database), seed(database, platform="demo")
    with database.session_factory.begin() as session:
        for index, item in enumerate(articles):
            row = session.get(InformationRecord, item.id)
            row.record_kind = "article" if index == 0 else "legacy"
            row.activity_status = "cancelled"
            row.activity_date = (datetime.now(UTC) - timedelta(days=100)).date()
        row = session.get(InformationRecord, activity.id)
        row.record_kind, row.activity_status = "activity", "cancelled"
        session.get(InformationRecord, hidden.id).available = False
    result = await run_once(database.session_factory, model=Model())
    assert result["classification"] == {"published": 2}
    public = (await client.get("/content/articles")).json()["items"]
    assert {r["id"] for r in public} == {str(r.id) for r in articles}
    assert all(r["processing"]["state"] == "ready" for r in public)
    with database.session_factory() as session:
        assert recommend(session)["items"] == []
        for item in (activity, hidden, demo):
            assert session.get(ContentClassification, item.id) is None


@pytest.mark.anyio
async def test_upgrade_links_existing_classification_without_reprocessing(database, client):
    item, model = seed(database), Model()
    with database.session_factory() as session:
        await classify(database.session_factory, session.get(InformationRecord, item.id), model)
        original = session.get(ContentClassification, item.id)
        job_id, content_hash = original.job_id, original.fingerprint
    config = Config(str(BACKEND / "alembic.ini"))
    with database.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.downgrade(config, "0015_personalization")
    migrate(database.engine)
    with database.session_factory() as session:
        link = session.get(ContentProcessingLink, item.id)
        assert (link.job_id, link.fingerprint) == (job_id, content_hash)
    result = await run_once(database.session_factory, model=model)
    assert result["classification"] == {} and model.calls == 1
    processing = (await client.get("/content/articles")).json()["items"][0]["processing"]
    assert processing["state"] == "ready" and processing["job_id"] == str(job_id)


@pytest.mark.anyio
async def test_article_bookmarks_durable_idempotent_owned_and_activity_boundary(database, client):
    owner, headers = account(database)
    _, other = account(database)
    item = seed(database)
    path = f"/favorites/articles/{item.id}"
    assert (await client.put(path)).status_code == 401
    first = await client.put(path, headers=headers)
    assert first.status_code == 200, first.text
    assert (await client.put(path, headers=headers)).json() == first.json()
    assert (await client.get("/favorites/articles", headers=other)).json()["items"] == []
    own = (
        await client.post(
            "/favorites/articles/status", headers=headers, json={"ids": [str(item.id)]}
        )
    ).json()
    assert own["saved_ids"] == [str(item.id)]
    assert (
        await client.put(f"/favorites/activities/{item.id}", headers=headers)
    ).status_code == 404
    with database.session_factory() as session:
        assert session.scalar(select(func.count()).select_from(ArticleFavorite)) == 1
        row = session.get(InformationRecord, item.id)
        row.title = "最新标题"
        row.record_kind = "article"
        row.activity_date = datetime.now(UTC).date()
        session.commit()
    assert (
        await client.put(f"/favorites/activities/{item.id}", headers=headers)
    ).status_code == 404
    current = (await client.get("/favorites/articles", headers=headers)).json()["items"][0]
    assert current["title"] == "最新标题"
    await client.delete(path, headers=other)
    assert (await client.get("/favorites/articles", headers=headers)).json()["total"] == 1
    with database.session_factory() as session:
        session.execute(delete(InformationRecord).where(InformationRecord.id == item.id))
        session.commit()
    removed = (await client.get("/favorites/articles", headers=headers)).json()["items"][0]
    assert not removed["available"] and removed["title"] == first.json()["title"]
    assert (
        removed["excerpt"] == "" and removed["processing"] is None and removed["source_url"] is None
    )
    assert (await client.delete(path, headers=headers)).status_code == 204
    assert (await client.delete(path, headers=headers)).status_code == 204
    assert (await client.get("/favorites/articles", headers=headers)).json()["total"] == 0
    activity = seed(database)
    with database.session_factory() as session:
        session.get(InformationRecord, activity.id).record_kind = "activity"
        session.commit()
    assert (
        await client.put(f"/favorites/articles/{activity.id}", headers=headers)
    ).status_code == 404
    assert (await client.put(f"/favorites/articles/{uuid4()}", headers=headers)).status_code == 404


@pytest.mark.anyio
async def test_bookmark_pagination_and_account_deletion(database, client):
    owner, headers = account(database)
    for _ in range(3):
        row = seed(database)
        assert (
            await client.put(f"/favorites/articles/{row.id}", headers=headers)
        ).status_code == 200
    a = (await client.get("/favorites/articles?limit=2", headers=headers)).json()
    b = (await client.get("/favorites/articles?limit=2&offset=2", headers=headers)).json()
    assert a["total"] == 3 and a["next_offset"] == 2 and b["next_offset"] is None
    assert len({r["id"] for r in a["items"] + b["items"]}) == 3
    assert (
        await client.request(
            "DELETE", "/auth/me", headers=headers, json={"password": "test-password-100"}
        )
    ).status_code == 204
    with database.session_factory() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ArticleFavorite)
                .where(ArticleFavorite.user_id == owner)
            )
            == 0
        )
