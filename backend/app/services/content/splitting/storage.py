"""One atomic reconciliation with optimistic baseline checks and durable IDs."""

import hashlib
import json
from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select

from app.db.models import ActivityRecord, ActivitySource, InformationRecord, SourceArticle
from app.schemas.information import InformationInput
from app.services.content.changes import protect_confirmed_fields
from app.services.content.locations import LocationResolver
from app.services.content.processing.schemas import FIELDS, EvidenceError


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def normalize_source(source):
    # Only the known official adapter's single-event suffix is an article alias.
    source_id = source.source_id
    if source.platform.startswith("pku_") and source_id.endswith(":event:1"):
        source_id = source_id[:-8]
    return InformationInput.model_validate(
        {
            **source.model_dump(),
            "source_id": source_id,
            **{field: None for field in (*FIELDS, "place_id")},
            "raw_payload": {},
            "activity_end_date": None,
            "activity_all_day": False,
        }
    )


def source_hash(source):
    data = source.model_dump(mode="json", exclude={"fetched_at", "raw_payload"})
    if source.raw_payload.get("poster_evidence"):
        media = source.raw_payload["poster_evidence"]
        # Recognition updates are not a changed publisher snapshot. The task itself
        # still hashes every OCR version and result; original input ordering matters.
        data["content"] = media["body"]
        data["poster_assets"] = [image["sha256"] for image in media["images"]]
    return digest(data)


def context(session, source):
    article = session.scalar(
        select(SourceArticle).where(
            SourceArticle.platform == source.platform, SourceArticle.source_id == source.source_id
        )
    )
    if article:
        rows = session.execute(
            select(ActivitySource, ActivityRecord)
            .join(ActivityRecord, ActivityRecord.id == ActivitySource.activity_id)
            .where(ActivitySource.article_id == article.id)
            .order_by(ActivityRecord.id)
        ).all()
        if len(rows) > 200:
            raise EvidenceError("split_previous_activity_limit")
        return {
            "article_id": str(article.id),
            "revision": article.revision,
            "fingerprint": article.fingerprint,
            "fetched_at": article.fetched_at.isoformat(),
            "legacy_id": None,
            "activities": [
                {
                    "id": str(row.id),
                    "active": link.active,
                    "group_id": str(row.group_id),
                    "facts": row.facts,
                }
                for link, row in rows
            ],
        }
    legacy = session.scalars(
        select(InformationRecord).where(
            InformationRecord.platform == source.platform,
            InformationRecord.source_id.in_([source.source_id, source.source_id + ":event:1"]),
            InformationRecord.record_kind == "legacy",
        )
    ).all()
    if len(legacy) > 1:
        raise EvidenceError("split_multiple_legacy_aliases")
    row = legacy[0] if legacy else None
    facts = (
        {
            field: getattr(row, field)
            for field in (
                "title",
                "content",
                "activity_date",
                "activity_start_at",
                "activity_end_at",
                "activity_location",
                "registration_deadline_at",
                "fetched_at",
            )
        }
        if row
        else None
    )
    # JSON-safe baseline also enters the model prompt and task hash.
    activities = []
    if row and any(
        getattr(row, f) is not None
        for f in ("activity_date", "activity_start_at", "activity_location")
    ):
        # Do not send the legacy full article as each activity's facts.
        facts.pop("content")
        activities = [
            {
                "id": str(row.id),
                "active": True,
                "group_id": str(row.id),
                "facts": json.loads(json.dumps(facts, default=str)),
            }
        ]
    return {
        "article_id": None,
        "revision": 0,
        "fingerprint": digest(facts),
        "fetched_at": row.fetched_at.isoformat() if row else None,
        "legacy_id": str(row.id) if row else None,
        "activities": activities,
    }


def project(session, record_id, source, *, kind, available=True):
    row = session.get(InformationRecord, record_id)
    resolution = LocationResolver(session).resolve(source.activity_location)
    values = source.model_dump(exclude={"raw_payload", "source_url"})
    values.update(
        source_url=str(source.source_url) if source.source_url else None,
        content=source.content.strip(),
        raw_content=source.content,
        raw_payload={},
        record_kind=kind,
        available=available,
        place_id=resolution.place_id,
        location_resolution=resolution.model_dump(mode="json"),
        processed_at=datetime.now(UTC),
    )
    if row is None:
        row = InformationRecord(id=record_id, first_fetched_at=source.fetched_at, **values)
        session.add(row)
    else:
        for key, value in protect_confirmed_fields(row, values).items():
            setattr(row, key, value)
    return row


def apply(session, job, source, result):
    baseline = source.raw_payload["split_context"]
    # A DB write lock, not a process-local lock. Different processors use the #101 gate too.
    article = session.scalar(
        select(SourceArticle)
        .where(
            SourceArticle.platform == source.platform, SourceArticle.source_id == source.source_id
        )
        .with_for_update()
    )
    if context(session, source) != baseline:
        raise EvidenceError("split_stale_baseline_submit_again")
    if baseline["fetched_at"] and source.fetched_at < datetime.fromisoformat(
        baseline["fetched_at"]
    ):
        raise EvidenceError("split_older_source_snapshot")
    if (
        baseline["article_id"]
        and source.fetched_at == datetime.fromisoformat(baseline["fetched_at"])
        and source_hash(source) != baseline["fingerprint"]
    ):
        raise EvidenceError("split_conflicting_same_time_snapshot")
    proposals = result["events"]
    for proposal in proposals:
        item = InformationInput.model_validate(proposal["proposed"])
        if LocationResolver(session).resolve(item.activity_location).status == "ambiguous":
            raise EvidenceError("split_ambiguous_location")
    # Existing single-event references keep their UUID; the Agent must explicitly map them.
    legacy_id = UUID(baseline["legacy_id"]) if baseline["legacy_id"] else None
    legacy_events = {row["id"] for row in baseline["activities"]}
    if article is None:
        if legacy_id and not legacy_events:
            article_id = legacy_id  # Existing ordinary article retains its original ID.
        else:
            article_id = uuid4()
        if legacy_id and legacy_events:
            legacy = session.get(InformationRecord, legacy_id)
            legacy.source_id = "activity:" + str(legacy_id)
            legacy.record_kind = "activity"
            session.flush()
            session.add(
                ActivityRecord(
                    id=legacy_id,
                    group_id=legacy_id,
                    facts=baseline["activities"][0]["facts"],
                    available=True,
                    updated_at=datetime.now(UTC),
                )
            )
        parent_source = source.model_copy(update={"raw_payload": {}})
        project(session, article_id, parent_source, kind="article")
        session.flush()
        article = SourceArticle(
            id=article_id,
            information_id=article_id,
            platform=source.platform,
            source_id=source.source_id,
            revision=0,
            fingerprint=source_hash(source),
            fetched_at=source.fetched_at,
            job_id=job.id,
        )
        session.add(article)
        session.flush()
        if legacy_events:
            session.add(
                ActivitySource(
                    activity_id=legacy_id,
                    article_id=article.id,
                    active=True,
                    evidence={"legacy": True},
                    job_id=job.id,
                )
            )
            session.flush()
    groups = {}
    for proposal in proposals:
        chosen = proposal["selection"]
        if chosen["previous_activity_id"]:
            record = session.get(ActivityRecord, UUID(chosen["previous_activity_id"]))
            prior = groups.setdefault(chosen["group_key"], record.group_id)
            if prior != record.group_id:
                raise EvidenceError("split_conflicting_existing_groups")
    ids = []
    for proposal in proposals:
        chosen = proposal["selection"]
        record_id = (
            UUID(chosen["previous_activity_id"]) if chosen["previous_activity_id"] else uuid4()
        )
        group_id = groups.setdefault(chosen["group_key"], uuid4())
        item = InformationInput.model_validate(proposal["proposed"]).model_copy(
            update={"source_id": "activity:" + str(record_id), "raw_payload": {}}
        )
        row = session.get(ActivityRecord, record_id)
        facts = item.model_dump(mode="json", exclude={"raw_payload"})
        facts.update(proposal["metadata"])
        if row is None:
            row = ActivityRecord(
                id=record_id,
                group_id=group_id,
                facts=facts,
                available=True,
                updated_at=datetime.now(UTC),
            )
            session.add(row)
        elif (
            not (projection := session.get(InformationRecord, record_id))
            or projection.activity_revision == 0
        ):
            row.facts, row.available, row.updated_at = facts, True, datetime.now(UTC)
        proof = {key: value for key, value in chosen.items() if key != "body_quote"}
        offset = source.content.find(chosen["body_quote"])
        proof["source_span"] = [offset, offset + len(chosen["body_quote"])]
        proof["normalization_notices"] = proposal["normalization_notices"]
        if proposal["shared_context"]:
            common = proposal["shared_context"]
            proof["shared_context"] = {
                key: value for key, value in common.items() if key != "body_quote"
            }
            offset = source.content.index(common["body_quote"])
            proof["shared_context"]["source_span"] = [offset, offset + len(common["body_quote"])]
        link = session.get(ActivitySource, (record_id, article.id))
        if proposal.get("media_evidence"):
            proof["media_evidence"] = proposal["media_evidence"]
        if link is None:
            session.add(
                ActivitySource(
                    activity_id=record_id,
                    article_id=article.id,
                    active=True,
                    evidence=proof,
                    job_id=job.id,
                )
            )
        else:
            link.active, link.evidence, link.job_id = True, proof, job.id
        projection = project(session, record_id, item, kind="activity")
        if projection.activity_revision:
            from app.services.content.changes import snapshot

            row.facts = {**facts, **snapshot(projection)}
            row.available, row.updated_at = projection.available, projection.processed_at
        ids.append(str(record_id))
    for removed in result["selection"]["removed"]:
        record_id = UUID(removed["activity_id"])
        link = session.get(ActivitySource, (record_id, article.id))
        previous_job = link.job_id
        link.active, link.job_id = False, job.id
        link.evidence = {"removed": removed, "previous_job_id": str(previous_job)}
        session.flush()
        has_other = session.scalar(
            select(ActivitySource.activity_id)
            .where(ActivitySource.activity_id == record_id, ActivitySource.active.is_(True))
            .limit(1)
        )
        if not has_other:
            row = session.get(ActivityRecord, record_id)
            row.available = False
            row.updated_at = datetime.now(UTC)
            projection = session.get(InformationRecord, record_id)
            if projection:
                projection.available = False
    project(
        session,
        article.information_id,
        source.model_copy(update={"raw_payload": {}}),
        kind="article",
    )
    article.revision += 1
    article.fingerprint, article.fetched_at, article.job_id = (
        source_hash(source),
        source.fetched_at,
        job.id,
    )
    return {
        "article_id": str(article.id),
        "activity_ids": ids,
        "revision": article.revision,
        "decision_by": "agent",
        "job_id": str(job.id),
    }
