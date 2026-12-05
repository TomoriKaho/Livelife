"""Evidence-bound changes shared by automatic publication and maintainer corrections."""

import re
import unicodedata
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import or_, select

from app.db.models import ActivityChange, ActivityRecord, InformationRecord, ProcessingJob
from app.schemas.information import InformationInput
from app.services.content.locations import LocationResolver
from app.services.content.processing.schemas import Evidence, EvidenceError

STATE_FIELDS = (
    "activity_status",
    "activity_date",
    "activity_end_date",
    "activity_all_day",
    "activity_start_at",
    "activity_end_at",
    "activity_location",
    "place_id",
    "content",
)


def protect_confirmed_fields(row, values):
    """Allow fresh source metadata while retaining confirmed schedule and location."""
    if row.activity_revision:
        for key in (
            "activity_date",
            "activity_end_date",
            "activity_all_day",
            "activity_start_at",
            "activity_end_at",
            "activity_location",
            "place_id",
            "location_resolution",
        ):
            values.pop(key, None)
        _, separator, notice = row.content.partition("\n[活动变更依据]\n")
        if separator and "content" in values:
            values["content"] += separator + notice
    return values


class ChangeSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    activity_id: UUID
    expected_revision: int = Field(ge=0)
    status: Literal["scheduled", "cancelled", "postponed", "rescheduled", "relocated"]
    target_quote: str = Field(min_length=1, max_length=2000)
    change_quote: str = Field(min_length=1, max_length=4000)
    reason: str = Field(min_length=1, max_length=1000)
    all_day_quote: str | None = Field(default=None, min_length=1, max_length=200)
    fields: dict[
        Literal[
            "activity_date",
            "activity_end_date",
            "activity_start_at",
            "activity_end_at",
            "activity_location",
        ],
        Evidence,
    ] = Field(default_factory=dict)


def normalized(text):
    return "".join((text or "").split()).casefold()


def candidates(session, source):
    # Stream titles across the whole catalogue, then load only exact title mentions.
    # This is a conservative candidate filter, never a model's authority decision.
    scope = normalized((source.title or "") + "\n" + source.content)
    eligible = (
        InformationRecord.available.is_(True),
        InformationRecord.record_kind != "article",
        InformationRecord.platform != "demo",
        or_(
            InformationRecord.record_kind == "activity",
            InformationRecord.activity_date.is_not(None),
            InformationRecord.activity_start_at.is_not(None),
        ),
    )
    ids = []
    for identity, title in session.execute(
        select(InformationRecord.id, InformationRecord.title)
        .where(*eligible)
        .order_by(InformationRecord.id)
        .execution_options(yield_per=1000)
    ):
        if normalized(title) and normalized(title) in scope:
            ids.append(identity)
            if len(ids) > 200:
                break
    rows = (
        session.scalars(
            select(InformationRecord)
            .where(InformationRecord.id.in_(ids[:200]))
            .order_by(InformationRecord.id)
        ).all()
        if ids
        else []
    )
    return {
        "overflow": len(ids) > 200,
        "items": [
            {
                "id": str(r.id),
                "title": r.title,
                "revision": r.activity_revision,
                "status": r.activity_status,
                "date": str(r.activity_date) if r.activity_date else None,
                "start": r.activity_start_at.isoformat() if r.activity_start_at else None,
                "location": r.activity_location,
            }
            for r in rows
        ],
    }


def snapshot(row):
    return {
        key: value.isoformat() if hasattr(value := getattr(row, key), "isoformat") else value
        for key in STATE_FIELDS
    }


def field_value(name, evidence, *, day_hint=None):
    if name == "activity_location":
        return evidence.value
    from app.services.content.splitting.contract import explicit_date

    day = explicit_date(evidence.quote)
    if (
        day is None
        and normalized(evidence.quote) == normalized(evidence.value)
        and re.fullmatch(r"[0-9]{1,2}:[0-9]{2}", evidence.value)
    ):
        day = day_hint
    if day is None:
        raise EvidenceError("change_date_not_explicit")
    if not name.endswith("_at"):
        value = explicit_date(evidence.value) or date.fromisoformat(evidence.value)
        if value != day:
            raise EvidenceError("change_date_not_explicit")
        return value
    text = unicodedata.normalize("NFKC", evidence.value).strip()
    if re.fullmatch(r"[0-9]{1,2}:[0-9]{2}", text):
        if evidence.value not in evidence.quote:
            raise EvidenceError("change_time_not_explicit")
        hour, minute = map(int, text.split(":"))
        value = datetime(
            day.year, day.month, day.day, hour, minute, tzinfo=timezone(timedelta(hours=8))
        )
    else:
        value = datetime.fromisoformat(text)
    times = [
        tuple(map(int, pair))
        for pair in re.findall(
            r"([0-9]{1,2})\s*[:：]\s*([0-9]{2})", unicodedata.normalize("NFKC", evidence.quote)
        )
    ]
    if (
        value.date() != day
        or value.utcoffset() != timedelta(hours=8)
        or value.second
        or value.microsecond
        or (value.hour, value.minute) not in times
    ):
        raise EvidenceError("change_time_not_explicit")
    return value


def change_values(change):
    values = {
        key: field_value(key, evidence)
        for key, evidence in change.fields.items()
        if key in {"activity_date", "activity_end_date"}
    }
    for key, evidence in change.fields.items():
        if key not in values:
            hint = values.get("activity_end_date") if key == "activity_end_at" else None
            values[key] = field_value(key, evidence, day_hint=hint or values.get("activity_date"))
    return values


def effective_updates(change):
    updates = change_values(change)
    if change.status in {"rescheduled", "scheduled", "postponed"}:
        updates = {
            "activity_date": None,
            "activity_end_date": None,
            "activity_all_day": False,
            "activity_start_at": None,
            "activity_end_at": None,
            **updates,
        }
    if change.all_day_quote:
        updates["activity_all_day"] = True
    return updates


def is_exact_replay(session, row, source, change):
    latest = session.scalar(
        select(ActivityChange).where(
            ActivityChange.activity_id == row.id, ActivityChange.revision == row.activity_revision
        )
    )
    if latest is None:
        return False
    previous = session.get(ProcessingJob, latest.job_id)
    if previous is None:
        return False
    excluded = {"fetched_at", "raw_payload"}
    if InformationInput.model_validate(previous.source).model_dump(
        mode="json", exclude=excluded
    ) != source.model_dump(mode="json", exclude=excluded):
        return False
    status = (
        row.activity_status
        if change.status == "relocated" and row.activity_status in {"cancelled", "postponed"}
        else change.status
    )
    return status == row.activity_status and all(
        getattr(row, key) == value for key, value in effective_updates(change).items()
    )


def validate_changes(changes, source, *, allow_ambiguous=False):
    if not changes:
        return
    pool = source.raw_payload.get("change_context", {})
    if pool.get("overflow"):
        raise EvidenceError("change_candidate_limit")
    if source.published_at is None:
        raise EvidenceError("change_publication_time_required")
    by_id = {row["id"]: row for row in pool.get("items", [])}
    seen = set()
    for change in changes:
        if change.activity_id in seen:
            raise EvidenceError("change_duplicate_target")
        seen.add(change.activity_id)
        target = by_id.get(str(change.activity_id))
        if not target or target["revision"] != change.expected_revision:
            raise EvidenceError("change_foreign_or_stale_target")
        for quote in (change.target_quote, change.change_quote):
            if not quote.strip() or (quote not in source.content and quote != source.title):
                raise EvidenceError("change_evidence_not_in_source")

        def normalize(s):
            return "".join((s or "").split()).casefold()

        title = normalize(target["title"])
        if not title or title not in normalize(change.target_quote):
            raise EvidenceError("change_target_title_not_in_evidence")
        if (
            not allow_ambiguous
            and sum(normalize(row["title"]) == title for row in by_id.values()) != 1
        ):
            raise EvidenceError("change_ambiguous_target")
        if change.status in {"cancelled", "postponed"} and change.fields:
            raise EvidenceError("change_unexpected_fields")
        if change.all_day_quote and (
            change.status not in {"rescheduled", "scheduled"}
            or change.all_day_quote not in change.change_quote
            or not any(
                word in change.all_day_quote.casefold() for word in ("全天", "all day", "all-day")
            )
        ):
            raise EvidenceError("change_all_day_not_explicit")
        if change.status in {"rescheduled", "scheduled"} and not (
            set(change.fields) & {"activity_date", "activity_start_at"}
        ):
            raise EvidenceError("change_new_time_required")
        if change.status == "relocated" and set(change.fields) != {"activity_location"}:
            raise EvidenceError("change_new_location_required")
        for name, evidence in change.fields.items():
            if evidence.quote not in change.change_quote or (
                name == "activity_location" and evidence.value not in evidence.quote
            ):
                raise EvidenceError("change_field_outside_evidence")
        change_values(change)


def apply_changes(session, job, source, changes, *, actor="agent", reason=None, manual=False):
    validate_changes(changes, source, allow_ambiguous=manual)
    if changes:
        current_pool = candidates(session, source)
        if current_pool["overflow"]:
            raise EvidenceError("change_candidate_limit")
    for change in sorted(changes, key=lambda c: str(c.activity_id)):
        row = session.scalar(
            select(InformationRecord)
            .where(InformationRecord.id == change.activity_id)
            .with_for_update(of=InformationRecord)
        )
        if (
            not manual
            and row
            and sum(
                normalized(item["title"]) == normalized(row.title) for item in current_pool["items"]
            )
            != 1
        ):
            raise EvidenceError("change_ambiguous_current_target")
        if not row or not row.available or row.activity_revision != change.expected_revision:
            raise EvidenceError("change_stale_baseline")
        baseline = next(
            item
            for item in source.raw_payload["change_context"]["items"]
            if item["id"] == str(row.id)
        )
        current = {
            "title": row.title,
            "date": str(row.activity_date) if row.activity_date else None,
            "start": row.activity_start_at.isoformat() if row.activity_start_at else None,
            "location": row.activity_location,
            "status": row.activity_status,
        }
        if any(baseline[key] != value for key, value in current.items()):
            raise EvidenceError("change_target_facts_changed")
        if not manual and is_exact_replay(session, row, source, change):
            continue
        # Acquisition/retry times are never precedence evidence.
        previous_time = row.activity_changed_at or row.published_at
        if not manual and previous_time and source.published_at <= previous_time:
            raise EvidenceError("change_late_or_conflicting_announcement")
        before = snapshot(row)
        updates = effective_updates(change)
        try:
            validated = InformationInput.model_validate(
                {
                    **{
                        k: getattr(row, k)
                        for k in InformationInput.model_fields
                        if k != "raw_payload"
                    },
                    **updates,
                    "raw_payload": {},
                }
            )
        except ValidationError as error:
            raise EvidenceError("change_invalid_time_interval") from error
        resolution = LocationResolver(session).resolve(validated.activity_location)
        if resolution.status == "ambiguous":
            raise EvidenceError("change_ambiguous_location")
        for key in updates:
            setattr(row, key, getattr(validated, key))
        row.place_id = resolution.place_id
        row.location_resolution = resolution.model_dump(mode="json")
        if change.status == "rescheduled" and row.activity_status == "cancelled":
            raise EvidenceError("change_cancelled_requires_explicit_restoration")
        row.activity_status = (
            row.activity_status
            if change.status == "relocated" and row.activity_status in {"cancelled", "postponed"}
            else change.status
        )
        row.activity_revision += 1
        row.activity_changed_at = (
            max(previous_time, source.published_at) if previous_time else source.published_at
        )
        row.processed_at = datetime.now(UTC)
        base_content = row.content.split("\n[活动变更依据]\n", 1)[0]
        row.content = (
            base_content + "\n[活动变更依据]\n" + change.status + "\n" + change.change_quote
        )
        canonical = session.get(ActivityRecord, row.id)
        if canonical:
            canonical.facts = {**canonical.facts, **snapshot(row)}
            canonical.updated_at = row.processed_at
        session.add(
            ActivityChange(
                id=uuid4(),
                activity_id=row.id,
                revision=row.activity_revision,
                before=before,
                after=snapshot(row),
                evidence={
                    "platform": source.platform,
                    "source_id": source.source_id,
                    "source_url": str(source.source_url) if source.source_url else None,
                    "target_quote": change.target_quote,
                    "target_in_title": change.target_quote == source.title,
                    "change_quote": change.change_quote,
                    "change_in_title": change.change_quote == source.title,
                    "all_day_quote": change.all_day_quote,
                    "fields": {k: v.model_dump() for k, v in change.fields.items()},
                },
                announced_at=source.published_at,
                processed_at=row.processed_at,
                job_id=job.id,
                actor=actor,
                reason=reason or change.reason,
            )
        )
