import os
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

os.environ.setdefault('BOT_TOKEN', '123456:TEST_FEED')
os.environ.setdefault('TESTING', '1')
os.environ.setdefault('DATABASE_URL', 'sqlite+aiosqlite:///:memory:')
from web.routers import webapp as api


@pytest.mark.asyncio
async def test_deck_request(monkeypatch):
    app = FastAPI()
    app.include_router(api.router)
    user = SimpleNamespace(id=9, mode=api.ModeEnum.career)
    app.dependency_overrides[api.get_current_student] = lambda: user
    app.dependency_overrides[api.get_db] = lambda: None
    find = AsyncMock(return_value=[])
    monkeypatch.setattr(api, 'get_profile_batch', find)
    monkeypatch.setattr(api, 'check_webapp_rate_limit', AsyncMock())
    async with AsyncClient(transport=ASGITransport(app=app), base_url='https://test') as client:
        url = '/api/webapp/feed'
        response = await client.get(url, params={'skipped_only': 'true', 'exclude_ids': '1,2,2'})
        assert response.json()['profiles'] == []
        find.assert_awaited_once_with(None, viewer_id=9, mode=user.mode, exclude_ids={1, 2}, skipped_only=True)
        for bad in ['1,x', '1,,3', '9'*25, ','.join(['1']*101)]:
            assert (await client.get(url, params={'exclude_ids': bad})).status_code == 422
        find.reset_mock()
        assert (await client.get(url)).json()['count'] == 0
        find.assert_awaited_once_with(None, viewer_id=9, mode=user.mode, exclude_ids=set(), skipped_only=False)
