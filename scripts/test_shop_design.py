import os
import pytest
from scripts.test_shop_flow_ui import Store, deck


@pytest.mark.asyncio
@pytest.mark.parametrize("width,theme", [(320, "dark"), (390, "light")])
async def test_market(width, theme):
    store = Store()
    store.balance = 80

    async def api(path, q, req):
        data = await store(path, q, req)
        if path == "economy/shop/catalog":
            data["items"] = [
                dict(
                    code=k,
                    title=t,
                    price_credits=p,
                    description=d,
                    icon=i,
                    bonus_type=k.split("_")[0],
                )
                for k, t, p, d, i in [
                    (
                        "boost_24h",
                        "Буст на сутки",
                        120,
                        "Поднимите анкету в ленте на 24 часа",
                        "⚡",
                    ),
                    ("superlike_1", "Суперлайк", 25, "Покажите особый интерес", "⭐"),
                    ("rewind", "Откат свайпа", 80, "Верните пропущенную анкету", "🔄"),
                    ("frame_gold", "Золотая рамка", 160, "Украсьте своё фото", "👑"),
                ]
            ]
        if path == "economy/overview":
            data["packages"][0]["title"] = "Студенческий"
            data["packages"][2]["title"] = "Первокурсник"
        return data

    async with deck(api) as page:
        await page.set_viewport_size(
            dict(width=width, height=568 if width == 320 else 844)
        )
        await page.evaluate("t=>document.documentElement.dataset.theme=t", theme)
        await page.click("#openShopBtn")
        await page.wait_for_selector(".btn-buy-shop-item")
        await page.wait_for_timeout(450)
        if os.getenv("MARKET_SCREEN"):
            await page.screenshot(path=f"market-{width}.png")
        assert await page.locator("#shopAffordable").count() == 1
        await page.click("#shopAffordable")
        assert await page.locator(".btn-buy-shop-item").count() == 2
        assert not await page.is_visible("#shopSpecialOffer")
        assert await page.locator(".shop-modal-body").evaluate(
            "el=>el.scrollWidth<=el.clientWidth+1"
        )
        await page.click("#shopAffordable")
        await page.click("#shopChipCredits")
        await page.wait_for_selector("#btnBuyStarterPack")
        if os.getenv("MARKET_SCREEN"):
            await page.screenshot(path=f"packs-{width}.png")
        assert not store.posts
