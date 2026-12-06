from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.profile.deps import get_current_user_id
from app.db.dependencies import get_session
from app.db.models import ArticleFavorite
from app.schemas.article_favorite import ArticleFavoriteItem, ArticleFavoritePage
from app.schemas.favorite import FavoriteIds, FavoriteMembership
from app.services.favorites import articles

router = APIRouter(prefix="/favorites/articles", tags=["article-favorites"])


@router.get("", response_model=ArticleFavoritePage)
def read(
    response: Response,
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
    owner=Depends(get_current_user_id),
):
    response.headers["Cache-Control"] = "no-store"
    return articles.page(session, owner, limit, offset)


@router.post("/status", response_model=FavoriteMembership)
def membership(
    payload: FavoriteIds,
    response: Response,
    session: Session = Depends(get_session),
    owner=Depends(get_current_user_id),
):
    response.headers["Cache-Control"] = "no-store"
    return FavoriteMembership(
        saved_ids=list(
            session.scalars(
                select(ArticleFavorite.information_id).where(
                    ArticleFavorite.user_id == owner,
                    ArticleFavorite.information_id.in_(payload.ids),
                )
            )
        )
    )


@router.put("/{target}", response_model=ArticleFavoriteItem)
def save(
    target: UUID,
    response: Response,
    session: Session = Depends(get_session),
    owner=Depends(get_current_user_id),
):
    response.headers["Cache-Control"] = "no-store"
    return articles.save(session, owner, target)


@router.delete("/{target}", status_code=204)
def remove(
    target: UUID,
    response: Response,
    session: Session = Depends(get_session),
    owner=Depends(get_current_user_id),
):
    response.headers["Cache-Control"] = "no-store"
    articles.remove(session, owner, target)
