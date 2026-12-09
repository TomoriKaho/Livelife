"""Public activity read model, including undated/online events and exact source evidence."""

from sqlalchemy import or_, select
from sqlalchemy.orm import aliased

from app.db.models import (
    ActivityChange,
    ActivityRecord,
    ActivitySource,
    InformationRecord,
    SourceArticle,
)
from app.schemas.activity import ActivityDetail
from app.schemas.information import Information


def public_activity_clause():
    """Eligibility for reads that outer join the canonical activity on the information ID."""
    return (
        InformationRecord.available.is_(True)
        & (InformationRecord.record_kind != "article")
        & (InformationRecord.platform != "demo")
        & (
            ActivityRecord.available.is_(True)
            | (
                ActivityRecord.id.is_(None)
                & or_(
                    InformationRecord.activity_date.is_not(None),
                    InformationRecord.activity_start_at.is_not(None),
                    InformationRecord.activity_location != "",
                )
            )
        )
    )


def activity_detail(session, identity):
    # One statement snapshot: an automatic update must not mix old activity facts
    # with a new article's evidence between several READ COMMITTED queries.
    parent = aliased(InformationRecord)
    rows = session.execute(
        select(InformationRecord, ActivityRecord, ActivitySource, SourceArticle, parent)
        .outerjoin(ActivityRecord, ActivityRecord.id == InformationRecord.id)
        .outerjoin(
            ActivitySource,
            (ActivitySource.activity_id == ActivityRecord.id) & ActivitySource.active.is_(True),
        )
        .outerjoin(SourceArticle, SourceArticle.id == ActivitySource.article_id)
        .outerjoin(parent, parent.id == SourceArticle.information_id)
        .where(
            InformationRecord.id == identity,
            public_activity_clause(),
        )
        .order_by(SourceArticle.id)
        .execution_options(populate_existing=True)
    ).all()
    if not rows:
        return None
    item = Information.model_validate(rows[0][0])
    canonical = rows[0][1]
    history = [
        {
            "revision": c.revision,
            "before": c.before,
            "after": c.after,
            "evidence": c.evidence,
            "announced_at": c.announced_at.isoformat(),
            "processed_at": c.processed_at.isoformat(),
            "actor": c.actor,
            "reason": c.reason,
        }
        for c in session.scalars(
            select(ActivityChange)
            .where(
                ActivityChange.activity_id == identity,
                ActivityChange.revision <= item.activity_revision,
            )
            .order_by(ActivityChange.revision.desc())
        )
    ]
    if canonical is None:
        return ActivityDetail(
            information=item,
            group_id=None,
            attendance="unknown",
            registration_text=None,
            sources=[],
            changes=history,
        )
    return ActivityDetail(
        information=item,
        group_id=canonical.group_id,
        attendance=canonical.facts.get("attendance", "unknown"),
        registration_text=canonical.facts.get("registration_text"),
        changes=history,
        sources=[
            {
                "article_id": str(article.id),
                "platform": article.platform,
                "source_id": article.source_id,
                "source_url": original.source_url,
                "title": original.title,
                "processing_job_id": str(link.job_id),
                "evidence": link.evidence,
            }
            for _, _, link, article, original in rows
            if link is not None
        ],
    )
