"""Real persistence, automatic notice publication and calendar date boundaries."""

from datetime import date, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select
from test_activity_splitting import SECOND, event, process, selection
from test_activity_splitting import split as split_fixture
from test_content_processing import setup as processing_setup  # noqa: F401

from app.db.models import ActivityChange, InformationRecord
from app.schemas.information import InformationQuery
from app.services.content.activities import activity_detail
from app.services.content.calendar import calendar_page
from app.services.content.provider import InformationProvider

split = split_fixture  # pytest fixture registration


def test_reschedule_rejects_conflicting_calendar_date_atomically(split):
    service, model, source = split
    identity = process(service, model, source, selection())["review"]["activity_ids"][0]
    text = "星空讲座原定2026年11月20日，改为2026年11月25日19:00。"
    announcement = source.model_copy(
        update={
            "source_id": "conflicting-date",
            "content": text,
            "published_at": source.fetched_at + timedelta(days=1),
            "fetched_at": source.fetched_at + timedelta(days=2),
        }
    )
    result = process(
        service,
        model,
        announcement,
        {
            "decision": "complete",
            "reason": "日期冲突用例",
            "events": [],
            "changes": [
                {
                    "activity_id": identity,
                    "expected_revision": 0,
                    "status": "rescheduled",
                    "target_quote": "星空讲座",
                    "change_quote": text,
                    "reason": "日期冲突用例",
                    "fields": {
                        "activity_date": {"value": "2026年11月20日", "quote": "2026年11月20日"},
                        "activity_start_at": {"value": "19:00", "quote": "2026年11月25日19:00"},
                    },
                }
            ],
        },
    )
    assert result["status"] != "published"
    with service.sessions() as session:
        row = session.get(InformationRecord, UUID(identity))
        assert row.activity_revision == 0 and row.activity_status == "scheduled"
        assert not session.scalars(select(ActivityChange)).all()


def test_mixed_clock_and_date_precision_covers_every_known_day(split):
    service, model, source = split
    identity = UUID(process(service, model, source, selection())["review"]["activity_ids"][0])
    with service.sessions.begin() as session:
        row = session.get(InformationRecord, identity)
        row.activity_date, row.activity_end_date = date(2026, 11, 20), date(2026, 11, 22)
        row.activity_start_at = datetime.fromisoformat("2026-11-20T11:00:00+00:00")
        row.activity_end_at = None
    with service.sessions() as session:
        for day in (20, 21, 22):
            details = calendar_page(session, date(2026, 11, day), date(2026, 11, day + 1)).items
            assert identity in {detail.information.id for detail in details}
        assert identity not in {
            detail.information.id
            for detail in calendar_page(session, date(2026, 11, 23), date(2026, 11, 24)).items
        }
        assert session.get(InformationRecord, identity).activity_end_at is None
        from app.services.retrieval.constraints import constraints

        matching = session.scalars(
            select(InformationRecord.id).where(constraints(session, "2026年11月21日").clause)
        ).all()
        assert identity in matching


def test_unknown_start_clock_and_known_end_clock_cover_intermediate_dates(split):
    service, model, source = split
    identity = UUID(process(service, model, source, selection())["review"]["activity_ids"][0])
    with service.sessions.begin() as session:
        row = session.get(InformationRecord, identity)
        row.activity_start_at = None
        row.activity_date = date(2026, 11, 20)
        row.activity_end_at = datetime.fromisoformat("2026-11-21T16:00:00Z")
    with service.sessions() as session:
        assert identity in {
            d.information.id
            for d in calendar_page(session, date(2026, 11, 21), date(2026, 11, 22)).items
        }
        assert identity not in {
            d.information.id
            for d in calendar_page(session, date(2026, 11, 22), date(2026, 11, 23)).items
        }


def test_conflicting_end_date_is_rejected_and_midnight_uses_last_covered_day(split):
    from app.schemas.information import InformationInput

    _, _, source = split
    values = {
        **source.model_dump(),
        "activity_date": "2026-11-20",
        "activity_start_at": "2026-11-20T19:00:00+08:00",
        "activity_end_at": "2026-11-22T00:00:00+08:00",
    }
    with pytest.raises(ValueError, match="last covered"):
        InformationInput.model_validate({**values, "activity_end_date": "2026-11-22"})
    assert InformationInput.model_validate(
        {**values, "activity_end_date": "2026-11-21"}
    ).activity_end_date == date(2026, 11, 21)


def test_new_source_metadata_refreshes_without_reverting_confirmed_change(split):
    service, model, source = split
    first, second = process(service, model, source, selection())["review"]["activity_ids"]
    cancelled, announcement, _ = notice(split, first)
    assert cancelled["status"] == "published"
    from test_activity_splitting import FIRST

    new_body = FIRST.replace("星空讲座", "星空讲座更名版")
    fresh = source.model_copy(
        update={
            "content": new_body + "\n" + SECOND,
            "published_at": announcement.published_at + timedelta(days=1),
            "fetched_at": announcement.fetched_at + timedelta(days=1),
        }
    )
    updated = process(
        service,
        model,
        fresh,
        selection(
            event(new_body, "星空讲座更名版", previous=first),
            event(SECOND, "数学沙龙", "2026年11月21日", "14:00", previous=second, group="math"),
        ),
    )
    assert updated["status"] == "published", updated
    with service.sessions() as session:
        row = session.get(InformationRecord, UUID(first))
        assert row.title == "星空讲座更名版" and "星空讲座更名版" in row.content
        assert row.activity_status == "cancelled" and row.activity_revision == 1
        assert "因故取消" in row.content
        from app.db.models import ActivityRecord

        assert session.get(ActivityRecord, UUID(first)).facts["title"] == row.title


def test_date_and_start_consistency_uses_beijing_not_utc(split):
    from app.schemas.information import InformationInput

    _, _, source = split
    item = InformationInput.model_validate(
        {
            **source.model_dump(),
            "activity_date": "2026-11-21",
            "activity_start_at": "2026-11-20T16:30:00Z",
        }
    )
    assert item.activity_date == date(2026, 11, 21)


def test_changed_legacy_record_refreshes_metadata_with_autoflush_disabled(split):
    from sqlalchemy.orm import sessionmaker

    from app.services.content.aggregation import InformationAggregator

    service, model, source = split
    legacy = source.model_copy(
        update={
            "source_id": "legacy-metadata",
            "title": "星空讲座",
            "activity_date": date(2026, 11, 20),
        }
    )
    factory = sessionmaker(service.sessions.kw["bind"], autoflush=False, expire_on_commit=False)
    with factory() as session:
        identity = InformationAggregator(session).ingest([legacy])[0].id
    assert notice(split, str(identity))[0]["status"] == "published"
    fresh = legacy.model_copy(
        update={"title": "更名后的星空讲座", "fetched_at": source.fetched_at + timedelta(days=3)}
    )
    with factory() as session:
        updated = InformationAggregator(session).ingest([fresh])[0]
        assert updated.title == fresh.title and updated.activity_status == "cancelled"
        assert updated.activity_date == legacy.activity_date


def test_rule_upgrade_replays_same_notice_without_another_change(split):
    service, model, source = split
    identity = process(service, model, source, selection())["review"]["activity_ids"][0]
    published, announcement, output = notice(split, identity)
    assert published["status"] == "published"
    model.version += "-next"
    output["changes"][0]["expected_revision"] = 1
    replayed = process(service, model, announcement, output)
    assert replayed["status"] == "published", replayed
    with service.sessions() as session:
        assert session.get(InformationRecord, UUID(identity)).activity_revision == 1
        assert len(session.scalars(select(ActivityChange)).all()) == 1


def notice(split, target, *, status="cancelled", revision=0, suffix="", days=1, fields=None):
    service, model, original = split
    text = "星空讲座因故取消。" if status == "cancelled" else "星空讲座延期，新日期待定。"
    if status == "rescheduled":
        text = "星空讲座改期至2026年11月25日 19:00。"
    if status == "relocated":
        text = "星空讲座地点改为新报告厅。"
    source = original.model_copy(
        update={
            "source_id": "notice" + suffix,
            "platform": "another_source",
            "content": text,
            "published_at": original.fetched_at + timedelta(days=days),
            "fetched_at": original.fetched_at + timedelta(days=days + 1),
        }
    )
    output = {
        "decision": "complete",
        "reason": "公告明确改变已有活动",
        "events": [],
        "changes": [
            {
                "activity_id": target,
                "expected_revision": revision,
                "status": status,
                "target_quote": "星空讲座",
                "change_quote": text,
                "reason": "明确公告及原场次对应",
                "fields": fields or {},
            }
        ],
    }
    return process(service, model, source, output), source, output


def test_cancellation_is_visible_in_calendar_detail_favorites_but_not_map(split):
    service, model, source = split
    first = process(service, model, source, selection())
    target = first["review"]["activity_ids"][0]
    result, announcement, output = notice(split, target)
    assert result["status"] == "published", result
    with service.sessions() as session:
        detail = activity_detail(session, UUID(target))
        assert detail.information.activity_status == "cancelled"
        assert detail.changes[0]["before"]["activity_status"] == "scheduled"
        assert detail.changes[0]["evidence"]["platform"] == "another_source"
        assert any(
            str(d.information.id) == target
            for d in calendar_page(session, date(2026, 11, 20), date(2026, 11, 21)).items
        )
        assert not InformationProvider(session).list(InformationQuery(events_only=True))
        assert len(session.scalars(select(ActivityChange)).all()) == 1
    replay = process(service, model, announcement, output)
    assert replay["review"] == result["review"]
    # Original source reprocessing must not resurrect the cancelled facts.
    refreshed = process(
        service,
        model,
        source.model_copy(
            update={
                "content": source.content + "\n补充说明",
                "fetched_at": announcement.fetched_at + timedelta(days=1),
            }
        ),
        selection(
            event(previous=target),
            event(
                SECOND,
                "数学沙龙",
                "2026年11月21日",
                "14:00",
                previous=first["review"]["activity_ids"][1],
                group="math",
            ),
        ),
    )
    assert refreshed["status"] == "published", refreshed
    with service.sessions() as session:
        assert session.get(InformationRecord, UUID(target)).activity_status == "cancelled"


def test_postponement_moves_to_undated_without_deleting_identity(split):
    service, model, source = split
    target = process(service, model, source, selection())["review"]["activity_ids"][0]
    result, _, _ = notice(split, target, status="postponed")
    assert result["status"] == "published", result
    with service.sessions() as session:
        dated = calendar_page(session, date(2026, 11, 20), date(2026, 11, 21)).items
        assert not dated
        pending = calendar_page(session, date(2026, 11, 20), date(2026, 11, 21), undated=True).items
        assert str(pending[0].information.id) == target
        assert pending[0].information.activity_start_at is None


@pytest.mark.parametrize("attack", ["old", "revision", "title", "quote", "duplicate_title"])
def test_invalid_notice_never_changes_current_facts(split, attack):
    service, model, source = split
    target = process(service, model, source, selection())["review"]["activity_ids"][0]
    if attack == "old":
        assert notice(split, target)[0]["status"] == "published"
        result, _, _ = notice(split, target, revision=1, suffix="old", days=0)
    else:
        if attack == "duplicate_title":
            with service.sessions.begin() as session:
                rows = session.scalars(
                    select(InformationRecord).where(InformationRecord.record_kind == "activity")
                ).all()
                rows[1].title = "星空讲座"
        result, announcement, output = notice(
            split, target, revision=99 if attack == "revision" else 0
        )
        if attack in {"title", "quote"}:
            # Start a fresh source rather than reuse a published job.
            output["changes"][0]["target_quote" if attack == "title" else "change_quote"] = "无依据"
            result = process(
                service, model, announcement.model_copy(update={"source_id": attack}), output
            )
    assert result["status"] != "published", result


def test_reschedule_clears_unknown_old_end_and_audits_new_date(split):
    service, model, source = split
    target = process(service, model, source, selection())["review"]["activity_ids"][0]
    result, _, _ = notice(
        split,
        target,
        status="rescheduled",
        fields={
            "activity_start_at": {
                "value": "2026-11-25T19:00:00+08:00",
                "quote": "2026年11月25日 19:00",
            }
        },
    )
    assert result["status"] == "published", result
    with service.sessions() as session:
        row = session.get(InformationRecord, UUID(target))
        assert row.activity_start_at.day == 25 and row.activity_end_at is None
        assert row.activity_status == "rescheduled"


@pytest.mark.parametrize("clock_quote", ["2026年11月25日 19:00", "19:00"])
def test_model_can_select_literal_chinese_date_and_clock_without_generating_iso(split, clock_quote):
    service, model, source = split
    target = process(service, model, source, selection())["review"]["activity_ids"][0]
    result, _, _ = notice(
        split,
        target,
        status="rescheduled",
        fields={
            "activity_date": {"value": "2026年11月25日", "quote": "2026年11月25日"},
            "activity_start_at": {"value": "19:00", "quote": clock_quote},
        },
    )
    assert result["status"] == "published", result
    with service.sessions() as session:
        row = session.get(InformationRecord, UUID(target))
        assert row.activity_date == date(2026, 11, 25)
        assert row.activity_start_at.hour == 11  # UTC, formatted by the program.


def test_date_only_ranges_and_midnight_intervals_are_not_invented(split):
    service, model, source = split
    identities = process(service, model, source, selection())["review"]["activity_ids"]
    with service.sessions.begin() as session:
        first = session.get(InformationRecord, UUID(identities[0]))
        first.activity_start_at = first.activity_end_at = None
        first.activity_date, first.activity_end_date = date(2026, 11, 20), date(2026, 11, 22)
        first.activity_all_day = False
    with service.sessions() as session:
        found = calendar_page(session, date(2026, 11, 22), date(2026, 11, 23)).items
        assert str(found[0].information.id) == identities[0]
        assert found[0].information.activity_start_at is None
        assert not found[0].information.activity_all_day
        assert not calendar_page(session, date(2026, 11, 23), date(2026, 11, 24)).items


def test_manual_correction_is_explicit_audited_idempotent_and_version_checked(split):
    service, model, source = split
    target = process(service, model, source, selection())["review"]["activity_ids"][0]
    blocked, _, output = notice(split, target, revision=99)
    assert blocked["status"] != "published"
    output["changes"][0]["expected_revision"] = 0
    corrected = service.correct(
        blocked["id"],
        output["changes"],
        reviewed_by="test-maintainer",
        reason="核对原文及正确目标版本",
    )
    assert corrected["status"] == "published"
    again = service.correct(
        blocked["id"],
        output["changes"],
        reviewed_by="test-maintainer",
        reason="核对原文及正确目标版本",
    )
    assert again["id"] == corrected["id"]
    with service.sessions() as session:
        history = session.scalars(select(ActivityChange)).all()
        assert len(history) == 1 and history[0].actor == "test-maintainer"
    with pytest.raises(ValueError, match="change_foreign_or_stale_target"):
        service.correct(
            blocked["id"],
            output["changes"],
            reviewed_by="another-maintainer",
            reason="过期版本不能覆盖",
        )


def test_only_explicit_maintainer_correction_can_resolve_same_title_targets(split):
    service, model, source = split
    ids = process(service, model, source, selection())["review"]["activity_ids"]
    with service.sessions.begin() as session:
        session.get(InformationRecord, UUID(ids[1])).title = "星空讲座"
    blocked, _, output = notice(split, ids[0])
    assert blocked["status"] != "published"
    corrected = service.correct(
        blocked["id"],
        output["changes"],
        reviewed_by="test-maintainer",
        reason="人工核对原日期及地点，明确选择此 UUID",
    )
    assert corrected["status"] == "published"
    with service.sessions() as session:
        assert session.get(InformationRecord, UUID(ids[0])).activity_status == "cancelled"
        assert session.get(InformationRecord, UUID(ids[1])).activity_status == "scheduled"


def test_relocation_does_not_revive_cancelled_activity(split):
    service, model, source = split
    target = process(service, model, source, selection())["review"]["activity_ids"][0]
    assert notice(split, target)[0]["status"] == "published"
    relocated, _, _ = notice(
        split,
        target,
        revision=1,
        status="relocated",
        suffix="location",
        days=2,
        fields={"activity_location": {"value": "新报告厅", "quote": "新报告厅"}},
    )
    assert relocated["status"] == "published", relocated
    with service.sessions() as session:
        row = session.get(InformationRecord, UUID(target))
        assert row.activity_location == "新报告厅"
        assert row.activity_status == "cancelled" and row.activity_revision == 2


def test_change_candidates_scan_beyond_first_two_hundred_catalogue_entries(split):
    from app.services.content.aggregation import InformationAggregator
    from app.services.content.changes import candidates

    service, model, source = split
    target = process(service, model, source, selection())["review"]["activity_ids"][0]
    with service.sessions() as session:
        InformationAggregator(session).ingest(
            [
                source.model_copy(
                    update={
                        "source_id": f"unrelated-{i}",
                        "title": f"完全不同的活动 {i}",
                        "activity_date": date(2026, 11, 20),
                    }
                )
                for i in range(205)
            ]
        )
    announcement = source.model_copy(update={"content": "星空讲座因故取消。"})
    with service.sessions() as session:
        pool = candidates(session, announcement)
        assert not pool["overflow"]
        assert [row["id"] for row in pool["items"]] == [target]
    result, _, _ = notice(split, target)
    assert result["status"] == "published", result


def test_calendar_clock_overlap_excludes_exact_midnight_and_missing_end(split):
    service, model, source = split
    target = UUID(process(service, model, source, selection())["review"]["activity_ids"][0])

    def includes_next_day():
        with service.sessions() as session:
            return target in {
                d.information.id
                for d in calendar_page(session, date(2026, 11, 21), date(2026, 11, 22)).items
            }

    with service.sessions.begin() as session:
        row = session.get(InformationRecord, target)
        row.activity_date = None
        row.activity_start_at = datetime.fromisoformat("2026-11-20T15:30:00+00:00")
        row.activity_end_at = datetime.fromisoformat("2026-11-20T16:00:00+00:00")
    assert not includes_next_day()
    with service.sessions.begin() as session:
        session.get(InformationRecord, target).activity_end_at = datetime.fromisoformat(
            "2026-11-20T16:30:00+00:00"
        )
    assert includes_next_day()
    with service.sessions.begin() as session:
        session.get(InformationRecord, target).activity_end_at = None
    assert not includes_next_day()


def test_real_postgres_notice_locks_only_activity_and_persists_audit(request, tmp_path):
    if not request.config.getoption("--local-postgres"):
        pytest.skip("Use --local-postgres for the real PostgreSQL row-lock regression")
    from datetime import UTC

    from test_activity_splitting import FIRST
    from test_content_processing import FakeModel

    from app.db.local import local_database
    from app.db.session import Database
    from app.schemas.information import InformationInput
    from app.services.content.splitting.contract import VERSION
    from app.services.content.splitting.service import SplitProcessor

    with local_database(tmp_path / "change-postgres") as url:
        db = Database(url)
        try:
            model = FakeModel()
            model.splits_events, model.version = True, VERSION
            service = SplitProcessor(db.session_factory, model)
            source = InformationInput(
                platform="manual",
                source_id="pg-changes",
                content=FIRST + "\n" + SECOND,
                fetched_at=datetime.now(UTC),
            )
            initial = process(service, model, source, selection())
            assert initial["status"] == "published", initial
            target = initial["review"]["activity_ids"][0]
            result, _, _ = notice((service, model, source), target)
            assert result["status"] == "published", result
            with service.sessions() as session:
                detail = activity_detail(session, UUID(target))
                assert detail.information.activity_status == "cancelled"
                assert detail.changes[0]["revision"] == 1
        finally:
            db.close()
