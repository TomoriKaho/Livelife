"""Durable inbox and current, revocable local alarm plans; no remote delivery."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.db.models import ActivityFavorite, ActivityRecord, InformationRecord, User, UserNotice
from app.services.preferences.service import read_preferences
from app.services.recommendations.service import recommend

BJT = ZoneInfo("Asia/Shanghai")


def quiet_delivery(at, quiet):
    if not quiet:
        return at
    local = at.astimezone(BJT)
    if local.hour >= 22:
        local = (local + timedelta(days=1)).replace(hour=8, minute=0, second=0, microsecond=0)
    elif local.hour < 8:
        local = local.replace(hour=8, minute=0, second=0, microsecond=0)
    return local.astimezone(UTC)


def put(session, user_id, key, identity, kind, title, body, at):
    insert = pg_insert if session.bind.dialect.name == "postgresql" else sqlite_insert
    session.execute(
        insert(UserNotice)
        .values(
            user_id=user_id,
            key=key,
            information_id=identity,
            kind=kind,
            title=title[:500],
            body=body,
            deliver_at=at,
            read_at=None,
            active=True,
        )
        .on_conflict_do_nothing(index_elements=["user_id", "key"])
    )
    return session.scalar(
        select(UserNotice).where(UserNotice.user_id == user_id, UserNotice.key == key)
    )


def current_favorites(session, user_id):
    return session.execute(
        select(ActivityFavorite, InformationRecord, ActivityRecord)
        .outerjoin(InformationRecord, InformationRecord.id == ActivityFavorite.information_id)
        .outerjoin(ActivityRecord, ActivityRecord.id == InformationRecord.id)
        .where(ActivityFavorite.user_id == user_id)
    ).all()


def reminder_plan(session, user_id, *, now=None):
    now = now or datetime.now(UTC)
    # Both workers and client sync serialize with preference updates for this account.
    session.execute(select(User.id).where(User.id == user_id).with_for_update()).scalar_one()
    prefs = read_preferences(session, user_id)
    valid = {}
    for favorite, item, canonical in current_favorites(session, user_id):
        available = bool(
            item
            and item.available
            and item.platform != "demo"
            and item.record_kind != "article"
            and (canonical is None or canonical.available)
        )
        if (
            not available
            or item.activity_status in {"cancelled", "postponed"}
            or not item.activity_start_at
            or not prefs.reminders
        ):
            continue
        start = item.activity_start_at
        if start <= now or start > now + timedelta(days=30):
            continue
        at = quiet_delivery(start - timedelta(minutes=prefs.advance_minutes), prefs.quiet)
        # Do not create a late or night-delayed alarm after its activity has started.
        if at >= start:
            continue
        key = f"reminder:{item.id}"
        previous = session.scalar(
            select(UserNotice).where(UserNotice.user_id == user_id, UserNotice.key == key)
        )
        if at < now and not previous:
            continue
        notice = put(
            session,
            user_id,
            key,
            item.id,
            "reminder",
            item.title or "未提供标题",
            "收藏活动即将开始，请核对当前时间与地点。",
            at,
        )
        notice.active, notice.deliver_at, notice.title = (
            True,
            at,
            (item.title or "未提供标题")[:500],
        )
        valid[notice.id] = {
            "id": notice.id,
            "activity_id": str(item.id),
            "title": notice.title,
            "at": at.isoformat(),
            "start_at": start.isoformat(),
            "revision": item.activity_revision,
            "body": "收藏活动即将开始 · "
            + (item.activity_location or (item.place.name if item.place else "地点待确认")),
        }
    for old in session.scalars(
        select(UserNotice).where(
            UserNotice.user_id == user_id,
            UserNotice.kind == "reminder",
            UserNotice.active.is_(True),
        )
    ):
        if old.id not in valid:
            old.active = False
    session.flush()
    future = sorted(
        (item for item in valid.values() if datetime.fromisoformat(item["at"]) > now),
        key=lambda item: (item["at"], item["id"]),
    )
    return {
        "owner": str(user_id),
        "items": future[:50],
        "limited": len(future) > 50,
        "as_of": now.isoformat(),
        "remote_push_available": False,
    }


def sync_notices(session, user_id, *, now=None):
    now = now or datetime.now(UTC)
    plan = reminder_plan(session, user_id, now=now)
    prefs = read_preferences(session, user_id)
    if prefs.reminders:
        for favorite, item, canonical in current_favorites(session, user_id):
            available = bool(
                item
                and item.available
                and item.platform != "demo"
                and (canonical is None or canonical.available)
            )
            if not available:
                key, title, body = (
                    f"unavailable:{favorite.information_id}",
                    favorite.title or "收藏活动",
                    "收藏活动的内容已不可用，可移除收藏。",
                )
            elif item.activity_revision:
                key, title, body = (
                    f"change:{item.id}:{item.activity_revision}",
                    item.title or "收藏活动",
                    {
                        "cancelled": "活动已取消，本地提醒将在本设备同步时撤销。",
                        "postponed": "活动延期，日期待定。",
                        "rescheduled": "活动时间已变更，请查看最新安排。",
                        "relocated": "活动地点已变更，请查看最新安排。",
                    }.get(item.activity_status, "活动安排已更新，请查看详情。"),
                )
            else:
                continue
            # Changes remain available in-app during quiet hours; no OS remote push is sent.
            put(session, user_id, key, favorite.information_id, "change", title, body, now)
    if prefs.recommendations and prefs.personalized:
        for item in recommend(session, user_id, limit=5, now=now)["items"]:
            from uuid import UUID

            put(
                session,
                user_id,
                f"recommendation:{item['id']}",
                UUID(item["id"]),
                "recommendation",
                item["title"] or "校园新信息",
                "；".join(item["reasons"]),
                quiet_delivery(now, prefs.quiet),
            )
    session.commit()
    return plan


def inbox(session, user_id, *, limit=30, offset=0, now=None):
    now = now or datetime.now(UTC)
    prefs = read_preferences(session, user_id)
    current_recommendations = (
        {item["id"]: item for item in recommend(session, user_id, limit=50, now=now)["items"]}
        if prefs.personalized and prefs.recommendations
        else {}
    )
    rows = session.scalars(
        select(UserNotice)
        .where(
            UserNotice.user_id == user_id, UserNotice.active.is_(True), UserNotice.deliver_at <= now
        )
        .order_by(UserNotice.deliver_at.desc(), UserNotice.id.desc())
    )
    visible = []
    for row in rows:
        if row.kind == "recommendation":
            if not prefs.personalized or not prefs.recommendations:
                continue
            item = session.get(InformationRecord, row.information_id)
            if not item or str(row.information_id) not in current_recommendations:
                continue
        if row.kind in {"reminder", "change"} and not prefs.reminders:
            continue
        item = session.get(InformationRecord, row.information_id)
        event = (
            item is None
            or item.record_kind != "article"
            and bool(
                item.record_kind == "activity"
                or item.activity_date
                or item.activity_start_at
                or item.activity_location
            )
        )
        visible.append(
            {
                "id": row.id,
                "activity_id": str(row.information_id),
                "kind": row.kind,
                "title": row.title,
                "body": "；".join(current_recommendations[str(row.information_id)]["reasons"])
                if row.kind == "recommendation"
                else row.body,
                "target_kind": "activity" if event else "article",
                "source_url": item.source_url if item else None,
                "created_at": row.deliver_at.isoformat(),
                "read": row.read_at is not None,
            }
        )
    return {
        "items": visible[offset : offset + limit],
        "unread": sum(not item["read"] for item in visible),
        "next_offset": offset + limit if len(visible) > offset + limit else None,
    }
