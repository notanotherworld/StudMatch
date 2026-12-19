"""Offline Mini App shop flows, real markup and browser, intercepted API."""
import asyncio
from collections import Counter
from uuid import UUID

import pytest
from scripts.test_deck_ui import deck

pytestmark = pytest.mark.asyncio


class Store:
    def __init__(self):
        self.calls = Counter()
        self.posts = []
        self.balance = 12
        self.price = 61
        self.pending = []
        self.result = dict(status="success", payment_id="pay1", payment_status="pending",
                           payment_url="https://pay.test/one")
        self.hold = asyncio.Event()
        self.hold.set()
        self.fail = False
        self.fail_overview = False

    async def __call__(self, path, query, req):
        key = path.split("/")[-1]
        self.calls[path] += 1
        if path == "economy/overview":
            await self.hold.wait()
            if self.fail_overview:
                return dict(status="error", code=503)
            return dict(status="success", credits_balance=self.balance, can_buy_starter=True,
                        server_time="2024-01-01T22:57:00Z", next_quest_reset_at="2024-01-02T00:00:00Z",
                        packages=[dict(code=k, title=k, price=v, credits=40, bonus=12,
                                       is_available=k != "gone", is_starter=k == "intro")
                                  for k, v in [("regular", 111), ("gone", 1), ("intro", 42)]])
        if path == "economy/shop/catalog":
            if self.fail:
                return dict(status="error", code=503)
            return dict(status="success", items=[dict(code="boost_new", title="Сияние", bonus_type="boost",
                                                      price_credits=self.price)])
        if path == "gifts/catalog":
            return dict(status="success", gifts=[dict(code="gift_bear", title="Мишка", price_credits=10)])
        if key == "pending":
            return dict(status="success", payments=self.pending)
        if key in ("create-pack", "check-status", "buy"):
            self.posts.append((key, req.post_data_json))
            return self.result.copy()


async def test_live_catalog():
    api = Store()
    async with deck(api) as page:
        await page.click("#openShopBtn")
        await page.wait_for_selector(".btn-buy-shop-item")
        assert api.calls["economy/overview"] == api.calls["economy/shop/catalog"] == 1
        assert not api.calls["gifts/catalog"]
        assert "Сияние" in await page.inner_text("#shopSpecialOffer")
        await page.click("#btnBuySpecialOffer")
        assert "intro" in await page.inner_text("#spendConfirmPackTitle")
        await page.click("#btnSpendConfirmSubmit")
        assert not api.posts
        await page.click("#tabShopQuests")
        assert (await page.inner_text("#questsResetCountdown")).startswith("01:0")
        await page.click("#tabShopGifts")
        await page.wait_for_selector(".gift-card-title:text('Мишка')")
        await page.click("#tabShopGifts")
        assert api.calls["gifts/catalog"] == 1


async def test_payment_return():
    api = Store()
    async with deck(api) as page:
        await page.click("#openShopBtn")
        await page.click("#tabShopPacks")
        await page.click("#btnBuyStarterPack")
        assert not api.posts and await page.is_visible("#spendConfirmModal")
        await page.click("#btnSpendConfirmCancel")
        assert not api.posts
        await page.click("#btnBuyStarterPack")
        await page.click("#btnSpendConfirmSubmit")
        await page.wait_for_function("links.length === 1")
        key, body = api.posts[0]
        assert key == "create-pack" and UUID(body.pop("request_id"))
        assert body == dict(pack_code="intro", expected_price=42, expected_credits=52)
        api.result.update(payment_status="succeeded")
        api.balance += 52
        await page.evaluate("window.dispatchEvent(new Event('focus'))")
        await page.wait_for_selector('#shopBalanceDisplay:text("64")')
        assert api.posts[1:] == [("check-status", {"payment_id": "pay1"})]
        assert not await page.is_visible(".shop-payment button")


async def test_price_rejection_and_retry():
    api = Store()
    api.fail = True
    api.balance = 98
    async with deck(api) as page:
        await page.click("#openShopBtn")
        await page.wait_for_selector("#shopNotice button")
        assert not await page.is_visible("#btnBuySpecialOffer")
        api.fail = False
        await page.click("#shopNotice button")
        await page.click(".btn-buy-shop-item")
        api.result = dict(status="error", code=409, message="Цена изменилась")
        api.price = 77
        await page.click("#btnSpendConfirmSubmit")
        await page.wait_for_selector('.btn-buy-shop-item:has-text("77")')
        assert len(api.posts) == 1
        key, body = api.posts[0]
        assert key == "buy" and UUID(body.pop("request_id"))
        assert body == dict(item_code="boost_new", expected_price=61)


@pytest.mark.parametrize("restored", [True, False])
async def test_pending_manual_check(restored):
    api = Store()
    if restored:
        api.pending = [dict(api.result, pack_code="intro", amount_rub=42)]
    else:
        api.result.update(status="error", payment_url=None, code=503)
    async with deck(api) as page:
        await page.click("#openShopBtn")
        await page.click("#tabShopPacks")
        if not restored:
            await page.click("#btnBuyStarterPack")
            await page.click("#btnSpendConfirmSubmit")
        await page.wait_for_selector('.shop-payment button:text("Проверить оплату")')
        assert await page.is_disabled("#btnBuyStarterPack")
        assert await page.evaluate("links.length") == 0
        api.result = dict(status="success", payment_id="pay1", payment_status="canceled")
        await page.click('.shop-payment button:text("Проверить оплату")')
        await page.wait_for_selector("#btnBuyStarterPack:enabled")
        assert api.posts[-1] == ("check-status", {"payment_id": "pay1"})
        assert api.calls["economy/payments/create-pack"] == int(not restored)
        assert not await page.is_visible(".shop-payment")


async def test_failed_balance_does_not_leave_loading_or_enable_spending():
    api = Store()
    api.fail_overview = True
    api.hold.clear()
    async with deck(api) as page:
        await page.click("#openShopBtn")
        await page.click("#tabShopQuests")
        api.hold.set()
        await page.wait_for_selector("#shopNotice button")
        assert not await page.locator(".shop-quest-skeleton").first.is_visible()
        await page.click("#tabShopCatalog")
        assert await page.is_disabled("#btnBuySpecialOffer")
        assert await page.is_disabled(".btn-buy-shop-item")
        assert not api.posts
