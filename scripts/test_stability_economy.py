"""Disposable SQLite checks for paid swipes and retries."""
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from scripts.test_skip_cooldown import deck
from scripts.test_application_domain import project
from database import crud
from database.models import User, Swipe, Profile
from web.routers import webapp as api
from bot.handlers import browse

pytestmark = pytest.mark.asyncio


async def setup_sender(deck, monkeypatch):
    db, clock = deck
    clock.instant = datetime.now(timezone.utc)
    user = await db.get(User, 1)
    user.superlike_balance = 2
    await db.commit()
    monkeypatch.setattr(api, 'check_webapp_rate_limit', AsyncMock())
    return db, user


async def test_repeat(deck, monkeypatch):
    db, user = await setup_sender(deck, monkeypatch)
    payload = api.WebAppSwipeRequest(target_id=2, action='skip')
    for _ in range(2):
        reply = await api.webapp_swipe(payload, user, db)
        assert reply['streak_event']['today_swipes'] == 1
    assert await db.scalar(select(Swipe.skip_count)) == 1


@pytest.mark.parametrize('transfer', [False, True])
async def test_rating_write_failure(deck, monkeypatch, transfer):
    db, user = await setup_sender(deck, monkeypatch)
    await db.execute(text("CREATE TRIGGER broken BEFORE UPDATE OF rating_score ON profiles "
                          "BEGIN SELECT RAISE(ABORT, 'rating failed'); END"))
    await db.commit()
    with pytest.raises(IntegrityError, match='rating failed'):
        if transfer:
            await crud.transfer_superlike_rating(db, 1, 2)
        else:
            await api.webapp_swipe(api.WebAppSwipeRequest(target_id=2, action='superlike'), user, db)
    await db.rollback()
    assert await db.scalar(select(User.superlike_balance).where(User.id == 1)) == 2
    assert await db.scalar(select(Swipe.id)) is None


async def test_bot_project_single_debit(deck, monkeypatch):
    db, user = await setup_sender(deck, monkeypatch)
    item = await project(db)
    cb = AsyncMock()
    cb.data = f'pswipe:superlike:{item.id}'
    monkeypatch.setattr(browse, 'send_next_card', AsyncMock())
    for _ in range(2):
        await browse.router.callback_query.trigger(cb, user=user, db=db)
    assert await db.scalar(select(User.superlike_balance).where(User.id == 1)) == 1
    assert await db.scalar(select(Profile.rating_score).where(Profile.user_id == 2)) == 1


async def test_two_connections_one_paid_swipe(monkeypatch, tmp_path):
    import asyncio
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
    from database.models import Base

    engine = create_async_engine(f'sqlite+aiosqlite:///{tmp_path.as_posix()}/race.db')
    monkeypatch.setattr(api, 'check_webapp_rate_limit', AsyncMock())
    gate = asyncio.Barrier(2)

    async def swipe():
        async with AsyncSession(engine, expire_on_commit=False) as db:
            user = await db.get(User, 1)
            await gate.wait()
            try:
                reply = await api.webapp_swipe(api.WebAppSwipeRequest(target_id=2, action='superlike'), user, db)
                assert reply['superlike_balance'] == 1
                return True
            except api.HTTPException as exc:
                assert exc.status_code == 400 and 'уже' in exc.detail
                return False

    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSession(engine) as db:
            db.add_all([User(id=1, superlike_balance=2), User(id=2),
                        Profile(user_id=2, name='Target', is_visible=True, is_complete=True, avatar_file_id='photo')])
            await db.commit()
        assert sorted(await asyncio.gather(swipe(), swipe())) == [False, True]
        async with AsyncSession(engine) as db:
            user = await db.get(User, 1)
            assert (user.superlike_balance, user.today_swipes_count) == (1, 1)
            assert await db.scalar(select(Profile.rating_score)) == 1
            assert len((await db.scalars(select(Swipe))).all()) == 1
    finally:
        await engine.dispose()


async def test_bot_profile_retry(deck, monkeypatch):
    db, user = await setup_sender(deck, monkeypatch)
    cb = AsyncMock()
    cb.data = 'swipe:superlike:2'
    monkeypatch.setattr(browse, 'send_next_card', AsyncMock())
    spawned = []
    monkeypatch.setattr(browse, 'spawn', lambda fn, *args, **kwargs: spawned.append(fn))
    for _ in range(2):
        await browse.router.callback_query.trigger(cb, user=user, db=db)
    assert spawned.count(browse._deliver_like) == 1
    assert await db.scalar(select(User.superlike_balance).where(User.id == 1)) == 1
    assert await db.scalar(select(Profile.rating_score).where(Profile.user_id == 2)) == 1
