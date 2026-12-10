import json
import logging
import math
import re
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlparse
from uuid import UUID

from sqlalchemy import Float, case, cast, func, literal, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, aliased

from app.db.models import (
    ActivityRecord,
    ActivitySource,
    InformationRecord,
    MapPlaceRecord,
    RetrievalChunk,
    RetrievalState,
    SourceArticle,
)
from app.db.vector import Vector
from app.services.agent.citations import citation_markers
from app.services.agent.schemas import CitationResourceType
from app.services.content.activities import public_activity_clause
from app.services.retrieval.chunks import context_header, split_record
from app.services.retrieval.config import RetrievalSettings, get_retrieval_settings
from app.services.retrieval.constraints import constraints
from app.services.retrieval.embeddings import EmbeddingClient, EmbeddingError


@dataclass(frozen=True)
class RetrievedInformation:
    id: UUID
    title: str | None
    source_url: str | None
    platform: str
    source_id: str
    published_at: object | None
    activity_location: str | None
    activity_start_at: object | None
    activity_end_at: object | None
    registration_deadline_at: object | None
    content: str
    score: float
    activity_status: str = "scheduled"
    rank: int = 0
    view: str = "片段"
    revision: int | None = None
    resource_type: CitationResourceType = "unknown"
    map_building_id: str | None = None

    def citation(self, rank: int) -> dict:
        body = self.content.strip()
        try:
            parsed_url = urlparse(self.source_url or "")
            safe_url = (
                self.source_url
                if parsed_url.scheme in {"http", "https"} and parsed_url.hostname
                else None
            )
        except ValueError:
            safe_url = None
        return {
            "rank": rank,
            "information_id": str(self.id),
            "resource_type": self.resource_type,
            "map_building_id": self.map_building_id,
            "title": self.title,
            "source_url": safe_url,
            "platform": self.platform,
            "source_id": self.source_id,
            "published_at": self.published_at.isoformat() if self.published_at else None,
            "activity_location": self.activity_location,
            "activity_start_at": self.activity_start_at.isoformat()
            if self.activity_start_at
            else None,
            "activity_end_at": self.activity_end_at.isoformat() if self.activity_end_at else None,
            "registration_deadline_at": self.registration_deadline_at.isoformat()
            if self.registration_deadline_at
            else None,
            "snippet": body[:500],
        }


def _terms(question: str) -> tuple[str, ...]:
    runs = re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", question.casefold())
    terms: list[str] = []
    for run in runs:
        if len(run) < 2:
            continue
        if re.fullmatch(r"[\u3400-\u9fff]+", run):
            terms.extend(run[index : index + 2] for index in range(len(run) - 1))
        else:
            terms.append(run)
    return tuple(dict.fromkeys(terms))


logger = logging.getLogger(__name__)
STOP_TERMS = frozenset(
    {
        "今天",
        "明天",
        "昨天",
        "现在",
        "此刻",
        "正在",
        "什么",
        "有什",
        "么课",
        "怎么",
        "哪里",
        "在哪",
        "是谁",
        "这个",
        "一下",
        "请问",
        "想知",
        "知道",
        "能不",
        "不能",
        "多少",
        "几点",
    }
)


def _keyword_candidates(session, question, query, pinned_ids):
    lexical = re.sub(
        r"是什么|有什么|怎么|哪里|在哪|请问|今天|明天|昨天|现在|此刻|正在", " ", question
    )
    terms = tuple(t for t in _terms(lexical) if t not in STOP_TERMS)[:64]
    primary_terms = terms
    terms = tuple(dict.fromkeys((*terms, *query.aliases)))
    if not terms and not pinned_ids and not query.structured:
        return [], terms
    score = literal(0)
    for column, weight in (
        (InformationRecord.title, 8),
        (InformationRecord.activity_location, 5),
        (InformationRecord.content, 2),
        (InformationRecord.source_name, 1),
    ):
        for term in terms:
            score += case((column.icontains(term, autoescape=True), weight), else_=0)
    priority = []
    if pinned_ids:
        priority.append(InformationRecord.id.in_(pinned_ids).desc())
        score += case((InformationRecord.id.in_(pinned_ids), 1), else_=0)
    if query.structured and not terms:
        score += 1
    coverage = literal(0)
    for term in primary_terms:
        coverage += case(
            (
                or_(
                    InformationRecord.title.icontains(term, autoescape=True),
                    InformationRecord.content.icontains(term, autoescape=True),
                    InformationRecord.activity_location.icontains(term, autoescape=True),
                ),
                1,
            ),
            else_=0,
        )
    eligible = (
        or_(
            coverage >= max(1, math.ceil(len(primary_terms) * 0.35)),
            InformationRecord.id.in_(pinned_ids),
        )
        if primary_terms and not query.structured
        else literal(True)
    )
    rows = session.execute(
        select(InformationRecord, score.label("keyword_score"), RetrievalState.revision)
        .join(RetrievalState, RetrievalState.information_id == InformationRecord.id)
        .where(InformationRecord.available.is_(True), query.clause, score > 0, eligible)
        .order_by(*priority, score.desc(), InformationRecord.id)
        .limit(64)
        .execution_options(populate_existing=True)
    ).all()
    return rows, terms


def _vector_candidates(session, query, vector, settings):
    if session.get_bind().dialect.name != "postgresql":
        raise EmbeddingError("vector_requires_postgresql")
    c = RetrievalChunk
    distance = c.embedding.op("<=>", return_type=Float)(
        cast(literal(json.dumps(vector, allow_nan=False)), Vector())
    )
    # Rank chunks per original record before limiting: one long article must not
    # consume every vector candidate. All filters apply before the top-k selection.
    ranked = (
        select(
            c.information_id,
            c.body,
            c.revision,
            distance.label("distance"),
            func.row_number()
            .over(partition_by=c.information_id, order_by=(distance, c.ordinal))
            .label("chunk_rank"),
        )
        .join(RetrievalState, RetrievalState.information_id == c.information_id)
        .join(InformationRecord, InformationRecord.id == c.information_id)
        .where(
            InformationRecord.available.is_(True),
            query.clause,
            c.profile == settings.profile,
            RetrievalState.profile == settings.profile,
            c.revision == RetrievalState.revision,
            RetrievalState.indexed_revision == RetrievalState.revision,
        )
        .subquery()
    )
    return session.execute(
        select(InformationRecord, ranked.c.body, ranked.c.distance, ranked.c.revision)
        .join(ranked, ranked.c.information_id == InformationRecord.id)
        .where(ranked.c.chunk_rank == 1, ranked.c.distance <= 1 - settings.min_similarity)
        .order_by(ranked.c.distance, InformationRecord.id)
        .limit(64)
        .execution_options(populate_existing=True)
    ).all()


def _evidence_body(record, selected: str, settings: RetrievalSettings) -> str:
    """Keep introductory facts when the best semantic match is deep in an article."""
    chunks = split_record(record, settings)
    opening = chunks[0].body if chunks else ""
    if opening and opening != selected:
        return opening + "\n\n相关片段：\n" + selected
    return selected


def search_information(
    session: Session,
    question: str,
    *,
    limit: int = 8,
    pinned_ids: tuple = (),
    now: datetime | None = None,
    settings: RetrievalSettings | None = None,
    embedding_client=None,
    diagnostics: dict | None = None,
    constraint_question: str | None = None,
) -> tuple[RetrievedInformation, ...]:
    if not 1 <= limit <= 8:
        raise ValueError("retrieval limit must be between 1 and 8")
    settings = settings or get_retrieval_settings()
    diagnostics = diagnostics if diagnostics is not None else {}
    diagnostics.update(mode="keyword", reason="configured_keyword")
    query = constraints(
        session,
        constraint_question if constraint_question is not None else question,
        now,
        reference_ids=pinned_ids,
    )
    keyword, terms = _keyword_candidates(session, question, query, pinned_ids)
    vectors = []
    if settings.mode == "hybrid":
        try:
            client = embedding_client or EmbeddingClient(settings)
            vector = client.encode([question], query=True)[0]
            # A failed optional vector SELECT must not poison the caller's transaction.
            with session.begin_nested():
                vectors = _vector_candidates(session, query, vector, settings)
            diagnostics.update(mode="hybrid", reason=None, vector_candidates=len(vectors))
            logger.info("retrieval_hybrid keyword=%d vector=%d", len(keyword), len(vectors))
        except (EmbeddingError, SQLAlchemyError) as error:
            code = str(error) if isinstance(error, EmbeddingError) else "vector_query_failed"
            diagnostics.update(mode="keyword", reason=code)
            logger.warning("retrieval_degraded mode=keyword reason=%s", code)
    combined = {}
    for rank, (row, lexical_score, revision) in enumerate(keyword, 1):
        chunks = split_record(row, settings)
        best = max(
            chunks, key=lambda chunk: sum(t in chunk.body.casefold() for t in terms), default=None
        )
        combined[row.id] = [
            row,
            best.body if best else row.content[: settings.chunk_chars],
            1 / (60 + rank),
            lexical_score,
            revision,
        ]
    for rank, (row, body, distance, revision) in enumerate(vectors, 1):
        if row.id in combined:
            combined[row.id][1] = body
            combined[row.id][2] += 1 / (60 + rank)
            combined[row.id][4] = revision
        else:
            combined[row.id] = [row, body, 1 / (60 + rank), 0, revision]
    # Explicit follow-up records remain preferred, but cannot bypass fresh filters.
    ordered = sorted(
        combined.values(),
        key=lambda item: (item[0].id not in pinned_ids, -item[2], -item[3], item[0].id.hex),
    )
    selected = ordered[:limit]
    if not selected:
        return ()
    buildings = _activity_buildings(session, [row.id for row, *_ in selected])
    return tuple(
        _source(
            row,
            _evidence_body(row, body, settings) + "\n资料背景:\n" + context_header(row),
            rank=rank,
            score=score,
            revision=revision,
            buildings=buildings,
        )
        for rank, (row, body, score, _, revision) in enumerate(selected, 1)
    )


def _activity_buildings(session, identities):
    # Resolve only the final candidates, using the same visibility rules as public detail.
    return dict(
        session.execute(
            select(InformationRecord.id, MapPlaceRecord.building_id)
            .outerjoin(ActivityRecord, ActivityRecord.id == InformationRecord.id)
            .outerjoin(MapPlaceRecord, MapPlaceRecord.id == InformationRecord.place_id)
            .where(
                InformationRecord.id.in_(identities),
                InformationRecord.record_kind.in_(("legacy", "activity")),
                public_activity_clause(),
            )
        ).all()
    )


def _source(row, content, *, buildings, rank, score, view="片段", revision=None):
    return RetrievedInformation(
        id=row.id,
        title=row.title,
        source_url=row.source_url,
        platform=row.platform,
        source_id=row.source_id,
        published_at=row.published_at,
        activity_location=row.activity_location,
        activity_start_at=row.activity_start_at,
        activity_end_at=row.activity_end_at,
        registration_deadline_at=row.registration_deadline_at,
        activity_status=row.activity_status,
        resource_type="activity"
        if row.id in buildings
        else "article"
        if row.record_kind == "article"
        else "unknown",
        map_building_id=buildings.get(row.id),
        content=content,
        score=score,
        rank=rank,
        view=view,
        revision=revision,
    )


def read_fulltext(session, sources, ranks, *, question, now, pinned, retain_snippets=False):
    """Resolve only offered ranks, using the same turn's public-record constraints."""
    selected = {s.id: s for s in sources if s.rank in ranks}
    query = constraints(session, question, now, reference_ids=pinned)
    parent = aliased(InformationRecord)
    rows = session.execute(
        select(InformationRecord, parent.content)
        .outerjoin(
            ActivityRecord,
            (ActivityRecord.id == InformationRecord.id) & ActivityRecord.available.is_(True),
        )
        .outerjoin(
            ActivitySource,
            (ActivitySource.activity_id == ActivityRecord.id) & ActivitySource.active.is_(True),
        )
        .outerjoin(SourceArticle, SourceArticle.id == ActivitySource.article_id)
        .outerjoin(parent, (parent.id == SourceArticle.information_id) & parent.available.is_(True))
        .where(
            InformationRecord.id.in_(selected), InformationRecord.available.is_(True), query.clause
        )
        .order_by(SourceArticle.id)
    )
    buildings = _activity_buildings(session, list(selected))
    result = {}
    for row, article_body in rows:
        original = selected[row.id]
        if row.record_kind == "activity":
            if article_body is None or original.rank in result:
                continue
            body = (
                "本场活动资料：\n"
                + row.content
                + "\n来源文章全文（注意区分场次）：\n"
                + article_body
            )
        else:
            body = row.content
        result[original.rank] = _source(
            row, body, buildings=buildings, rank=original.rank, score=original.score, view="全文"
        )
    full = tuple(result[rank] for rank in ranks if rank in result)
    others = [s for s in sources if s.rank not in ranks]
    if not full or not retain_snippets or not others:
        return full

    # Reuse only snippets from the same public revision. Do not load their full bodies.
    revisions = dict(
        session.execute(
            select(InformationRecord.id, RetrievalState.revision)
            .join(RetrievalState, RetrievalState.information_id == InformationRecord.id)
            .where(
                InformationRecord.id.in_([s.id for s in others]),
                InformationRecord.available.is_(True),
                query.clause,
            )
        ).all()
    )
    return full + tuple(s for s in others if s.id in revisions and revisions[s.id] == s.revision)


def cited_snapshots(answer, candidates):
    """Preserve original ranks, including sparse historic citation lists."""
    ranks = {int(token[1]) for token in citation_markers(answer)}
    return [c for n, c in enumerate(candidates, 1) if c.get("rank", n) in ranks]
