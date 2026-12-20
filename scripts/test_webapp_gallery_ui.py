"""Браузерная регрессия галереи. Нужны Playwright и Chromium (или CHROMIUM_EXECUTABLE)."""
import io
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from jinja2 import Environment, FileSystemLoader
from PIL import Image


@pytest.mark.asyncio
async def test_profile_photos_recover_after_partial_load():
    pw = pytest.importorskip("playwright.async_api")
    web = Path(__file__).resolve().parents[1] / "web"
    html = Environment(loader=FileSystemLoader(web / "templates")).get_template("webapp.html").render(
        maintenance_message="", legal={}
    )
    urls = [f"/api/webapp/photo/AgACAgI_fake_image_000{i}" for i in range(3)]
    photos = [{"url": url, "id": str(i), "is_private": i == 2} for i, url in enumerate(urls)]
    user = {"id": 88, "is_complete": True, "mode": "dating", "name": "Test", "photos": urls, "raw_photos": photos}
    images = {}
    for i, url in enumerate(urls):
        buf = io.BytesIO()
        Image.new("RGB", (140 + i, 210), ["royalblue", "darkorange", "teal"][i]).save(buf, "JPEG")
        images[url] = buf.getvalue()
    failed = set()

    async def route(req):
        url = urlsplit(req.request.url)
        path = url.path
        if url.hostname != "gallery.test":
            return await req.fulfill(status=204)
        if path == "/app":
            return await req.fulfill(content_type="text/html", body=html)
        if path in {"/static/webapp/webapp.css", "/static/webapp/webapp.js", "/static/webapp/assets/default_avatar.jpg"}:
            return await req.fulfill(path=web / path.lstrip("/"))
        if path == '/api/webapp/profile/photos' and req.request.method == 'POST':
            user['photos'] = urls + [urls[0] + '?added=1']
            return await req.fulfill(json={'status': 'ok'})
        if path in images:
            if path in urls[1:] and path not in failed:
                failed.add(path)
                if path == urls[1]:
                    return await req.fulfill(status=502)
                return await req.abort("connectionreset")
            return await req.fulfill(content_type="image/jpeg", body=images[path])
        if path in {"/api/webapp/auth", "/api/webapp/profile"}:
            return await req.fulfill(json={"status": "ok", "user": user, "token": "offline"})
        if path == "/api/webapp/privacy":
            return await req.fulfill(json={"status": "ok", "privacy": dict(online_visibility='all', message_permission='matches', hide_age=False, hide_course=False, hide_email=True, allow_employer_access=False), "photos": photos})
        if path.startswith("/api/"):
            return await req.fulfill(json={"status": "ok", "profiles": [], "stories": [], "items": []})
        return await req.fulfill(status=204)

    async with pw.async_playwright() as playwright:
        exe = os.getenv("CHROMIUM_EXECUTABLE")
        if not exe and not Path(playwright.chromium.executable_path).is_file():
            pytest.skip("Установите Chromium для Playwright или задайте CHROMIUM_EXECUTABLE")
        browser = await playwright.chromium.launch(headless=True, executable_path=exe)
        try:
            page = await browser.new_page(viewport={"width": 390, "height": 844})
            page.set_default_timeout(6000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.route("**/*", route)
            await page.goto("https://gallery.test/app?dev=1")
            await page.locator('#smCookieBannerNecessary').evaluate("el => el.click()")
            await page.locator('#onboardingSkipBtn').evaluate("el => el.click()")
            await page.locator('[data-tab="profile"]').first.evaluate("el => el.click()")

            async def check_images(selector):
                await page.wait_for_function(
                    "sel => {const a = [...document.querySelectorAll(sel)];"
                    "return a.length === 3 && a.every(el => el.complete && el.naturalWidth > 0)}",
                    arg=selector,
                )
                assert await page.locator(selector).evaluate_all("a => a.map(i => i.naturalWidth)") == [140, 141, 142]
                assert failed == set(urls[1:])

            await check_images("#profileContainer .gallery-grid-cell img")
            await check_images("#myProfileHeroWrap .profile-hero-img")
            failed.clear()
            await page.locator("#btnMyPrivacyTop").evaluate("el => el.click()")
            await check_images("#privacyPhotosGrid img")
            assert await page.locator("#privacyPhotosGrid .blurred").count() == 1
            await page.evaluate('window.openFullscreenGallery(["a"], 0, false)')
            add = page.locator('#galleryAddPhotoBtn')
            assert not await add.is_visible()
            await page.evaluate('window.openFullscreenGallery(Array(6).fill("a"), 0, true)')
            assert not await add.is_visible()
            await page.evaluate('window.closeFullscreenGallery()')
            await page.locator('#profileContainer .gallery-grid-cell').first.evaluate('el => el.click()')
            assert await add.is_visible()
            async with page.expect_file_chooser() as picker:
                await add.click()
            await (await picker.value).set_files({'name':'test.jpg','mimeType':'image/jpeg','buffer':images[urls[0]]})
            await page.wait_for_function("document.getElementById('galleryPhotoCounter').textContent === '4 / 4'")
            assert not errors
        finally:
            await browser.close()
