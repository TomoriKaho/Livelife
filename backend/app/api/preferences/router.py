from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.api.profile.deps import get_current_user_id
from app.db.dependencies import get_session
from app.schemas.preferences import Preferences, PreferencesPatch
from app.services.preferences.service import read_preferences, update_preferences

router = APIRouter(prefix="/preferences", tags=["preferences"])


@router.get("/me", response_model=Preferences)
def read(
    response: Response,
    session: Session = Depends(get_session),
    user_id=Depends(get_current_user_id),
):
    response.headers["Cache-Control"] = "no-store"
    return read_preferences(session, user_id)


@router.patch("/me", response_model=Preferences)
def patch(
    payload: PreferencesPatch,
    response: Response,
    session: Session = Depends(get_session),
    user_id=Depends(get_current_user_id),
):
    response.headers["Cache-Control"] = "no-store"
    return update_preferences(session, user_id, payload)
