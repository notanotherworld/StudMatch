"""Offline Chromium regression tests for the Mini App deck; no Telegram or DB."""
import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from jinja2 import Environment, FileSystemLoader


pytestmark = pytest.mark.asyncio

TOP = '#cardDeck .swipe-card:last-child'


def profile(uid):
    return {"user_id": uid, "name": f"Student {uid}", "age": 21, "photos": []}


@asynccontextmanager
async def deck(api, *, academy=False):
    pw = pytest.importorskip("playwright.async_api")
    web = Path(__file__).resolve().parents[1] / "web"
    html = Environment(loader=FileSystemLoader(web / "templates")).get_template("webapp.html").render(
        maintenance_message="", legal={}, bot_username="@deck_test_bot"
    )
    user = {"id": 100001, "mode": "dating", "is_complete": True, "name": "Анна", "age": 21,
            "year": 3, "major": "Физика", "university_id": None, "university_locked": False, "rewind_count": 2}
    errors = []
    if academy:
        user['id'] = 88
        user['is_complete'] = academy == 'registered'

    async def route(req):
        url = urlsplit(req.request.url)
        if url.hostname != "deck.test":
            return await req.fulfill(status=204)
        if url.path == "/app":
            return await req.fulfill(content_type="text/html", body=html)
        if academy and url.path.startswith('/static/webapp/academy-'):
            return await req.fulfill(path=web / 'static/webapp' / Path(url.path).name)
        if url.path.startswith("/static/webapp/icons/") and Path(url.path).suffix == ".svg":
            return await req.fulfill(path=web / "static/webapp/icons" / Path(url.path).name)
        if url.path in {"/static/webapp/webapp.js", "/static/webapp/webapp.css",
                        "/static/webapp/chat-actions.js", "/static/webapp/chat-layout.js",
                        "/static/webapp/chat-media.js", "/static/webapp/form-drafts.js", "/static/webapp/invite-cards.js", "/static/webapp/partner.js",
                        "/static/webapp/assets/mascot_hero_3d.jpg"}:
            return await req.fulfill(path=web / url.path.lstrip("/"))
        if url.path == "/api/webapp/profile/mode":
            user.update(req.request.post_data_json)
            return await req.fulfill(json={"status": "ok", "mode": user["mode"]})
        if url.path.startswith("/api/webapp/"):
            reply = await api(url.path.removeprefix("/api/webapp/"), parse_qs(url.query), req.request)
            if reply is not None:
                return await req.fulfill(status=reply.pop("code", 200), json=reply)
        if url.path.startswith("/api/"):
            return await req.fulfill(json={"status": "ok", "user": user, "token": "offline",
                                           "profiles": [], "stories": [], "items": []})
        return await req.fulfill(status=204)

    async with pw.async_playwright() as playwright:
        exe = os.getenv("CHROMIUM_EXECUTABLE")
        # Headless Playwright also works with a shell-only Chromium install.
        browser = await playwright.chromium.launch(headless=True, executable_path=exe)
        try:
            page = await browser.new_page(viewport={"width": 390, "height": 844})
            page.set_default_timeout(5000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.route("**/*", route)
            await page.add_init_script("window.links=[]; window.open = url => window.links.push(url)")
            await page.goto("https://deck.test/app?dev=1")
            await page.locator("#smCookieBannerNecessary").evaluate("el => el.click()")
            if not academy:
                await page.locator("#onboardingCloseBtn").click()
            yield page
            assert not errors
        finally:
            await browser.close()


async def skip(page, uid):
    await page.locator(f'{TOP}[data-user-id="{uid}"] [data-action="skip"]').click()


async def test_tiny_pool_and_review():
    feeds, writes = [], []
    release = asyncio.Event()

    async def api(path, query, request):
        if path == "feed":
            feeds.append(query)
            return {"profiles": [profile(1), profile("1")]}
        if path == 'invite':
            return {'url':'https://t.me/StudTestBot?start=iv_'+'z'*24}
        if path == 'projects/feed':
            return {'projects': []}
        if path == "swipe":
            writes.append(request.post_data_json)
            await release.wait()
            return {"status": "ok"}

    async with deck(api) as page:
        await page.locator(TOP).wait_for()
        assert await page.locator("#cardDeck .swipe-card").count() == 1
        await skip(page, 1)
        try:
            await page.locator(TOP).wait_for(state="detached")
            assert not await page.is_visible("#deckEmpty")
        finally:
            release.set()
        await page.locator("#deckEmpty").wait_for()
        assert feeds[-1]["exclude_ids"] == ["1"]
        await page.get_by_role("button", name="Посмотреть пропущенные").click()
        await skip(page, 1)
        await page.locator("#deckEmpty").wait_for()
        assert feeds[-1] == {"skipped_only": ["true"], "exclude_ids": ["1"]}
        assert len(writes) == 2
        assert not await page.get_by_role("button", name="Посмотреть пропущенные").is_visible()
        await page.locator('#inviteDeckBtn').click()
        await page.wait_for_function('links.length>0')
        assert await page.evaluate('links[0].includes("t.me/share/url")')
        assert await page.evaluate('new URL(links[0]).searchParams.get("url")') == 'https://t.me/StudTestBot?start=iv_'+'z'*24
        await page.locator('#projectsDeckBtn').click()
        await page.get_by_text('Новых рекомендаций пока нет', exact=True).wait_for()
        assert await page.is_visible('#emptyCatalogBtn')


async def test_failed_swipe_keeps_card():
    async def api(path, query, request):
        if path == 'feed':
            return {'profiles': [profile(7)]}
        if path == 'swipe':
            return {'code': 429, 'detail': 'Подождите'}

    async with deck(api) as page:
        await skip(page, 7)
        await page.get_by_text('Не удалось подтвердить свайп.', exact=False).first.wait_for()
        assert await page.locator(TOP).get_attribute('data-user-id') == '7'
        assert not await page.is_visible('#deckEmpty')


async def test_top_only_exposure():
    views = []

    async def api(path, query, request):
        if path == 'feed':
            return {'profiles': [dict(profile(i), view_token=str(i)) for i in [1, 2, 3]]}
        if path == 'card-view':
            views.append(request.post_data_json['token'])
            return {'status': 'ok'}

    async with deck(api) as page:
        await page.locator(TOP).wait_for()
        await page.evaluate("document.body.insertAdjacentHTML('beforeend', '<div id=cover style=\"position:fixed;inset:0;z-index:2147483647;background:white\"></div>')")
        await page.wait_for_timeout(1300)
        assert not views
        # Keep the observation windows, but tolerate a delayed visibility tick.
        async with page.expect_response('**/api/webapp/card-view'):
            await page.evaluate("document.getElementById('cover').remove()")
            await page.wait_for_timeout(1550)
        assert views == ['1']
        async with page.expect_response('**/api/webapp/card-view'):
            await skip(page, 1)
            await page.wait_for_timeout(1800)
        assert views == ['1', '2']
