from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import delete, select

from app.api.profile.router import _get_or_create_profile
from app.db.models import User, UserInterest, UserPreference
from app.schemas.preferences import Preferences
from app.schemas.profile import INTEREST_CATALOG


def read_preferences(session, user_id):
    row = session.get(UserPreference, user_id)
    return Preferences.model_validate(row.data if row else {})


def update_preferences(session, user_id, payload):
    changes = payload.model_dump(exclude_unset=True)
    if any(value is None for value in changes.values()):
        raise HTTPException(422, "Preference fields cannot be null")
    tags = changes.pop("interests", None)
    if tags is not None:
        if len(tags) != len(set(tags)) or any(tag not in INTEREST_CATALOG for tag in tags):
            raise HTTPException(422, "Use unique IDs from the interest catalogue")
        _get_or_create_profile(session, user_id)
    # Serialize partial writes and first preference creation for the same account.
    session.execute(select(User.id).where(User.id == user_id).with_for_update()).scalar_one()
    row = session.get(UserPreference, user_id, populate_existing=True)
    data = read_preferences(session, user_id).model_dump()
    data.update(changes)
    data = Preferences.model_validate(data).model_dump()
    if row is None:
        row = UserPreference(user_id=user_id, data=data, updated_at=datetime.now(UTC))
        session.add(row)
    else:
        row.data, row.updated_at = data, datetime.now(UTC)
    if tags is not None:
        session.execute(delete(UserInterest).where(UserInterest.user_id == user_id))
        session.add_all(UserInterest(user_id=user_id, tag=tag) for tag in tags)
    session.commit()
    return Preferences.model_validate(data)
