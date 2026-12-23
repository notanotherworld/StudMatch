from unittest.mock import AsyncMock
import pytest
from scripts.test_webapp_signup import mini  # noqa: F401
from database import crud
from database.models import User
from bot.handlers import start

pytestmark = pytest.mark.asyncio


async def test_bot_consent_then_profile(mini, monkeypatch):
    _, sessions, _ = mini
    monkeypatch.setattr(start, '_after_consent', AsyncMock())
    async with sessions() as db:
        owner = User(id=402, consent_given=True)
        db.add(owner)
        await db.flush()
        user = await db.get(User, 401)
        user.referrer_id = owner.id
        await db.commit()
        state = AsyncMock()
        state.get_data.return_value = {}
        await start.consent_accepted(AsyncMock(), state, user, db)
        await db.refresh(user)
        assert user.consent_given and not user.referral_rewarded
        await crud.update_profile(db, 401, name='Оля', age=20, year=2, major='ИТ')
        await db.refresh(user)
        assert not user.referral_rewarded
        for _ in range(2):
            await crud.update_profile(db, 401, photos=['pic'], is_complete=True)
            await db.refresh(user)
            await db.refresh(owner)
            assert user.referral_rewarded and user.credits_balance == 30
            assert (owner.credits_balance, owner.superlike_balance) == (50, 3)
