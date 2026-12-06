"""Local OCR reuses durable #101 leases/attempts; CPU admission is separate from LLM tokens."""

import asyncio
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.db.models import ProcessingAttempt, ProcessingJob
from app.schemas.information import InformationInput
from app.services.content.posters.contracts import Recognition
from app.services.content.posters.worker import manifest
from app.services.content.processing.model import Limits, ModelFailure
from app.services.content.processing.service import Processor, digest

VERSION = "poster-recognition-v1"


async def child(mode, root, *, timeout, image=None):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    output = root / (uuid4().hex + ".result.json")
    process = None
    try:
        args = [
            sys.executable,
            "-m",
            "app.services.content.posters.worker",
            mode,
            str(root / "models"),
            str(output),
        ]
        if image:
            args.append(str(image))
        process = await asyncio.create_subprocess_exec(
            *args, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL
        )
        await asyncio.wait_for(process.wait(), timeout)
        if process.returncode or not output.exists() or output.stat().st_size > 1_000_000:
            raise ModelFailure("ocr_worker_failed")
        return json.loads(output.read_text(encoding="utf-8"))
    finally:
        if process is not None and process.returncode is None:
            process.kill()
            await process.wait()
        output.unlink(missing_ok=True)


class RecognitionModel:
    name = "local-rapidocr-qr"
    version = VERSION
    classifies_content = True

    def __init__(self, store):
        self.store = store
        self.timeout = store.limits.timeout + 5
        self.limits = Limits(daily_tokens=2**60, requests_per_minute=6, max_attempts=3)
        path = store.root / "models/manifest.json"
        self.expected = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        self.configured = self.expected is not None
        self.identity = digest([self.name, self.expected])

    def reservation(self, source):
        return 0  # OCR consumes CPU/image slots, never fictitious LLM token usage.

    def admission(self, session, now):
        spent = session.scalar(
            select(func.count())
            .select_from(ProcessingAttempt)
            .join(ProcessingJob, ProcessingJob.id == ProcessingAttempt.job_id)
            .where(
                ProcessingJob.version.like("poster-recognition-%"),
                ProcessingAttempt.started_at >= now - timedelta(hours=24),
            )
        )
        recent = session.scalar(
            select(func.count())
            .select_from(ProcessingAttempt)
            .join(ProcessingJob, ProcessingJob.id == ProcessingAttempt.job_id)
            .where(
                ProcessingJob.version.like("poster-recognition-%"),
                ProcessingAttempt.started_at >= now - timedelta(minutes=1),
            )
        )
        if spent >= self.store.limits.daily_images:
            return "image_budget_exhausted"
        return "image_rate_limited" if recent >= 6 else None

    async def extract(self, source):
        self.store.read(source.source_id)
        try:
            if manifest(self.store.root / "models") != self.expected:
                raise ModelFailure("ocr_models_changed_prepare_again")
        except (OSError, ImportError) as error:
            raise ModelFailure("ocr_models_unavailable") from error
        try:
            result = await child(
                "recognize",
                self.store.root,
                timeout=self.store.limits.timeout,
                image=self.store.path(source.source_id),
            )
        except TimeoutError as error:
            raise ModelFailure("ocr_timeout") from error
        return json.dumps(result, ensure_ascii=False), {"images": 1}

    def validate_output(self, output, source):
        result = Recognition.model_validate_json(output)
        asset = source.raw_payload["asset"]
        reasons = result.checked(asset["width"], asset["height"], self.store.limits)
        return {
            "recognition": result.model_dump(mode="json"),
            "blocking_reasons": reasons,
            "engine": self.name,
            "engine_identity": self.identity,
            "schema": self.version,
        }


class RecognitionProcessor(Processor):
    async def retry_failed(self, job_id):
        with self.sessions.begin() as session:
            job = session.get(ProcessingJob, job_id)
            if (
                job
                and job.version == VERSION
                and job.status == "needs_review"
                and job.result.get("blocking_reasons")
            ):
                job.status, job.error = "failed", "ocr_quality_blocked"
        return await super().retry_failed(job_id)

    def submit_asset(self, asset):
        now = datetime.now(UTC)
        source = InformationInput(
            platform="poster_asset",
            source_id=asset["sha256"],
            content=asset["sha256"],
            fetched_at=now,
            raw_payload={"asset": {k: v for k, v in asset.items() if k != "observation"}},
        )
        content_hash = digest(source.model_dump(mode="json", exclude={"fetched_at"}))
        key = digest([content_hash, self.model.identity, self.model.version])
        with self.sessions() as session:
            prior = session.scalar(select(ProcessingJob.id).where(ProcessingJob.key == key))
            if prior:
                return prior
            row = ProcessingJob(
                id=uuid4(),
                key=key,
                content_hash=content_hash,
                model=self.model.name,
                version=self.model.version,
                status="pending",
                attempts=0,
                source=source.model_dump(mode="json"),
                created_at=now,
                updated_at=now,
            )
            session.add(row)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                return session.scalar(select(ProcessingJob.id).where(ProcessingJob.key == key))
            return row.id

    def fallback(self, job_id, data, *, actor, reason):
        if not actor.strip() or not reason.strip() or len(actor) > 200 or len(reason) > 1000:
            raise ValueError("manual_actor_and_reason_required")
        recognized = Recognition.model_validate(data)
        with self.sessions.begin() as session:
            parent = session.get(ProcessingJob, job_id)
            if (
                parent is None
                or parent.version != VERSION
                or parent.status not in {"failed", "needs_review"}
            ):
                raise ValueError("recognition_not_fallback_ready")
            asset = parent.source["raw_payload"]["asset"]
            self.model.store.read(asset["sha256"])
            reasons = recognized.checked(asset["width"], asset["height"], self.model.store.limits)
            if reasons:
                raise ValueError("manual_recognition_still_blocked")
            result = {
                "recognition": recognized.model_dump(mode="json"),
                "blocking_reasons": [],
                "engine": "human",
                "schema": "poster-manual-v1",
            }
            audit = {
                "parent_job_id": str(parent.id),
                "parent_result_hash": digest(parent.result),
                "actor": actor.strip(),
                "reason": reason.strip(),
            }
            key = digest([result, audit])
            prior = session.scalar(select(ProcessingJob.id).where(ProcessingJob.key == key))
            if prior:
                return prior
            row = ProcessingJob(
                id=uuid4(),
                key=key,
                content_hash=parent.content_hash,
                model="human",
                version="poster-manual-v1",
                status="needs_review",
                source=parent.source,
                attempts=0,
                result=result,
                review=audit,
                created_at=datetime.now(UTC),
                updated_at=datetime.now(UTC),
            )
            session.add(row)
            return row.id
