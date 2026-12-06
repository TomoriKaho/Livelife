from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.accounts.router import get_current_user
from app.db.dependencies import get_session
from app.db.models import User, UserFeedback
from app.schemas.feedback import FeedbackDetail, FeedbackPage, FeedbackReceipt, FeedbackSubmission
from app.services.feedback.service import FeedbackError, submit_feedback


class FeedbackRoute(APIRoute):
    def get_route_handler(self):
        handler = super().get_route_handler()

        async def guarded(request: Request):
            try:
                return await handler(request)
            except RequestValidationError as error:
                # Reuse the application's sanitized validation response (no submitted input).
                response = await request.app.exception_handlers[RequestValidationError](
                    request, error
                )
                response.headers["Cache-Control"] = "no-store"
                return response
            except HTTPException as error:
                error.headers = {**(error.headers or {}), "Cache-Control": "no-store"}
                raise
            except SQLAlchemyError:
                # Include authentication/database dependency failures, not only writes.
                # Never expose SQL parameters (feedback text) in responses or logs.
                return JSONResponse(
                    status_code=503,
                    content={"detail": "Feedback persistence unavailable"},
                    headers={"Cache-Control": "no-store"},
                )

        return guarded


router = APIRouter(prefix="/feedback", tags=["feedback"], route_class=FeedbackRoute)


@router.get(
    "",
    response_model=FeedbackPage,
    responses={
        401: {"description": "Authentication required"},
        503: {"description": "Persistence unavailable"},
    },
)
def history(
    response: Response,
    limit: int = Query(20, ge=1, le=50),
    offset: int = Query(0, ge=0),
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> FeedbackPage:
    response.headers["Cache-Control"] = "no-store"
    rows = list(
        session.scalars(
            select(UserFeedback)
            .where(UserFeedback.user_id == user.id)
            .order_by(UserFeedback.submitted_at.desc(), UserFeedback.id.desc())
            .offset(offset)
            .limit(limit + 1)
        )
    )
    return FeedbackPage(
        items=[FeedbackDetail.model_validate(row) for row in rows[:limit]],
        next_offset=offset + limit if len(rows) > limit else None,
    )


@router.get(
    "/{feedback_id}",
    response_model=FeedbackDetail,
    responses={
        401: {"description": "Authentication required"},
        404: {"description": "Feedback not found"},
        503: {"description": "Persistence unavailable"},
    },
)
def detail(
    feedback_id: UUID,
    response: Response,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> FeedbackDetail:
    response.headers["Cache-Control"] = "no-store"
    row = session.scalar(
        select(UserFeedback).where(UserFeedback.id == feedback_id, UserFeedback.user_id == user.id)
    )
    if row is None:
        raise HTTPException(404, "Feedback not found")
    return FeedbackDetail.model_validate(row)


@router.post(
    "",
    response_model=FeedbackReceipt,
    status_code=201,
    responses={
        200: {"model": FeedbackReceipt, "description": "Original receipt on retry"},
        401: {"description": "Authentication required"},
        409: {"description": "Request ID reused for different content"},
        429: {"description": "Account submission limit reached"},
        503: {"description": "Persistence unavailable"},
    },
)
def submit(
    payload: FeedbackSubmission,
    response: Response,
    user: User = Depends(get_current_user),
    session: Session = Depends(get_session),
) -> FeedbackReceipt:
    response.headers["Cache-Control"] = "no-store"
    try:
        receipt, created = submit_feedback(session, user.id, payload)
    except FeedbackError as error:
        headers = {"Cache-Control": "no-store"}
        if error.retry_after is not None:
            headers["Retry-After"] = str(error.retry_after)
        if error.status == 401:
            headers["WWW-Authenticate"] = "Bearer"
        raise HTTPException(error.status, str(error), headers=headers) from None
    response.status_code = 201 if created else 200
    return receipt
