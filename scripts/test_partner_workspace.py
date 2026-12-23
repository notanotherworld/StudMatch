import pytest
from scripts.test_deck_ui import deck
from scripts.test_partner_desk import seed, url
from scripts.test_webapp_signup import mini  # noqa:F401


@pytest.mark.asyncio
async def test_workspace(mini):
    c, s, _ = mini
    await seed(s)
    data = (await c.get(url)).json()
    data.setdefault(
        "progress",
        dict(
            campus="Кампус",
            weekly=dict(start="2026-12-21", registered=3, active=1),
            badges=[dict(name="Старт", goal=1, earned=True)],
            people=[dict(label="Вы", rank=1, score=25, me=True)],
            teams=[],
            analytics=dict(
                buyers=1,
                conversion=4,
                days=[dict(date="2026-12-22", registered=3, active=1)],
            ),
        ),
    )

    async def api(path, q, req):
        if path == "ambassador":
            return {"status": "approved"}
        if path == "ambassador/desk":
            return dict(data)

    async with deck(api) as page:
        await page.set_viewport_size(dict(width=320, height=568))
        await page.click("[data-tab=profile]")
        await page.click("#partnerBtn")
        await page.click("#ambGuide", timeout=2000)
        for i in range(3):
            await page.click("#ambLearn")
        await page.wait_for_selector("#ambGuideDone")
        for key in ("ambWeek", "ambRanks", "ambStats", "ambAwards"):
            await page.click("#" + key)
            await page.wait_for_selector("#ambContent:not(:empty)")
            assert await page.locator(".paBody").evaluate(
                "e=>e.scrollWidth<=e.clientWidth"
            )
        await page.click("#paClose")
        data["registered"] += 2
        await page.click("#partnerBtn")
        await page.wait_for_selector("#ambNews")
        assert "+2" in await page.inner_text("#ambNews")
        assert await page.is_visible("#ambGuideDone")
        await page.click("#ambNewsRead")
        await page.click("#paClose")
        await page.click("#partnerBtn")
        await page.wait_for_selector("#ambWeek")
        assert not await page.is_visible("#ambNews")
