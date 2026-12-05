"""Agent decisions are untrusted; identity ownership and source evidence are checked."""

import re
import unicodedata
from datetime import date, datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.information import InformationInput
from app.services.content.changes import ChangeSelection, validate_changes
from app.services.content.processing.schemas import Evidence, EvidenceError
from app.services.content.processing.selection import Quote

VERSION = "article-activities-v3"


class EventSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    previous_activity_id: UUID | None
    identity_reason: str = Field(min_length=1, max_length=500)
    group_key: str = Field(min_length=1, max_length=100)
    shared_context_key: str | None = Field(default=None, min_length=1, max_length=100)
    inherit_shared_fields: list[
        Literal[
            "description",
            "activity_location",
            "attendance",
            "registration_text",
            "registration_deadline_at",
        ]
    ] = Field(default_factory=list, max_length=5)
    title: Evidence
    body_quote: str = Field(min_length=1, max_length=20000)
    description_quotes: list[str] = Field(default_factory=list, max_length=5)
    activity_date: Evidence | None = None
    activity_end_date: Evidence | None = None
    all_day_quote: str | None = None
    activity_start_at: Evidence | None = None
    activity_end_at: Evidence | None = None
    registration_deadline_at: Evidence | None = None
    activity_location: Quote | None = None
    attendance: Literal["offline", "online", "hybrid", "unknown"] = "unknown"
    attendance_quote: str | None = Field(default=None, max_length=500)
    registration_quote: str | None = Field(default=None, max_length=1000)
    notices: list[str] = Field(default_factory=list, max_length=20)


class Removal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    activity_id: UUID
    reason: str = Field(min_length=1, max_length=500)


class SharedContext(BaseModel):
    """A common header explicitly separated from all occurrence regions."""

    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=100)
    group_key: str = Field(min_length=1, max_length=100)
    body_quote: str = Field(min_length=1, max_length=4000)
    description_quotes: list[str] = Field(default_factory=list, max_length=5)
    activity_location: Quote | None = None
    attendance: Literal["offline", "online", "hybrid", "unknown"] = "unknown"
    attendance_quote: str | None = Field(default=None, max_length=500)
    registration_quote: str | None = Field(default=None, max_length=1000)
    registration_deadline_at: Evidence | None = None


class SplitSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["complete", "uncertain"]
    reason: str = Field(min_length=1, max_length=1000)
    # Global date headers only; other common fields need explicit shared_contexts.
    shared_date_quotes: list[str] = Field(default_factory=list, max_length=10)
    shared_contexts: list[SharedContext] = Field(default_factory=list, max_length=30)
    changes: list[ChangeSelection] = Field(default_factory=list, max_length=30)
    events: list[EventSelection] = Field(max_length=30)
    removed: list[Removal] = Field(default_factory=list, max_length=200)


def explicit_date(quote: str) -> date | None:
    dates = {
        tuple(map(int, parts))
        for parts in re.findall(
            r"(\d{4})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})",
            unicodedata.normalize("NFKC", quote),
        )
    }
    if len(dates) > 1:
        raise EvidenceError("split_ambiguous_date")
    return date(*next(iter(dates))) if dates else None


def region(text, quote):
    start = text.find(quote)
    if not quote.strip() or start < 0 or text.find(quote, start + 1) >= 0:
        raise EvidenceError("split_non_unique_source_region")
    return start, start + len(quote)


def contains(region_quote, quote):
    if not quote.strip() or quote not in region_quote:
        raise EvidenceError("split_evidence_outside_event")


def overlap(first, second):
    return first[0] < second[1] and second[0] < first[1]


def folded(text):
    return "".join(unicodedata.normalize("NFKC", text).split())


def metadata_only(text, quote, scope, *, clock_value=None):
    """Reject explicit publication/update/acquisition labels, not inferred years."""
    left, right = scope if isinstance(scope, tuple) else region(text, scope)
    pattern = (
        r"(\d{1,2})\s*[:：]\s*(\d{2})"
        if clock_value is not None
        else r"\d{4}\s*[-年./．－]\s*\d{1,2}\s*[-月./．－]\s*\d{1,2}"
    )
    labelled = []
    for occurrence in re.finditer(re.escape(quote), text[left:right]):
        for match in re.finditer(pattern, quote):
            if clock_value is not None and tuple(map(int, match.groups())) != clock_value:
                continue
            pos = left + occurrence.start() + match.start()
            prefix = unicodedata.normalize("NFKC", text[max(0, pos - 80) : pos]).casefold()
            cue = (
                r"(?:(?:发布|发表|刊发|更新|采集|获取)(?:时间|日期|时刻)?于?"
                r"|published(?:\s+(?:at|on|date))?|updated(?:\s+(?:at|on))?)"
                r"\s*[:：]?\s*(?:(?:\d{4}[-年./])?\d{1,2}[-月./]\d{1,2}日?\s*T?\s*)?$"
            )
            labelled.append(bool(re.search(cue, prefix)))
    return bool(labelled) and all(labelled)


def validate_split(selected: SplitSelection, source: InformationInput) -> dict:
    if selected.decision != "complete":
        return {
            "schema": VERSION,
            "selection": selected.model_dump(mode="json"),
            "events": [],
            "blocked": "agent_uncertain",
            "review_required": False,
        }
    validate_changes(selected.changes, source)
    context = source.raw_payload["split_context"]
    previous = {row["id"]: row for row in context["activities"]}
    active = {key for key, row in previous.items() if row["active"]}
    matched = [str(e.previous_activity_id) for e in selected.events if e.previous_activity_id]
    removed = [str(r.activity_id) for r in selected.removed]
    if len(set(matched + removed)) != len(matched + removed):
        raise EvidenceError("split_duplicate_identity")
    if not set(matched + removed) <= previous.keys() or not active <= (
        set(matched + removed) | {str(c.activity_id) for c in selected.changes}
    ):
        raise EvidenceError("split_incomplete_or_foreign_identity")
    regions = [region(source.content, event.body_quote) for event in selected.events]
    for index, first in enumerate(regions):
        if any(overlap(first, other) for other in regions[index + 1 :]):
            raise EvidenceError("split_overlapping_event_regions")
    shared, shared_regions = {}, []
    for header in selected.shared_contexts:
        if header.key in shared:
            raise EvidenceError("split_duplicate_shared_context")
        span = region(source.content, header.body_quote)
        if any(overlap(span, own) for own in regions + shared_regions):
            raise EvidenceError("split_shared_context_overlaps_event")
        members = [
            regions[i]
            for i, event in enumerate(selected.events)
            if event.shared_context_key == header.key and event.group_key == header.group_key
        ]
        if not members or any(span[1] > own[0] for own in members):
            raise EvidenceError("split_shared_context_not_a_group_header")
        quotes = [
            *header.description_quotes,
            *[v.quote for v in (header.activity_location, header.registration_deadline_at) if v],
            *[v for v in (header.attendance_quote, header.registration_quote) if v],
        ]
        for quote in quotes:
            contains(header.body_quote, quote)
        if any(len(quote) > 500 for quote in header.description_quotes):
            raise EvidenceError("split_description_too_large")
        if header.attendance != "unknown" and not header.attendance_quote:
            raise EvidenceError("split_attendance_without_evidence")
        shared[header.key] = header
        shared_regions.append(span)
    shared_dates = {}
    for quote in selected.shared_date_quotes:
        if not quote.strip() or quote not in source.content or explicit_date(quote) is None:
            raise EvidenceError("split_invalid_shared_date")
        # Redundant declarations do not widen an event's scope. An external date
        # must have an actual occurrence outside every event, before its reader.
        shared_dates[quote] = [
            (match.start(), match.end())
            for match in re.finditer(re.escape(quote), source.content)
            if not any(overlap((match.start(), match.end()), own) for own in regions)
            and not metadata_only(source.content, quote, (match.start(), match.end()))
        ]
    results, signatures, occurrences = [], set(), set()
    for event_index, event in enumerate(selected.events):
        normalization_notices = []
        common = shared.get(event.shared_context_key)
        if event.shared_context_key and (common is None or common.group_key != event.group_key):
            raise EvidenceError("split_invalid_shared_context_reference")
        inherit = set(event.inherit_shared_fields)
        if len(inherit) != len(event.inherit_shared_fields) or (inherit and not common):
            raise EvidenceError("split_invalid_shared_field_reference")
        if len(selected.events) > 1 and folded(event.body_quote) == folded(source.content):
            raise EvidenceError("split_full_article_as_event")

        def own(quote):
            contains(event.body_quote, quote)

        def scoped(quote, field, common_quote):
            if quote in event.body_quote:
                own(quote)
            elif common and field in inherit and quote == common_quote:
                contains(common.body_quote, quote)
            else:
                own(quote)

        if event.title.quote == source.title:
            pass
        elif common and event.title.quote in common.body_quote:
            contains(common.body_quote, event.title.quote)
        else:
            own(event.title.quote)
        if not event.title.value.strip() or event.title.value not in event.title.quote:
            raise EvidenceError("split_title_not_in_evidence")
        for quote in event.description_quotes:
            if common and "description" in inherit and quote in common.description_quotes:
                contains(common.body_quote, quote)
            else:
                own(quote)
            if len(quote) > 500:
                raise EvidenceError("split_description_too_large")
        day = None
        if event.activity_date:
            evidence = event.activity_date
            if evidence.quote in shared_dates and evidence.quote not in event.body_quote:
                if not any(
                    span[1] <= regions[event_index][0] for span in shared_dates[evidence.quote]
                ):
                    raise EvidenceError("split_shared_date_inside_event")
            else:
                own(evidence.quote)
                if metadata_only(source.content, evidence.quote, event.body_quote):
                    raise EvidenceError("split_publication_date_as_activity")
            if evidence.value not in evidence.quote:
                raise EvidenceError("split_date_not_in_evidence")
            day = explicit_date(evidence.value)
            if day is None and explicit_date(evidence.quote) is None:
                normalization_notices.append("activity_date:explicit_year_missing")
            elif day is None or explicit_date(evidence.quote) != day:
                raise EvidenceError("split_date_not_explicit")

        def clock(evidence, *, inherit, scope=None, field="activity_time"):
            if evidence is None:
                return None
            contains(scope or event.body_quote, evidence.quote)
            if evidence.value not in evidence.quote:
                raise EvidenceError("split_clock_not_in_evidence")
            parts = re.fullmatch(
                r"(?:\d{4}\s*[年./-]\s*\d{1,2}\s*[月./-]\s*\d{1,2}\s*日?\s*T?\s*)?"
                r"(\d{1,2})\s*:\s*(\d{2})",
                unicodedata.normalize("NFKC", evidence.value),
            )
            if not parts:
                raise EvidenceError("split_unsupported_clock")
            hour, minute = map(int, parts.groups())
            if hour > 23 or minute > 59:
                raise EvidenceError("split_invalid_clock")
            local_day = explicit_date(evidence.quote) or (day if inherit else None)
            if metadata_only(
                source.content, evidence.quote, scope or event.body_quote
            ) or metadata_only(
                source.content,
                evidence.quote,
                scope or event.body_quote,
                clock_value=(hour, minute),
            ):
                raise EvidenceError("split_publication_time_as_activity")
            if local_day is None:
                normalization_notices.append(field + ":explicit_date_missing")
                return None
            return datetime(
                local_day.year,
                local_day.month,
                local_day.day,
                hour,
                minute,
                tzinfo=timezone(timedelta(hours=8)),
            )

        end_day = None
        if event.activity_end_date:
            own(event.activity_end_date.quote)
            if event.activity_end_date.value not in event.activity_end_date.quote:
                raise EvidenceError("split_end_date_not_in_evidence")
            end_day = explicit_date(event.activity_end_date.value)
            if end_day is None:
                raise EvidenceError("split_end_date_not_explicit")
        if event.all_day_quote:
            own(event.all_day_quote)
            if not any(word in event.all_day_quote for word in ("全天", "all day", "all-day")):
                raise EvidenceError("split_all_day_not_explicit")
        start = clock(event.activity_start_at, inherit=True, field="activity_start_at")
        end = clock(event.activity_end_at, inherit=True, field="activity_end_at")
        common_deadline = common.registration_deadline_at if common else None
        deadline_scope = None
        if (
            event.registration_deadline_at
            and common_deadline
            and "registration_deadline_at" in inherit
            and event.registration_deadline_at == common_deadline
        ):
            deadline_scope = common.body_quote
        deadline = clock(
            event.registration_deadline_at,
            inherit=False,
            scope=deadline_scope,
            field="registration_deadline_at",
        )
        if deadline is None and common and "registration_deadline_at" in inherit:
            deadline = clock(
                common.registration_deadline_at,
                inherit=False,
                scope=common.body_quote,
                field="registration_deadline_at",
            )
        if start and day and start.date() != day:
            raise EvidenceError("split_date_conflict")
        if event.activity_location:
            scoped(
                event.activity_location.quote,
                "activity_location",
                common.activity_location.quote if common and common.activity_location else None,
            )
        confirmed_common_attendance = (
            common
            and "attendance" in inherit
            and common.attendance == event.attendance
            and common.attendance_quote
        )
        if (
            event.attendance != "unknown"
            and not event.attendance_quote
            and not confirmed_common_attendance
        ):
            raise EvidenceError("split_attendance_without_evidence")
        if event.attendance_quote:
            scoped(
                event.attendance_quote, "attendance", common.attendance_quote if common else None
            )
        if event.registration_quote:
            scoped(
                event.registration_quote,
                "registration_text",
                common.registration_quote if common else None,
            )
        location = event.activity_location or (
            common.activity_location if common and "activity_location" in inherit else None
        )
        attendance = (
            event.attendance
            if event.attendance != "unknown"
            or (event.attendance_quote and event.attendance_quote in event.body_quote)
            else (common.attendance if common and "attendance" in inherit else "unknown")
        )
        registration = event.registration_quote or (
            common.registration_quote if common and "registration_text" in inherit else None
        )
        inherited = []
        if common:
            if "description" in inherit:
                inherited.extend(common.description_quotes)
            if (
                "activity_location" in inherit
                and not event.activity_location
                and common.activity_location
            ):
                inherited.append(common.activity_location.quote)
            if (
                "registration_deadline_at" in inherit
                and not event.registration_deadline_at
                and common.registration_deadline_at
            ):
                inherited.append(common.registration_deadline_at.quote)
            if "attendance" in inherit and not event.attendance_quote and common.attendance_quote:
                inherited.append(common.attendance_quote)
            if (
                "registration_text" in inherit
                and not event.registration_quote
                and common.registration_quote
            ):
                inherited.append(common.registration_quote)
        data = source.model_dump(exclude={"raw_payload"})
        data.update(
            title=event.title.value,
            content="\n".join(
                dict.fromkeys(
                    [
                        event.title.value,
                        *inherited,
                        *event.description_quotes,
                        *[
                            v.quote
                            for v in (
                                event.activity_date,
                                event.activity_end_date,
                                event.activity_start_at,
                                event.activity_end_at,
                                event.registration_deadline_at,
                                event.activity_location,
                            )
                            if v
                        ],
                        *[
                            v
                            for v in (
                                event.attendance_quote,
                                event.registration_quote,
                                event.all_day_quote,
                            )
                            if v
                        ],
                    ]
                )
            ),
            activity_date=day,
            activity_end_date=end_day,
            activity_all_day=bool(event.all_day_quote),
            activity_start_at=start,
            activity_end_at=end,
            registration_deadline_at=deadline,
            place_id=None,
            activity_location=re.sub(
                r"^(?:活动地点|举办地点|地点|场地)\s*(?:为|是|位于|设在|在|[:：])\s*",
                "",
                location.quote.strip(),
                count=1,
            )
            if location
            else None,
        )
        proposed = InformationInput.model_validate(data)
        if len(selected.events) > 1 and folded(source.content) in folded(proposed.content):
            raise EvidenceError("split_full_article_as_event_facts")
        if event.previous_activity_id is None:
            normalized = proposed.model_dump(mode="json")
            identity_fields = ("title", "activity_date", "activity_start_at", "activity_location")
            if any(
                all(row["facts"].get(key) == normalized.get(key) for key in identity_fields)
                for row in previous.values()
            ):
                raise EvidenceError("split_new_duplicates_previous_identity")
        signature = (proposed.title, day, start, proposed.activity_location)
        if signature in signatures:
            raise EvidenceError("split_duplicate_occurrence")
        signatures.add(signature)
        occurrence = (event.group_key, day, start, proposed.activity_location)
        if occurrence in occurrences:
            raise EvidenceError("split_duplicate_group_occurrence")
        occurrences.add(occurrence)
        results.append(
            {
                "selection": event.model_dump(mode="json"),
                "proposed": proposed.model_dump(mode="json"),
                "metadata": {"attendance": attendance, "registration_text": registration},
                "shared_context": common.model_dump(mode="json") if common else None,
                "normalization_notices": normalization_notices,
            }
        )
    return {
        "schema": VERSION,
        "selection": selected.model_dump(mode="json"),
        "events": results,
        "blocked": None,
        "review_required": False,
    }
