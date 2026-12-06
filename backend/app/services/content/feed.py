from sqlalchemy.orm import Session

from app.db.models import InformationRecord
from app.repositories.sql.information import InformationRepository
from app.schemas.content_feed import ContentPage, ContentQuery
from app.schemas.information import InformationQuery
from app.services.content.enrichment import enriched_statement, present


def excerpt(content: str) -> str:
    # Adapters supply text, not HTML. Parsing again would erase comparisons and
    # generic type parameters. Clients must render this excerpt as text as well.
    text = " ".join(content.split())
    return text[:300] + ("…" if len(text) > 300 else "")


def list_articles(session: Session, query: ContentQuery) -> ContentPage:
    base = InformationRepository(session).statement(
        InformationQuery(**query.model_dump(exclude={"tag", "limit"}), exclude_activities=True)
    )
    statement = (
        enriched_statement()
        .where(
            InformationRecord.id.in_(base.with_only_columns(InformationRecord.id)),
            InformationRecord.platform != "demo",
        )
        .order_by(InformationRecord.fetched_at.desc(), InformationRecord.id.desc())
    )
    if query.tag is None:
        items = [
            present(row)
            for row in session.execute(statement.offset(query.offset).limit(query.limit + 1))
        ]
    else:
        # Apply fingerprint/evidence validity and tag matching before offset/limit.
        # Stream all candidates; no silent recent-N truncation or retained full corpus.
        items, skipped = [], 0
        for row in session.execute(statement.execution_options(yield_per=100)):
            item = present(row)
            if not any(tag.tag == query.tag for tag in item.processing.tags):
                continue
            if skipped < query.offset:
                skipped += 1
                continue
            items.append(item)
            if len(items) > query.limit:
                break
    return ContentPage(
        items=items[: query.limit],
        next_offset=query.offset + query.limit if len(items) > query.limit else None,
    )
