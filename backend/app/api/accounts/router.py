import hmac
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.dependencies import get_session
from app.db.models.accounts import EmailVerificationCode, User, UserSession
from app.db.models.agent import AgentMessage, AgentSession, AgentUserUsage
from app.db.models.favorite import ActivityFavorite
from app.db.models.feedback import FeedbackEvent, UserFeedback
from app.db.models.profile import UserInterest, UserProfile
from app.schemas.accounts import (
    AccountDeletionRequest,
    EmailRequest,
    LoginRequest,
    PasswordChangeRequest,
    PasswordResetRequest,
    RegistrationRequest,
    SessionResponse,
    UserResponse,
)
from app.services.accounts import throttle
from app.services.accounts.auth import (
    CODE_MAX_ATTEMPTS,
    CODE_PURPOSE_PASSWORD_RESET,
    CODE_PURPOSE_REGISTER,
    authenticated_user,
    code_digest,
    create_session,
    get_test_user,
    issue_code,
    lock_code_requests,
    password_hash,
    test_login_enabled,
    token_digest,
    utcnow,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["accounts"])
bearer = HTTPBearer(auto_error=False)
GENERIC_CODE_MESSAGE = "If the address can be registered, a verification code will be sent."
GENERIC_RESET_CODE_MESSAGE = "If the address is registered, a password reset code will be sent."


@router.post("/email-codes", status_code=status.HTTP_202_ACCEPTED)
def send_email_code(
    payload: EmailRequest, session: Session = Depends(get_session)
) -> dict[str, str]:
    if session.scalar(select(User.id).where(User.email == payload.email)) is not None:
        return {"message": GENERIC_CODE_MESSAGE}
    try:
        if not issue_code(session, payload.email):
            return {"message": GENERIC_CODE_MESSAGE}
    except Exception as exc:
        session.rollback()
        raise HTTPException(status_code=503, detail="Email delivery is unavailable") from exc
    return {"message": GENERIC_CODE_MESSAGE}


@router.post("/register", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
def register(
    payload: RegistrationRequest,
    response: Response,
    session: Session = Depends(get_session),
) -> SessionResponse:
    if session.scalar(select(User.id).where(User.email == payload.email)) is not None:
        raise HTTPException(status_code=409, detail="Email is already registered")
    code_record = session.scalar(
        select(EmailVerificationCode)
        .where(
            EmailVerificationCode.email == payload.email,
            EmailVerificationCode.purpose == CODE_PURPOSE_REGISTER,
            EmailVerificationCode.consumed_at.is_(None),
            EmailVerificationCode.expires_at > utcnow(),
            EmailVerificationCode.attempts < CODE_MAX_ATTEMPTS,
        )
        .order_by(EmailVerificationCode.created_at.desc())
    )
    if code_record is None:
        raise HTTPException(status_code=400, detail="Verification code is invalid or expired")
    if not hmac.compare_digest(code_record.code_hash, code_digest(payload.code, code_record.salt)):
        code_record.attempts += 1
        session.commit()
        raise HTTPException(status_code=400, detail="Verification code is invalid or expired")

    now = utcnow()
    code_record.consumed_at = now
    user = User(
        id=uuid4(),
        email=payload.email,
        password_hash=password_hash(payload.password),
        created_at=now,
    )
    session.add(user)
    try:
        session.flush()
        token, expires_in = create_session(session, user, remember=False)
    except IntegrityError as exc:
        session.rollback()
        raise HTTPException(status_code=409, detail="Email is already registered") from exc
    response.headers["Cache-Control"] = "no-store"
    return SessionResponse(
        access_token=token, expires_in=expires_in, user=UserResponse.model_validate(user)
    )


@router.post(
    "/login",
    response_model=SessionResponse,
    responses={429: {"description": "Authentication cooldown; see Retry-After"}},
)
def login(
    payload: LoginRequest,
    response: Response,
    request: Request,
    session: Session = Depends(get_session),
) -> SessionResponse:
    throttle.admit_source(session, "login", throttle.source(request))
    if not payload.email and not payload.password:
        if not test_login_enabled():
            raise HTTPException(status_code=403, detail="Test login is disabled")
        user = get_test_user(session)
    else:
        attempt = throttle.admit_account(session, "login", payload.email)
        # Serialize password verification + session creation with password changes.
        # A login verified before a change must not mint a fresh token afterwards.
        user = session.scalar(select(User).where(User.email == payload.email).with_for_update())
        valid = (
            verify_password(payload.password, user.password_hash)
            if user
            else verify_password(
                payload.password, "scrypt$00000000000000000000000000000000$" + "00" * 64
            )
        )
        if user is None or not valid:
            throttle.failed(session, attempt)
            raise HTTPException(status_code=401, detail="Email or password is incorrect")
        throttle.succeeded(session, attempt)
    token, expires_in = create_session(session, user, payload.remember)
    response.headers["Cache-Control"] = "no-store"
    return SessionResponse(
        access_token=token, expires_in=expires_in, user=UserResponse.model_validate(user)
    )


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: Session = Depends(get_session),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=401,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = authenticated_user(session, credentials.credentials)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail="Session is invalid or expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    request.state.user = user
    return user


@router.get("/me", response_model=UserResponse)
def me(response: Response, user: User = Depends(get_current_user)) -> UserResponse:
    response.headers["Cache-Control"] = "no-store"
    return UserResponse.model_validate(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: Session = Depends(get_session),
    _user: User = Depends(get_current_user),
) -> Response:
    if credentials is not None:
        record = session.scalar(
            select(UserSession).where(
                UserSession.token_hash == token_digest(credentials.credentials)
            )
        )
        if record is not None:
            record.revoked_at = datetime.now(UTC)
            session.commit()
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post(
    "/password",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        400: {"description": "Current password is incorrect"},
        401: {"description": "Authentication required or session invalid"},
        503: {"description": "Database is not configured"},
        429: {"description": "Password-check cooldown; see Retry-After"},
    },
)
def change_password(
    payload: PasswordChangeRequest,
    response: Response,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
    request: Request = None,
) -> Response:
    """修改密码：校验当前密码后更新，并撤销该账号的其他有效会话。"""

    throttle.admit_source(session, "password", throttle.source(request))
    attempt = throttle.admit_account(session, "password", user.email)

    # Authentication dependencies may have read an older password/session before
    # waiting for another change. Refresh under the account lock, then recheck.
    user = session.scalar(
        select(User)
        .where(User.id == user.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    current_hash = token_digest(credentials.credentials) if credentials is not None else None
    current_session = (
        session.scalar(
            select(UserSession.id)
            .where(
                UserSession.user_id == user.id,
                UserSession.token_hash == current_hash,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > utcnow(),
            )
            .with_for_update()
        )
        if user is not None and current_hash is not None
        else None
    )
    if current_session is None:
        raise HTTPException(
            status_code=401,
            detail="Session is invalid or expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if not user.password_hash.startswith("scrypt$") or not verify_password(
        payload.current_password, user.password_hash
    ):
        throttle.failed(session, attempt)
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    throttle.succeeded(session, attempt)
    user.password_hash = password_hash(payload.new_password)
    session.execute(
        update(UserSession)
        .where(
            UserSession.user_id == user.id,
            UserSession.token_hash != current_hash,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=utcnow())
    )
    session.commit()
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.post("/password-reset/codes", status_code=status.HTTP_202_ACCEPTED)
def send_password_reset_code(
    payload: EmailRequest, session: Session = Depends(get_session)
) -> dict[str, str]:
    """Identical issuance and delivery for all valid campus mailboxes."""
    try:
        if not issue_code(session, payload.email, CODE_PURPOSE_PASSWORD_RESET):
            return {"message": GENERIC_RESET_CODE_MESSAGE}
    except Exception as exc:
        session.rollback()
        raise HTTPException(status_code=503, detail="Email delivery is unavailable") from exc
    return {"message": GENERIC_RESET_CODE_MESSAGE}


@router.post(
    "/password-reset",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        400: {"description": "Verification code is invalid, expired or already used"},
        422: {"description": "New password does not meet the requirements"},
        503: {"description": "Database is not configured"},
    },
)
def reset_password(
    payload: PasswordResetRequest,
    response: Response,
    session: Session = Depends(get_session),
) -> Response:
    """忘记密码：邮箱验证码校验通过后更新密码并撤销该账号全部会话。"""

    lock_code_requests(session, payload.email, CODE_PURPOSE_PASSWORD_RESET)
    user = session.scalar(
        select(User)
        .where(User.email == payload.email)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is None:
        code_digest(payload.code, "00" * 16)
        raise HTTPException(status_code=400, detail="Verification code is invalid or expired")
    code_record = session.scalar(
        select(EmailVerificationCode)
        .where(
            EmailVerificationCode.email == payload.email,
            EmailVerificationCode.purpose == CODE_PURPOSE_PASSWORD_RESET,
            EmailVerificationCode.consumed_at.is_(None),
            EmailVerificationCode.expires_at > utcnow(),
            EmailVerificationCode.attempts < CODE_MAX_ATTEMPTS,
        )
        .order_by(EmailVerificationCode.created_at.desc())
    )
    if code_record is None:
        code_digest(payload.code, "00" * 16)
        raise HTTPException(status_code=400, detail="Verification code is invalid or expired")
    if not hmac.compare_digest(code_record.code_hash, code_digest(payload.code, code_record.salt)):
        code_record.attempts += 1
        session.commit()
        raise HTTPException(status_code=400, detail="Verification code is invalid or expired")

    now = utcnow()
    code_record.consumed_at = now
    user.password_hash = password_hash(payload.new_password)
    session.execute(
        update(EmailVerificationCode)
        .where(
            EmailVerificationCode.email == payload.email,
            EmailVerificationCode.purpose == CODE_PURPOSE_PASSWORD_RESET,
            EmailVerificationCode.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )
    session.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=now)
    )
    session.commit()
    response.status_code = status.HTTP_204_NO_CONTENT
    return response


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    payload: AccountDeletionRequest,
    response: Response,
    session: Session = Depends(get_session),
    user: User = Depends(get_current_user),
) -> Response:
    """注销账号：密码二次确认后删除账户及其会话、资料与验证码。"""

    if not user.password_hash.startswith("scrypt$") or not verify_password(
        payload.password, user.password_hash
    ):
        raise HTTPException(status_code=400, detail="Password is incorrect")
    # Lock the account before quota creation/deletion, including first Agent use.
    if session.scalar(select(User.id).where(User.id == user.id).with_for_update()) is None:
        raise HTTPException(status_code=401, detail="Session is invalid or expired")
    # Match Agent admission/finalization: usage first, then conversations.
    session.execute(
        delete(FeedbackEvent).where(
            FeedbackEvent.feedback_id.in_(
                select(UserFeedback.id).where(UserFeedback.user_id == user.id)
            )
        )
    )
    session.execute(delete(UserFeedback).where(UserFeedback.user_id == user.id))
    from app.db.models import ArticleFavorite, UserNotice, UserPreference

    session.execute(delete(UserNotice).where(UserNotice.user_id == user.id))
    session.execute(delete(UserPreference).where(UserPreference.user_id == user.id))
    session.execute(delete(ArticleFavorite).where(ArticleFavorite.user_id == user.id))
    session.execute(delete(ActivityFavorite).where(ActivityFavorite.user_id == user.id))
    session.execute(delete(AgentUserUsage).where(AgentUserUsage.user_id == user.id))
    session.execute(
        delete(AgentMessage).where(
            AgentMessage.session_id.in_(
                select(AgentSession.id).where(AgentSession.user_id == user.id)
            )
        )
    )
    session.execute(delete(AgentSession).where(AgentSession.user_id == user.id))
    session.execute(delete(UserSession).where(UserSession.user_id == user.id))
    session.execute(delete(UserInterest).where(UserInterest.user_id == user.id))
    session.execute(delete(UserProfile).where(UserProfile.user_id == user.id))
    session.execute(delete(EmailVerificationCode).where(EmailVerificationCode.email == user.email))
    session.delete(user)
    session.commit()
    response.status_code = status.HTTP_204_NO_CONTENT
    return response
