import pytest
from test_deck_ui import deck
from scripts.test_webapp_signup import mini  # noqa: F401


@pytest.mark.asyncio
async def test_invite_profile():
    url = "https://t.me/StudyBot?start=iv_" + "a" * 24
    calls = []

    async def api(path, q, req):
        if path == "invite":
            calls.append(req.method)
            return {"code": 503} if len(calls) == 1 else {"url": url}

    async with deck(api) as p:
        await p.set_viewport_size(dict(width=320, height=568))
        await p.evaluate(
            "Object.defineProperty(navigator,'clipboard',{value:{writeText:async t=>window.saved=t}})"
        )
        await p.click(".nav-tab-btn[data-tab=profile]")
        await p.click("#profileInvite", timeout=2000)
        await p.click("#inviteRetry")
        await p.click("#inviteCopy")
        assert await p.evaluate("window.saved") == url
        assert await p.locator("#inviteSheet").evaluate(
            "e=>e.scrollWidth<=e.clientWidth"
        )
        await p.evaluate("()=>{navigator.clipboard.writeText=async()=>{throw Error()}}")
        await p.click("#inviteCopy")
        await p.wait_for_function(
            "document.querySelector('#inviteAddress').selectionEnd===document.querySelector('#inviteAddress').value.length"
        )
        await p.keyboard.press("Escape")
        await p.wait_for_selector("#inviteSheet", state="detached")
        assert calls == ["POST", "POST"]


@pytest.mark.asyncio
async def test_share_and_summary():
    from urllib.parse import parse_qs, urlsplit

    url = "https://t.me/StudyBot?start=iv_" + "x" * 24
    seen = []

    async def api(path, q, req):
        if path == "invite":
            return {"url": url}
        if path == "invite/stats":
            seen.append(req.method)
            if len(seen) == 1:
                return {"code": 503}
            return {
                "invited": 3,
                "registered": 2,
                "credits": 100,
                "history": [{"amount": 50, "date": "2026-01-01"}],
            }

    async with deck(api) as p:
        await p.set_viewport_size(dict(width=320, height=568))
        await p.evaluate(
            "()=>{window.links=[];window.open=u=>links.push(u);if(window.Telegram?.WebApp)Telegram.WebApp.openTelegramLink=u=>links.push(u)}"
        )
        await p.click(".nav-tab-btn[data-tab=profile]")
        await p.click("#profileInvite")
        await p.click("#inviteShare", timeout=1800)
        link = await p.evaluate("links[0]")
        assert link.startswith("https://t.me/share/url?") and parse_qs(
            urlsplit(link).query
        )["url"] == [url]
        await p.click("#statsRetry")
        await p.wait_for_selector("#inviteStats progress")
        assert "100" in await p.inner_text("#inviteStats")
        assert await p.locator("#inviteStats progress").evaluate(
            "e=>e.value===2 && e.max===3"
        )
        assert seen == ["GET", "GET"]


@pytest.mark.asyncio
async def test_profile_badges(mini):
    from database.models import User

    client, sessions, _ = mini
    async with sessions() as db:
        (await db.get(User, 401)).consent_given = True
        db.add_all(
            [User(id=i, referrer_id=401, consent_given=True) for i in range(500, 503)]
        )
        await db.commit()

    async def api(path, q, req):
        if path == "invite/stats":
            return (await client.get("/api/webapp/invite/stats")).json()
        if path == "invite":
            return {"url": "https://t.me/StudyBot?start=iv_" + "a" * 24}

    async with deck(api) as p:
        await p.set_viewport_size(dict(width=320, height=568))
        await p.click(".nav-tab-btn[data-tab=profile]")
        await p.click("#profileInvite")
        await p.click("#inviteBadges summary", timeout=2000)
        assert await p.locator("#inviteBadges li").count() == 7
        assert await p.locator("#inviteBadges li[data-earned=true]").count() == 2
        assert "Осталось: 2" in await p.inner_text("#inviteBadges")
        assert await p.locator("#inviteSheet").evaluate(
            "e=>e.scrollWidth<=e.clientWidth"
        )
