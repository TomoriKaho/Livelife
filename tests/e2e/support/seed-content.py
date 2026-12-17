'''Seed the local dev database with synthetic public content for the E2E content chain.

Writes through the product's own ingestion entry point so the rows pass the same
validation, projection and location resolution as real adapters. No raw INSERTs,
no real user data, and no writes to any shared account.

Usage (from the repository root):
  backend/.venv/Scripts/python.exe tests/e2e/support/seed-content.py
  backend/.venv/Scripts/python.exe tests/e2e/support/seed-content.py --cleanup
'''

from __future__ import annotations

import argparse
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / 'backend'))

os.environ.setdefault(
    'DATABASE_URL', 'postgresql+psycopg://postgres@127.0.0.1:1119/livelife'
)

from sqlalchemy import delete  # noqa: E402

from app.db.models import InformationRecord  # noqa: E402
from app.db.session import Database  # noqa: E402
from app.schemas.content_feed import ContentQuery  # noqa: E402
from app.schemas.information import InformationInput  # noqa: E402
from app.services.content.aggregation import InformationAggregator  # noqa: E402
from app.services.content.feed import list_articles  # noqa: E402

PLATFORM = 'e2e_seed'
MARKER = 'E2E-SEED'
TOTAL = 24


def build_records(now: datetime) -> list[InformationInput]:
    '''Indexes 3/5/7/9 drop one display field each; index 24 is the newest.'''
    records: list[InformationInput] = []
    for index in range(1, TOTAL + 1):
        records.append(
            InformationInput(
                platform=PLATFORM,
                source_id=f'e2e-seed-{index:02d}',
                source_url=None if index == 7 else f'https://example.invalid/e2e/{index:02d}',
                source_name=None if index == 5 else f'E2E 合成来源 {index:02d}',
                title=None if index == 3 else f'E2E 样本文章 {index:02d}',
                content=(
                    f'{MARKER} 合成正文 {index:02d}：本条内容仅为本地端到端测试构造，'
                    '不含任何真实用户信息，也不指向真实活动或真实人物。'
                ),
                fetched_at=now - timedelta(minutes=TOTAL - index),
                published_at=None if index == 9 else now - timedelta(days=index),
                raw_payload={'origin': 'e2e-seed', 'index': index},
            )
        )
    return records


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
            print(f'removed {removed} seeded records for platform {PLATFORM}')
            return 0

        now = datetime.now(UTC)
        records = build_records(now)
        InformationAggregator(session).ingest(records)

    with database.session_factory() as session:
        page = list_articles(session, ContentQuery(keyword=MARKER, limit=50, offset=0))
        first = page.items[0] if page.items else None
        print(f'seeded {len(records)} records, keyword {MARKER} returns {len(page.items)}')
        print(f'next_offset={page.next_offset}')
        if first is not None:
            print(f'first item title={first.title!r} source={first.source_name!r}')
        if len(page.items) != TOTAL:
            raise SystemExit(f'expected {TOTAL} readable records, got {len(page.items)}')
    database.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
