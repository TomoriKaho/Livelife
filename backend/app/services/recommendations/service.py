"""Read-only ranking: current facts and consent precede optional Agent labels."""

import heapq
import math
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import or_, select

from app.db.models import ActivityRecord, ContentClassification, InformationRecord, UserInterest
from app.schemas.profile import INTEREST_CATALOG
from app.services.preferences.service import read_preferences
from app.services.recommendations.classification import VERSION, fingerprint

BJT = ZoneInfo("Asia/Shanghai")
IDENTITIES = {
    "undergraduate": "本科生",
    "postgraduate": "研究生",
    "staff": "教职工",
    "alumni": "校友",
    "visitor": "访客",
}


def eligible_rows(session, now, *, all_articles=False):
    return session.scalars(eligible_statement(now, all_articles=all_articles))


def eligible_statement(now, *, all_articles=False):
    today = now.astimezone(BJT).date()
    return (
        select(InformationRecord)
        .outerjoin(ActivityRecord, ActivityRecord.id == InformationRecord.id)
        .where(
            InformationRecord.available.is_(True),
            InformationRecord.platform != "demo",
            or_(
                # Public source articles remain readable/classifiable even if their
                # legacy activity metadata describes a cancelled or past event.
                (InformationRecord.record_kind != "activity") if all_articles else False,
                or_(ActivityRecord.id.is_(None), ActivityRecord.available.is_(True))
                & InformationRecord.activity_status.not_in(("cancelled", "postponed"))
                & or_(
                    InformationRecord.activity_end_at > now,
                    (InformationRecord.activity_end_at.is_(None))
                    & (InformationRecord.activity_start_at >= now),
                    (InformationRecord.activity_start_at.is_(None))
                    & (InformationRecord.activity_end_at.is_(None))
                    & (InformationRecord.activity_date >= today),
                    (InformationRecord.activity_end_at.is_(None))
                    & (InformationRecord.activity_end_date >= today),
                    (InformationRecord.activity_start_at.is_(None))
                    & (InformationRecord.activity_end_at.is_(None))
                    & (InformationRecord.activity_date.is_(None)),
                ),
            ),
        )
        .execution_options(yield_per=100)
    )


def recommend(
    session,
    user_id=None,
    *,
    limit=10,
    offset=0,
    kind="all",
    latitude=None,
    longitude=None,
    now=None,
):
    now = now or datetime.now(UTC)
    prefs = read_preferences(session, user_id) if user_id else None
    tags = (
        set(session.scalars(select(UserInterest.tag).where(UserInterest.user_id == user_id)))
        if prefs and prefs.personalized and prefs.use_interests
        else set()
    )
    personal = bool(prefs and prefs.personalized)
    if not personal:
        latitude = longitude = None
    identity = prefs.identity if personal and prefs.use_identity else "unspecified"
    explore = bool(personal and tags and prefs.direction == "explore")
    missing = 0
    classifications = {
        row.information_id: row for row in session.scalars(select(ContentClassification))
    }

    def candidates():
        nonlocal missing
        for item in eligible_rows(session, now):
            is_event = item.record_kind == "activity" or bool(
                item.activity_date or item.activity_start_at or item.activity_location
            )
            if item.record_kind == "article":
                is_event = False
            if kind == "activity" and not is_event:
                continue
            reference = item.published_at or item.fetched_at
            if (
                reference < now - timedelta(days=14)
                and not item.activity_date
                and not item.activity_start_at
            ):
                continue
            if (item.activity_start_at and item.activity_start_at > now + timedelta(days=30)) or (
                item.activity_date
                and item.activity_date > now.astimezone(BJT).date() + timedelta(days=30)
            ):
                continue
            stored = classifications.get(item.id)
            result = (
                stored.result
                if stored
                and stored.fingerprint == fingerprint(item)
                and stored.result.get("version") == VERSION
                else None
            )
            if not result:
                missing += 1
            matched = [entry for entry in (result or {}).get("tags", []) if entry["tag"] in tags]
            # Self-declared identity is never presented as verified eligibility.
            audience = [key for key, label in IDENTITIES.items() if label in item.content]
            reasons = [f"与你选择的「{INTEREST_CATALOG[entry['tag']]}」相关" for entry in matched]
            score = len(matched) * (10 if not prefs or prefs.direction == "interest" else 3)
            if identity != "unspecified" and identity in audience:
                reasons.append(f"原文提及{IDENTITIES[identity]}，请自行核对适用对象与参加条件")
                score += 2
            if latitude is not None and longitude is not None and item.place:
                p = item.place
                distance = (
                    6371008.8
                    * 2
                    * math.asin(
                        min(
                            1,
                            math.sqrt(
                                math.sin(math.radians(p.latitude - latitude) / 2) ** 2
                                + math.cos(math.radians(latitude))
                                * math.cos(math.radians(p.latitude))
                                * math.sin(math.radians(p.longitude - longitude) / 2) ** 2
                            ),
                        )
                    )
                )
                reasons.append(f"距所提供位置约 {round(distance)} 米")
                score += 1 / (1 + distance / 500)
            if not reasons:
                reasons = (
                    ["拓展兴趣的校园新发现"]
                    if explore
                    else ["近期校园活动" if is_event else "近期公开内容"]
                )
            data = {
                "id": str(item.id),
                "kind": "activity" if is_event else "article",
                "title": item.title,
                "excerpt": (result["summary_quote"] if result else item.content[:300]),
                "source_url": item.source_url,
                "platform": item.platform,
                "source_name": item.source_name,
                "activity_status": item.activity_status,
                "activity_revision": item.activity_revision,
                "activity_date": str(item.activity_date) if item.activity_date else None,
                "activity_start_at": item.activity_start_at.isoformat()
                if item.activity_start_at
                else None,
                "activity_location": item.activity_location
                or (item.place.name if item.place else None),
                "reasons": reasons,
                "classification_job_id": str(stored.job_id) if result else None,
                "evidence": matched,
                "classification": "agent" if result else "general",
            }
            yield (score, reference, str(item.id)), data, bool(matched)

    count = offset + limit + 1
    if explore:
        # Keep pagination stable while reserving every third slot for discovery.
        # Each bounded heap retains only the prefix needed by this request.
        matched, discovery = [], []
        for rank, data, has_match in candidates():
            bucket = matched if has_match else discovery
            heapq.heappush(bucket, (rank, data))
            if len(bucket) > count:
                heapq.heappop(bucket)
        matched.sort(reverse=True)
        discovery.sort(reverse=True)
        selected = []
        left = right = 0
        while len(selected) < count and (left < len(matched) or right < len(discovery)):
            if right < len(discovery) and (len(selected) % 3 == 2 or left == len(matched)):
                selected.append(discovery[right])
                right += 1
            else:
                selected.append(matched[left])
                left += 1
    else:
        selected = [
            (rank, data)
            for rank, data, _ in heapq.nlargest(count, candidates(), key=lambda pair: pair[0])
        ]
    return {
        "items": [data for _, data in selected[offset : offset + limit]],
        "next_offset": offset + limit if len(selected) > offset + limit else None,
        "mode": "personalized" if personal and (tags or identity != "unspecified") else "general",
        "degraded": bool(missing),
        "notice": "部分内容尚无有效兴趣分类，已回退为通用候选。"
        if missing
        else "推荐仅供发现信息，参加条件请核对原文。",
    }
