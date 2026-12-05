"""Password changes must revalidate facts read before an account lock."""

import asyncio
from threading import Barrier
from uuid import uuid4

import httpx
import pytest
from fastapi import Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from test_accounts import client as client_fixture
from test_accounts import database as database_fixture

from app.api.accounts.router import bearer, change_password, get_current_user
from app.db.dependencies import get_session
from app.db.models.accounts import User
from app.db.session import Database
from app.main import app
from app.schemas.accounts import PasswordChangeRequest
from app.services.accounts.auth import create_session, password_hash, utcnow

OLD_PASSWORD = "test-old-password"
NEW_PASSWORD = "test-new-password"
client = client_fixture
database = database_fixture


def account_sessions(database):
    with database.session_factory() as session:
        user = User(
            id=uuid4(),
            email="password-test@pku.edu.cn",
            password_hash=password_hash(OLD_PASSWORD),
            created_at=utcnow(),
        )
        session.add(user)
        first, _ = create_session(session, user, False)
        second, _ = create_session(session, user, False)
        return user.id, first, second


@pytest.mark.anyio
@pytest.mark.parametrize("same_session", [True, False])
async def test_password_change_rechecks_stale_dependency(client, database, same_session):
    identity, first, second = account_sessions(database)
    with database.session_factory() as stale:
        user = stale.get(User, identity)
        result = await client.post(
            "/auth/password",
            headers={"Authorization": f"Bearer {first if same_session else second}"},
            json={"current_password": OLD_PASSWORD, "new_password": NEW_PASSWORD},
        )
        assert result.status_code == 204
        with pytest.raises(HTTPException) as error:
            change_password(
                PasswordChangeRequest(
                    current_password=OLD_PASSWORD, new_password="test-late-password"
                ),
                Response(),
                HTTPAuthorizationCredentials(scheme="Bearer", credentials=first),
                stale,
                user,
            )
        assert error.value.status_code == (400 if same_session else 401)
        if not same_session:
            assert error.value.headers == {"WWW-Authenticate": "Bearer"}


@pytest.fixture
def postgres_database(request, tmp_path, monkeypatch):
    if not request.config.getoption("--local-postgres"):
        pytest.skip("Use --local-postgres for real password-change locking")
    from app.db.local import local_database

    with local_database(tmp_path / "postgres") as url:
        database = Database(url)
        monkeypatch.setattr(app.state, "database", database)
        try:
            yield database
        finally:
            database.close()


@pytest.mark.anyio
@pytest.mark.parametrize("same_session", [True, False])
async def test_concurrent_password_changes_keep_one_current_session(
    postgres_database, monkeypatch, same_session
):
    _, first, second = account_sessions(postgres_database)
    gate = Barrier(2)

    def read_before_lock(
        request: Request,
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
        session: Session = Depends(get_session),
    ):
        user = get_current_user(request, credentials, session)
        gate.wait(timeout=15)
        return user

    monkeypatch.setitem(app.dependency_overrides, get_current_user, read_before_lock)
    tokens = [first, first if same_session else second]
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        results = await asyncio.gather(
            *[
                client.post(
                    "/auth/password",
                    headers={"Authorization": f"Bearer {token}"},
                    json={
                        "current_password": OLD_PASSWORD,
                        "new_password": f"test-new-password-{index}",
                    },
                )
                for index, token in enumerate(tokens)
            ]
        )
        assert sorted(response.status_code for response in results) == [
            204,
            400 if same_session else 401,
        ]
        # The override only coordinates those first two requests.
        monkeypatch.delitem(app.dependency_overrides, get_current_user)
        statuses = [
            (await client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})).status_code
            for token in [first, second]
        ]
        assert sorted(statuses) == [200, 401]
