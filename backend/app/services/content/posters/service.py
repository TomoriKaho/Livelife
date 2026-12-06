"""No background crawling: a maintainer explicitly imports and runs bounded manifests."""

from uuid import UUID

from app.db.models import PosterSource, ProcessingJob
from app.services.content.posters.contracts import Manifest, Packet
from app.services.content.posters.recognition import RecognitionModel, RecognitionProcessor
from app.services.content.posters.semantic import PosterModel, PosterSplitProcessor, compose


class PosterService:
    def __init__(self, store, *, recognition_model=None, semantic_model=None):
        self.store = store
        self.ocr = RecognitionProcessor(
            store.sessions, recognition_model or RecognitionModel(store)
        )
        self.semantic = PosterSplitProcessor(store.sessions, semantic_model or PosterModel(store))

    async def submit(self, packet, *, refresh=False):
        packet = Packet.model_validate(packet)
        assets = [
            await self.store.acquire(image, packet.article, refresh=refresh)
            for image in packet.images
        ]
        # All files are validated before any model task is created. Imports are audit records,
        # not public content; a later failed image cannot cause partial publication.
        if len({asset["sha256"] for asset in assets}) != len(assets):
            raise ValueError("duplicate_image_in_packet")
        return {
            "schema": "poster-manifest-v1",
            "observations": [a["observation"] for a in assets],
            "recognition_jobs": [str(self.ocr.submit_asset(a)) for a in assets],
        }

    async def run(self, manifest, *, retry=False):
        validated = Manifest.model_validate(manifest)
        observations = validated.observations
        jobs = [str(identity) for identity in validated.recognition_jobs]
        # Validate every task before spending any OCR or semantic budget.
        with self.store.sessions() as session:
            parent = None
            seen = set()
            for key, identity in zip(observations, jobs):
                job = session.get(ProcessingJob, UUID(identity))
                observation = session.get(PosterSource, key)
                if not job or job.version not in {"poster-recognition-v1", "poster-manual-v1"}:
                    raise ValueError("invalid_recognition_job")
                if observation is None or observation.asset_sha256 != job.source["source_id"]:
                    raise ValueError("recognition_source_mismatch")
                stable = {k: v for k, v in observation.source.items() if k != "fetched_at"}
                if (parent is not None and parent != stable) or observation.asset_sha256 in seen:
                    raise ValueError("mixed_or_duplicate_poster_manifest")
                parent = stable
                seen.add(observation.asset_sha256)
                self.store.read(observation.asset_sha256)
        results = []
        for identity in jobs:
            identity = UUID(identity)
            result = self.ocr.get(identity)
            if result["version"] != "poster-manual-v1":
                if retry and (
                    result["status"] == "failed" or (result["result"] or {}).get("blocking_reasons")
                ):
                    result = await self.ocr.retry_failed(identity)
                else:
                    result = await self.ocr.process(identity)
            results.append(result)
        if any(
            row["status"] != "needs_review"
            or not row["result"]
            or row["result"].get("blocking_reasons")
            for row in results
        ):
            return {"stage": "recognition", "status": "blocked", "recognitions": results}
        source = compose(self.store, observations, jobs)
        identity = self.semantic.submit(source)
        previous = self.semantic.get(identity)
        if retry and previous["status"] in {"failed", "needs_review"}:
            result = await self.semantic.retry_failed(identity)
        else:
            result = await self.semantic.process(identity)
        return {
            "stage": "semantic",
            "status": result["status"],
            "job": result,
            "recognition_jobs": jobs,
        }
