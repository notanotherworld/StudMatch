import time
import pytest


def grant(uid):
    return {'user_id': uid, 'role': 'student', 'exp': int(time.time()) + 600}
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from database import crud
from database.models import User, SupportTicket
from scripts.test_skip_cooldown import deck
from web.routers import webapp as api


@pytest.mark.asyncio
async def test_account(deck):
    db, _ = deck
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.get_db] = lambda: db
    def auth(uid):
        return {'Authorization': 'Bearer ' + api.jwt.encode(grant(uid), api.SECRET, algorithm=api.ALGORITHM)}
    owner = await db.get(User, 1)
    owner.email = 'private@test.invalid'
    await db.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url='https://test/api/webapp/') as c:
        assert (await c.get('account')).status_code == 401
        c.headers.update(auth(1))
        c.base_url = 'https://test/api/webapp/account/'
        assert (await c.put('blocks/1')).status_code == 400
        for _ in range(2):
            assert (await c.put('blocks/2')).json()['blocked'] == [2]
        assert (await c.get('https://test/api/webapp/account',headers=auth(2))).json()['blocked'] == []
        assert await crud.get_next_profile(db, 2) is None
        assert (await c.delete('blocks/1',headers=auth(2))).json()['blocked'] == []
        assert (await c.get('https://test/api/webapp/account')).json()['blocked'] == [2]
        assert (await c.delete('blocks/2')).json()['blocked'] == []
        assert (await crud.get_next_profile(db, 2)).user_id == 1
        assert (await c.post('deactivate')).json()['deactivated']
        assert owner.is_active and await crud.get_next_profile(db, 2) is None
        assert (await c.get('https://test/api/webapp/profile')).status_code == 403
        assert (await c.get('export')).json()['user']['email'] == owner.email
        assert owner.email not in (await c.get('export',headers=auth(2))).text
        owner.is_active = False
        await db.commit()
        assert (await c.post('reactivate')).status_code == 401
        owner.is_active = True
        await db.commit()
        assert not (await c.post('reactivate')).json()['deactivated']
        assert (await crud.get_next_profile(db, 2)).user_id == 1
        assert (await c.post('deletion',json={})).status_code == 422
        assert await db.scalar(select(SupportTicket)) is None
        for _ in range(2):
            assert (await c.post('deletion',json={'confirmation':'УДАЛИТЬ'})).json()['deletion_pending']
        assert (await db.scalars(select(SupportTicket))).one().user_id == 1


@pytest.mark.asyncio
async def test_account_ui(deck):
    import os
    from pathlib import Path
    from playwright.async_api import async_playwright
    source = Path('web/static/webapp/webapp.js').read_text(encoding='utf8')
    assert 'id="accountSettings"' in source
    db, _ = deck
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.get_db] = lambda: db
    token = api.jwt.encode(grant(1), api.SECRET, algorithm=api.ALGORITHM)
    async with AsyncClient(transport=ASGITransport(app=app)) as client, async_playwright() as pw:
        browser = await pw.chromium.launch(executable_path=os.environ['CHROMIUM_EXECUTABLE'])
        page = await browser.new_page()
        page.set_default_timeout(4000)
        async def route_request(route):
            req = route.request
            if req.url == 'https://test/':
                return await route.fulfill(content_type='text/html', body='<section id="accountSettings"></section>')
            resp = await client.request(req.method, req.url, headers=req.headers, content=req.post_data)
            await route.fulfill(status=resp.status_code, json=resp.json())
        await page.route('**/*', route_request)
        await page.goto('https://test/')
        await page.add_script_tag(content='const state={token:"'+token+'"};'+source[source.index('  async function apiFetch('):source.index('  function getEffectiveEmployerId(')])
        await page.evaluate('accountPanel(document.querySelector("section"))')
        await page.get_by_placeholder('Telegram ID').fill('2')
        await page.get_by_text('Заблокировать', exact=True).click()
        await page.get_by_text('Разблокировать ID 2').click()
        await page.get_by_text('Список пуст').wait_for()
        await page.get_by_text('Запросить удаление').click()
        await page.get_by_text('Отмена').click()
        assert await db.scalar(select(SupportTicket)) is None
        await page.get_by_text('Запросить удаление').click()
        await page.get_by_placeholder('УДАЛИТЬ').fill('УДАЛИТЬ')
        await page.get_by_text('Подтвердить запрос').click()
        await page.get_by_text('Запрос на удаление передан администрации.').wait_for()
        async with page.expect_download() as download:
            await page.get_by_text('Скачать данные (JSON)').click()
        assert (await download.value).suggested_filename == 'studmatch.json'
        await page.get_by_text('Деактивировать аккаунт').click()
        async with page.expect_response('**/account/reactivate') as restored:
            await page.get_by_text('Восстановить аккаунт').click()
        assert (await restored.value).ok
        assert not (await db.get(User, 1)).deactivated
        await browser.close()
