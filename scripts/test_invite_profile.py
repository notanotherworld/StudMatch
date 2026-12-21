import pytest
from test_deck_ui import deck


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
