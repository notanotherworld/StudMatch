import pytest

from scripts.test_deck_ui import deck


async def api(path, q, req):
    return None


@pytest.mark.asyncio
@pytest.mark.parametrize("theme", ["dark", "amoled", "light", "auto"])
async def test_boot(theme):
    async with deck(api) as p:
        await p.emulate_media(
            color_scheme="light" if theme in ("dark", "amoled") else "dark"
        )
        await p.evaluate(
            "theme=>{localStorage.setItem('studmatch_tg_user_id','100001');localStorage.setItem('sm:preferences:100001',JSON.stringify({theme}))}",
            theme,
        )

        async def sdk(route):
            await route.fulfill(
                content_type="application/javascript",
                body="window.firstMode=document.documentElement.dataset.theme",
            )

        await p.route("https://telegram.org/js/telegram-web-app.js", sdk)
        await p.reload()
        await p.wait_for_selector(".nav-tab-btn[data-tab=profile]")
        expected = "light" if theme == "light" else "dark"
        assert await p.evaluate("firstMode") == expected
        assert await p.evaluate("document.documentElement.dataset.theme") == expected
        assert await p.evaluate(
            'document.documentElement.classList.contains("app-amoled")'
        ) == (theme == "amoled")
        if theme == "auto":
            await p.emulate_media(color_scheme="light")
            await p.wait_for_function(
                "document.documentElement.dataset.theme==='light'"
            )


@pytest.mark.asyncio
@pytest.mark.parametrize("theme", ["dark", "amoled"])
async def test_panels(theme):
    async with deck(api) as p:
        await p.evaluate(
            "theme=>localStorage.setItem('sm:preferences:100001',JSON.stringify({theme}))",
            theme,
        )
        await p.reload()
        await p.wait_for_selector(".nav-tab-btn[data-tab=profile]")
        await p.wait_for_function("document.documentElement.dataset.theme==='dark'")
        panels = ".onboarding-overlay,.privacy-sheet-content,.privacy-section,.privacy-sheet-footer,.streak-hero-card,.career-composer-card,.send-gift-content,.spend-confirm-content,.gift-textarea,#signupName,.hall-tabs,.admin-stat-card"
        bad = await p.evaluate(
            """sel=>sel.split(',').filter(s=>{const els=[...document.querySelectorAll(s)];return !els.length||els.some(e=>{const c=getComputedStyle(e);return Math.min(...c.backgroundColor.match(/[0-9]+/g).slice(0,3))>170 || c.backgroundImage.includes('255, 255, 255, 0.9')})})""",
            panels,
        )
        assert not bad, bad
        if await p.is_visible("#onboardingCloseBtn"):
            await p.click("#onboardingCloseBtn")
        for tab in ["likes", "matches", "profile", "explore"]:
            await p.click(".nav-tab-btn[data-tab=" + tab + "]")
            assert await p.evaluate("document.documentElement.dataset.theme") == "dark"
