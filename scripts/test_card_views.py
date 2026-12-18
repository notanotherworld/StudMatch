from datetime import datetime, timedelta, timezone
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from scripts.test_skip_cooldown import deck  # noqa: F401
from database.models import User, Match, ModeEnum
from web.routers import webapp as api


@pytest.mark.asyncio
async def test_view_and_first_match(deck, monkeypatch):
    db, _ = deck
    app = FastAPI()
    app.include_router(api.router)
    user = await db.get(User, 1)
    user.mode = ModeEnum.dating
    now = datetime.now(timezone.utc)
    user.created_at = now - timedelta(hours=2)
    other = await db.get(User, 2)
    other.created_at = now - timedelta(hours=4)
    await db.commit()
    app.dependency_overrides[api.get_db] = lambda: db
    app.dependency_overrides[api.get_current_student] = lambda: user
    from unittest.mock import AsyncMock
    monkeypatch.setattr(api, 'check_webapp_rate_limit', AsyncMock())
    async with AsyncClient(transport=ASGITransport(app=app), base_url='https://test') as client:
        data = (await client.get('/api/webapp/feed')).json()
        token = data['profiles'][0]['view_token']
        from database.deck_metrics import report
        assert (await report(db, user.mode, 7))['views'] == 0
        url = '/api/webapp/card-view'
        assert (await client.post(url, json={'token': token+'x'})).status_code == 403
        for _ in range(2):
            assert (await client.post(url, json={'token': token})).status_code == 200
        app.dependency_overrides[api.get_current_student] = lambda: other
        assert (await client.post(url, json={'token': token})).status_code == 403
    pair = Match(user1_id=1, user2_id=2, mode=user.mode, created_at=now)
    db.add(pair)
    await db.commit()
    stats = await report(db, user.mode, 7)
    assert stats['views'] == stats['unique'] == 1 and len(stats['days']) == 7
    assert stats['median'] == 180 and stats['people'] == 2
    assert (await report(db, ModeEnum.career, 7))['views'] == 0
    await db.delete(pair)
    await db.commit()
    assert (await report(db, user.mode, 7))['median'] == 180
