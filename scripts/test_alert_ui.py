import os
from pathlib import Path
from urllib.parse import urlsplit
import pytest
from jinja2 import Environment, FileSystemLoader
from scripts.test_skip_cooldown import deck  # noqa:F401
from scripts.test_team_api import client_for
from database.models import User


@pytest.mark.asyncio
async def test_alert_settings(deck, monkeypatch):
    pw = pytest.importorskip('playwright.async_api')
    db, _ = deck
    web = Path(__file__).resolve().parents[1] / 'web'
    html = Environment(loader=FileSystemLoader(web / 'templates')).get_template('webapp.html').render(maintenance_message='', legal={})
    user = dict(id=1, name='Test', is_complete=True, mode='dating', photos=[])
    reject = True

    async def route(r):
        path = urlsplit(r.request.url).path
        if path == '/app':
            return await r.fulfill(content_type='text/html', body=html)
        if path in ('/static/webapp/webapp.js', '/static/webapp/webapp.css'):
            return await r.fulfill(path=web / path[1:])
        if path == '/api/webapp/alert-center':
            if r.request.method == 'POST':
                if reject:
                    return await r.fulfill(status=422, json={'status': 'error'})
                res = await client.post('alert-center', json=r.request.post_data_json)
            else:
                res = await client.get('alert-center')
            return await r.fulfill(status=res.status_code, json=res.json())
        if path.startswith('/api/'):
            return await r.fulfill(json=dict(status='ok', user=user, token='offline', profiles=[], stories=[], items=[]))
        return await r.fulfill(status=204)

    async with client_for(db, await db.get(User, 1), monkeypatch) as client, pw.async_playwright() as p:
        browser = await p.chromium.launch(executable_path=os.getenv('CHROMIUM_EXECUTABLE'))
        page = await browser.new_page(viewport={'width': 375, 'height': 800})
        page.set_default_timeout(4000)
        await page.route('**/*', route)
        await page.goto('https://alerts.test/app?dev=1')
        for selector in ('#smCookieBannerNecessary', '#onboardingSkipBtn', '[data-tab="profile"]', '#profileOptions'):
            await page.locator(selector).first.evaluate('el=>el.click()')
        panel = page.locator('#personalAlerts')
        await panel.locator('summary').click()
        await panel.locator('[name=mode]').select_option('weekly')
        await panel.locator('[name=likes]').uncheck()
        await panel.locator('button').click()
        await panel.get_by_text('Не удалось сохранить', exact=False).wait_for()
        reject = False
        await panel.locator('button').click()
        await panel.get_by_text('Настройки сохранены').wait_for()
        await panel.locator('summary').click()
        await panel.locator('summary').click()
        await panel.locator('[name=mode]').wait_for()
        assert await panel.locator('[name=mode]').input_value() == 'weekly'
        assert not await panel.locator('[name=likes]').is_checked()
        assert (await client.get('alert-center')).json()['options']['likes'] is False
        await browser.close()
