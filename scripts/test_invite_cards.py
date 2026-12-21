import pytest
from PIL import Image
from scripts.test_webapp_signup import mini  # noqa: F401
from scripts.test_deck_ui import deck
from database.models import User


@pytest.mark.asyncio
async def test_cards(mini, monkeypatch, tmp_path):
    from web.routers import webapp

    monkeypatch.setattr(webapp.settings, "BOT_USERNAME", "StudyBot")
    client, sessions, _ = mini
    async with sessions() as db:
        (await db.get(User, 401)).consent_given = True
        await db.commit()

    async def api(path, q, req):
        if path == "invite":
            return (await client.post("/api/webapp/invite")).json()

    async with deck(api) as p:
        await p.set_viewport_size(dict(width=320, height=620))
        await p.click(".nav-tab-btn[data-tab=profile]")
        await p.click("#profileInvite")
        await p.click("#inviteCards summary", timeout=2000)
        link = await p.input_value("#inviteAddress")
        assert link.startswith("https://t.me/StudyBot?start=iv_")
        zxingcpp = pytest.importorskip("zxingcpp")
        for kind, size in [
            ("square", (1080, 1080)),
            ("story", (1080, 1920)),
            ("wide", (1200, 630)),
            ("qr", (1080, 1080)),
        ]:
            await p.select_option("#inviteFormat", kind)
            async with p.expect_download() as job:
                await p.click("#saveInviteCard")
            download = await job.value
            path = tmp_path / download.suggested_filename
            await download.save_as(path)
            with Image.open(path) as img:
                assert img.size == size and img.format == "PNG"
                assert zxingcpp.read_barcode(img.convert("RGB")).text == link
        assert await p.locator("#inviteSheet").evaluate(
            "e=>e.scrollWidth<=e.clientWidth"
        )
