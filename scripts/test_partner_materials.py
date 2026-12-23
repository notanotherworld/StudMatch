from datetime import UTC, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

from database.models import GrowthPartner, PartnerApplication, University
from scripts.test_deck_ui import deck
from scripts.test_partner_apply import ready, url
from scripts.test_webapp_signup import mini  # noqa: F401


@pytest.mark.asyncio
async def test_partner_materials(mini, monkeypatch, tmp_path):
    from web.routers import webapp

    monkeypatch.setattr(webapp.settings, "BOT_USERNAME", "StudyBot")
    client, sessions, _ = mini
    await ready(sessions)
    campus = "Политех"
    async with sessions() as db:
        db.add(University(id=17, name=campus, short_name=campus, city="Казань"))
        await db.flush()
        db.add(
            PartnerApplication(
                user_id=401, campus=17, status="approved", plan="Встречи клуба"
            )
        )
        db.add(GrowthPartner(user_id=401, approved_at=datetime.now(UTC)))
        await db.commit()

    links = []

    async def api(path, q, req):
        if path in ("ambassador", "ambassador/desk"):
            return (await client.get(url + path[len("ambassador") :])).json()
        if path == "invite":
            assert req.method == "POST"
            data = (await client.post("/api/webapp/invite")).json()
            links.append(data["url"])
            return data

    async with deck(api) as p:
        await p.set_viewport_size(dict(width=320, height=568))
        await p.click(".nav-tab-btn[data-tab=profile]")
        await p.click("#partnerBtn")
        await p.evaluate("""() => {
            window.labels = [];
            const proto = CanvasRenderingContext2D.prototype, draw = proto.fillText;
            proto.fillText = function(...args) { labels.push(args[0]); draw.apply(this,args); };
            Object.defineProperty(navigator,'clipboard',{value:undefined});
            window.Telegram = {WebApp:{openTelegramLink: link => window.shared = link}};
        }""")
        await p.click("#ambMaterials", timeout=2500)
        library = p.locator("#ambLibrary")
        field = library.locator("textarea")
        await field.wait_for(timeout=2500)
        (link,) = links
        texts = set()
        for n in range(3):
            await library.locator("#ambTemplate").select_option(index=n)
            text = await field.input_value()
            assert campus in text and "College" not in text and text.endswith(link)
            texts.add(text)
        assert len(texts) == 3
        await library.locator("#ambCopy").click()
        assert await field.evaluate(
            "e=>e.selectionStart===0 && e.selectionEnd===e.value.length"
        )
        await library.locator("#ambShare").click()
        shared = urlsplit(await p.evaluate("window.shared"))
        assert shared.netloc == "t.me" and shared.path == "/share/url"
        assert parse_qs(shared.query) == {
            "url": [link],
            "text": [text.removesuffix(link).strip()],
        }
        zxingcpp = pytest.importorskip("zxingcpp")
        await library.locator("summary").click()
        for kind, size in [
            ("square", (1080, 1080)),
            ("story", (1080, 1920)),
            ("wide", (1200, 630)),
        ]:
            await p.evaluate("labels.length = 0")
            await library.locator("details select").select_option(kind)
            async with p.expect_download() as job:
                await library.locator("details a").click()
            assert campus in await p.evaluate("labels")
            download = await job.value
            path = tmp_path / download.suggested_filename
            await download.save_as(path)
            with Image.open(path) as img:
                assert img.format == "PNG" and img.size == size
                assert zxingcpp.read_barcode(img.convert("RGB")).text == link
            assert await library.evaluate("e=>e.scrollWidth<=e.clientWidth")
