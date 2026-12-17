'''Create a local synthetic account that has never finished onboarding.

The shared blank-login identity (builtin-test@livelife.invalid) is reset to
onboarding_completed=true by migration 0015, so the "first login stops on the
interests step" branch needs its own account. This script creates one, never
writes preferences for it, and proves the branch precondition by reading the
preferences API contract back through read_preferences.

Usage (from the repository root):
  backend/.venv/Scripts/python.exe tests/e2e/support/create-onboarding-user.py
  backend/.venv/Scripts/python.exe tests/e2e/support/create-onboarding-user.py --cleanup
'''

from __future__ import annotations

import argparse
import json
import os
import secrets
import sys
from pathlib import Path
from uuid import uuid4

REPO_ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO_ROOT / 'backend'))

os.environ.setdefault(
    'DATABASE_URL', 'postgresql+psycopg://postgres@127.0.0.1:1119/livelife'
)

from sqlalchemy import delete, select  # noqa: E402

from app.db.models import User, UserPreference, UserSession  # noqa: E402
from app.db.session import Database  # noqa: E402
from app.services.accounts.auth import password_hash, utcnow  # noqa: E402
from app.services.preferences.service import read_preferences  # noqa: E402

# POST /auth/login runs normalize_email, which accepts only pku.edu.cn and
# stu.pku.edu.cn, so the address has to look like a campus address. It still
# exists only in the local dev database and never receives mail.
EMAIL = 'e2e-onboarding@stu.pku.edu.cn'
# The first attempt used @livelife.invalid and the real login endpoint rejected
# it with 422 (script-own issue SE-04); clean it up instead of leaving a row that
# can never authenticate behind.
LEGACY_EMAILS = ('e2e-onboarding@livelife.invalid',)
OUT_DIR = Path(os.environ.get('E2E_OUT_DIR') or (Path(__file__).resolve().parents[1] / '.out')).resolve()
OUT_DIR.mkdir(parents=True, exist_ok=True)
CREDENTIALS = OUT_DIR / 'onboarding-credentials.json'


def remove_account(session, email: str) -> bool:
    user = session.scalar(select(User).where(User.email == email))
    if user is None:
        return False
    session.execute(delete(UserSession).where(UserSession.user_id == user.id))
    session.execute(delete(UserPreference).where(UserPreference.user_id == user.id))
    session.delete(user)
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--cleanup', action='store_true')
    args = parser.parse_args()

    database = Database.from_environment()
    if not database.configured or database.session_factory is None:
        raise SystemExit('DATABASE_URL is not configured')

    with database.session_factory() as session:
        user = session.scalar(select(User).where(User.email == EMAIL))

        if args.cleanup:
            removed = remove_account(session, EMAIL)
            for legacy in LEGACY_EMAILS:
                removed = remove_account(session, legacy) or removed
            session.commit()
            if not removed:
                print(f'no account for {EMAIL}')
                return 0
            CREDENTIALS.unlink(missing_ok=True)
            print(f'removed account {EMAIL}')
            return 0

        for legacy in LEGACY_EMAILS:
            if remove_account(session, legacy):
                print(f'removed legacy account {legacy}')

        password = os.environ.get('E2E_ONBOARDING_PASSWORD', '').strip() or secrets.token_urlsafe(12)
        if len(password) < 10:
            raise SystemExit('E2E_ONBOARDING_PASSWORD must be at least 10 characters')

        if user is None:
            user = User(
                id=uuid4(),
                email=EMAIL,
                password_hash=password_hash(password),
                created_at=utcnow(),
            )
            session.add(user)
        else:
            user.password_hash = password_hash(password)
            # Keep the branch reachable on reruns without touching any other account.
            session.execute(delete(UserPreference).where(UserPreference.user_id == user.id))
            session.execute(delete(UserSession).where(UserSession.user_id == user.id))
        session.commit()

        user_id = user.id
        prefs = read_preferences(session, user_id)
        if prefs.onboarding_completed:
            raise SystemExit('precondition failed: a fresh account already reports onboarding_completed=true')

    CREDENTIALS.write_text(
        json.dumps({'email': EMAIL, 'password': password}, ensure_ascii=False),
        encoding='utf-8',
    )
    print(f'account {EMAIL} id={user_id}')
    print('onboarding_completed=false confirmed for a row-less preference')
    print(f'password length {len(password)} stored in {CREDENTIALS.name} (untracked)')
    database.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
