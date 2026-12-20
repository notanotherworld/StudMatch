import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from database.session import Base, engine, AsyncSessionLocal
from database.models import User
from web.routers import webapp as applet


@pytest.mark.asyncio
async def test_session_lifecycle():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSessionLocal() as db:
        db.add_all([User(id=i) for i in (9876101, 9876102)])
        await db.commit()
    app = FastAPI()
    app.include_router(applet.router)
    a, b, outsider = [applet.create_student_token(i) for i in (9876101, 9876101, 9876102)]
    def auth(token):
        return {'Authorization': 'Bearer ' + token}
    async with AsyncClient(transport=ASGITransport(app=app), base_url='https://test/api/webapp/') as client:
        assert (await client.get('sessions')).status_code == 401
        assert (await client.get('sessions', headers=auth(b))).status_code == 200
        rows = (await client.get('sessions', headers=auth(a))).json()['sessions']
        assert len(rows) == 2 and sum(x['current'] for x in rows) == 1
        target = next(x['id'] for x in rows if not x['current'])
        path = f'sessions/{target}/revoke'
        assert (await client.post(path, headers=auth(outsider))).status_code == 404
        assert (await client.post(path, headers=auth(a))).status_code == 200
        assert (await client.get('profile', headers=auth(b))).status_code == 401
        client.cookies.set('student_token', b)
        assert (await client.get('sessions')).status_code == 401
        assert (await client.post('logout', headers=auth(a))).status_code == 200
        assert (await client.get('sessions', headers=auth(a))).status_code == 401
        from unittest.mock import AsyncMock
        from fastapi import HTTPException
        from web.routers.vacancies_api import _resolve_hr_context_or_raise
        ws = AsyncMock(mini_session_id=target)
        manager = applet.ChatConnectionManager()
        await manager.connect(ws, 'room', 9876101)
        await manager.broadcast_to_match('room', {'type': 'typing'})
        ws.send_json.assert_not_awaited()
        ws.close.assert_awaited_once_with(code=1008)
        async with AsyncSessionLocal() as db:
            with pytest.raises(HTTPException) as error:
                await _resolve_hr_context_or_raise(None, 'Bearer ' + b, None, None, db)
            assert error.value.status_code == 401


@pytest.mark.asyncio
async def test_sessions_ui():
    from scripts.test_deck_ui import deck
    calls = []
    async def api(path, query, req):
        if path == 'sessions':
            rows = [dict(id='here', current=True, created_at=1700000000)]
            if not calls:
                rows.append(dict(id='other', current=False, created_at=1700001000))
            return dict(status='ok', sessions=rows)
        if path == 'sessions/other/revoke':
            calls.append(req.method)
            return dict(status='ok')
    async with deck(api) as page:
        await page.click('[data-tab="profile"]')
        await page.click('#profileOptions')
        await page.click('#btnMiniSessions')
        await page.get_by_text('Текущая сессия', exact=False).wait_for()
        await page.evaluate('window.confirm = () => true')
        await page.click('#miniSessions button')
        await page.wait_for_selector('#miniSessions button', state='detached')
        assert calls == ['POST']
        await page.click('#btnLogoutProfile')
        await page.get_by_text('Сессия завершена.', exact=False).wait_for()
        assert not await page.evaluate("localStorage.getItem('studmatch_token')")


@pytest.mark.asyncio
async def test_login_registers_before_first_use_and_adopts_legacy(monkeypatch):
    from bot.utils import multi_bot, dynamic_settings
    from time import time
    async def offline_setting(key, default):
        return default
    monkeypatch.setattr(dynamic_settings, 'get_system_setting', offline_setting)
    monkeypatch.setattr(multi_bot, 'verify_telegram_init_data_multi', lambda *_: ({'id': 9876103}, None))
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    app = FastAPI()
    app.include_router(applet.router)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='https://test/api/webapp/') as client:
        first = (await client.post('auth', json={'init_data': 'offline'})).json()['token']
        second = (await client.post('auth', json={'init_data': 'offline'})).json()['token']
        assert first != second
        rows = (await client.get('sessions')).json()['sessions']
        assert len(rows) == 2
        assert (await client.post('logout')).status_code == 200
        assert not client.cookies.get('student_token')
        assert (await client.get('sessions', headers={'Authorization': 'Bearer ' + second})).status_code == 401
        legacy = applet.jwt.encode(dict(user_id=9876103, role='student', exp=int(time())+3600),
                                   applet.SECRET, algorithm=applet.ALGORITHM)
        client.cookies.set('student_token', legacy)
        assert len((await client.get('sessions')).json()['sessions']) == 2
        assert (await client.post('logout')).status_code == 200
        assert (await client.get('sessions')).status_code == 401
