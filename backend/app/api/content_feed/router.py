from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.db.dependencies import get_session
from app.schemas.activity import ActivityDetail, ActivityPage, CalendarSummaryPage
from app.schemas.content_feed import ContentPage, ContentQuery
from app.schemas.information import InformationQuery
from app.services.content.activities import activity_detail
from app.services.content.calendar import calendar_page
from app.services.content.feed import list_articles
from app.services.content.provider import InformationProvider

router = APIRouter(prefix="/content", tags=["content"])


@router.get(
    "/calendar",
    response_model=ActivityPage | CalendarSummaryPage,
    responses={503: {"description": "数据库未配置"}},
)
def calendar(
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    start: date,
    end: date,
    undated: bool = False,
    summary: bool = False,
    platform: str | None = None,
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> ActivityPage | CalendarSummaryPage:
    if start == date.min or end <= start or (end - start).days > 366:
        raise HTTPException(422, "Calendar window must span 1-366 days")
    response.headers["Cache-Control"] = "no-store"
    return calendar_page(
        session,
        start,
        end,
        undated=undated,
        platform=platform,
        limit=limit,
        offset=offset,
        summary=summary,
    )


@router.get(
    "/articles", response_model=ContentPage, responses={503: {"description": "数据库未配置"}}
)
def articles(
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    query: Annotated[ContentQuery, Query()],
) -> ContentPage:
    response.headers["Cache-Control"] = "no-store"
    return list_articles(session, query)


@router.get(
    "/activities", response_model=ActivityPage, responses={503: {"description": "数据库未配置"}}
)
def activities(
    response: Response,
    session: Annotated[Session, Depends(get_session)],
    query: Annotated[InformationQuery, Query()],
) -> ActivityPage:
    response.headers["Cache-Control"] = "no-store"
    records = InformationProvider(session).list(
        query.model_copy(
            update={
                "activity_objects_only": True,
                "exclude_activities": False,
            }
        )
    )
    details = [activity_detail(session, row.id) for row in records]
    return ActivityPage(
        items=[detail for detail in details if detail is not None],
        next_offset=query.offset + query.limit if len(records) == query.limit else None,
    )


@router.get(
    "/activities/{identity}",
    response_model=ActivityDetail,
    responses={
        404: {"description": "活动不存在或不可公开读取"},
        503: {"description": "数据库未配置"},
    },
)
def activity(
    identity: UUID, response: Response, session: Annotated[Session, Depends(get_session)]
) -> ActivityDetail:
    response.headers["Cache-Control"] = "no-store"
    result = activity_detail(session, identity)
    if result is None:
        raise HTTPException(404, "Activity unavailable", headers={"Cache-Control": "no-store"})
    return result
