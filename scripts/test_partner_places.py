import pytest
from scripts.test_webapp_signup import mini  # noqa: F401
from scripts.test_partner_apply import ready, body, url
from database.models import User, University, PartnerApplication as App, GrowthPartner
from datetime import datetime, UTC

pytestmark = pytest.mark.asyncio


async def test_places(mini):
    c, s, _ = mini
    await ready(s)
    async with s() as db:
        db.add(
            University(
                id=17, name="Технический университет", short_name="ТУ", city="Казань"
            )
        )
        await db.commit()

    async def remaining():
        res = await c.get(url + "?places=true")
        assert "schools" in res.json(), res.text
        return next(x["free"] for x in res.json()["schools"] if x["id"] == 17)

    assert await remaining() == 3
    assert (await c.post(url, json={**body, "campus": 99999})).status_code == 422
    assert (await c.post(url, json={**body, "campus": 17})).status_code == 200
    assert await remaining() == 3
    async with s() as db:
        assert (await db.get(User, 401)).university_id == 1
        assert (await db.get(App, 401)).campus == 17
        for uid in range(711, 714):
            db.add(User(id=uid, consent_given=True))
            await db.flush()
            db.add(App(user_id=uid, plan="План по вузу", campus=17, status="approved"))
            db.add(GrowthPartner(user_id=uid, approved_at=datetime.now(UTC)))
            await db.commit()
            assert await remaining() == 713 - uid
        await db.delete(await db.get(App, 401))
        await db.commit()
    assert (await c.post(url, json={**body, "campus": 17})).status_code == 409


async def test_picker(mini):
    from scripts.test_deck_ui import deck

    c, s, _ = mini
    await ready(s)
    async with s() as db:
        db.add(
            University(
                id=19, name="Университет технологий", short_name="УТ", city="Москва"
            )
        )
        await db.commit()

    async def api(path, q, req):
        if path != "ambassador":
            return
        response = (
            await c.post(url, json=req.post_data_json)
            if req.method == "POST"
            else await c.get(url, params=q)
        )
        return {"code": response.status_code, **response.json()}

    async with deck(api) as page:
        await page.click("[data-tab=profile]")
        await page.click("#partnerBtn")
        await page.click("#paNext", timeout=3000)
        await page.select_option("#paSchool", "19")
        await page.click("#paNext")
        await page.fill("#partnerDialog textarea", body["plan"])
        await page.click("#paBack")
        await page.click("#paNext")
        assert await page.input_value("#partnerDialog textarea") == body["plan"]
        await page.check("#partnerDialog input")
        await page.click("#partnerSend")
        await page.wait_for_selector('#partnerDialog :text("На рассмотрении")')
    async with s() as db:
        assert (await db.get(App, 401)).campus == 19
