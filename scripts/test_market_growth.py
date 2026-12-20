import pytest
from uuid import uuid4
from database import crud
from database.models import User
from scripts.test_skip_cooldown import deck

pytestmark = pytest.mark.asyncio


async def test_history(deck, monkeypatch):
    from scripts.test_team_api import client_for

    db, _ = deck
    user = await db.get(User, 1)
    user.credits_balance = 150
    await db.commit()
    st = await crud.get_fortune_wheel_status(db, 1)
    assert sum(s["probability"] for s in st["sectors"]) == 100
    import secrets

    monkeypatch.setattr(
        secrets.SystemRandom, "choices", lambda self, seq, **kw: [seq[5]]
    )
    assert (await crud.spin_fortune_wheel(db, 1, False))[0]
    assert not (await crud.spin_fortune_wheel(db, 1, False))[0]
    assert (await crud.spin_fortune_wheel(db, 1, True))[0]
    async with client_for(db, user, monkeypatch) as http:
        rows = (await http.get("economy/wheel/history")).json()["rows"]
        assert len(rows) == 2 and {x["cost"] for x in rows} == {0, st["paid_price"]}
        assert all(x["code"] == "boost_6h" for x in rows)
    async with client_for(db, await db.get(User, 2), monkeypatch) as http:
        assert not (await http.get("economy/wheel/history")).json()["rows"]


async def test_rewards_ui():
    from scripts.test_shop_flow_ui import Store, deck as browser

    store = Store()
    claimed = []

    async def api(path, q, req):
        if path == "economy/wheel/status":
            return dict(
                status="success",
                credits_balance=10,
                can_spin_free=True,
                sectors=[
                    dict(x, probability=x["weight"]) for x in crud.FORTUNE_WHEEL_SECTORS
                ],
            )
        if path == "economy/wheel/history":
            return dict(
                status="success",
                rows=[
                    dict(
                        id=1, cost=0, title="Пробный приз", date="2026-01-02T03:00:00Z"
                    )
                ],
            )
        if path == "economy/quests/claim":
            claimed.append(req.post_data_json)
            return dict(status="success", reward_credits=17)
        data = await store(path, q, req)
        if path == "economy/overview":
            data["quests"] = [
                dict(
                    key="a",
                    title="Тест",
                    current_progress=2,
                    target_progress=2,
                    is_ready=not claimed,
                    is_claimed=bool(claimed),
                    reward_credits=17,
                )
            ]
        return data

    async with browser(api) as page:
        await page.click("#openShopBtn")
        await page.wait_for_selector(".btn-buy-shop-item")
        await page.click("#btnOpenFortuneWheel")
        assert await page.locator("#winHistory").count() == 1
        await page.click("#wheelPrizes summary")
        await page.wait_for_selector('#fortuneSectorsLegend:has-text("30%")')
        await page.click("#winHistory summary")
        await page.wait_for_selector('#winList:has-text("Пробный приз")')
        await page.click("#closeFortuneWheelBtn")
        await page.click("#tabShopQuests")
        await page.click("#readyOnly")
        await page.click(".btn-claim-quest")
        await page.wait_for_selector('#freeSummary:has-text("Получено: 1")')
        assert claimed == [{"quest_key": "a"}]


async def test_streak_reset(deck):
    from web.routers.webapp import webapp_economy_overview
    from datetime import datetime, timezone, timedelta

    db, _ = deck
    user = await db.get(User, 1)
    user.streak_days = 6
    user.last_streak_date = datetime.now(timezone.utc) - timedelta(days=4)
    await db.commit()
    data = await webapp_economy_overview(user, db)
    assert data["today_streak_reward"] == crud.STREAK_REWARDS_MAP[1]
    assert data["streak_day"] == 1
    ok, _, _, amount = await crud.claim_daily_streak(db, 1)
    assert ok and amount == data["today_streak_reward"]
    assert not (await crud.claim_daily_streak(db, 1))[0]


async def test_personal_shelf():
    from scripts.test_shop_flow_ui import Store, deck as browser

    store = Store()
    store.balance = 99

    async def api(path, q, req):
        if path == "economy/shop/catalog":
            return dict(
                status="success",
                items=[
                    dict(
                        code="freeze",
                        bonus_type="freeze",
                        title="Защита серии",
                        price_credits=45,
                    ),
                    dict(
                        code="premium_7d",
                        bonus_type="premium",
                        title="Подписка",
                        price_credits=90,
                    ),
                ],
            )
        data = await store(path, q, req)
        if path == "economy/overview":
            data.update(
                streak_days=6,
                streak_freeze_count=0,
                is_premium=True,
                can_claim_streak=True,
                today_streak_reward=24,
            )
        return data

    async with browser(api) as page:
        await page.click("#openShopBtn")
        await page.wait_for_selector(".btn-buy-shop-item")
        assert await page.locator("#personalShelf").count() == 1
        shelf = await page.inner_text("#personalShelf")
        assert "24" in shelf and "Защита серии" in shelf and "Подписка" not in shelf
        await page.click('#personalShelf [data-offer="freeze"]')
        await page.click("#btnSpendConfirmCancel")
        assert not store.posts
        await page.click('#personalShelf [data-offer="streak"]')
        assert await page.is_visible("#btnClaimDailyStreak") and not store.posts


async def test_metrics(deck, monkeypatch):
    from database.models import (
        Payment,
        PaymentProduct,
        PaymentStatus,
        ShopReceipt,
        EconomyTransaction,
    )
    from scripts.test_team_api import client_for
    from services.market_growth import report

    db, _ = deck
    u = await db.get(User, 1)
    u.is_fake = False
    visit = uuid4()
    key = uuid4()
    other = uuid4()
    async with client_for(db, u, monkeypatch) as http:

        async def event(stage, code="", source="shop", req=None):
            return await http.post(
                "economy/market-events",
                json={
                    "visit": str(visit),
                    "stage": stage,
                    "code": code,
                    "source": source,
                    "request_id": str(req) if req else None,
                },
            )

        assert (await event("paid")).status_code == 422
        assert (await event("open")).status_code == 200
        for stage in ["view", "view", "click", "confirm"]:
            assert (
                await event(
                    stage, "credits_100", "smart", key if stage == "confirm" else None
                )
            ).status_code == 200
        for stage in ["view", "click", "confirm"]:
            assert (
                await event(
                    stage, "credits_300", "packs", other if stage == "confirm" else None
                )
            ).status_code == 200
    for state, amount, request in [
        ("succeeded", 79, key),
        ("refunded", 249, other),
        ("pending", 250, uuid4()),
    ]:
        db.add(
            Payment(
                user_id=1,
                request_id=request,
                product=PaymentProduct.credits_100,
                product_code="credits_100" if request == key else "credits_300",
                amount_rub=amount,
                status=PaymentStatus(state),
                snapshot={"on_sale": True, "regular_price": 99},
            )
        )
    for x in [9, -5]:
        db.add(
            EconomyTransaction(
                user_id=1,
                amount=x,
                balance_after=15,
                description="test",
                tx_type="quest",
            )
        )
    await db.commit()
    data = await report(db, 7)
    assert data["net"] == 79 and data["refunds"] == 249 and data["gross"] == 328
    assert data["issued"] == 9 and data["spent"] == 5 and data["visits"] == 1
    offers = {x["source"]: x for x in data["offers"]}
    assert (
        offers["smart"]["wins"] == 1
        and offers["smart"]["views"] == 1
        and offers["packs"]["wins"] == 0
    )
    assert data["paid_visits"] == 1


async def test_events_ui():
    from scripts.test_shop_flow_ui import Store, deck as browser

    store = Store()
    events = []

    async def api(path, q, req):
        if path == "economy/market-events":
            events.append(req.post_data_json)
            return dict(status="success")
        return await store(path, q, req)

    async with browser(api) as page:
        await page.click("#openShopBtn")
        await page.wait_for_selector(".btn-buy-shop-item")
        await page.wait_for_timeout(500)
        assert any(x["stage"] == "open" for x in events) and not any(
            x["source"] == "packs" for x in events
        )
        await page.click("#tabShopPacks")
        await page.click("#btnBuyStarterPack")
        await page.click("#btnSpendConfirmSubmit")
        await page.wait_for_timeout(400)
        rows = [x for x in events if x["code"] == "intro" and x["source"] == "packs"]
        assert {x["stage"] for x in rows} == {"view", "click", "confirm"}
        assert (
            next(x["request_id"] for x in rows if x["stage"] == "confirm")
            == store.posts[0][1]["request_id"]
        )


async def test_admin_report(deck):
    from scripts.test_shop_catalog_admin import client
    from contextlib import asynccontextmanager

    db, _ = deck
    async with asynccontextmanager(client.__wrapped__)(db) as (http, token, admin):
        url = "/admin/economy/analytics"
        page = await http.get(url + "?days=7")
        assert page.status_code == 200 and "Воронка" in page.text
        assert (await http.get(url + "?days=900")).status_code == 422
        admin.role = "viewer"
        assert (await http.get(url)).status_code == 403


async def test_second_checkout_counts(deck, monkeypatch):
    from services.market_growth import Touch, track, report
    from database.models import ShopReceipt

    user = await deck[0].get(User, 1)
    db = deck[0]
    visit = uuid4()
    key = uuid4()
    await track(db, user, Touch(visit=visit, stage="open", source="shop"))
    for stage, request in [
        ("view", None),
        ("click", None),
        ("confirm", uuid4()),
        ("confirm", key),
        ("confirm", key),
    ]:
        await track(
            db,
            user,
            Touch(
                visit=visit,
                stage=stage,
                source="catalog",
                code="rewind",
                request_id=request,
            ),
        )
    db.add(ShopReceipt(user_id=1, request_id=key, code="rewind", price=50))
    await db.commit()
    data = await report(db, 7)
    assert data["paid_visits"] == 1 and data["offers"][0]["wins"] == 1
