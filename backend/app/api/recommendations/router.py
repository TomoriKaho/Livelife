from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session

from app.api.accounts.router import bearer, get_current_user
from app.db.dependencies import get_session
from app.schemas.personalization import RecommendationPage
from app.services.recommendations.service import recommend

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


def optional_user(
    request: Request, credentials=Depends(bearer), session: Session = Depends(get_session)
):
    return get_current_user(request, credentials, session) if credentials is not None else None


@router.get("", response_model=RecommendationPage)
def read(
    response: Response,
    session: Session = Depends(get_session),
    user=Depends(optional_user),
    limit: int = Query(10, ge=1, le=50),
    offset: int = Query(0, ge=0, le=10000),
    kind: Literal["all", "activity"] = "all",
    latitude: float | None = Query(None, ge=-90, le=90),
    longitude: float | None = Query(None, ge=-180, le=180),
):
    if (latitude is None) != (longitude is None):
        raise HTTPException(422, "Provide both coordinates or neither")
    response.headers["Cache-Control"] = "no-store"
    return recommend(
        session,
        user.id if user else None,
        limit=limit,
        offset=offset,
        kind=kind,
        latitude=latitude,
        longitude=longitude,
    )
