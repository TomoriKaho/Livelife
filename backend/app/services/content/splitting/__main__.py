"""Explicit automatic Agent splitting; no human publication/approval step."""

import argparse
import asyncio
import json
from pathlib import Path
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError

from app.db.session import Database
from app.schemas.information import InformationInput
from app.services.content.processing.service import ProcessingError
from app.services.content.splitting.service import SplitProcessor


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    submit = commands.add_parser("submit")
    submit.add_argument("file", type=Path)
    for name in ("run", "retry", "show"):
        commands.add_parser(name).add_argument("job_id", type=UUID)
    commands.add_parser("list")
    correction = commands.add_parser("correct")
    correction.add_argument("job_id", type=UUID)
    correction.add_argument("file", type=Path)
    correction.add_argument("--reviewed-by", required=True)
    correction.add_argument("--reason", required=True)
    args = parser.parse_args()
    database = Database.from_environment()
    try:
        if not database.session_factory:
            parser.error("Set a migrated development DATABASE_URL")
        processor = SplitProcessor(database.session_factory)
        if args.command == "submit":
            if args.file.stat().st_size > 10_000_000:
                parser.error("input exceeds 10 MB")
            data = json.loads(args.file.read_text(encoding="utf-8-sig"))
            rows = data if isinstance(data, list) else [data]
            if not 1 <= len(rows) <= 100:
                parser.error("submit 1-100 articles")
            # Validate the whole file before creating tasks.
            sources = [InformationInput.model_validate(row) for row in rows]
            result = [{"job_id": str(processor.submit(source))} for source in sources]
        elif args.command == "correct":
            if args.file.stat().st_size > 1_000_000:
                parser.error("correction exceeds 1 MB")
            result = processor.correct(
                args.job_id,
                json.loads(args.file.read_text(encoding="utf-8-sig")),
                reviewed_by=args.reviewed_by,
                reason=args.reason,
            )
        elif args.command == "list":
            result = processor.list_jobs(version=processor.model.version)
        elif args.command == "show":
            result = processor.get(args.job_id)
        else:
            result = asyncio.run(
                processor.retry_failed(args.job_id)
                if args.command == "retry"
                else processor.process(args.job_id)
            )
        print(json.dumps(result, ensure_ascii=True, default=str, indent=2))
        if args.command in {"run", "retry"} and result["status"] != "published":
            raise SystemExit(1)
    except (ProcessingError, SQLAlchemyError, ValueError, OSError):
        parser.exit(
            1, "Split workflow could not finish; inspect task state/configuration and retry\n"
        )
    finally:
        database.close()


if __name__ == "__main__":
    main()
