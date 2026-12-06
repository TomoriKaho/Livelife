"""Account-owned article bookmarks; content remains a live public projection."""

from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.db.models import ArticleFavorite, InformationRecord
from app.schemas.article_favorite import ArticleFavoriteItem, ArticleFavoritePage
from app.services.content.enrichment import enriched_statement, present
from app.services.favorites.service import lock_owner


def project(bookmark, source):
    available = bool(
        source
        and source[0].available
        and source[0].platform != "demo"
        and source[0].record_kind != "activity"
    )
    if available:
        data = present(source)
        return ArticleFavoriteItem(
            id=bookmark.information_id,
            saved_at=bookmark.created_at,
            available=True,
            **data.model_dump(exclude={"id", "source_id", "fetched_at"}),
        )
    return ArticleFavoriteItem(
        id=bookmark.information_id,
        saved_at=bookmark.created_at,
        available=False,
        title=bookmark.title,
        platform=bookmark.platform,
        source_name=bookmark.source_name,
        source_url=None,
        published_at=bookmark.published_at,
    )


def save(session, owner, target):
    lock_owner(session, owner)
    existing = session.get(ArticleFavorite, (owner, target))
    if not existing:
        source = session.scalar(
            select(InformationRecord).where(
                InformationRecord.id == target,
                InformationRecord.available.is_(True),
                InformationRecord.record_kind != "activity",
                InformationRecord.platform != "demo",
            )
        )
        if source is None:
            raise HTTPException(404, "Article unavailable")
        insert = pg_insert if session.bind.dialect.name == "postgresql" else sqlite_insert
        session.execute(
            insert(ArticleFavorite)
            .values(
                user_id=owner,
                information_id=target,
                created_at=datetime.now(UTC),
                title=source.title,
                platform=source.platform,
                source_name=source.source_name,
                source_url=source.source_url,
                published_at=source.published_at,
            )
            .on_conflict_do_nothing(index_elements=["user_id", "information_id"])
        )
    session.commit()
    bookmark = session.get(ArticleFavorite, (owner, target))
    return project(
        bookmark,
        session.execute(enriched_statement().where(InformationRecord.id == target)).first(),
    )


def remove(session, owner, target):
    lock_owner(session, owner)
    session.execute(
        delete(ArticleFavorite).where(
            ArticleFavorite.user_id == owner, ArticleFavorite.information_id == target
        )
    )
    session.commit()


def page(session, owner, limit, offset):
    total = session.scalar(
        select(func.count()).select_from(ArticleFavorite).where(ArticleFavorite.user_id == owner)
    )
    bookmarks = list(
        session.scalars(
            select(ArticleFavorite)
            .where(ArticleFavorite.user_id == owner)
            .order_by(ArticleFavorite.created_at.desc(), ArticleFavorite.information_id.desc())
            .offset(offset)
            .limit(limit + 1)
        )
    )
    rows = {
        row[0].id: row
        for row in session.execute(
            enriched_statement().where(
                InformationRecord.id.in_([b.information_id for b in bookmarks[:limit]])
            )
        )
    }
    return ArticleFavoritePage(
        items=[project(b, rows.get(b.information_id)) for b in bookmarks[:limit]],
        total=total,
        next_offset=offset + limit if len(bookmarks) > limit else None,
    )
