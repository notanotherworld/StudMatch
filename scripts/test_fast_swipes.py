import asyncio
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiogram.types import CallbackQuery

os.environ.setdefault('TESTING', '1')
os.environ.setdefault('BOT_TOKEN', '123456:TEST_FAST')
os.environ.setdefault('DATABASE_URL', 'sqlite+aiosqlite:///:memory:')
from bot.handlers import browse as b
from bot.middlewares import throttling as th


@pytest.mark.asyncio
@pytest.mark.parametrize('strict,ms', [('false', 500), ('true', 2000)])
async def test_atomic_callback_limit(strict, ms):
    redis = AsyncMock()
    redis.ttl.return_value = -2
    redis.exists.return_value = False
    redis.incr.return_value = 1
    redis.set.side_effect = [True, None]
    cb = MagicMock(spec=CallbackQuery)
    cb.from_user = SimpleNamespace(id=1)
    cb.answer = AsyncMock()
    handler = AsyncMock()
    with patch.object(th, 'get_redis', return_value=redis), patch.object(
            th, 'get_system_setting', AsyncMock(return_value=strict)):
        limiter = th.CallbackThrottlingMiddleware(rate_limit=0.5)
        await asyncio.gather(*(limiter(handler, cb, {}) for _ in range(2)))
    handler.assert_awaited_once()
    assert redis.set.await_args_list[0].kwargs == {'nx': True, 'px': ms}


@pytest.mark.asyncio
@pytest.mark.parametrize('matched', [False, True])
async def test_swipe_does_not_wait_for_delivery_or_cleanup(monkeypatch, matched):
    from database import crud, session
    from bot.utils import multi_bot
    cb = AsyncMock()
    cb.data = 'swipe:like:2'
    cb.message.chat.id = 1
    user = SimpleNamespace(id=1, mode=b.ModeEnum.dating, is_active=True, profile=SimpleNamespace(name='A'))
    db = AsyncMock()
    db.scalar.return_value = None
    monkeypatch.setattr(b, 'contact_allowed', AsyncMock(return_value=True))
    monkeypatch.setattr(b, 'profile_allowed', AsyncMock(return_value=True))
    monkeypatch.setattr(b.visibility, 'allowed', AsyncMock(return_value=True))
    ready = asyncio.Event()
    slow = asyncio.Event()
    started = asyncio.Event()
    async def notify(*args, **kwargs):
        started.set()
        assert kwargs.get('db') is not db
        await slow.wait()
    async def card(*args, **kwargs):
        ready.set()
    async def save(*args, **kwargs):
        assert cb.answer.await_count == 1
        kwargs['effects'].changed = True
        return matched
    cb.message.delete.side_effect = slow.wait
    monkeypatch.setattr(crud, 'track_daily_quest_event', AsyncMock())
    monkeypatch.setattr(b, 'get_user', AsyncMock(return_value=user))
    monkeypatch.setattr(b, 'get_match_between_users', AsyncMock(return_value=SimpleNamespace(id=5) if matched else None))
    monkeypatch.setattr(b, 'create_swipe', save)
    monkeypatch.setattr(b, 'send_next_card', card)
    monkeypatch.setattr(b, 'send_like_notification', notify)
    monkeypatch.setattr(multi_bot, 'send_message_to_user', notify)
    monkeypatch.setattr(session, 'AsyncSessionLocal', MagicMock(return_value=AsyncMock()))
    monkeypatch.setattr('database.alert_center.immediate', AsyncMock(return_value=True))
    try:
        await asyncio.wait_for(b.swipe_callback(cb, user, db), 1)
        await asyncio.wait_for(started.wait(), 1)
        assert ready.is_set()
        cb.answer.assert_awaited_once()
    finally:
        slow.set()
        await asyncio.sleep(0)
        await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_bulk_yields_to_activity(monkeypatch):
    from bot.services import interactive
    redis = AsyncMock()
    redis.exists.side_effect = [1, 0]
    monkeypatch.setattr(th, 'get_redis', lambda: redis)
    with patch('asyncio.sleep', new_callable=AsyncMock) as sleep:
        await interactive.yield_to_users()
        sleep.assert_awaited_once()


@pytest.mark.asyncio
async def test_prepared_ids_rechecked():
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from sqlalchemy import event
    from database.models import Base, User, Profile
    from database.crud import get_next_profile
    engine = create_async_engine('sqlite+aiosqlite://')
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            for i in range(1, 5):
                db.add(User(id=i, is_active=True, mode=b.ModeEnum.dating))
                db.add(Profile(user_id=i, name='Anna', gender='male' if i == 1 else 'female',
                               target_gender='female' if i == 1 else 'male', is_visible=True,
                               is_complete=True, avatar_file_id='photo'))
            await db.commit()
            selects = []
            event.listen(engine.sync_engine, 'before_cursor_execute',
                         lambda c, cur, sql, *args: selects.append(sql) if sql.startswith('SELECT') else None)
            ids = []
            first = await get_next_profile(db, 1, prepared=ids)
            assert len(ids) == 2 and first.user_id not in ids
            assert first.user.privacy is None and first.user.university is None
            assert len(selects) <= 4
            hidden, eligible = ids
            from sqlalchemy import update
            await db.execute(update(Profile).where(Profile.user_id == hidden).values(is_visible=False))
            await db.commit()
            next_card = await get_next_profile(db, 1, exclude_ids=[first.user_id], prepared=ids)
            assert next_card.user_id == eligible
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_double_click_while_first_is_saving(monkeypatch):
    from database import crud
    cb = AsyncMock()
    cb.data = 'swipe:superlike:2'
    user = SimpleNamespace(id=1, mode=b.ModeEnum.dating, superlike_balance=2)
    db = AsyncMock()
    db.scalar.return_value = None
    monkeypatch.setattr(b, 'contact_allowed', AsyncMock(return_value=True))
    monkeypatch.setattr(b, 'profile_allowed', AsyncMock(return_value=True))
    monkeypatch.setattr(b.visibility, 'allowed', AsyncMock(return_value=True))
    entered, finish = asyncio.Event(), asyncio.Event()
    async def save(*args, **kwargs):
        entered.set()
        await finish.wait()
        return False
    paid_save = AsyncMock(side_effect=save)
    monkeypatch.setattr(b, 'create_swipe', paid_save)
    monkeypatch.setattr(b, '_deliver_like', AsyncMock())
    monkeypatch.setattr(b, 'send_next_card', AsyncMock())
    monkeypatch.setattr(crud, 'track_daily_quest_event', AsyncMock())
    first = asyncio.create_task(b.swipe_callback(cb, user, db))
    await asyncio.wait_for(entered.wait(), 1)
    try:
        await asyncio.wait_for(b.swipe_callback(cb, user, db), 0.3)
    finally:
        finish.set()
        await first
    paid_save.assert_awaited_once()
    assert paid_save.await_args.kwargs['charge']
