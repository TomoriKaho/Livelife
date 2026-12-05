"""Calendar windows compare dates as dates; clock intervals remain half-open."""

from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, or_, select

from app.db.models import InformationRecord as I
from app.schemas.activity import ActivityPage
from app.services.content.activities import activity_detail

ZONE = ZoneInfo("Asia/Shanghai")


def date_window_clause(start: date, end: date):
    return or_(
        and_(
            I.activity_start_at.is_not(None),
            I.activity_start_at < datetime.combine(end, time.min, ZONE).astimezone(UTC),
            or_(
                I.activity_end_at > datetime.combine(start, time.min, ZONE).astimezone(UTC),
                and_(
                    I.activity_end_at.is_(None),
                    or_(
                        I.activity_end_date >= start,
                        and_(
                            I.activity_end_date.is_(None),
                            I.activity_start_at
                            >= datetime.combine(start, time.min, ZONE).astimezone(UTC),
                        ),
                    ),
                ),
            ),
        ),
        and_(
            I.activity_start_at.is_(None),
            I.activity_date < end,
            or_(
                I.activity_end_at > datetime.combine(start, time.min, ZONE).astimezone(UTC),
                and_(
                    I.activity_end_at.is_(None),
                    func.coalesce(I.activity_end_date, I.activity_date) >= start,
                ),
            ),
        ),
    )


def calendar_page(
    session, start: date, end: date, *, undated=False, platform=None, limit=100, offset=0
):
    dated = date_window_clause(start, end)
    pending = or_(
        I.activity_status == "postponed",
        and_(I.activity_date.is_(None), I.activity_start_at.is_(None)),
    )
    statement = select(I.id).where(
        I.available.is_(True),
        I.platform != "demo",
        I.record_kind != "article",
        or_(
            I.record_kind == "activity",
            I.activity_date.is_not(None),
            I.activity_start_at.is_not(None),
        ),
        pending if undated else and_(I.activity_status != "postponed", dated),
    )
    if platform:
        statement = statement.where(I.platform == platform)
    ids = session.scalars(
        statement.order_by(I.activity_date, I.activity_start_at, I.id)
        .offset(offset)
        .limit(limit + 1)
    ).all()
    return ActivityPage(
        items=[
            detail for identity in ids[:limit] if (detail := activity_detail(session, identity))
        ],
        next_offset=offset + limit if len(ids) > limit else None,
    )
