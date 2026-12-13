"""Переход из Mini App к недозаполненной анкете и возврат готового профиля."""
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from jinja2 import Environment, FileSystemLoader


@pytest.mark.asyncio
@pytest.mark.parametrize("complete, hr", [(False, False), (True, False), (False, True)])
async def test_signup_link_only_for_incomplete_student(complete, hr):
    pw = pytest.importorskip("playwright.async_api")
    web = Path(__file__).resolve().parents[1] / "web"
    html = Environment(loader=FileSystemLoader(web / "templates")).get_template("webapp.html").render(
        maintenance_message="", legal={}, bot_username="@campus_test_bot"
    )
    user = {"id": 88, "mode": "dating", "name": "Тест", "is_complete": complete,
            "hr_profiles": [{"id": 3, "name": "Test"}] if hr else []}

    async def route(req):
        url = urlsplit(req.request.url)
        if url.hostname != "campus.test":
            return await req.fulfill(status=204)
        if url.path == "/app":
            return await req.fulfill(content_type="text/html", body=html)
        if url.path in {"/static/webapp/webapp.js", "/static/webapp/webapp.css",
                        "/static/webapp/assets/mascot_hero_3d.jpg"}:
            return await req.fulfill(path=web / url.path.lstrip("/"))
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
            if needs_signup:
                await page.evaluate("window.BOT_USERNAME = ''")
                await shortcut.click()
                assert not await page.evaluate("window.links")
                assert "/start" in await page.locator("#appGlobalToast").inner_text(timeout=1200)
                await page.evaluate("localStorage.removeItem('studmatch_onboarded')")
                await page.reload()
            await button.click()
            await button.click()
            assert "2 месяца" not in await button.inner_text()
            assert ("анкету" in (await button.inner_text()).lower()) == needs_signup
            await button.click()
            expected = ["https://t.me/campus_test_bot?start=signup"] if needs_signup else []
            assert await page.evaluate("window.links") == expected
            if complete:
                await page.locator("#screen-profile.active").wait_for()
            else:
                await page.locator('.nav-tab-btn[data-tab="profile"]').click()
            await page.locator("#btnMyEditTop").wait_for(state="attached")
            cta = page.locator("#completeSignupBtn")
            assert await cta.count() == int(needs_signup)
            if needs_signup:
                await cta.click()
                assert await page.evaluate("window.links") == expected * 2
                user["is_complete"] = True
                await page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
                await cta.wait_for(state="detached", timeout=2000)
                await page.locator("#btnOpenOnboarding").click()
                await button.click()
                await button.click()
                assert "Открыть профиль" in await button.inner_text()
                assert "шесть шагов" not in await page.locator(".onboarding-slide.active").inner_text()
            assert not errors
        finally:
            await browser.close()
