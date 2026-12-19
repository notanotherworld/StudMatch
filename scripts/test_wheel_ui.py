import pytest
from scripts.test_deck_ui import deck


@pytest.mark.asyncio
@pytest.mark.parametrize("free,width", [(True, 390), (False, 320)])
async def test_wheel(free, width):
    calls = []

    async def api(path, q, req):
        if path == "economy/wheel/status":
            return dict(
                status="success",
                credits_balance=90,
                can_spin_free=free and not calls,
                seconds_left=3600,
                paid_price=32,
            )
        if path == "economy/wheel/spin":
            calls.append(req.post_data_json)
            return dict(
                status="success",
                new_balance=95,
                sector=dict(
                    sector_id=0, sector_title="+5 Зачётов", sector_code="credits_5"
                ),
            )

    async with deck(api) as page:
        await page.set_viewport_size(dict(width=width, height=844 if free else 568))
        await page.emulate_media(
            reduced_motion="reduce" if not free else "no-preference"
        )
        from pathlib import Path

        await page.route(
            "**/gifts/gift_bear.webp*",
            lambda route: route.fulfill(
                path=Path("web/static/webapp/gifts/gift_bear.webp")
            ),
        )
        if not free:
            await page.evaluate("document.body.dataset.theme='dark'")
        await page.click("#openShopBtn")
        await page.click("#btnOpenFortuneWheel")
        await page.wait_for_selector('#wheelBalance:text("90")', timeout=1500)
        button = "#btnSpinWheelFree" if free else "#btnSpinWheelPaid"
        assert await page.is_visible(button)
        assert await page.locator(button).evaluate(
            "b=>b.getBoundingClientRect().bottom<=innerHeight"
        )
        await page.click(button)
        if not free:
            assert not calls and "32" in await page.inner_text("#spendConfirmCost")
            await page.click("#btnSpendConfirmCancel")
            assert not calls
            await page.click("#wheelCenterCapBtn")
            await page.click("#btnSpendConfirmSubmit")
        await page.wait_for_selector('#fortuneWinRewardPill:text("+5")')
        assert calls == [{"use_paid": not free}]
        await page.click("#closeFortuneWinBtn")
        await page.click("#wheelPrizes summary")
        assert await page.locator("#fortuneSectorsLegend li").count() == 8


@pytest.mark.asyncio
async def test_failed_spin_refresh_does_not_repeat_charge():
    attempts = []

    async def api(path, q, req):
        if path == "economy/wheel/status":
            return dict(
                status="success",
                credits_balance=0,
                can_spin_free=not attempts,
                seconds_left=900,
                paid_price=25,
            )
        if path == "economy/wheel/spin":
            attempts.append(req.post_data_json)
            return dict(status="error", message="Попытка недоступна")

    async with deck(api) as page:
        await page.click("#openShopBtn")
        await page.click("#btnOpenFortuneWheel")
        await page.click("#btnSpinWheelFree")
        await page.click("#wheelRetry")
        await page.wait_for_selector('#btnSpinWheelPaid:text("Не хватает")')
        assert await page.is_disabled("#wheelCenterCapBtn")
        assert await page.is_disabled("#btnSpinWheelPaid")
        assert not await page.is_visible("#fortuneWinModal")
        assert attempts == [{"use_paid": False}]


@pytest.mark.asyncio
@pytest.mark.parametrize("motion", ["reduce", "no-preference"])
async def test_visible_rotation_before_reply_and_landing(motion):
    import asyncio

    release = asyncio.Event()
    calls = []

    async def api(path, q, req):
        if path == "economy/wheel/status":
            return dict(status="success", credits_balance=10, can_spin_free=True)
        if path == "economy/wheel/spin":
            calls.append(req.post_data_json)
            await release.wait()
            return dict(
                status="success",
                sector=dict(
                    sector_id=5, sector_code="boost_6h", sector_title="Буст 6 часов"
                ),
            )

    async with deck(api) as page:
        await page.emulate_media(reduced_motion=motion)
        await page.click("#openShopBtn")
        await page.click("#btnOpenFortuneWheel")
        rotor = page.locator("#fortuneWheelCanvas")
        await rotor.evaluate("el=>{el.animate=undefined}")
        await page.click("#wheelCenterCapBtn")
        try:
            samples = []
            for _ in range(4):
                await page.wait_for_timeout(70)
                samples.append(
                    await rotor.evaluate("el=>getComputedStyle(el).transform")
                )
            assert len(set(samples)) >= 3
            assert not await page.is_visible("#fortuneWinModal")
            assert await page.is_disabled("#wheelCenterCapBtn")
        finally:
            release.set()
        await page.wait_for_selector('#fortuneWinRewardPill:text("Буст")')
        assert await rotor.evaluate(
            "el=>{const a=el.getBoundingClientRect(),b=el.children[5].firstChild.getBoundingClientRect();return Math.abs(b.x+b.width/2-a.x-a.width/2)<2 && b.y<a.y+a.height/3}"
        )
        assert calls == [{"use_paid": False}]
