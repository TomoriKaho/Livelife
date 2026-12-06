"""Automatic split workflow reusing #101's durable attempts, budgets and execution lease."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.db.models import ProcessingGate, ProcessingJob, SourceArticle
from app.schemas.information import InformationInput
from app.services.content.changes import apply_changes, candidates
from app.services.content.processing.service import ProcessingError, Processor, digest, snapshot
from app.services.content.splitting.contract import EvidenceError, SplitSelection, validate_split
from app.services.content.splitting.model import SplitModel
from app.services.content.splitting.storage import apply, context, normalize_source, source_hash


class SplitProcessor(Processor):
    def __init__(self, sessions, model=None):
        super().__init__(sessions, model or SplitModel())

    def normalize(self, source):
        return normalize_source(source)

    def extra_context(self, source):
        return {}

    def correct(self, job_id, changes, *, reviewed_by, reason):
        """Explicit local maintenance; reuse source evidence, never approve automatically."""
        from app.services.content.changes import ChangeSelection

        if (
            not reviewed_by.strip()
            or not reason.strip()
            or len(reviewed_by) > 200
            or len(reason) > 1000
        ):
            raise ProcessingError("correction_actor_and_reason_required")
        selected = [ChangeSelection.model_validate(value) for value in changes]
        if not 1 <= len(selected) <= 30:
            raise ProcessingError("correction_requires_1_to_30_changes")
        with self.sessions.begin() as session:
            now = datetime.now(UTC)
            acquired = session.execute(
                update(ProcessingGate)
                .where(
                    ProcessingGate.id == 1,
                    ProcessingGate.lease_until <= now,
                )
                .values(owner=uuid4(), lease_until=now)
            )
            if acquired.rowcount != 1:
                raise ProcessingError("processor_busy")
            original = session.get(ProcessingJob, UUID(str(job_id)))
            if original is None:
                raise ProcessingError("job_not_found")
            source = InformationInput.model_validate(original.source)
            source = source.model_copy(
                update={"raw_payload": {"change_context": candidates(session, source)}}
            )
            key = digest(["manual-change-v1", str(job_id), changes, reviewed_by, reason])
            prior = session.scalar(select(ProcessingJob).where(ProcessingJob.key == key))
            if prior:
                return snapshot(prior)
            job = ProcessingJob(
                id=uuid4(),
                key=key,
                content_hash=digest(source.model_dump(mode="json")),
                model="human",
                version="manual-change-v1",
                status="published",
                source=source.model_dump(mode="json"),
                attempts=0,
                created_at=now,
                updated_at=now,
            )
            session.add(job)
            apply_changes(
                session, job, source, selected, actor=reviewed_by, reason=reason, manual=True
            )
            job.result = {"changes": changes}
            job.review = {
                "decision_by": reviewed_by,
                "reason": reason,
                "source_job_id": str(job_id),
            }
            return snapshot(job)

    def submit(self, source):
        source = self.normalize(InformationInput.model_validate(source))
        with self.sessions() as session:
            article = session.scalar(
                select(SourceArticle).where(
                    SourceArticle.platform == source.platform,
                    SourceArticle.source_id == source.source_id,
                )
            )
            prior = session.get(ProcessingJob, article.job_id) if article else None
            old_media = (
                prior.source.get("raw_payload", {}).get("poster_evidence") if prior else None
            )
            new_media = source.raw_payload.get("poster_evidence")
            if old_media and not new_media:
                raise ProcessingError("poster_source_requires_image_workflow")
            if article and article.fingerprint == source_hash(source):
                previous = session.get(ProcessingJob, article.job_id)
                if (
                    previous
                    and previous.key
                    == digest([previous.content_hash, self.model.identity, self.model.version])
                    and old_media == new_media
                ):
                    return previous.id
            baseline = context(session, source)
            data = source.model_dump(mode="json")
            data["raw_payload"] = {
                **self.extra_context(source),
                "split_context": baseline,
                "change_context": candidates(session, source),
            }
            stable = {k: v for k, v in data.items() if k != "fetched_at"}
            content_hash = digest(stable)
            key = digest([content_hash, self.model.identity, self.model.version])
            existing = session.scalar(select(ProcessingJob.id).where(ProcessingJob.key == key))
            if existing:
                return existing
            job = ProcessingJob(
                id=uuid4(),
                key=key,
                content_hash=content_hash,
                model=self.model.name,
                version=self.model.version,
                status="pending",
                source=data,
                attempts=0,
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )
            session.add(job)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                return session.scalar(select(ProcessingJob.id).where(ProcessingJob.key == key))
            return job.id

    def get(self, job_id):
        result = super().get(job_id)
        if result["status"] == "needs_review":
            result["diagnosis"].update(
                category="automatic_reconciliation",
                next_action="retry_agent_or_submit_current_source",
                requires_human_approval=False,
            )
        return result

    async def retry_failed(self, job_id):
        with self.sessions.begin() as session:
            job = session.get(ProcessingJob, UUID(str(job_id)))
            if job and job.status == "needs_review" and (job.result or {}).get("blocked"):
                job.status, job.error = "failed", "split_reconciliation_blocked"
        return await super().retry_failed(job_id)

    async def process(self, job_id, *, retry=False):
        result = await super().process(job_id, retry=retry)
        if result["status"] != "needs_review" or result["result"].get("blocked") not in {
            None,
            "split_storage_unavailable",
        }:
            return result
        try:
            with self.sessions.begin() as session:
                # Reuse the database execution gate for publication as well. A model call
                # never holds a SQL transaction open; baseline checks reject intervening edits.
                now = datetime.now(UTC)
                acquired = session.execute(
                    update(ProcessingGate)
                    .where(ProcessingGate.id == 1, ProcessingGate.lease_until <= now)
                    .values(owner=uuid4(), lease_until=now)
                )
                if acquired.rowcount != 1:
                    raise ProcessingError("processor_busy")
                job = session.scalar(
                    select(ProcessingJob)
                    .where(ProcessingJob.id == UUID(str(job_id)))
                    .with_for_update()
                )
                if job.status == "published":
                    return snapshot(job)
                if job.status != "needs_review":
                    raise ProcessingError("split_job_not_ready")
                if job.version != self.model.version or job.model != self.model.name:
                    raise ProcessingError("model_version_mismatch_submit_again")
                source = InformationInput.model_validate(job.source)
                if hasattr(self.model, "validate_for_publication"):
                    self.model.validate_for_publication(session, source)
                selected = SplitSelection.model_validate(job.result["selection"])
                verified = (
                    self.model.validate_selection(selected, source)
                    if hasattr(self.model, "validate_selection")
                    else validate_split(selected, source)
                )
                if verified.get("blocked"):
                    raise EvidenceError(verified["blocked"])
                job.review = apply(session, job, source, verified)
                apply_changes(
                    session,
                    job,
                    source,
                    SplitSelection.model_validate(verified["selection"]).changes,
                )
                job.status, job.updated_at = "published", now
                result = snapshot(job)
        except (EvidenceError, SQLAlchemyError) as error:
            code = str(error) if isinstance(error, EvidenceError) else "split_storage_unavailable"
            with self.sessions.begin() as session:
                job = session.get(ProcessingJob, UUID(str(job_id)))
                if job.status != "published":
                    job.result = {**job.result, "blocked": code}
                    job.updated_at = datetime.now(UTC)
                result = snapshot(job)
        return result
