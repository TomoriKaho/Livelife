"""Permitted poster CLI. Originals stay private; QR payloads are never visited."""

import argparse
import asyncio
import json
import os
import re
from pathlib import Path
from uuid import UUID

from pydantic import ValidationError
from sqlalchemy.exc import SQLAlchemyError

from app.db.session import Database
from app.services.content.posters.contracts import media_root
from app.services.content.posters.recognition import child
from app.services.content.posters.service import PosterService
from app.services.content.posters.storage import ImageStore
from app.services.content.processing.model import ModelFailure
from app.services.content.processing.service import ProcessingError
from app.services.ingestion.poster_images import ImageError


def read_json(path):
    if path.stat().st_size > 1_000_000:
        raise ValueError("input_file_too_large")
    return json.loads(path.read_text(encoding="utf-8-sig"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("prepare")
    submit = commands.add_parser("submit")
    submit.add_argument("file", type=Path)
    submit.add_argument("--refresh", action="store_true")
    submit.add_argument(
        "--output", type=Path, help="write UTF-8 manifest without shell redirection"
    )
    run = commands.add_parser("run")
    run.add_argument("manifest", type=Path)
    run.add_argument("--retry", action="store_true")
    commands.add_parser("show").add_argument("job_id", type=UUID)
    export = commands.add_parser("export-fallback")
    export.add_argument("job_id", type=UUID)
    export.add_argument("--output", type=Path, required=True)
    commands.add_parser("list")
    fallback = commands.add_parser("fallback")
    fallback.add_argument("job_id", type=UUID)
    fallback.add_argument(
        "file", type=Path, help="corrected Recognition JSON from show.result.recognition"
    )
    fallback.add_argument("--actor", required=True)
    fallback.add_argument("--reason", required=True)
    delete = commands.add_parser("delete-original")
    delete.add_argument("sha256")
    delete.add_argument("--reason", required=True)
    args = parser.parse_args()
    db = Database.from_environment()  # Loads the shared server-side .env.
    try:
        if args.command == "prepare":
            result = asyncio.run(child("prepare", media_root(), timeout=600))
        else:
            if db.session_factory is None:
                raise ValueError("set_DATABASE_URL_and_migrate_first")
            store = ImageStore(
                db.session_factory,
                hosts={
                    h.strip().lower()
                    for h in os.getenv("POSTER_ALLOWED_HOSTS", "").split(",")
                    if h.strip()
                },
            )
            if args.command == "delete-original":
                store.delete(args.sha256, reason=args.reason)
                print(json.dumps({"deleted_original": args.sha256}))
                return 0
            service = PosterService(store)
            if args.command == "submit":
                result = asyncio.run(service.submit(read_json(args.file), refresh=args.refresh))
            elif args.command == "run":
                result = asyncio.run(service.run(read_json(args.manifest), retry=args.retry))
            elif args.command == "show":
                result = service.ocr.get(args.job_id)
                if result["version"] == service.semantic.model.version:
                    result = service.semantic.get(args.job_id)
            elif args.command == "list":
                result = {
                    "recognitions": service.ocr.list_jobs(version="poster-recognition-v1"),
                    "semantics": service.semantic.list_jobs(version="poster-activities-v1"),
                }
            elif args.command == "export-fallback":
                job = service.ocr.get(args.job_id)
                if job["version"] != "poster-recognition-v1" or job["status"] not in {
                    "failed",
                    "needs_review",
                }:
                    raise ProcessingError("recognition_not_fallback_ready")
                result = (job["result"] or {}).get("recognition") or {
                    "lines": [],
                    "qr_codes": [],
                    "elapsed_seconds": 0,
                }
            elif args.command == "fallback":
                result = {
                    "recognition_job": service.ocr.fallback(
                        args.job_id, read_json(args.file), actor=args.actor, reason=args.reason
                    )
                }
        output = getattr(args, "output", None)
        if output:
            output.write_text(
                json.dumps(result, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
            )
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        if args.command == "run" and result["status"] != "published":
            return 1
        return 0
    except (
        ValueError,
        OSError,
        ProcessingError,
        SQLAlchemyError,
        ModelFailure,
        TimeoutError,
    ) as error:
        # Never echo arbitrary JSON, model output, URL query strings or private local paths.
        code = str(error) if isinstance(error, (ImageError, ProcessingError, ModelFailure)) else ""
        if isinstance(error, ValidationError):
            code = "invalid_poster_input"
        print(
            json.dumps(
                {
                    "error": code
                    if re.fullmatch(r"[a-z_]{1,100}", code)
                    else "poster_command_failed",
                    "action": "check_input_config_or_show_job",
                }
            )
        )
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
