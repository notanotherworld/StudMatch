import asyncio
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database import crud
from database.models import AccountBlock, ChatMessage, Match, ModeEnum, Project, Swipe, SwipeAction, User
from database.session import Base
from web.routers import webapp as api


@pytest_asyncio.fixture
async def sessions(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'chat.db'}")
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with factory() as db:
            db.add_all(User(id=i) for i in range(1, 5))
            await db.commit()
        yield factory
    finally:
        await engine.dispose()


def pair(mode=ModeEnum.dating, other=2, project=None):
    return Match(user1_id=other, user2_id=1, mode=mode, project_id=project)


@pytest.mark.asyncio
@pytest.mark.parametrize('report', [False, True])
async def test_remove_personal_chat(sessions, report):
    async with sessions() as db:
        pid = uuid.uuid4()
        target = pair()
        keep = [pair(ModeEnum.career), pair(other=3), pair(project=pid)]
        db.add_all([target, *keep, Project(id=pid, user_id=2, title='P', pitch='P', description='P')])
        for mode, project in [(ModeEnum.dating, None), (ModeEnum.career, None), (ModeEnum.dating, pid)]:
            for a, b, action in [(1, 2, SwipeAction.like), (2, 1, SwipeAction.superlike)]:
                db.add(Swipe(from_user_id=a, to_user_id=b, mode=mode, action=action, to_project_id=project))
        await db.commit()
        student = await crud.get_user(db, 1)
        if report:
            await api.webapp_report_from_chat(str(target.id), api.ChatReportRequest(reason='spam'), student, db)
        else:
            await api.webapp_unmatch(str(target.id), student, db)
        assert len((await db.scalars(select(Swipe))).all()) == 4
        for uid in (1, 2):
            await crud.get_user_matches(db, uid, ModeEnum.dating)
            await crud.get_user_matches(db, uid)
        assert set(await db.scalars(select(Match.id))) == {m.id for m in keep}


@pytest.mark.asyncio
async def test_backfill_requires_same_mode_and_available_partners(sessions):
    async with sessions() as db:
        db.add_all([pair(other=3), pair(other=4), AccountBlock(owner_id=3, target_id=1)])
        (await db.get(User, 4)).deactivated = True
        db.add_all([Swipe(from_user_id=1, to_user_id=2, mode=ModeEnum.career, action=SwipeAction.like),
                    Swipe(from_user_id=2, to_user_id=1, mode=ModeEnum.dating, action=SwipeAction.like)])
        await db.commit()
        assert await crud.get_user_matches(db, 1) == []
        db.add(Swipe(from_user_id=2, to_user_id=1, mode=ModeEnum.career, action=SwipeAction.like))
        await db.commit()
        assert [(m.mode, u.id) for m, u in await crud.get_user_matches(db, 1)] == [(ModeEnum.career, 2)]
        assert await crud.get_user_matches(db, 4) == []


@pytest.mark.asyncio
async def test_concurrent_consent_and_retries(sessions, monkeypatch):
    events = []

    async def record(room, event):
        events.append(event)

    monkeypatch.setattr(api.chat_manager, 'broadcast_to_match', record)
    async with sessions() as db:
        match = pair()
        db.add(match)
        await db.commit()

    ready = asyncio.Barrier(2)

    async def approve(uid):
        async with sessions() as db:
            student = await crud.get_user(db, uid)
            stale = await db.get(Match, match.id)
            assert not stale.is_tg_unlocked
            await ready.wait()
            return await api.webapp_request_telegram(str(match.id), student, db)

    await asyncio.gather(approve(1), approve(2))
    async with sessions() as db:
        current = await db.get(Match, match.id)
        assert current.is_tg_unlocked and current.tg_unlocked_at
        for uid in (1, 2):
            result = await api.webapp_request_telegram(str(match.id), await crud.get_user(db, uid), db)
            assert result['is_tg_unlocked']
        assert sorted(await db.scalars(select(ChatMessage.msg_type))) == ['tg_approved', 'tg_request']
    assert len(events) == 2
    assert all((e['type'], e['user1_id'], e['user2_id']) == ('tg_approval_update', 2, 1) for e in events)


@pytest.mark.asyncio
async def test_consent_rechecks_contact_on_write(sessions):
    async with sessions() as db:
        match = pair()
        db.add_all([match, AccountBlock(owner_id=2, target_id=1)])
        await db.commit()
        assert await crud.approve_match_telegram(db, match.id, 1) == (None, False)
        assert not await db.scalar(select(ChatMessage.id))
