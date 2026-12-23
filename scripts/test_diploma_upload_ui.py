"""Браузерная регрессия отправки диплома. Нужны Playwright и Chromium (или CHROMIUM_EXECUTABLE)."""
import io
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from jinja2 import Environment, FileSystemLoader
from PIL import Image


@pytest.mark.asyncio
@pytest.mark.parametrize("saved", [False, True, "recheck"])
async def test_diploma_picker_and_submission(saved):
    pw = pytest.importorskip("playwright.async_api")
    web = Path(__file__).resolve().parents[1] / "web"
    html = Environment(loader=FileSystemLoader(web / "templates")).get_template("webapp.html").render(
        maintenance_message="", legal={}
    )
    calls = []
    keys, checks = [], []
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "teal").save(buf, "JPEG")
    photo = {"name": "photo.jpg", "mimeType": "image/jpeg", "buffer": buf.getvalue()}

    async def route(req):
        url = urlsplit(req.request.url)
        path = url.path
        if url.hostname != "gallery.test":
            return await req.fulfill(status=204)
        if path == "/app":
            return await req.fulfill(content_type="text/html", body=html)
        if path in {"/static/webapp/webapp.js", "/static/webapp/webapp.css"}:
            return await req.fulfill(path=web / path.lstrip("/"))
        if path.startswith("/api/webapp/achievements/"):
            if req.request.method == "GET":
                checks.append(path)
                if saved == "recheck" and len(checks) == 1:
                    return await req.fulfill(status=503, json={"status": "missing"})
                return await req.fulfill(json={"status": "pending", "id": "test-1"} if saved else {"status": "missing"})
            keys.append(req.request.headers.get("x-submission-id"))
            calls.append((path, req.request.post_data_buffer))
            if len(calls) == 1:
                return await req.fulfill(status=503, json={"detail": "Хранилище недоступно"})
            return await req.fulfill(json={"status": "pending", "id": "test-1"})
        if path.startswith("/api/"):
            return await req.fulfill(json={"status": "ok", "user": {"id": 88, "mode": "dating"},
                                           "token": "offline", "profiles": [], "stories": [], "items": []})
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
            await page.locator("#openRatingInfoBtn").evaluate("el => el.click()")
            pick = page.locator("#openBotAchievementsBtn")
            async with page.expect_file_chooser() as picker:
                await pick.click()
            await (await picker.value).set_files([])
            assert not calls and await pick.is_visible()
            async with page.expect_file_chooser() as picker:
                await pick.click()
            await (await picker.value).set_files(photo)
            await page.select_option("#diplomaType", "place_1")
            await page.fill("#diplomaTitle", "Моя олимпиада")
            assert not calls
            submit = page.locator("#submitDiplomaBtn")
            await submit.click()
            if saved == "recheck":
                check = page.get_by_text("Проверить статус", exact=True)
                await check.wait_for()
                assert await submit.is_disabled() and len(calls) == 1
                await check.click()
            if saved:
                await page.get_by_text("Диплом отправлен на проверку.", exact=True).wait_for()
                assert not await submit.is_visible() and len(calls) == 1 and not errors
                assert keys[0] and checks == [calls[0][0] + "/" + keys[0]] * (2 if saved == "recheck" else 1)
                return
            await page.get_by_text("Хранилище недоступно", exact=True).wait_for()
            assert keys[0] and checks == [calls[0][0] + "/" + keys[0]]
            assert await page.input_value("#diplomaTitle") == "Моя олимпиада"
            assert await page.input_value("#diplomaType") == "place_1"
            assert await submit.is_enabled() and len(calls) == 1
            assert calls[0][0] == "/api/webapp/achievements/upload"
            assert photo["buffer"] in calls[0][1] and "Моя олимпиада".encode() in calls[0][1]
            await submit.click()
            await page.get_by_text("Диплом отправлен на проверку.", exact=True).wait_for()
            assert len(calls) == 2 and not errors and not await submit.is_visible()
            assert keys[0] == keys[1] and photo["buffer"] in calls[1][1]
        finally:
            await browser.close()
