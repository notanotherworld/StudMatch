import pytest
from uuid import uuid4
from sqlalchemy import select, func
from database import crud
from database.models import Payment, User, PaymentProduct, ShopItem, EconomyTransaction
from scripts.test_skip_cooldown import deck

pytestmark = pytest.mark.asyncio


async def test_credit_receipt(deck):
    db, _ = deck
    user = await db.get(User, 1)
    user.credits_balance = 150
    user.superlike_balance = 0
    item = ShopItem(
        code="pack",
        title="Likes",
        bonus_type="superlike",
        bonus_value=2,
        price_credits=50,
    )
    db.add(item)
    await db.commit()
    key = uuid4()

    async def buy(price):
        return await crud.buy_shop_item_with_credits(
            db, 1, "pack", expected_price=price, request_id=key
        )

    assert not (await buy(40))[0] and user.credits_balance == 150
    assert (await buy(50))[0]
    item.price_credits = 60
    await db.commit()
    assert (await buy(50))[0]
    assert user.credits_balance == 100 and user.superlike_balance == 2
    assert await db.scalar(select(func.count()).select_from(EconomyTransaction)) == 1
    assert not (
        await crud.buy_shop_item_with_credits(
            db, 1, "other", expected_price=50, request_id=key
        )
    )[0]


@pytest.mark.parametrize("kind", ["pack", "item"])
async def test_frozen_reward(deck, kind):
    db, _ = deck
    u = await db.get(User, 1)
    u.credits_balance = 5
    u.superlike_balance = 1
    p = Payment(
        user_id=1,
        product=PaymentProduct.credits_100,
        product_code="credits_100",
        amount_rub=99,
        yookassa_payment_id="fixture",
        snapshot=dict(
            kind=kind,
            code="credits_100",
            total_credits=456,
            bonus_type="superlike",
            bonus_value=7,
        ),
    )
    db.add(p)
    await db.commit()
    assert await crud.confirm_payment(db, "fixture")
    assert not await crud.confirm_payment(db, "fixture")
    assert (u.credits_balance, u.superlike_balance) == (
        (461, 1) if kind == "pack" else (5, 8)
    )
    await crud.process_payment_refund(db, "fixture")
    await crud.process_payment_refund(db, "fixture")
    assert (u.credits_balance, u.superlike_balance) == (5, 1)


async def test_view_and_checkout_contract(deck, monkeypatch):
    from web.routers import webapp as api
    from unittest.mock import AsyncMock
    from datetime import datetime

    db, _ = deck
    u = await db.get(User, 1)
    u.credits_balance = 60
    db.add(ShopItem(code="test", title="test", price_credits=10, bonus_type="freeze"))
    await db.commit()
    monkeypatch.setattr(
        api, "check_economy_rate_limit_async", AsyncMock(return_value=True)
    )
    ov = await api.webapp_economy_overview(u, db)
    assert datetime.fromisoformat(ov["next_quest_reset_at"]).hour == 21
    key = uuid4()
    req = api.BuyShopItemRequest(item_code="test", expected_price=9, request_id=key)
    assert not (await api.webapp_shop_buy(req, u, db))["ok"]
    req.expected_price = 10
    for _ in range(2):
        assert (await api.webapp_shop_buy(req, u, db))["new_balance"] == 50
    assert (await api.webapp_pending_payments(u, db))["payments"] == []


async def test_old_buttons(deck):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from bot.handlers import shop

    db, _ = deck
    u = await db.get(User, 1)
    u.credits_balance = 50
    db.add(ShopItem(code="test", title="test", price_credits=10, bonus_type="freeze"))
    await db.commit()
    cb = SimpleNamespace(data="shop:buy:test", message=AsyncMock(), answer=AsyncMock())
    await shop.cb_shop_buy_credits(cb, u, db)
    assert u.credits_balance == 50


async def test_bot_receipt_dispatch(deck):
    from aiogram import Bot, Dispatcher
    from aiogram.types import Update
    from unittest.mock import patch
    from bot.handlers import shop
    from bot.keyboards.shop import shop_item_detail_keyboard

    db, _ = deck
    u = await db.get(User, 1)
    u.credits_balance = 60
    u.superlike_balance = 0
    item = ShopItem(
        code="test",
        title="Likes",
        bonus_type="superlike",
        bonus_value=1,
        price_credits=10,
    )
    db.add(item)
    await db.commit()
    data = shop_item_detail_keyboard(item, 60).inline_keyboard[0][0].callback_data
    assert data == "shop:buy:test:10"
    dispatcher = Dispatcher()
    dispatcher.include_router(shop.router)
    bot = Bot("123456:offline_fixture")

    async def send(*args, **kwargs):
        return True

    try:
        with patch.object(Bot, "__call__", send):
            for event in (1, 2):
                person = dict(id=1, is_bot=False, first_name="Test")
                update = Update.model_validate(
                    {
                        "update_id": event,
                        "callback_query": {
                            "id": str(event),
                            "from": person,
                            "chat_instance": "test",
                            "data": data,
                            "message": {
                                "message_id": 7,
                                "date": 1700000000,
                                "chat": {"id": 1, "type": "private"},
                                "text": "test",
                            },
                        },
                    }
                )
                await dispatcher.feed_update(bot, update, db=db, user=u)
        assert (u.credits_balance, u.superlike_balance) == (50, 1)
    finally:
        await bot.session.close()
        dispatcher.sub_routers.remove(shop.router)
        shop.router._parent_router = None


async def test_schema_upgrade_preserves_orders():
    import sqlalchemy as sa
    from database.shop_schema import upgrade

    engine = sa.create_engine("sqlite://")
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "CREATE TABLE payments (id INTEGER PRIMARY KEY,user_id INTEGER,status TEXT,created_at TEXT)"
        )
        conn.exec_driver_sql("INSERT INTO payments VALUES (1,1,'pending','2026-01-01')")
        upgrade(conn)
        upgrade(conn)
        assert conn.exec_driver_sql(
            "SELECT status,request_id,snapshot,checkout_url FROM payments"
        ).one() == ("pending", None, None, None)
        assert "shop_receipts" in sa.inspect(conn).get_table_names()
    engine.dispose()
