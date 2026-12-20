import pytest
from datetime import datetime, timezone, timedelta
from database.models import (
    User,
    EconomyTransaction,
    Payment,
    PaymentProduct,
    PaymentStatus,
)
from scripts.test_skip_cooldown import deck

pytestmark = pytest.mark.asyncio


async def test_wallet(deck):
    db, _ = deck
    from web.routers import webapp as api

    u = await db.get(User, 1)
    u.premium_until = datetime.now(timezone.utc) + timedelta(days=2)
    u.boost_until = datetime.now(timezone.utc) - timedelta(hours=1)
    for uid in (1, 2):
        db.add(
            Payment(
                user_id=uid,
                amount_rub=99,
                product=PaymentProduct.credits_100,
                status=PaymentStatus.succeeded,
                snapshot={"title": str(uid), "shop_id": "private"},
            )
        )
        for i in range(13):
            db.add(
                EconomyTransaction(
                    user_id=uid,
                    description=str(uid),
                    amount=2,
                    balance_after=i * 2,
                    tx_type="quest",
                )
            )
    await db.commit()

    async def read(mode, offset=0):
        return await api.shop_wallet(mode, offset, u, db)

    first = await read("credits")
    second = await read("credits", 12)
    assert len(first["rows"]) == 12 and first["more"] and not second["more"]
    rows = first["rows"] + second["rows"]
    assert len({x["id"] for x in rows}) == 13 and all(x["title"] == "1" for x in rows)
    assert [x["title"] for x in first["active"]] == ["Premium"]
    paid = await read("payments")
    assert [x["title"] for x in paid["rows"]] == ["1"] and "private" not in str(paid)


async def test_backpack():
    from scripts.test_shop_flow_ui import Store, deck as browser

    store = Store()

    async def api(path, q, req):
        if path == "economy/wallet":
            paid = "payments" in str(q)
            return dict(
                status="success",
                rows=[
                    dict(
                        id="abc",
                        title="Пополнение" if paid else "Задание",
                        amount=10,
                        balance=40,
                        state="succeeded" if paid else None,
                        date="2026-01-02T03:00:00Z",
                    )
                ],
                active=[dict(title="Premium", end="2030-01-02T03:00:00Z")],
            )
        return await store(path, q, req)

    async with browser(api) as page:
        await page.click("#openShopBtn")
        await page.wait_for_selector(".btn-buy-shop-item")
        assert await page.locator("#walletOpen").count() == 1
        await page.click("#walletOpen")
        await page.wait_for_selector('#walletRows:has-text("Задание")')
        assert "2030" in await page.inner_text("#walletActive")
        await page.wait_for_function(
            "document.querySelector('#shopEquippedCard img.shop-frame-avatar-img')?.naturalWidth>0"
        )
        await page.click("#walletPaid")
        await page.wait_for_selector('#walletRows:has-text("Оплачено")')
        assert not store.posts


async def test_premium_projects():
    from scripts.test_shop_flow_ui import Store, deck as browser

    store = Store()
    store.balance = 600

    async def api(path, q, req):
        if path == "projects/my":
            return dict(status="ok", projects=[dict(id="mine", title="Лаборатория")])
        if path == "projects/mine/boost":
            return dict(
                status="ok",
                plans={"day": "24 ч · 150 зачётов"},
                text="Условия продвижения",
            )
        if path == "economy/shop/catalog":
            return dict(
                status="success",
                items=[
                    dict(
                        code="premium_7d",
                        title="Неделя",
                        bonus_type="premium",
                        bonus_value=7,
                        price_credits=148,
                    )
                ],
            )
        return await store(path, q, req)

    async with browser(api) as page:
        await page.click("#openShopBtn")
        await page.wait_for_selector(".btn-buy-shop-item")
        assert await page.locator("#shopPlus").count() == 1
        await page.click("#shopPlus summary")
        await page.click("#plusPlans button")
        assert "148" in await page.inner_text("#spendConfirmCost")
        await page.click("#btnSpendConfirmCancel")
        await page.click("#plusProjects button")
        await page.click("[data-plan=day]")
        await page.click("#boostCancel")
        assert not store.posts


async def test_sale(deck, monkeypatch):
    from services import shop_checkout

    monkeypatch.setattr(shop_checkout, "_provider", lambda: None)
    monkeypatch.setenv("TESTING", "1")
    from services.shop_catalog import packages, save_package
    from services.shop_checkout import create
    from uuid import uuid4

    db, _ = deck
    now = datetime.now(timezone.utc)
    fields = dict(
        title="Пакет",
        price=99,
        credits=100,
        bonus=0,
        is_active=True,
        sale_price=73,
        sale_start=(now - timedelta(hours=1)).isoformat(),
        sale_end=(now + timedelta(hours=1)).isoformat(),
    )

    async def read():
        return next(x for x in await packages(db) if x["code"] == "credits_100")

    await save_package(db, "credits_100", **fields)
    assert (await read())["price"] == 73
    assert not (await create(db, 1, "credits_100", 99, uuid4(), 100))["ok"]
    fields.update(sale_end=(now - timedelta(minutes=1)).isoformat())
    await save_package(db, "credits_100", **fields)
    assert (await read())["price"] == 99
    assert not (await create(db, 1, "credits_100", 73, uuid4(), 100))["ok"]
    with pytest.raises(ValueError):
        await save_package(db, "credits_100", **(fields | dict(sale_price=101)))


async def test_advisor():
    from scripts.test_shop_flow_ui import Store, deck as browser

    store = Store()

    async def api(path, q, req):
        data = await store(path, q, req)
        if path == "economy/overview":
            data["packages"][2].update(
                on_sale=True,
                regular_price=99,
                change_at="2024-01-02T00:00:00Z",
                one_time=True,
            )
        return data

    async with browser(api) as page:
        await page.click("#openShopBtn")
        await page.wait_for_selector(".btn-buy-shop-item")
        await page.click("#tabShopPacks")
        assert await page.locator("#packGoal").count() == 1
        await page.fill("#packGoal", "64")
        assert "42 ₽" in await page.inner_text("#packChoice")
        assert "99" in await page.inner_text(".shop-intro")
        await page.fill("#packGoal", "12")
        assert "достаточно" in await page.inner_text("#packChoice")
        await page.fill("#packGoal", "1000")
        assert "Нет пакета" in await page.inner_text("#packChoice")
        assert not store.posts


async def test_bundle(deck, monkeypatch):
    from services import shop_checkout

    monkeypatch.setattr(shop_checkout, "_provider", lambda: None)
    monkeypatch.setenv("TESTING", "1")
    from services.shop_catalog import packages, save_package
    from services.shop_checkout import create
    from database.crud import process_payment_refund
    from bot.keyboards.shop import deposit_credits_keyboard
    from uuid import uuid4, UUID

    db, _ = deck
    user = await db.get(User, 1)
    user.credits_balance = 0
    user.superlike_balance = 0
    await save_package(
        db,
        "credits_100",
        title="Набор",
        price=99,
        credits=100,
        bonus=0,
        is_active=True,
        bundle="likes",
    )
    await db.commit()
    board = deposit_credits_keyboard(packages=await packages(db))
    assert any(
        b.callback_data.endswith(":likes") for row in board.inline_keyboard for b in row
    )
    assert not (await create(db, 1, "credits_100", 99, uuid4(), 100))["ok"]
    key = uuid4()
    for _ in range(2):
        result = await create(
            db, 1, "credits_100", 99, key, 100, expected_bundle="likes"
        )
    assert (
        result["is_succeeded"]
        and user.superlike_balance == 3
        and user.credits_balance == 100
    )
    order = await db.get(Payment, UUID(result["payment_id"]))
    await process_payment_refund(db, order.yookassa_payment_id)
    assert user.superlike_balance == 0 and user.credits_balance == 0


async def test_scheduled_admin_offer():
    from services.shop_catalog import packages
    from scripts.test_shop_catalog_admin import (
        db as db_fixture,
        client as client_fixture,
    )
    from contextlib import asynccontextmanager

    async with asynccontextmanager(db_fixture.__wrapped__)() as db:
        async with asynccontextmanager(client_fixture.__wrapped__)(db) as (
            http,
            token,
            admin,
        ):
            now = datetime.now(timezone.utc)
            form = dict(
                code="credits_300",
                title="Набор",
                price=249,
                credits=300,
                bonus=30,
                is_active="on",
                bundle="care",
                sale_price=201,
                sale_start=(now - timedelta(hours=1)).isoformat(),
                sale_end=(now + timedelta(hours=1)).isoformat(),
                csrf_token=token,
            )
            response = await http.post("/admin/economy/packages/edit", data=form)
            assert "success=" in response.headers["location"]
            current = next(p for p in await packages(db) if p["code"] == "credits_300")
            assert current["price"] == 201 and current["bundle"] == "care"
            page = await http.get("/admin/economy")
            assert 'value="201"' in page.text and 'value="care" selected' in page.text


async def test_live_contract(deck, monkeypatch):
    from scripts.test_team_api import client_for
    from services.shop_catalog import save_package
    from services import shop_checkout
    from uuid import uuid4

    monkeypatch.setattr(shop_checkout, "_provider", lambda: None)
    monkeypatch.setenv("TESTING", "1")
    db, _ = deck
    user = await db.get(User, 1)
    user.superlike_balance = 0
    await save_package(
        db,
        "credits_100",
        title="Набор",
        price=99,
        credits=100,
        bonus=0,
        is_active=True,
        bundle="likes",
    )
    await db.commit()
    async with client_for(db, user, monkeypatch) as http:
        ov = (await http.get("economy/overview")).json()
        assert ov["project_rates"]["bonus"] == [24, 0]
        pack = next(p for p in ov["packages"] if p["code"] == "credits_100")
        body = dict(
            request_id=str(uuid4()),
            expected_bundle=pack["bundle"],
            expected_credits=pack["total_credits"],
            expected_price=pack["price"],
            pack_code=pack["code"],
        )
        response = await http.post("economy/payments/create-pack", json=body)
        assert response.json()["is_succeeded"] and user.superlike_balance == 3
        history = (await http.get("economy/wallet?mode=payments")).json()
        assert (
            history["rows"][0]["state"] == "succeeded"
            and "суперлайка" in history["rows"][0]["title"]
        )
        assert (await http.get("economy/wallet?offset=-1")).status_code == 422
