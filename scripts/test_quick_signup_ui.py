"""Регистрация целиком в Mini App. Диалог с ботом открываться не должен."""
import io
import os

from PIL import Image
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from jinja2 import Environment, FileSystemLoader


@pytest.mark.asyncio
@pytest.mark.parametrize("complete, hr", [(False, False), (True, False), (False, True)])
async def test_signup_inside_app_only_for_incomplete_student(complete, hr):
    pw = pytest.importorskip("playwright.async_api")
    web = Path(__file__).resolve().parents[1] / "web"
    html = Environment(loader=FileSystemLoader(web / "templates")).get_template("webapp.html").render(
        maintenance_message="", legal={}, bot_username="@campus_test_bot"
    )
    user = {"id": 88, "mode": "dating", "name": "Тест", "is_complete": complete,
            "hr_profiles": [{"id": 3, "name": "Test"}] if hr else []}

    submissions = []
    buf = io.BytesIO()
    Image.new("RGB", (56, 70), "blue").save(buf, "JPEG")
    image = {"name": "profile.jpg", "mimeType": "image/jpeg", "buffer": buf.getvalue()}

    async def route(req):
        url = urlsplit(req.request.url)
        if url.hostname != "campus.test":
            return await req.fulfill(status=204)
        if url.path == "/app":
            return await req.fulfill(content_type="text/html", body=html)
        if url.path in {"/static/webapp/webapp.js", "/static/webapp/webapp.css",
                        "/static/webapp/assets/mascot_hero_3d.jpg"}:
            return await req.fulfill(path=web / url.path.lstrip("/"))
        if url.path == "/api/webapp/signup":
            submissions.append(req.request.post_data_buffer)
            if len(submissions) == 1:
                return await req.fulfill(status=400, json={"detail": "Фото не принято"})
            if len(submissions) == 2:
                return await req.fulfill(json={"status": "ok", "is_complete": False})
            user.update(is_complete=True, name="Анна", age=21, major="Физика", year=2)
            return await req.fulfill(json={"status": "ok", "is_complete": True, "is_visible": False})
        if url.path.startswith("/api/"):
            return await req.fulfill(json={"status": "ok", "user": user, "token": "offline",
                                           "profiles": [], "stories": [], "items": []})
        return await req.fulfill(status=204)

    async with pw.async_playwright() as playwright:
        exe = os.getenv("CHROMIUM_EXECUTABLE")
        if not exe and not Path(playwright.chromium.executable_path).is_file():
            pytest.skip("Установите Chromium или задайте CHROMIUM_EXECUTABLE")
        browser = await playwright.chromium.launch(headless=True, executable_path=exe)
        try:
            page = await browser.new_page(viewport={"width": 390, "height": 844})
            page.set_default_timeout(5000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.route("**/*", route)
            await page.add_init_script("window.links=[]; window.open = url => window.links.push(url)")
            await page.goto("https://campus.test/app?dev=1")
            await page.locator("#smCookieBannerNecessary").evaluate("el => el.click()")
            button = page.locator("#onboardingNextBtn")
            needs_signup = not complete and not hr
            shortcut = page.locator("#onboardingCloseBtn")
            assert ("анкет" in (await shortcut.inner_text()).lower()) == needs_signup
            dialog = page.locator("#signupDialog")
            if needs_signup:
                await shortcut.click()
                assert not await page.evaluate("window.links")
                await dialog.wait_for()
                await page.locator("#signupClose").click()
                await page.evaluate("localStorage.removeItem('studmatch_onboarded')")
                await page.reload()
            await button.click()
            await button.click()
            assert "2 месяца" not in await button.inner_text()
            assert ("анкету" in (await button.inner_text()).lower()) == needs_signup
            assert "в боте" not in (await button.inner_text()).lower()
            await button.click()
            if needs_signup:
                await dialog.wait_for()
                await page.locator("#signupClose").click()
            if complete:
                await page.locator("#screen-profile.active").wait_for()
            else:
                await page.locator('.nav-tab-btn[data-tab="profile"]').click()
            await page.locator("#btnMyEditTop").wait_for(state="attached")
            cta = page.locator("#completeSignupBtn")
            assert await cta.count() == int(needs_signup)
            if needs_signup:
                await page.add_style_tag(content=".profile-placeholder-upload-pill { animation: none !important }")
                await page.locator("#btnPlaceholderUpload").click()
                await dialog.wait_for(timeout=1400)
                await page.locator("#signupClose").click()
                await page.locator("#btnMyEditTop").click()
                await dialog.wait_for()
                await page.locator("#signupClose").click()
                await cta.click()
                await dialog.wait_for()
                assert not await page.locator("#signupBack").is_visible()
                await page.locator("#signupName").fill("Анна")
                await page.locator("#signupAge").fill("17")
                await page.locator("#signupYear").select_option("2")
                await page.locator("#signupMajor").fill("Физика")
                submit = page.locator("#signupSubmit")
                await submit.click()
                assert await page.locator("#signupAge").is_visible()
                await page.locator("#signupAge").fill("21")
                await submit.click()
                await page.locator("#signupBack").click()
                assert await page.locator("#signupName").input_value() == "Анна"
                await submit.click()
                assert not await page.locator("#signupConsent").is_checked()
                await submit.click()
                assert not submissions
                await page.locator("#signupConsent").check()
                await submit.click()
                assert not submissions
                await page.locator("#signupPhoto").set_input_files(image)
                await page.locator("#signupPreview").wait_for()
                assert await page.locator("#signupPreference").input_value() == "private"
                await submit.click()
                error = page.locator("#signupError")
                await page.get_by_text("Фото не принято", exact=True).wait_for()
                await submit.click()
                await page.wait_for_function("document.querySelector('#signupError').textContent.includes('подтвердить')")
                assert await dialog.is_visible() and await error.is_visible()
                await submit.click()
                await dialog.wait_for(state="hidden")
                await cta.wait_for(state="detached")
                assert len(submissions) == 3
                assert buf.getvalue() in submissions[-1] and "Физика".encode() in submissions[-1]
                await page.locator("#screen-profile.active").wait_for()
                await page.click("#profileOptions")
                await page.locator("#btnOpenOnboarding").click()
                await button.click()
                await button.click()
                assert "Открыть профиль" in await button.inner_text()
            assert not await page.evaluate("window.links")
            assert not errors
        finally:
            await browser.close()
