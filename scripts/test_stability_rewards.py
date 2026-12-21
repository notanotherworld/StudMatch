"""One Moscow stipend across clients, independently of quest collection."""
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from database import crud
from database.models import EconomyTransaction, User, SwipeAction
from scripts.test_skip_cooldown import deck
from web.routers import webapp as api
from bot.handlers.quests import _render_quests_main

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize('first', ['manual', 'quest', 'swipe'])
async def test_one_weekly_bonus(deck, first):
    db, clock = deck
    user = await db.get(User, 1)
    user.streak_days = 6
    user.last_streak_date = clock.instant - timedelta(days=2)
    user.streak_freeze_count = 1
    user.credits_balance = user.superlike_balance = 0
    await db.commit()
    if first == 'manual':
        assert (await crud.claim_daily_streak(db, 1))[3] == 24
    if first == 'quest':
        await crud.track_daily_quest_event(db, 1, 'chat_1')
        assert user.credits_balance == 24
    for uid in range(2, 7):
        if uid > 2:
            db.add(User(id=uid))
            await db.commit()
        await crud.create_swipe(db, 1, uid, SwipeAction.skip)
        await crud.create_swipe(db, 1, uid, SwipeAction.skip)
        assert user.today_swipes_count == uid - 1
    assert (user.streak_days, user.superlike_balance, user.streak_freeze_count) == (7, 1, 0)
    assert not (await crud.claim_daily_streak(db, 1))[0]
    await crud.track_daily_quest_event(db, 1, 'chat_1')
    assert (await crud.claim_daily_quest(db, 1, 'chat_1'))[2] == 8
    assert not (await crud.claim_daily_quest(db, 1, 'chat_1'))[0]
    assert user.credits_balance == 32
    assert sorted(await db.scalars(select(EconomyTransaction.tx_type))) == ['quest', 'streak']
    quests = await crud.get_or_create_daily_quests(db, 1)
    assert next(q.current_progress for q in quests if q.quest_key == 'swipes_15') == 5


@pytest.mark.parametrize('gap, freezes, reward', [(2, 0, 4), (2, 1, 24), (3, 1, 4)])
async def test_preview(deck, gap, freezes, reward):
    db, clock = deck
    clock.instant = datetime(2026, 1, 2, 21, tzinfo=timezone.utc)
    user = await db.get(User, 1)
    user.last_streak_date = clock.instant - timedelta(days=gap-1, seconds=1)
    user.streak_days, user.streak_freeze_count = 6, freezes
    await db.commit()
    _, kb = await _render_quests_main(user, db)
    assert f"+{reward} 🎓" in next(b.text for row in kb.inline_keyboard for b in row if b.callback_data == 'quests:claim_streak')
    assert (await api.webapp_economy_overview(user, db))['today_streak_reward'] == reward
    assert user.streak_freeze_count == freezes
    assert (await crud.claim_daily_streak(db, 1))[3] == reward


async def test_bot_then_mini_app(deck, monkeypatch):
    from bot.handlers import browse
    db, clock = deck
    user = await db.get(User, 1)
    clock.instant = datetime.now(timezone.utc)
    cb = AsyncMock()
    cb.data = 'swipe:skip:2'
    monkeypatch.setattr(browse, 'send_next_card', AsyncMock())
    monkeypatch.setattr(api, 'check_webapp_rate_limit', AsyncMock())
    for _ in range(2):
        await browse.router.callback_query.trigger(cb, user=user, db=db)
    assert user.today_swipes_count == 1
    reply = await api.webapp_swipe(api.WebAppSwipeRequest(target_id=2, action='like'), user, db)
    assert reply['streak_event']['today_swipes'] == 1
    quests = await crud.get_or_create_daily_quests(db, 1)
    assert next(q.current_progress for q in quests if q.quest_key == 'swipes_15') == 1


async def test_midnight_job_preserves_new_progress(deck):
    db, clock = deck
    clock.instant = datetime(2026, 1, 2, 21, 1, tzinfo=timezone.utc)
    user = await db.get(User, 1)
    user.last_streak_date = clock.instant - timedelta(days=3)
    user.streak_days, user.streak_freeze_count = 6, 1
    await db.commit()
    await crud.create_swipe(db, 1, 2, SwipeAction.skip)
    clock.instant += timedelta(minutes=4)
    await crud.process_daily_streak_expiration(db)
    assert (user.today_swipes_count, user.streak_freeze_count) == (1, 1)
    assert (await crud.claim_daily_streak(db, 1))[3] == 4


async def test_weekly_balance_in_swipe_response(deck, monkeypatch):
    db, clock = deck
    user = await db.get(User, 1)
    user.last_streak_date = clock.instant - timedelta(days=1)
    user.streak_days, user.superlike_balance = 6, 0
    user.last_activity_date, user.today_swipes_count = clock.instant, 4
    await db.commit()
    monkeypatch.setattr(api, 'check_webapp_rate_limit', AsyncMock())
    reply = await api.webapp_swipe(api.WebAppSwipeRequest(target_id=2, action='skip'), user, db)
    assert reply['streak_event']['reward_credits'] == 24
    assert reply['superlike_balance'] == 1


async def test_manual_races_fifth_swipe_and_quest(tmp_path):
    import asyncio
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from database.models import Base

    engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path.as_posix()}/stipend.db')
    gate = asyncio.Barrier(3)

    async def race(action, *args):
        async with AsyncSession(engine, expire_on_commit=False) as db:
            stale = await db.get(User, 1)
            await gate.wait()
            await action(db, stale.id, *args)

    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSession(engine) as db:
            now = datetime.now(timezone.utc)
            db.add_all([User(id=1, streak_days=6, last_streak_date=now - timedelta(days=1),
                             today_swipes_count=4, last_activity_date=now), User(id=2)])
            await db.commit()
        await asyncio.gather(race(crud.claim_daily_streak),
                             race(crud.create_swipe, 2, SwipeAction.skip),
                             race(crud.track_daily_quest_event, 'chat_1'))
        async with AsyncSession(engine, expire_on_commit=False) as db:
            assert (await crud.claim_daily_quest(db, 1, 'chat_1'))[2] == 8
            user = await db.get(User, 1)
            assert (user.today_swipes_count, user.streak_days) == (5, 7)
            assert (user.credits_balance, user.superlike_balance) == (32, 1)
            assert sorted(await db.scalars(select(EconomyTransaction.amount))) == [8, 24]
    finally:
        await engine.dispose()
