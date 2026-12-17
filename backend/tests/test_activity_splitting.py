"""Multi-event evidence, automatic reconciliation, stable identity and public consumers."""

import asyncio
from datetime import timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import func, select
from test_content_processing import setup as processing_setup  # noqa: F401

from app.db.models import ActivityRecord, ActivitySource, InformationRecord, SourceArticle
from app.db.session import Database
from app.main import app
from app.schemas.content_feed import ContentQuery
from app.schemas.information import InformationInput
from app.services.agent.retrieval import read_fulltext, search_information
from app.services.content.activities import activity_detail
from app.services.content.feed import list_articles
from app.services.content.provider import InformationProvider
from app.services.content.splitting.contract import VERSION
from app.services.content.splitting.service import SplitProcessor

FIRST = "星空讲座。2026年11月20日 19:00-21:00。地点：未知报告厅。报名：无需预约。"
SECOND = "数学沙龙。2026年11月21日 14:00。线上直播。"


@pytest.fixture
def split(request):
    old, model, original = request.getfixturevalue("processing_setup")
    model.splits_events = True
    model.version = VERSION
    model.limits = type(model.limits)(requests_per_minute=100, daily_tokens=1000000)
    source = original.model_copy(update={"content": FIRST + "\n" + SECOND, "title": "每周活动合集"})
    service = SplitProcessor(old.sessions, model)
    return service, model, source


def event(
    body=FIRST,
    title="星空讲座",
    day="2026年11月20日",
    clock="19:00",
    previous=None,
    group="lecture",
):
    return {
        "previous_activity_id": str(previous) if previous else None,
        "identity_reason": "该场标题、日期和内容对应；与段落序号无关",
        "group_key": group,
        "title": {"value": title, "quote": title},
        "body_quote": body,
        "activity_date": {"value": day, "quote": day},
        "activity_start_at": {"value": clock, "quote": clock},
        "activity_location": {"quote": "未知报告厅"} if "未知报告厅" in body else None,
        "attendance": "online" if "线上直播" in body else "offline",
        "attendance_quote": "线上直播" if "线上直播" in body else "地点：未知报告厅",
        "registration_quote": "报名：无需预约" if "报名：无需预约" in body else None,
    }


def selection(first=None, second=None):
    return {
        "decision": "complete",
        "reason": "两段各有明确活动与独立场次",
        "events": [
            first or event(),
            second or event(SECOND, "数学沙龙", "2026年11月21日", "14:00", group="math"),
        ],
        "removed": [],
    }


def process(service, model, source, output):
    model.output = output
    job = service.submit(source)
    return asyncio.run(service.process(job))


def test_agent_reads_selected_activity_parent_only_while_public(split):
    service, model, source = split
    process(service, model, source, selection())
    with service.sessions.begin() as db:
        matches = search_information(db, "星空讲座")
        activity = next(s for s in matches if s.title == "星空讲座")
        assert SECOND not in activity.content
        read_args = {"question": "星空讲座", "now": source.fetched_at, "pinned": ()}
        (full,) = read_fulltext(db, matches, [activity.rank], **read_args)
        assert full.id == activity.id and full.rank == activity.rank
        assert full.resource_type == activity.resource_type == "activity"
        assert full.map_building_id == activity.map_building_id
        assert source.content in full.content
        parent = db.scalar(
            select(InformationRecord).where(InformationRecord.record_kind == "article")
        )
        parent.available = False
        db.flush()
        assert read_fulltext(db, matches, [activity.rank], **read_args) == ()


def test_auto_publishes_article_and_scoped_activities_once(split):
    service, model, source = split
    result = process(service, model, source, selection())
    assert result["status"] == "published", result
    assert result["review"]["decision_by"] == "agent"
    ids = result["review"]["activity_ids"]
    with service.sessions() as session:
        assert session.scalar(select(func.count()).select_from(SourceArticle)) == 1
        assert session.scalar(select(func.count()).select_from(ActivityRecord)) == 2
        assert session.scalar(select(func.count()).select_from(ActivitySource)) == 2
        assert session.scalar(select(func.count()).select_from(InformationRecord)) == 3
        for identity in ids:
            detail = activity_detail(session, UUID(identity))
            assert detail.sources[0]["article_id"] == result["review"]["article_id"]
            assert detail.information.content != source.content
            if detail.information.title == "星空讲座":
                assert "数学" not in detail.information.content
                assert detail.registration_text == "报名：无需预约"
                assert detail.information.activity_end_at is None
            else:
                assert detail.attendance == "online" and detail.information.place_id is None
        feed = list_articles(session, ContentQuery())
        assert len(feed.items) == 1 and feed.items[0].title == source.title
    assert (
        service.submit(
            source.model_copy(update={"fetched_at": source.fetched_at + timedelta(days=1)})
        )
        == result["id"]
    )
    assert asyncio.run(service.process(result["id"]))["review"] == result["review"]
    assert model.calls == 1


@pytest.mark.parametrize(
    "attack",
    ["whole_article", "cross_location", "cross_description", "shared_body", "non_unique_region"],
)
def test_same_group_never_grants_cross_event_evidence_or_full_article(split, attack):
    service, model, source = split
    output = selection()
    for row in output["events"]:
        row["group_key"] = "claimed-same-group"
    if attack == "whole_article":
        for row in output["events"]:
            row["body_quote"] = source.content
            row["description_quotes"] = [source.content]
    elif attack == "cross_location":
        output["events"][1]["activity_location"] = {"quote": "未知报告厅"}
    elif attack == "cross_description":
        output["events"][1]["description_quotes"] = [FIRST]
    elif attack == "shared_body":
        output["shared_contexts"] = [
            {
                "key": "all",
                "group_key": "claimed-same-group",
                "body_quote": source.content,
                "activity_location": {"quote": "未知报告厅"},
            }
        ]
        for row in output["events"]:
            row["shared_context_key"] = "all"
    else:
        source = source.model_copy(update={"content": source.content + "\n" + FIRST})
    result = process(service, model, source, output)
    assert result["status"] == "failed", result
    with service.sessions() as session:
        assert session.scalar(select(func.count()).select_from(ActivityRecord)) == 0


def shared_sessions():
    header = "两场共同安排：线下举办。地点：未知报告厅。报名：统一登记。"
    first = "上午场：2026年11月20日 09:00。"
    second = "晚间场：2026年11月20日 19:00。"
    rows = [event(first, "阅读工作坊", clock="09:00"), event(second, "阅读工作坊")]
    for row in rows:
        row.update(
            group_key="reading",
            shared_context_key="header",
            inherit_shared_fields=["activity_location", "attendance", "registration_text"],
            activity_location=None,
            attendance="unknown",
            attendance_quote=None,
            registration_quote=None,
        )
    return (
        header,
        first,
        second,
        {
            "decision": "complete",
            "reason": "同一工作坊两场，共用公开安排",
            "events": rows,
            "shared_contexts": [
                {
                    "key": "header",
                    "group_key": "reading",
                    "body_quote": header,
                    "activity_location": {"quote": "未知报告厅"},
                    "attendance": "offline",
                    "attendance_quote": "线下举办",
                    "registration_quote": "报名：统一登记",
                }
            ],
        },
    )


def test_explicit_common_header_has_independent_evidence_and_allows_own_overrides(split):
    service, model, source = split
    header, first, second, output = shared_sessions()
    second += "线上直播，报名：无需预约。"
    output["events"][1].update(
        body_quote=second,
        attendance="online",
        attendance_quote="线上直播",
        registration_quote="报名：无需预约",
        inherit_shared_fields=[],
    )
    source = source.model_copy(
        update={"title": "阅读工作坊", "content": header + "\n" + first + "\n" + second}
    )
    result = process(service, model, source, output)
    assert result["status"] == "published", result
    with service.sessions() as session:
        details = [activity_detail(session, UUID(key)) for key in result["review"]["activity_ids"]]
        assert details[0].group_id == details[1].group_id
        assert (
            details[0].attendance == "offline" and details[0].registration_text == "报名：统一登记"
        )
        assert (
            details[1].attendance == "online" and details[1].registration_text == "报名：无需预约"
        )
        assert "统一登记" not in details[1].information.content
        assert details[1].information.activity_location is None
        assert details[0].sources[0]["evidence"]["shared_context"]["source_span"] == [
            0,
            len(header),
        ]


@pytest.mark.parametrize(
    "attack", ["wrong_group", "unknown_key", "after_sessions", "event_as_header"]
)
def test_shared_headers_cannot_be_arbitrary_sibling_regions(split, attack):
    service, model, source = split
    header, first, second, output = shared_sessions()
    text = header + "\n" + first + "\n" + second
    if attack == "wrong_group":
        output["shared_contexts"][0]["group_key"] = "foreign"
    elif attack == "unknown_key":
        output["events"][0]["shared_context_key"] = "unknown"
    elif attack == "after_sessions":
        text = first + "\n" + second + "\n" + header
    else:
        output["shared_contexts"][0]["body_quote"] = first
    source = source.model_copy(update={"title": "阅读工作坊", "content": text})
    assert process(service, model, source, output)["status"] == "failed"


def test_multiple_paragraphs_of_one_occurrence_are_one_activity(split):
    service, model, source = split
    appendix = "讲座补充介绍：星空讲座邀请同学交流，报名方式仍是无需预约。"
    source = source.model_copy(update={"content": FIRST + "\n" + appendix})
    selected = event(source.content)
    selected["description_quotes"] = [appendix]
    result = process(
        service,
        model,
        source,
        {"decision": "complete", "reason": "补充介绍属于同一场", "events": [selected]},
    )
    assert result["status"] == "published" and len(result["review"]["activity_ids"]) == 1
    # A paraphrased title cannot bypass duplicate occurrence detection within the group.
    source = source.model_copy(update={"source_id": "duplicate-paragraph"})
    first = event(FIRST)
    duplicate = event(appendix, "星空讲座邀请同学交流")
    duplicate.update(
        activity_date=None,
        activity_start_at=None,
        activity_location=None,
        attendance="unknown",
        attendance_quote=None,
        registration_quote=None,
    )
    # Two undated aliases in the same group are not independently identifiable occurrences.
    first.update(activity_date=None, activity_start_at=None, activity_location=None)
    output = {"decision": "complete", "reason": "错误拆分补充段落", "events": [first, duplicate]}
    assert process(service, model, source, output)["status"] == "failed"


def test_partial_date_and_clock_remain_unknown_without_using_publication_year(split):
    service, model, source = split
    text = "星空讲座。12月5日19:00开始，地点另行通知。"
    source = source.model_copy(update={"content": text, "published_at": source.fetched_at})
    row = event(text)
    row.update(
        activity_date={"value": "12月5日", "quote": "12月5日"},
        activity_start_at={"value": "19:00", "quote": "12月5日19:00"},
        activity_location=None,
        attendance="unknown",
        attendance_quote=None,
        registration_quote=None,
    )
    result = process(
        service,
        model,
        source,
        {"decision": "complete", "reason": "年份缺失保留未知", "events": [row]},
    )
    assert result["status"] == "published", result
    with service.sessions() as session:
        detail = activity_detail(session, UUID(result["review"]["activity_ids"][0]))
        assert detail.information.activity_date is None
        assert detail.information.activity_start_at is None
        assert (
            "activity_start_at:explicit_date_missing"
            in detail.sources[0]["evidence"]["normalization_notices"]
        )


def test_literal_full_date_clock_is_formatted_but_invented_year_is_rejected(split):
    service, model, source = split
    text = FIRST + "报名截止：2026年11月19日18:00。"
    source = source.model_copy(update={"content": text})
    row = event(text)
    row["activity_start_at"] = {"value": "2026年11月20日 19:00", "quote": "2026年11月20日 19:00"}
    row["registration_deadline_at"] = {
        "value": "2026年11月19日18:00",
        "quote": "报名截止：2026年11月19日18:00",
    }
    result = process(
        service, model, source, {"decision": "complete", "reason": "精确原文时刻", "events": [row]}
    )
    assert result["status"] == "published", result
    with service.sessions() as session:
        detail = activity_detail(session, UUID(result["review"]["activity_ids"][0]))
        assert detail.information.activity_start_at.hour == 11
        assert (
            detail.information.registration_deadline_at.isoformat() == "2026-11-19T10:00:00+00:00"
        )
    other = source.model_copy(
        update={"source_id": "forged-year", "content": "星空讲座。11月20日19:00开始。"}
    )
    row = event(other.content)
    row.update(
        activity_date=None,
        activity_location=None,
        attendance="unknown",
        attendance_quote=None,
        registration_quote=None,
        activity_start_at={"value": "2026年11月20日19:00", "quote": "11月20日19:00"},
    )
    rejected = process(
        service, model, other, {"decision": "complete", "reason": "错误补全年份", "events": [row]}
    )
    assert (
        rejected["status"] == "failed"
        and rejected["result"]["validation_error"] == "split_clock_not_in_evidence"
    )


def test_new_rule_version_reprocesses_without_creating_new_activity_ids(split):
    service, model, source = split
    first = process(service, model, source, selection())
    a, b = first["review"]["activity_ids"]
    model.version = VERSION + "-next"
    result = process(
        service,
        model,
        source,
        selection(
            event(previous=a), event(SECOND, "数学沙龙", "2026年11月21日", "14:00", b, "math")
        ),
    )
    assert result["status"] == "published", result
    assert result["id"] != first["id"] and result["review"]["activity_ids"] == [a, b]
    assert model.calls == 2


def test_split_output_budget_default_and_explicit_environment(monkeypatch):
    from app.services.content.splitting.model import SplitModel

    monkeypatch.delenv("CONTENT_PROCESSING_MAX_OUTPUT_TOKENS", raising=False)
    assert SplitModel().limits.output_tokens == 12288
    monkeypatch.setenv("CONTENT_PROCESSING_MAX_OUTPUT_TOKENS", "6000")
    assert SplitModel().limits.output_tokens == 6000


@pytest.mark.parametrize("kind", ["shared_date", "own_date", "own_clock"])
def test_publication_fields_in_article_body_cannot_become_activity_fields(split, kind):
    service, model, source = split
    header = "发布时间：2026年11月27日19:00。"
    body = "星空讲座。12月5日19:00开始，年份未给出。"
    selected = event(body)
    selected.update(
        activity_location=None,
        attendance="unknown",
        attendance_quote=None,
        registration_quote=None,
        activity_date={"value": "2026年11月27日", "quote": "2026年11月27日"},
        activity_start_at={"value": "19:00", "quote": "12月5日19:00"},
    )
    output = {"decision": "complete", "reason": "错误把发布字段当活动字段", "events": [selected]}
    if kind == "shared_date":
        output["shared_date_quotes"] = ["2026年11月27日"]
    elif kind == "own_date":
        selected["body_quote"] = header + "\n" + body
    else:
        body = "星空讲座。活动日期为2026年12月5日，具体时刻未知。"
        selected.update(
            body_quote=header + "\n" + body,
            activity_date={"value": "2026年12月5日", "quote": "2026年12月5日"},
            activity_start_at={"value": "19:00", "quote": "19:00"},
        )
    source = source.model_copy(update={"content": header + "\n" + body})
    result = process(service, model, source, output)
    assert result["status"] == "failed", result
    with service.sessions() as session:
        assert session.scalar(select(func.count()).select_from(ActivityRecord)) == 0


def test_publication_and_activity_same_numeric_date_still_accepts_activity_evidence(split):
    service, model, source = split
    header = "发布时间：2026年11月20日19:00。"
    body = FIRST
    selected = event(header + "\n" + body)
    selected["activity_start_at"] = {"value": "19:00", "quote": "19:00"}
    source = source.model_copy(update={"content": header + "\n" + body})
    result = process(
        service,
        model,
        source,
        {"decision": "complete", "reason": "活动正文也明确给出同一日期时刻", "events": [selected]},
    )
    assert result["status"] == "published", result


def test_redundant_shared_dates_do_not_widen_ownership(split):
    service, model, source = split
    output = selection()
    output["shared_date_quotes"] = ["2026年11月20日", "2026年11月21日"]
    assert process(service, model, source, output)["status"] == "published"
    # Declaring a sibling's date global cannot authorize a cross-event date.
    other = source.model_copy(update={"source_id": "date-scope-attack"})
    output["events"][1]["activity_date"] = {"value": "2026年11月20日", "quote": "2026年11月20日"}
    assert process(service, model, other, output)["status"] == "failed"


def test_redundant_shared_fields_require_the_same_verified_value(split):
    service, model, source = split
    header, first, second, output = shared_sessions()
    header = "阅读工作坊共同安排：" + header
    output["shared_contexts"][0]["body_quote"] = header
    for row in output["events"]:
        row.update(
            title={"value": "阅读工作坊", "quote": "阅读工作坊共同安排"},
            attendance="offline",
            activity_location={"quote": "未知报告厅"},
            registration_quote="报名：统一登记",
        )
    source = source.model_copy(
        update={"title": "今日预告", "content": header + "\n" + first + "\n" + second}
    )
    result = process(service, model, source, output)
    assert result["status"] == "published", result
    other = source.model_copy(update={"source_id": "unproven-override"})
    output["events"][0].update(attendance="online", attendance_quote=None)
    assert process(service, model, other, output)["status"] == "failed"


def test_reorder_title_fix_removal_and_reappearance_preserve_identity(split):
    service, model, source = split
    first = process(service, model, source, selection())
    a, b = first["review"]["activity_ids"]
    renamed = FIRST.replace("星空讲座", "星空专题讲座")
    changed = source.model_copy(
        update={
            "content": SECOND + "\n" + renamed,
            "fetched_at": source.fetched_at + timedelta(hours=1),
        }
    )
    output = selection(
        event(renamed, "星空专题讲座", previous=a),
        event(SECOND, "数学沙龙", "2026年11月21日", "14:00", b, "math"),
    )
    output["events"].reverse()
    second = process(service, model, changed, output)
    assert second["status"] == "published", second
    assert second["review"]["activity_ids"] == [b, a]
    reduced = changed.model_copy(
        update={"content": SECOND, "fetched_at": source.fetched_at + timedelta(hours=2)}
    )
    output = {
        "decision": "complete",
        "reason": "新版只保留数学沙龙",
        "events": [event(SECOND, "数学沙龙", "2026年11月21日", "14:00", b, "math")],
        "removed": [{"activity_id": a, "reason": "新版原文已移除此场"}],
    }
    third = process(service, model, reduced, output)
    assert third["status"] == "published", third
    with service.sessions() as session:
        assert InformationProvider(session).get(UUID(a)) is None
        assert activity_detail(session, UUID(a)) is None
        assert session.get(ActivityRecord, UUID(a)).available is False
        assert session.get(InformationRecord, UUID(a)) is not None
    restored = changed.model_copy(update={"fetched_at": source.fetched_at + timedelta(hours=3)})
    output = selection(
        event(renamed, "星空专题讲座", previous=a),
        event(SECOND, "数学沙龙", "2026年11月21日", "14:00", b, "math"),
    )
    assert set(process(service, model, restored, output)["review"]["activity_ids"]) == {a, b}


@pytest.mark.parametrize("failure", ["foreign", "missing", "duplicate", "sibling", "uncertain"])
def test_invalid_or_uncertain_updates_keep_previous_batch(split, failure):
    service, model, source = split
    first = process(service, model, source, selection())
    a, b = first["review"]["activity_ids"]
    updated = source.model_copy(
        update={
            "content": source.content + "\n新版说明。",
            "fetched_at": source.fetched_at + timedelta(hours=1),
        }
    )
    output = selection(
        event(previous=a), event(SECOND, "数学沙龙", "2026年11月21日", "14:00", b, "math")
    )
    if failure == "foreign":
        output["events"][0]["previous_activity_id"] = str(uuid4())
    elif failure == "missing":
        output["events"].pop()
    elif failure == "duplicate":
        output["events"][1]["previous_activity_id"] = a
    elif failure == "sibling":
        output["events"][1]["activity_location"] = {"quote": "未知报告厅"}
    else:
        output.update(decision="uncertain", events=[])
    result = process(service, model, updated, output)
    assert result["status"] != "published"
    with service.sessions() as session:
        assert session.scalar(select(SourceArticle)).revision == 1
        assert all(session.get(ActivityRecord, UUID(key)).available for key in (a, b))
        assert (
            session.get(InformationRecord, UUID(first["review"]["article_id"])).content
            == source.content
        )


def test_single_article_date_only_missing_fields_and_non_event(split):
    service, model, source = split
    text = "读书会。2026年11月20日。"
    item = event(text, "读书会")
    item.update(
        activity_start_at=None, activity_location=None, attendance="unknown", attendance_quote=None
    )
    source = source.model_copy(update={"content": text})
    result = process(
        service,
        model,
        source,
        {"decision": "complete", "reason": "仅日期", "events": [item], "removed": []},
    )
    assert result["status"] == "published", result
    with service.sessions() as session:
        detail = activity_detail(session, UUID(result["review"]["activity_ids"][0]))
        assert detail.information.activity_date.isoformat() == "2026-11-20"
        assert detail.information.activity_start_at is None
        assert detail.information.activity_location is None
    ordinary = source.model_copy(
        update={"source_id": "ordinary", "content": "这是一篇普通校园介绍。"}
    )
    result = process(
        service,
        model,
        ordinary,
        {"decision": "complete", "reason": "没有活动", "events": [], "removed": []},
    )
    assert result["status"] == "published" and result["review"]["activity_ids"] == []


def test_multisession_group_and_hybrid_are_explicit(split):
    service, model, source = split
    source = source.model_copy(
        update={"content": source.content.replace("线上直播", "线上与线下同步直播")}
    )
    output = selection()
    output["events"][0]["group_key"] = "same-series"
    output["events"][1].update(
        group_key="same-series",
        attendance="hybrid",
        attendance_quote="线上与线下同步直播",
        body_quote=source.content.split("\n")[1],
    )
    result = process(service, model, source, output)
    assert result["status"] == "published", result
    with service.sessions() as session:
        details = [activity_detail(session, UUID(key)) for key in result["review"]["activity_ids"]]
        assert details[0].group_id == details[1].group_id
        assert details[1].attendance == "hybrid"


def test_stale_tasks_cannot_revert_newer_article(split):
    service, model, source = split
    first_job = service.submit(source)
    newer = source.model_copy(
        update={
            "content": source.content + "\n更新说明。",
            "fetched_at": source.fetched_at + timedelta(hours=2),
        }
    )
    current = process(service, model, newer, selection())
    model.output = selection()
    old = asyncio.run(service.process(first_job))
    assert old["status"] != "published" and old["result"]["blocked"].startswith("split_stale")
    with service.sessions() as session:
        assert session.scalar(select(SourceArticle)).job_id == current["id"]


def test_legacy_single_event_id_is_retained_and_direct_import_cannot_overwrite(split):
    from app.services.content.aggregation import InformationAggregator

    service, model, source = split
    legacy = source.model_copy(
        update={
            "platform": "pku_lib",
            "source_id": "legacy:event:1",
            "content": FIRST,
            "activity_date": __import__("datetime").date(2026, 11, 20),
            "activity_location": "未知报告厅",
        }
    )
    with service.sessions() as session:
        saved = InformationAggregator(session).ingest([legacy])[0]
    result = process(
        service,
        model,
        legacy,
        {
            "decision": "complete",
            "reason": "同一活动",
            "events": [event(previous=saved.id)],
            "removed": [],
        },
    )
    assert result["status"] == "published", result
    assert result["review"]["activity_ids"] == [str(saved.id)]
    with service.sessions() as session:
        assert activity_detail(session, saved.id).information.title == "星空讲座"
    with service.sessions() as session, pytest.raises(ValueError, match="Agent split"):
        InformationAggregator(session).ingest([legacy])


def test_public_reads_include_unknown_time_and_exclude_withdrawn_activities(split, monkeypatch):
    service, model, source = split
    result = process(service, model, source, selection())
    db = Database.__new__(Database)
    db.engine = service.sessions.kw["bind"]
    db.session_factory = service.sessions
    monkeypatch.setattr(app.state, "database", db)

    async def check():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            rows = await client.get("/content/activities")
            assert rows.status_code == 200, rows.text
            assert len(rows.json()["items"]) == 2
            one = await client.get("/content/activities/" + result["review"]["activity_ids"][0])
            assert one.status_code == 200 and one.json()["sources"]
            assert (await client.get("/content/activities/" + str(uuid4()))).status_code == 404

    asyncio.run(check())


def test_common_date_header_and_one_paragraph_multisession(split):
    service, model, source = split
    header = "统一日期：2026年11月20日"
    morning = "星空讲座上午场09:00。"
    evening = "星空讲座晚间场19:00。"
    source = source.model_copy(update={"content": header + "\n" + morning + "\n" + evening})
    a = event(morning, "星空讲座", clock="09:00", group="series")
    b = event(evening, "星空讲座", clock="19:00", group="series")
    for row in (a, b):
        row.update(
            activity_location=None,
            attendance="unknown",
            attendance_quote=None,
            registration_quote=None,
        )
    output = selection(a, b)
    output["shared_date_quotes"] = ["2026年11月20日"]
    result = process(service, model, source, output)
    assert result["status"] == "published", result
    assert len(result["review"]["activity_ids"]) == 2
    # Sessions in one paragraph use disjoint regions and an explicit common date header.
    paragraph = "2026年11月20日，09:00上午场；19:00晚间场。"
    another = source.model_copy(
        update={"source_id": "sessions", "title": "星空讲座", "content": paragraph}
    )
    output = selection()
    for index, row in enumerate(output["events"]):
        row.update(
            body_quote=["09:00上午场", "19:00晚间场"][index],
            group_key="series",
            title={"value": "星空讲座", "quote": "星空讲座"},
            activity_location=None,
            attendance="unknown",
            attendance_quote=None,
            registration_quote=None,
            activity_date={"value": "2026年11月20日", "quote": "2026年11月20日"},
            activity_start_at={
                "value": ["09:00", "19:00"][index],
                "quote": ["09:00", "19:00"][index],
            },
        )
    output["shared_date_quotes"] = ["2026年11月20日"]
    assert process(service, model, another, output)["status"] == "published"


def test_retry_agent_uncertainty_and_provider_failure_never_auto_approve(split):
    service, model, source = split
    result = process(
        service, model, source, {"decision": "uncertain", "reason": "身份无法区分", "events": []}
    )
    assert result["status"] == "needs_review" and result["result"]["blocked"] == "agent_uncertain"
    assert service.get(result["id"])["review_gate"]["review_required"] is False
    model.output = selection()
    retried = asyncio.run(service.retry_failed(result["id"]))
    assert retried["status"] == "published" and model.calls == 2
    changed = source.model_copy(
        update={
            "content": source.content + "\n新版",
            "fetched_at": source.fetched_at + timedelta(hours=1),
        }
    )
    model.failure = "model_timeout"
    failed = process(service, model, changed, selection())
    assert failed["status"] == "failed"
    with service.sessions() as session:
        assert session.scalar(select(SourceArticle)).revision == 1


def test_publish_failure_rolls_back_whole_batch_and_can_resume_without_model_call(
    split, monkeypatch
):
    from sqlalchemy.exc import OperationalError

    import app.services.content.splitting.storage as storage

    service, model, source = split
    original = storage.project
    calls = 0

    def fail_second(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise OperationalError(
                "synthetic private statement", {"private": "never expose"}, Exception()
            )
        return original(*args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(storage, "project", fail_second)
        result = process(service, model, source, selection())
    assert (
        result["status"] == "needs_review"
        and result["result"]["blocked"] == "split_storage_unavailable"
    )
    with service.sessions() as session:
        assert session.scalar(select(func.count()).select_from(InformationRecord)) == 0
        assert session.scalar(select(func.count()).select_from(ActivityRecord)) == 0
    assert asyncio.run(service.process(result["id"]))["status"] == "published"
    assert model.calls == 1


def test_removed_activity_keeps_favorite_snapshot_and_is_not_retrieved(split):
    from test_favorites import account

    from app.services.agent.retrieval import search_information
    from app.services.favorites.service import read_favorite, save_favorite

    service, model, source = split
    result = process(service, model, source, selection())
    identity = UUID(result["review"]["activity_ids"][0])
    db = Database.__new__(Database)
    db.session_factory = service.sessions
    owner, _ = account(db)
    with service.sessions() as session:
        saved = save_favorite(session, owner, identity)
    changed = source.model_copy(
        update={
            "content": "这篇文章现在仅说明服务调整，没有活动。",
            "fetched_at": source.fetched_at + timedelta(hours=1),
        }
    )
    output = {
        "decision": "complete",
        "reason": "原文已无活动",
        "events": [],
        "removed": [
            {"activity_id": key, "reason": "新版已移除"} for key in result["review"]["activity_ids"]
        ],
    }
    assert process(service, model, changed, output)["status"] == "published"
    with service.sessions() as session:
        favorite = read_favorite(session, owner, identity)
        assert (
            favorite.available is False
            and favorite.title == saved.title
            and favorite.location is None
        )
        assert not search_information(session, "星空讲座")


def test_map_and_calendar_use_each_activitys_facts_and_location(split):
    from app.db.models import MapPlaceRecord
    from app.schemas.information import InformationQuery
    from app.schemas.location_activity import MapActivityQuery
    from app.services.content.map_query import map_activities

    service, model, source = split
    with service.sessions.begin() as session:
        session.add(
            MapPlaceRecord(id="test-hall", name="未知报告厅", longitude=116.3, latitude=39.99)
        )
    result = process(service, model, source, selection())
    with service.sessions() as session:
        page = map_activities(
            session,
            MapActivityQuery(
                as_of="2026-11-20T18:00:00+08:00", activity_before="2026-11-20T22:00:00+08:00"
            ),
        )
        assert len(page.items) == 1
        assert str(page.items[0].id) == result["review"]["activity_ids"][0]
        assert "数学沙龙" not in page.items[0].summary
        assert page.items[0].place.id == "test-hall"
        # Calendar windows include the online occurrence on its own day, even
        # though it has no map place. Neither window inherits its sibling's time.
        for day, index, title in ((20, 0, "星空讲座"), (21, 1, "数学沙龙")):
            calendar = InformationProvider(session).list(
                InformationQuery(
                    activity_after=f"2026-11-{day}T00:00:00+08:00",
                    activity_before=f"2026-11-{day + 1}T00:00:00+08:00",
                )
            )
            assert len(calendar) == 1
            assert str(calendar[0].id) == result["review"]["activity_ids"][index]
            assert calendar[0].title == title


def test_undated_activity_can_be_saved_as_unknown(split):
    from test_favorites import account

    from app.services.favorites.service import save_favorite

    service, model, source = split
    source = source.model_copy(update={"content": "星空讲座，具体安排另行通知。"})
    selected = event(source.content)
    selected.update(
        activity_date=None,
        activity_start_at=None,
        activity_location=None,
        attendance="unknown",
        attendance_quote=None,
        registration_quote=None,
    )
    result = process(
        service,
        model,
        source,
        {"decision": "complete", "reason": "活动信息待定", "events": [selected], "removed": []},
    )
    assert result["status"] == "published", result
    db = Database.__new__(Database)
    db.session_factory = service.sessions
    owner, _ = account(db)
    with service.sessions() as session:
        saved = save_favorite(session, owner, UUID(result["review"]["activity_ids"][0]))
        assert saved.status == "unknown" and saved.available is True


def test_same_time_conflict_and_populated_downgrade_do_not_erase_identity(split):
    from alembic import command
    from alembic.config import Config

    service, model, source = split
    first = process(service, model, source, selection())
    a, b = first["review"]["activity_ids"]
    changed = source.model_copy(update={"content": source.content + "\n不同快照"})
    output = selection(
        event(previous=a), event(SECOND, "数学沙龙", "2026年11月21日", "14:00", b, "math")
    )
    result = process(service, model, changed, output)
    assert result["result"]["blocked"] == "split_conflicting_same_time_snapshot"
    engine = service.sessions.kw["bind"]
    with engine.begin() as connection:
        config = Config("alembic.ini")
        config.attributes["connection"] = connection
        with pytest.raises(RuntimeError, match="pre-split backup"):
            command.downgrade(config, "0011_user_feedback")
    with service.sessions() as session:
        assert session.scalar(select(SourceArticle)).revision == 1
        assert activity_detail(session, UUID(a)) is not None


def test_real_postgres_split_replay_and_row_locks(tmp_path, request):
    if not request.config.getoption("--local-postgres"):
        pytest.skip("Enable --local-postgres with pgvector installed for real split integration")
    from concurrent.futures import ThreadPoolExecutor
    from datetime import UTC, datetime

    from test_content_processing import FakeModel

    from app.db.local import local_database
    from app.services.content.processing.service import ProcessingError

    with local_database(tmp_path / "split-postgres") as url:
        db = Database(url)
        try:
            model = FakeModel()
            model.splits_events, model.version = True, VERSION
            service = SplitProcessor(db.session_factory, model)
            source = InformationInput(
                platform="manual",
                source_id="pg-split",
                content=FIRST + "\n" + SECOND,
                fetched_at=datetime.now(UTC),
            )
            model.output = selection()
            job = service.submit(source)

            def attempt(_):
                try:
                    return asyncio.run(service.process(job))["status"]
                except ProcessingError as error:
                    return str(error)

            with ThreadPoolExecutor(max_workers=4) as workers:
                statuses = list(workers.map(attempt, range(4)))
            assert "published" in statuses
            assert set(statuses) <= {"published", "processor_busy"}
            result = asyncio.run(service.process(job))
            assert result["status"] == "published", result
            assert model.calls == 1
            assert service.submit(source) == result["id"]
            assert asyncio.run(service.process(result["id"]))["review"] == result["review"]
        finally:
            db.close()
