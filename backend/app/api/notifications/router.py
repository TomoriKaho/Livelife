from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session

from app.api.profile.deps import get_current_user_id
from app.db.dependencies import get_session
from app.db.models import UserNotice
from app.schemas.personalization import Inbox, ReminderPlan
from app.services.notifications.service import inbox, reminder_plan, sync_notices

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=Inbox)
def read(
    response: Response,
    limit: int = Query(30, ge=1, le=100),
    offset: int = Query(0, ge=0),
    session: Session = Depends(get_session),
    user_id=Depends(get_current_user_id),
):
    response.headers["Cache-Control"] = "no-store"
    return inbox(session, user_id, limit=limit, offset=offset)


@router.post("/sync", response_model=ReminderPlan)
def sync(
    response: Response,
    session: Session = Depends(get_session),
    user_id=Depends(get_current_user_id),
):
    response.headers["Cache-Control"] = "no-store"
    return sync_notices(session, user_id)


@router.get("/reminder-plan", response_model=ReminderPlan)
def plan(
    response: Response,
    session: Session = Depends(get_session),
    user_id=Depends(get_current_user_id),
):
    response.headers["Cache-Control"] = "no-store"
    result = reminder_plan(session, user_id)
    session.commit()
    return result


@router.put("/{identity}/read", status_code=204)
def mark_read(
    identity: int,
    response: Response,
    session: Session = Depends(get_session),
    user_id=Depends(get_current_user_id),
):
    row = session.get(UserNotice, identity)
    if row is None or row.user_id != user_id:
        raise HTTPException(404, "Notification unavailable")
    row.read_at = row.read_at or datetime.now(UTC)
    session.commit()
    response.headers["Cache-Control"] = "no-store"
