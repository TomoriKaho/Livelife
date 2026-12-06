"""Opt-in public benchmark in a NEW isolated SQLite DB; never uses DATABASE_URL.

Reference lines are manually transcribed layout facts, NOT OCR output. --with-agent
tests that separate semantic stage after explicit audited reference correction.
"""

import argparse
import asyncio
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import select

from app.db.models import PosterSource, ProcessingAttempt
from app.db.session import Database
from app.services.content.posters.contracts import media_root
from app.services.content.posters.service import PosterService
from app.services.content.posters.storage import ImageStore

BACKEND = Path(__file__).resolve().parents[4]


def folded(value):
    return re.sub(r"[^\w]", "", unicodedata.normalize("NFKC", value)).casefold()


async def evaluate(samples, output, *, with_agent=False):
    output = output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    database_file = output.parent / ("poster-evaluation-" + uuid4().hex + ".sqlite")
    db = Database("sqlite:///" + database_file.as_posix())
    with db.engine.begin() as connection:
        config = Config(str(BACKEND / "alembic.ini"))
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    service = PosterService(
        ImageStore(
            db.session_factory, root=media_root(), hosts={"hall.pku.edu.cn", "lib.pku.edu.cn"}
        )
    )
    report = {"schema": "poster-benchmark-v1", "with_agent": with_agent, "samples": []}
    try:
        for sample in samples:
            manifest = await service.submit(
                {
                    "article": {
                        "platform": "poster_evaluation",
                        "source_id": sample["id"],
                        "source_url": sample["article_url"],
                        "title": sample["title"],
                        "source_name": sample["publisher"],
                        "content": "",
                    },
                    "images": [
                        {
                            "url": sample["image_url"],
                            "authorization": (
                                "Public campus poster approved for local benchmark; "
                                "no redistribution"
                            ),
                        }
                    ],
                }
            )
            with db.session_factory() as session:
                observation = session.get(PosterSource, manifest["observations"][0])
                if observation.asset_sha256 != sample["sha256"]:
                    raise ValueError("benchmark_image_changed_review_reference_first")
            original_id = UUID(manifest["recognition_jobs"][0])
            result = await service.ocr.process(original_id)
            if result["status"] != "needs_review" or not result["result"]:
                raise ValueError("benchmark_recognition_failed_inspect_job")
            ocr = result["result"]["recognition"]
            text = "\n".join(line["text"] for line in ocr["lines"])
            checks = {gold: folded(gold) in folded(text) for gold in sample["ocr_checks"]}
            qr_payloads = [q["payload"] for q in ocr["qr_codes"] if q["payload"]]
            row = {
                "id": sample["id"],
                "sha256": sample["sha256"],
                "recognition_job": str(original_id),
                "engine": result["result"]["engine_identity"],
                "ocr_checks": checks,
                "ocr_lines": len(ocr["lines"]),
                "ocr_elapsed_seconds": ocr["elapsed_seconds"],
                "ocr_blocking_reasons": result["result"]["blocking_reasons"],
                "qr_decoded": len(qr_payloads),
                "qr_visited": False,
                "qr_matches_published_url": any(
                    value.rstrip("#") == sample.get("qr_url_from_article", "").rstrip("#")
                    for value in qr_payloads
                )
                if sample.get("qr_url_from_article")
                else None,
            }
            if with_agent:
                corrected = {
                    "lines": [{**line, "confidence": 1} for line in sample["reference_lines"]],
                    "qr_codes": ocr["qr_codes"],
                    "elapsed_seconds": 0,
                }
                manual_id = service.ocr.fallback(
                    original_id,
                    corrected,
                    actor="fixed-reference-evaluation",
                    reason=(
                        "Manually verified reference transcription/coordinates from fixed "
                        "public original; isolated benchmark only"
                    ),
                )
                manifest["recognition_jobs"][0] = str(manual_id)
                outcome = await service.run(manifest)
                row["semantic_status"] = outcome["status"]
                row["candidate_count"] = len(
                    (outcome.get("job", {}).get("result") or {}).get("events", [])
                )
                row["semantic_job"] = str(outcome.get("job", {}).get("id"))
                candidates = (outcome.get("job", {}).get("result") or {}).get("events", [])
                row["semantic_checks"] = []
                for candidate in candidates:
                    proposed = candidate["proposed"]

                    def clock(key):
                        from zoneinfo import ZoneInfo

                        value = proposed[key]
                        return (
                            datetime.fromisoformat(value)
                            .astimezone(ZoneInfo("Asia/Shanghai"))
                            .strftime("%H:%M")
                            if value
                            else None
                        )

                    row["semantic_checks"].append(
                        {
                            "date": proposed["activity_date"] == sample["date"],
                            "title": folded(sample["title"]) == folded(proposed["title"] or ""),
                            "start": clock("activity_start_at") == sample["start"],
                            "end": clock("activity_end_at") == sample["end"],
                            "location": folded(proposed["activity_location"] or "")
                            == folded(sample["location"]),
                            "image_evidence": any(
                                origin.get("kind") == "image"
                                for proof in candidate.get("media_evidence", {}).values()
                                for origin in proof.get("origins", [])
                            ),
                        }
                    )
                with db.session_factory() as session:
                    row["model_attempts"] = [
                        {"reserved_tokens": a.reserved_tokens, "usage": a.usage, "error": a.error}
                        for a in session.scalars(
                            select(ProcessingAttempt).where(
                                ProcessingAttempt.job_id == outcome.get("job", {}).get("id")
                            )
                        )
                    ]
            report["samples"].append(row)
            output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--with-agent",
        action="store_true",
        help="two real LLM calls using verified reference transcriptions",
    )
    args = parser.parse_args()
    samples = json.loads((BACKEND / "evaluation/posters.json").read_text(encoding="utf-8"))[
        "samples"
    ]
    report = asyncio.run(evaluate(samples, args.output, with_agent=args.with_agent))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.with_agent and any(
        row.get("semantic_status") != "published"
        or row.get("candidate_count") != 1
        or not row.get("semantic_checks")
        or not all(all(check.values()) for check in row["semantic_checks"])
        for row in report["samples"]
    ):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
