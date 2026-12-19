"""Profile deck regression tests; never connect to the configured database."""
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from database import crud
from database.models import Base, ModeEnum, Profile, Swipe, SwipeAction, User


@pytest_asyncio.fixture
async def deck(monkeypatch):
    class Clock(datetime):
        instant = datetime(2026, 1, 1, tzinfo=timezone.utc)

        @classmethod
        def now(cls, tz=None):
            return cls.instant

    monkeypatch.setattr(crud, "datetime", Clock)
    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSession(engine, expire_on_commit=False) as db:
        for uid in (1, 2):
            db.add(User(id=uid, is_active=True))
            db.add(Profile(user_id=uid, name=str(uid), is_complete=True,
                           career_is_complete=True, is_visible=True, avatar_file_id="photo"))
        await db.commit()
        yield db, Clock
    await engine.dispose()


@pytest.mark.asyncio
async def test_cooldown_boundaries(deck):
    db, clock = deck
    assert (await crud.get_next_profile(db, 1)).user_id == 2
    for days in (1, 3, 7, 30, 30):
        await crud.create_swipe(db, 1, 2, SwipeAction.skip)
        assert await crud.get_next_profile(db, 1, prepared=[2]) is None
        clock.instant += timedelta(days=days, seconds=-1)
        assert await crud.get_next_profile(db, 1) is None
        clock.instant += timedelta(seconds=1)
        assert (await crud.get_next_profile(db, 1)).user_id == 2


@pytest.mark.asyncio
async def test_manual_review(deck):
    db, clock = deck
    assert await crud.get_next_profile(db, 1, skipped_only=True) is None
    await crud.create_swipe(db, 1, 2, SwipeAction.skip)
    assert (await crud.get_next_profile(db, 1, skipped_only=True)).user_id == 2
    assert await crud.get_next_profile(db, 1, skipped_only=True, exclude_ids=[2]) is None
    assert await crud.get_next_profile(db, 1, ModeEnum.career, skipped_only=True) is None
    assert (await crud.get_next_profile(db, 1, ModeEnum.career)).user_id == 2
    await crud.create_swipe(db, 1, 2, SwipeAction.like)
    assert await crud.get_next_profile(db, 1, skipped_only=True) is None


@pytest.mark.asyncio
async def test_duplicate_and_newer_like(deck):
    db, clock = deck
    await crud.create_swipe(db, 1, 2, SwipeAction.skip)
    clock.instant += timedelta(seconds=1)
    await crud.create_swipe(db, 1, 2, SwipeAction.skip)
    assert await db.scalar(select(Swipe.skip_count)) == 1
    assert (await db.scalar(select(Swipe.created_at))).replace(tzinfo=timezone.utc) == (
        clock.instant - timedelta(seconds=1)
    )
    await crud.create_swipe(db, 2, 1, SwipeAction.like)
    assert (await crud.get_next_profile(db, 1)).user_id == 2
    await crud.create_swipe(db, 1, 2, SwipeAction.skip)
    assert await crud.get_next_profile(db, 1) is None
    assert await db.scalar(select(Swipe.skip_count).where(Swipe.from_user_id == 1)) == 2


@pytest.mark.asyncio
async def test_project_skip_is_not_profile_history(deck):
    from database.models import Project

    db, _ = deck
    p = Project(user_id=2, title='Demo', pitch='Test', description='Test')
    db.add(p)
    await db.commit()
    await crud.create_swipe(db, 1, 2, SwipeAction.skip, ModeEnum.projects, to_project_id=p.id)
    assert await db.scalar(select(Swipe.action).where(Swipe.to_project_id == p.id)) == SwipeAction.skip
    assert await crud.get_next_profile(db, 1, skipped_only=True) is None
    assert (await crud.get_next_profile(db, 1)).user_id == 2
