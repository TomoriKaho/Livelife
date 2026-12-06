"""Read-only, evidence-checked projection of shared internal Agent results."""

from sqlalchemy import select
from sqlalchemy.orm import lazyload

from app.db.models import (
    ContentClassification,
    ContentProcessingLink,
    InformationRecord,
    ProcessingJob,
)
from app.schemas.content_feed import ContentArticle, ContentProcessing, ContentTag
from app.schemas.profile import INTEREST_CATALOG
from app.services.recommendations.classification import VERSION, Classification, fingerprint


def enriched_statement():
    return (
        select(InformationRecord, ContentClassification, ContentProcessingLink, ProcessingJob)
        .options(lazyload(InformationRecord.place))
        .outerjoin(
            ContentClassification, ContentClassification.information_id == InformationRecord.id
        )
        .outerjoin(
            ContentProcessingLink, ContentProcessingLink.information_id == InformationRecord.id
        )
        .outerjoin(ProcessingJob, ProcessingJob.id == ContentProcessingLink.job_id)
    )


def processing(item, stored, link, job):
    current = fingerprint(item)
    result = ContentProcessing(state="unprocessed", content_hash=current, version=VERSION)
    if stored and stored.fingerprint == current and stored.result.get("version") == VERSION:
        try:
            verified = Classification.model_validate(
                {key: stored.result[key] for key in ("tags", "summary_quote")}
            )
            quotes = [verified.summary_quote, *(tag.quote for tag in verified.tags)]
            if any(quote not in item.content and quote != item.title for quote in quotes):
                raise ValueError("Stale evidence")
            if len({tag.tag for tag in verified.tags}) != len(verified.tags):
                raise ValueError("Duplicate tags")
        except (ValueError, KeyError):
            result.state, result.error = "ambiguous", "invalid_output_or_evidence"
            return result
        result.state = "ready" if verified.tags else "unmatched"
        result.job_id, result.processed_at = stored.job_id, stored.updated_at
        result.summary_quote = verified.summary_quote
        result.tags = [
            ContentTag(tag=tag.tag, label=INTEREST_CATALOG[tag.tag], quote=tag.quote)
            for tag in verified.tags
        ]
        return result
    if stored or link:
        result.state = "stale"
    if link and link.fingerprint == current and job and job.version == VERSION:
        result.job_id = job.id
        result.state = {"pending": "pending", "running": "processing", "failed": "failed"}.get(
            job.status, "processing"
        )
        if job.status == "failed":
            result.error = job.error
            if job.error == "invalid_output_or_evidence":
                result.state = "ambiguous"
    return result


def present(row):
    item, stored, link, job = row
    text = " ".join(item.content.split())
    return ContentArticle(
        id=item.id,
        title=item.title,
        excerpt=text[:300] + ("…" if len(text) > 300 else ""),
        source_id=item.source_id,
        platform=item.platform,
        source_name=item.source_name,
        source_url=item.source_url,
        published_at=item.published_at,
        fetched_at=item.fetched_at,
        processing=processing(item, stored, link, job),
    )
