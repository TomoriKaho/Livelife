"""Explicit worker for public-content Agent classification and account inbox updates."""

import argparse
import asyncio
import json
import os
from datetime import UTC, datetime

from sqlalchemy import select

from app.db.models import ContentClassification, User
from app.db.session import Database
from app.services.content.processing.service import ProcessingError
from app.services.notifications.service import sync_notices
from app.services.recommendations.classification import (
    VERSION,
    InterestModel,
    classify,
    fingerprint,
)
from app.services.recommendations.service import eligible_rows


async def run_once(sessions, *, limit=20, retry_failed=False, model=None):
    model = model or InterestModel()
    outcomes = {}
    used = 0
    with sessions() as session:
        # Model input contains public text only; no account/profile/location is attached.
        for item in eligible_rows(session, datetime.now(UTC), all_articles=True):
            current = session.get(ContentClassification, item.id)
            if (
                current
                and current.fingerprint == fingerprint(item)
                and current.result.get("version") == VERSION
            ):
                continue
            try:
                result = await classify(sessions, item, model, retry_failed=retry_failed)
            except ProcessingError as error:
                if str(error) != "processor_busy":
                    raise
                outcomes["processor_busy"] = 1
                break
            outcomes[result] = outcomes.get(result, 0) + 1
            used += result != "failed_cached"
            if used >= limit:
                break
    with sessions() as session:
        users = list(session.scalars(select(User.id)))
    for user_id in users:
        with sessions() as session:
            sync_notices(session, user_id)
    return {
        "classification": outcomes,
        "accounts_synced": len(users),
        "remote_push_available": False,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--retry-failed", action="store_true")
    args = parser.parse_args()
    if args.interval < 10 or not 1 <= args.limit <= 100:
        parser.error("interval >= 10; limit 1-100")
    database = Database.from_environment()
    if not database.session_factory:
        parser.error("Configure DATABASE_URL and migrate the development database first")

    async def run():
        while True:
            result = await run_once(
                database.session_factory, limit=args.limit, retry_failed=args.retry_failed
            )
            # Emitted only after classification and the whole inbox sync finish.
            print(
                json.dumps(
                    {
                        **result,
                        "event": "recommendations_cycle_completed",
                        "completed_at": datetime.now(UTC).isoformat(),
                        "sha": os.environ.get("LIVELIFE_BACKEND_SHA"),
                        "pid": os.getpid(),
                    }
                ),
                flush=True,
            )
            if args.once:
                return
            await asyncio.sleep(args.interval)

    try:
        asyncio.run(run())
    finally:
        database.close()


if __name__ == "__main__":
    main()
