"""Bounded real-model acceptance against fixed synthetic articles and isolated storage."""

import argparse
import asyncio
import hashlib
import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from app.db.models import ActivityRecord, MapPlaceRecord, ProcessingAttempt
from app.schemas.information import InformationInput
from app.services.content.activities import activity_detail
from app.services.content.splitting.contract import VERSION
from app.services.content.splitting.model import SplitModel
from app.services.content.splitting.service import SplitProcessor

DATASET = Path(__file__).with_name("splitting.json")
BACKEND = DATASET.parents[1]


def instant(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC) if value else None


def assess(session, case, outcome, identities):
    errors = []
    if case.get("blocked"):
        if (
            outcome["status"] != "needs_review"
            or (outcome["result"] or {}).get("blocked") != "agent_uncertain"
        ):
            errors.append("expected_agent_uncertain")
        return errors, []
    if outcome["status"] != "published":
        return ["not_published"], []
    ids = outcome["review"]["activity_ids"]
    if len(ids) != len(case["expected"]):
        errors.append("activity_count")
    details = [activity_detail(session, UUID(identity)) for identity in ids]
    used = set()
    for expected in case["expected"]:
        matches = [
            item
            for item in details
            if item
            and expected["anchor"] in (item.information.title or "")
            and item.information.activity_start_at == instant(expected.get("start"))
        ]
        if len(matches) != 1:
            errors.append("event_match:" + expected["anchor"])
            continue
        detail = matches[0]
        info = detail.information
        if info.id in used:
            errors.append("duplicate_event_match")
        used.add(info.id)
        for field, actual in (
            ("date", info.activity_date.isoformat() if info.activity_date else None),
            ("attendance", detail.attendance),
        ):
            if actual != expected.get(field):
                errors.append(field + ":" + expected["anchor"])
        location = expected.get("location")
        if location is not None:
            if (
                location not in (info.activity_location or "")
                or info.place is None
                or info.place.name != location
            ):
                errors.append("location:" + expected["anchor"])
        elif info.place is not None or (info.activity_location and detail.attendance != "online"):
            errors.append("unexpected_physical_location:" + expected["anchor"])
        for field, actual in (
            ("start", info.activity_start_at),
            ("end", info.activity_end_at),
            ("deadline", info.registration_deadline_at),
        ):
            if field in expected and actual != instant(expected[field]):
                errors.append(field + ":" + expected["anchor"])
        if expected.get("registration_contains") and expected["registration_contains"] not in (
            detail.registration_text or ""
        ):
            errors.append("registration:" + expected["anchor"])
        if expected.get("same_as") and str(info.id) != identities.get(expected["same_as"]):
            errors.append("identity_changed:" + expected["anchor"])
        identities[case["id"] + ":" + expected["anchor"]] = str(info.id)
        if not detail.sources or not detail.sources[0].get("evidence"):
            errors.append("missing_source_evidence")
    if case.get("same_group") and len({item.group_id for item in details if item}) != 1:
        errors.append("sessions_not_grouped")
    for key in case.get("removed", []):
        identity = identities.get(key)
        row = session.get(ActivityRecord, UUID(identity)) if identity else None
        if row is None or row.available:
            errors.append("removed_activity_not_retired:" + key)
    return errors, [item.model_dump(mode="json") for item in details if item]


async def evaluate(args):
    data = args.dataset.read_bytes()
    dataset = json.loads(data)
    known_ids = {case["id"] for case in dataset["cases"][: args.max_cases]}
    if args.case and not set(args.case) <= known_ids:
        raise ValueError("Selected case is outside the requested dataset range")
    requested_count = len(set(args.case)) if args.case else len(known_ids)
    limits = SplitModel().limits
    if args.reserved_token_budget:
        limits = replace(limits, daily_tokens=args.reserved_token_budget)
    if args.output_tokens:
        limits = replace(limits, output_tokens=args.output_tokens)
    model = SplitModel(limits=limits)
    if not model.configured:
        raise RuntimeError("Configure AGENT_LLM_* before real-model acceptance")
    directory = BACKEND / ".local" / "splitting-evaluation" / uuid4().hex
    directory.mkdir(parents=True)
    engine = create_engine(f"sqlite+pysqlite:///{(directory / 'acceptance.db').as_posix()}")
    sessions = sessionmaker(engine, expire_on_commit=False)
    config = Config(str(BACKEND / "alembic.ini"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    with sessions.begin() as session:
        session.add_all(
            [
                MapPlaceRecord(
                    id="acceptance:a", name="测试报告厅A", longitude=116.30, latitude=39.99
                ),
                MapPlaceRecord(
                    id="acceptance:b", name="测试报告厅B", longitude=116.31, latitude=39.99
                ),
            ]
        )
    report = {
        "dataset_sha256": hashlib.sha256(data).hexdigest(),
        "processor_version": VERSION,
        "model": model.name,
        "real_model": True,
        "started_at": datetime.now(UTC).isoformat(),
        "reserved_token_budget": limits.daily_tokens,
        "output_token_limit": limits.output_tokens,
        "database": str(directory / "acceptance.db"),
        "cases": [],
        "dataset_case_count": len(dataset["cases"]),
        "requested_case_count": requested_count,
        "complete": False,
        "all_passed": False,
    }
    identities, definitions = {}, {}
    try:
        for index, entry in enumerate(dataset["cases"][: args.max_cases]):
            case = {**definitions[entry["reuse"]], **entry} if entry.get("reuse") else dict(entry)
            if case.get("reuse"):
                case["expected"] = [
                    {**expected, "same_as": entry["reuse"] + ":" + expected["anchor"]}
                    for expected in case["expected"]
                ]
            definitions[case["id"]] = case
            if args.case and case["id"] not in args.case:
                continue
            source = InformationInput(
                platform="synthetic_acceptance",
                source_id=case["source_id"],
                title=case["title"],
                content=case["content"],
                fetched_at=datetime(2026, 11, 27, tzinfo=UTC) + timedelta(hours=index),
                published_at="2026-11-25T08:00:00+08:00",
                source_url="https://example.org/articles/" + case["source_id"],
            )
            active_model = SplitModel(limits=limits)
            active_model.version = VERSION + case.get("version_suffix", "")
            processor = SplitProcessor(sessions, active_model)
            # Honor the existing rolling request window; no quota bypass/reset per case.
            while True:
                with sessions() as session:
                    recent = session.scalars(
                        select(ProcessingAttempt.started_at)
                        .where(
                            ProcessingAttempt.started_at
                            >= datetime.now(UTC) - timedelta(seconds=60)
                        )
                        .order_by(ProcessingAttempt.started_at)
                    ).all()
                if len(recent) < limits.requests_per_minute:
                    break
                wait = max(
                    0.1, (recent[0] + timedelta(seconds=60.1) - datetime.now(UTC)).total_seconds()
                )
                await asyncio.sleep(min(wait, 5))
            job = processor.submit(source)
            outcome = await processor.process(job)
            with sessions() as session:
                errors, details = assess(session, case, outcome, identities)
            row = {
                "id": case["id"],
                "job_id": str(job),
                "status": outcome["status"],
                "error": outcome["error"],
                "blocked": (outcome["result"] or {}).get("blocked"),
                "validation_error": (outcome["result"] or {}).get("validation_error"),
                "passed": not errors,
                "checks_failed": errors,
                "activities": details,
                "attempt_log": processor.get(job)["attempt_log"],
            }
            report["cases"].append(row)
            report["complete"] = len(report["cases"]) == requested_count
            report["all_passed"] = report["complete"] and all(
                case["passed"] for case in report["cases"]
            )
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
            )
            print(
                json.dumps(
                    {
                        "case": row["id"],
                        "passed": row["passed"],
                        "status": row["status"],
                        "errors": errors,
                        "validation_error": row["validation_error"],
                    }
                ),
                flush=True,
            )
    finally:
        engine.dispose()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--max-cases", type=int, default=8, choices=range(1, 9))
    parser.add_argument("--reserved-token-budget", type=int)
    parser.add_argument("--output-tokens", type=int)
    parser.add_argument("--case", action="append", help="Run selected independent cases only")
    args = parser.parse_args()
    if args.reserved_token_budget is not None and args.reserved_token_budget < 1:
        parser.error("budget must be positive")
    if args.output_tokens is not None and args.output_tokens < 1:
        parser.error("output token limit must be positive")
    report = asyncio.run(evaluate(args))
    raise SystemExit(0 if report["all_passed"] else 1)


if __name__ == "__main__":
    main()
