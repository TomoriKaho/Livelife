from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.db.dependencies import get_session
from app.schemas.activity import ActivityDetail, ActivityPage
from app.schemas.content_feed import ContentPage, ContentQuery
from app.schemas.information import InformationQuery
from app.services.content.activities import activity_detail
from app.services.content.feed import list_articles
from app.services.content.provider import InformationProvider

router = APIRouter(prefix="/content", tags=["content"])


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


@router.get("/activities", response_model=ActivityPage)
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
    responses={404: {"description": "Activity unavailable"}},
)
def activity(
    identity: UUID, response: Response, session: Annotated[Session, Depends(get_session)]
) -> ActivityDetail:
    response.headers["Cache-Control"] = "no-store"
    result = activity_detail(session, identity)
    if result is None:
        raise HTTPException(404, "Activity unavailable")
    return result
