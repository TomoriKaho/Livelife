"""Database-serialized admission; no passwords, tokens or raw addresses are stored."""

import hashlib
import math
from datetime import timedelta
from functools import wraps
from ipaddress import ip_address

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError

from app.db.models.auth_attempt import AuthAttemptBucket
from app.services.accounts.auth import utcnow

WINDOW = timedelta(minutes=15)
MINUTE = timedelta(minutes=1)


def storage_guard(work):
    @wraps(work)
    def guarded(session, *args):
        try:
            return work(session, *args)
        except SQLAlchemyError as exc:
            session.rollback()
            raise HTTPException(503, "Authentication protection is unavailable") from exc

    return guarded


def now(session):
    # A shared database clock avoids different API hosts advancing each other's windows.
    if session.get_bind().dialect.name == "postgresql":
        return session.scalar(select(func.clock_timestamp()))
    return utcnow()


def source(request):
    # ProxyHeadersMiddleware resolves only configured trusted proxies. Never parse headers here.
    host = request.client.host if request and request.client else "unknown"
    try:
        address = ip_address(host)
        return str(getattr(address, "ipv4_mapped", None) or address)
    except ValueError:
        return "unknown"


def key(scope, identity):
    return hashlib.sha256(f"auth:{scope}:{identity}".encode()).hexdigest()


def reject(seconds):
    raise HTTPException(
        429,
        "Too many authentication attempts; try again later",
        headers={"Retry-After": str(max(1, math.ceil(seconds))), "Cache-Control": "no-store"},
    )


def lock_bucket(session, scope, identity):
    """Retain the row lock until the caller commits/rolls back its authentication outcome."""
    target = key(scope, identity)
    try:
        current = now(session)
        insert = pg_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
        session.execute(
            insert(AuthAttemptBucket)
            .values(
                key=target,
                window_start=current,
                attempts=0,
                short_start=current,
                short_attempts=0,
                updated_at=current,
            )
            .on_conflict_do_nothing(index_elements=["key"])
        )
        row = session.scalar(
            select(AuthAttemptBucket)
            .where(AuthAttemptBucket.key == target)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if row is None:
            session.rollback()
            raise HTTPException(503, "Authentication protection is unavailable")
        return row
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(503, "Authentication protection is unavailable") from exc


@storage_guard
def admit_source(session, operation, address):
    try:
        # Bounded cleanup in its own transaction, before acquiring any admission locks.
        old = list(
            session.scalars(
                select(AuthAttemptBucket.key)
                .where(AuthAttemptBucket.updated_at < now(session) - timedelta(days=1))
                .order_by(AuthAttemptBucket.key)
                .limit(500)
                .with_for_update(skip_locked=True)
            )
        )
        if old:
            session.execute(delete(AuthAttemptBucket).where(AuthAttemptBucket.key.in_(old)))
        session.commit()
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(503, "Authentication protection is unavailable") from exc
    row = lock_bucket(session, f"{operation}:source", address)
    current = now(session)  # Time after acquiring the lock, not before waiting.
    if current >= row.window_start + WINDOW:
        row.window_start, row.attempts = current, 0
    if current >= row.short_start + MINUTE:
        row.short_start, row.short_attempts = current, 0
    waits = []
    if row.attempts >= 120:
        waits.append((row.window_start + WINDOW - current).total_seconds())
    if row.short_attempts >= 30:
        waits.append((row.short_start + MINUTE - current).total_seconds())
    if waits:
        session.rollback()
        reject(max(waits))
    row.attempts += 1
    row.short_attempts += 1
    row.updated_at = current
    try:
        session.commit()  # Count admitted source work even if password verification later crashes.
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(503, "Authentication protection is unavailable") from exc


@storage_guard
def admit_account(session, operation, identity):
    row = lock_bucket(session, f"{operation}:account", identity)
    current = now(session)
    if current >= row.window_start + WINDOW:
        row.window_start, row.attempts, row.blocked_until = current, 0, None
    if row.blocked_until and current < row.blocked_until:
        wait = (row.blocked_until - current).total_seconds()
        session.rollback()
        reject(wait)
    return row


@storage_guard
def failed(session, row):
    current = now(session)
    row.attempts += 1
    row.updated_at = current
    if row.attempts >= 5:
        # Saturate before exponentiation. Blocked requests never extend this time.
        seconds = min(900, 30 * 2 ** min(5, row.attempts - 5))
        row.blocked_until = min(current + timedelta(seconds=seconds), row.window_start + WINDOW)
    try:
        session.commit()
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(503, "Authentication protection is unavailable") from exc


@storage_guard
def succeeded(session, row):
    current = now(session)
    row.attempts, row.blocked_until, row.window_start, row.updated_at = 0, None, current, current
