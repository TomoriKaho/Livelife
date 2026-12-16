'''Seed the local dev database with synthetic dated activities for E2E chains.

Writes through the product's own ingestion entry point (InformationAggregator.ingest) so the
rows pass the same validation, location resolution and public query as real data. No raw INSERTs,
no real user data.

Usage (from the repository root):
  backend/.venv/Scripts/python.exe tests/e2e/support/seed-activities.py
  backend/.venv/Scripts/python.exe tests/e2e/support/seed-activities.py --cleanup
'''

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / 'backend'))

os.environ.setdefault('DATABASE_URL', 'postgresql+psycopg://postgres@127.0.0.1:10390/livelife')

from sqlalchemy import delete  # noqa: E402

from app.db.models import InformationRecord  # noqa: E402
from app.db.session import Database  # noqa: E402
from app.schemas.information import InformationInput  # noqa: E402
from app.services.content.aggregation import InformationAggregator  # noqa: E402
from app.services.content.calendar import calendar_page  # noqa: E402

PLATFORM = 'e2e_activity_seed'
MARKER = 'E2E-ACTIVITY'
OUT_DIR = Path(os.environ.get('E2E_OUT_DIR') or (Path(__file__).resolve().parents[1] / '.out')).resolve()
OUT_DIR.mkdir(parents=True, exist_ok=True)
OUT = OUT_DIR / 'seed-activities.json'
BEIJING = ZoneInfo('Asia/Shanghai')

# Dates relative to "today in Beijing" so the calendar window used by the E2E stays valid.
TODAY = datetime.now(BEIJING).date()


def build_records(now: datetime) -> list[InformationInput]:
    day1 = TODAY + timedelta(days=2)
    day2 = TODAY + timedelta(days=6)
    start1 = datetime(day1.year, day1.month, day1.day, 19, 0, tzinfo=BEIJING)
    end1 = datetime(day1.year, day1.month, day1.day, 20, 30, tzinfo=BEIJING)
    return [
        InformationInput(
            platform=PLATFORM,
            source_id='e2e-activity-01',
            source_url='https://example.invalid/e2e/activity/01',
            source_name='E2E 合成活动来源',
            title=f'{MARKER} 合成讲座：图书馆周末读书会',
            content=(
                f'{MARKER} 合成活动 01：本条仅用于本地端到端测试构造，不含任何真实活动或真实用户信息。'
            ),
            fetched_at=now,
            published_at=now - timedelta(days=1),
            activity_location='北京大学图书馆',
            activity_date=day1,
            activity_start_at=start1,
            activity_end_at=end1,
        ),
        InformationInput(
            platform=PLATFORM,
            source_id='e2e-activity-02',
            source_url=None,
            source_name=None,
            title=f'{MARKER} 合成活动：理科五号楼全天开放日',
            content=f'{MARKER} 合成活动 02：仅用于本地端到端测试构造。',
            fetched_at=now,
            published_at=now - timedelta(days=2),
            activity_location='理科五号楼',
            activity_date=day2,
            activity_all_day=True,
        ),
    ]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--cleanup', action='store_true')
    args = parser.parse_args()

    database = Database.from_environment()
    if not database.configured or database.session_factory is None:
        raise SystemExit('DATABASE_URL is not configured')

    with database.session_factory() as session:
        if args.cleanup:
            removed = session.execute(
                delete(InformationRecord).where(InformationRecord.platform == PLATFORM)
            ).rowcount
            session.commit()
            OUT.unlink(missing_ok=True)
            print(f'removed {removed} seeded activities for platform {PLATFORM}')
            return 0

        now = datetime.now(UTC)
        records = build_records(now)
        saved = InformationAggregator(session).ingest(records)

    ids = {item.source_id: str(item.id) for item in saved}
    with database.session_factory() as session:
        page = calendar_page(session, TODAY, TODAY + timedelta(days=14), platform=PLATFORM)
        print(f'seeded {len(records)} activities: {ids}')
        print(f'calendar window {TODAY}..{TODAY + timedelta(days=14)} returns {len(page.items)} items')

    OUT.write_text(
        json.dumps({'platform': PLATFORM, 'marker': MARKER, 'ids': ids}, ensure_ascii=False, indent=2),
        encoding='utf-8',
    )
    database.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
