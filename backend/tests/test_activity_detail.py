"""Public detail visibility, source metadata and consistent activity identities."""

import asyncio
from datetime import date
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import event, select
from test_activity_splitting import process, selection
from test_activity_splitting import split as split_fixture
from test_content_processing import setup as processing_setup  # noqa: F401

from app.db.models import ActivityRecord, InformationRecord
from app.db.session import Database
from app.main import app
from app.services.agent.retrieval import search_information
from app.services.content.aggregation import InformationAggregator

split = split_fixture


@pytest.fixture
def published(split, monkeypatch):
    service, model, source = split
    result = process(service, model, source, selection())
    database = Database.__new__(Database)
    database.engine = service.sessions.kw["bind"]
    database.session_factory = service.sessions
    monkeypatch.setattr(app.state, "database", database)
    return service, source, result["review"]["activity_ids"][0]


def request(path):
    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.get(path)

    return asyncio.run(run())


def test_anonymous_detail_calendar_and_list_share_identity_and_source(published):
    _, source, identity = published
    response = request("/content/activities/" + identity)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    detail = response.json()
    item = detail["information"]
    assert item["id"] == identity
    assert item["source_url"] == str(source.source_url)
    assert item["source_name"] is None and item["published_at"] is None
    assert item["fetched_at"] and item["processed_at"]
    assert detail["sources"][0]["title"] == source.title
    assert "raw_payload" not in item and "raw_content" not in item
    for path in (
        "/content/activities",
        "/content/calendar?start=2026-11-20&end=2026-11-21",
    ):
        same = next(
            row for row in request(path).json()["items"] if row["information"]["id"] == identity
        )
        assert same == detail


def test_calendar_summary_projects_the_same_page_in_one_query(published):
    service, source, _ = published
    with service.sessions() as session:
        InformationAggregator(session).ingest(
            [
                source.model_copy(
                    update={"source_id": f"legacy-{n}", "activity_date": date(2026, 11, 20)}
                )
                for n in range(3)
            ]
        )
    path = "/content/calendar?start=2026-11-20&end=2026-11-21&limit=2"
    engine = service.sessions.kw["bind"]
    for offset in (0, 2):
        full = request(f"{path}&offset={offset}").json()
        queries = []

        def record_query(conn, cursor, statement, parameters, context, many):
            queries.append(statement)

        event.listen(engine, "before_cursor_execute", record_query)
        try:
            response = request(f"{path}&offset={offset}&summary=true")
        finally:
            event.remove(engine, "before_cursor_execute", record_query)
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert len(queries) == 1
        compact = response.json()
        assert compact["next_offset"] == full["next_offset"]
        assert len(compact["items"]) == len(full["items"]) == 2
        for item, detail in zip(compact["items"], full["items"], strict=True):
            assert set(item) == {"attendance", "information"}
            assert "content" not in item["information"]
            assert item["attendance"] == detail["attendance"]
            assert item["information"] == {k: detail["information"][k] for k in item["information"]}


@pytest.mark.parametrize("hidden", ["projection", "canonical", "article", "demo"])
def test_hidden_and_non_activity_records_do_not_become_public_details(published, hidden):
    service, _, identity = published
    with service.sessions.begin() as session:
        row = session.get(InformationRecord, UUID(identity))
        if hidden == "projection":
            row.available = False
        elif hidden == "canonical":
            session.get(ActivityRecord, row.id).available = False
        elif hidden == "demo":
            row.platform = "demo"
        else:
            article = session.scalar(
                select(InformationRecord).where(InformationRecord.record_kind == "article")
            )
            # Article metadata must never turn the source article into a second event.
            article.activity_location = "第二教学楼"
            identity = str(article.id)
    compact = request("/content/calendar?start=2026-11-20&end=2026-11-21&summary=true").json()
    assert identity not in {item["information"]["id"] for item in compact["items"]}
    with service.sessions() as session:
        sources = search_information(session, "活动", pinned_ids=(UUID(identity),))
        matched = [row.citation(1) for row in sources if str(row.id) == identity]
        if hidden == "projection":
            assert not matched
        else:
            assert matched[0]["resource_type"] == ("article" if hidden == "article" else "unknown")
            assert matched[0]["map_building_id"] is None
    response = request("/content/activities/" + identity)
    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"
    assert response.json() == {"detail": "Activity unavailable"}


def test_existing_single_activity_and_plain_article_are_distinct(published):
    service, source, _ = published
    with service.sessions() as session:
        aggregator = InformationAggregator(session)
        article = aggregator.ingest(
            [source.model_copy(update={"source_id": "plain", "content": "普通文章"})]
        )[0]
        event = aggregator.ingest(
            [
                source.model_copy(
                    update={"source_id": "legacy-event", "activity_location": "地点待核实"}
                )
            ]
        )[0]
    assert request("/content/activities/" + str(article.id)).status_code == 404
    response = request("/content/activities/" + str(event.id))
    assert response.status_code == 200
    assert response.json()["sources"] == []
    assert response.json()["information"]["activity_start_at"] is None


def test_missing_bad_id_and_unconfigured_service_are_distinct(published, monkeypatch):
    assert request("/content/activities/" + str(uuid4())).status_code == 404
    assert request("/content/activities/not-a-real-id").status_code == 422
    monkeypatch.setattr(app.state, "database", Database(None))
    assert request("/content/activities/" + str(uuid4())).status_code == 503
    documented = app.openapi()["paths"]["/content/activities/{identity}"]["get"]["responses"]
    assert {"200", "404", "422", "503"} <= set(documented)
