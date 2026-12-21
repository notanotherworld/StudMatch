import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from runpy import run_path
from sqlalchemy import create_engine
from types import SimpleNamespace

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy import select, text, update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database.models import Base, EconomyTransaction, Profile, User
from web.routers import webapp

URL = '/api/webapp/academy'
pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def sessions(tmp_path):
    engine = create_async_engine('sqlite+aiosqlite:///' + (tmp_path / 'academy.db').as_posix())
    factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with factory() as db:
            db.add_all([User(id=88, credits_balance=7), Profile(user_id=88)])
            await db.commit()
        yield factory
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def client(sessions):
    async def session():
        async with sessions() as db:
            yield db

    app = FastAPI()
    app.include_router(webapp.router)
    app.dependency_overrides[webapp.get_db] = session
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test') as http:
        assert (await http.get(URL)).status_code == 401
        app.dependency_overrides[webapp.get_current_student] = lambda: SimpleNamespace(id=88)
        yield http


async def register(sessions):
    async with sessions() as db:
        await db.execute(update(Profile).values(is_complete=True))
        await db.commit()


async def test_manual_start(client, sessions):
    await register(sessions)
    assert (await client.get(URL)).json() == dict(started=False, goals=[], completed=[],
        step='welcome', skipped=False, earned=0, awarded=0, balance=7)
    assert (await client.post(URL, json=dict(action='next', expected_step='goals'))).status_code == 409
    assert not (await client.get(URL)).json()['started']
    data = (await client.post(URL, json=dict(action='signup'))).json()
    assert data['completed'] == [2] and data['awarded'] == 5 and data['step'] == 'welcome'
    assert (await client.get(URL)).json()['started']


async def test_rewards(client, sessions):
    async def post(action, **kw):
        return await client.post(URL, json=dict(action=action, **kw))

    assert (await post('swipe')).status_code == 409
    assert (await post('next', completed=[10])).status_code == 422
    assert (await post('next')).json()['step'] == 'goals'
    assert (await post('goals', goals=['bogus'])).status_code == 422
    assert (await post('goals', goals=['browse','career'])).status_code == 422
    assert (await post('goals', goals=['career', 'projects'])).json()['step'] == 'swipe'
    assert (await post('skip')).json()['skipped']
    assert (await post('swipe')).status_code == 409
    assert not (await post('resume')).json()['skipped']
    assert (await post('swipe')).json()['step'] == 'match'
    state = (await post('next')).json()
    assert state['completed'] == [1, 3, 4] and state['earned'] == 0
    assert (await post('signup')).status_code == 409
    await register(sessions)
    results = await asyncio.gather(*(post('signup') for _ in range(4)))
    assert sorted(x.json()['awarded'] for x in results) == [0, 0, 0, 20]
    for step in ['tour_modes', 'tour_card', 'tour_actions', 'tour_filters', 'tour_nav']:
        state = (await post('next', expected_step=step)).json()
    assert state['step'] == 'done' and state['completed'] == [1, 2, 3, 4, 5]
    assert state['earned'] == 25 and state['balance'] == 32
    async with sessions() as db:
        assert (await db.get(User, 88)).premium_until is None
        assert list(await db.scalars(select(EconomyTransaction.amount))) == [5] * 5


async def test_all_ten_extend_once(client, sessions):
    from database.models import AcademyProgress

    await register(sessions)
    until = datetime.now(timezone.utc) + timedelta(days=30)
    async with sessions() as db:
        await db.execute(update(User).values(premium_until=until))
        db.add(AcademyProgress(user_id=88, step='done', completed=list(range(1, 11)),
                               paid=list(range(1, 11))))
        await db.commit()
    for _ in range(2):
        assert (await client.post(URL, json=dict(action='signup'))).json()['awarded'] == 0
    async with sessions() as db:
        user = await db.get(User, 88)
        assert user.premium_until.replace(tzinfo=timezone.utc) == until + timedelta(days=10)


async def test_migration(tmp_path):
    script = run_path(str(Path(__file__).resolve().parents[1] / 'alembic/versions/063_academy.py'))
    assert script['down_revision'] == '062_chat_plus'
    engine = create_engine('sqlite:///' + (tmp_path / 'old.db').as_posix())
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE users (id BIGINT PRIMARY KEY)'))
        conn.execute(text('INSERT INTO users VALUES (88)'))
        script['upgrade'](conn)
        conn.execute(text("INSERT INTO academy_progress (user_id, step) VALUES (88, 'match')"))
        script['upgrade'](conn)
        assert conn.scalar(text('SELECT step FROM academy_progress')) == 'match'
    engine.dispose()
