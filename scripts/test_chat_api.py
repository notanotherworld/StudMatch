import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database.models import Base, ChatMessage, Match, ModeEnum, User
from web.routers import webapp as api

@pytest.mark.asyncio
async def test_retry(chat):
    _, client, _, url = chat
    body = dict(text='hello', client_message_id=str(uuid.uuid4()))
    first = await client.post(url, json=body)
    again = await client.post(url, json=body)
    assert first.json()['message'] == again.json()['message']
    assert api.chat_manager.broadcast_to_match.await_count == 1
    assert (await client.post(url, json=dict(body,text='different'))).status_code == 409
    assert (await client.post(url, json={'text':'x'*2001})).status_code == 422


@pytest_asyncio.fixture
async def chat(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path.as_posix()}/chat.db")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        match = Match(user1_id=101, user2_id=102, mode=ModeEnum.dating)
        db.add_all([User(id=101), User(id=102), match])
        await db.commit()
        await api.get_or_create_user_privacy(db, 102)

    async def session():
        async with sessions() as db:
            yield db

    async def student():
        async with sessions() as db:
            return await api.get_user(db, 101)

    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides.update({api.get_db: session, api.get_current_student: student})
    for name in ('check_webapp_rate_limit', 'notify_partner_about_message', 'track_daily_quest_event'):
        monkeypatch.setattr(api, name, AsyncMock())
    monkeypatch.setattr(api.chat_manager, 'broadcast_to_match', AsyncMock())
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test') as client:
            yield sessions, client, match.id, f'/api/webapp/matches/{match.id}/messages'
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_history(chat):
    sessions, client, mid, url = chat
    stamp = datetime(2026, 1, 1, tzinfo=timezone.utc)
    ids = sorted(uuid.uuid4() for _ in range(52))
    async with sessions() as db:
        db.add_all(ChatMessage(id=i, match_id=mid, sender_id=102, created_at=stamp, text='x') for i in reversed(ids))
        await db.commit()
    for params, expected, more in [({}, ids[2:], True), ({'before_id': ids[2]}, ids[:2], False),
                                   ({'after_id': ids[0]}, ids[1:51], True), ({'after_id': ids[-1]}, [], False)]:
        response = await client.get(url, params=params)
        assert response.status_code == 200, response.text
        data = response.json()
        assert [x['id'] for x in data['messages']] == list(map(str, expected))
        assert data['has_more'] is more
        for x in data['messages']:
            assert not x['is_read'] and not x['is_delivered']
            assert x['client_message_id'] is None
            assert datetime.fromisoformat(x['created_at_iso'].replace('Z', '+00:00')) == stamp
    async with sessions() as db:
        assert not (await db.get(ChatMessage, ids[-1])).is_read
    api.chat_manager.broadcast_to_match.assert_not_awaited()
    assert (await client.get(url, params={'before_id': ids[1], 'after_id': ids[0]})).status_code == 400
    assert (await client.get(url, params={'before_id': uuid.uuid4()})).status_code == 404
