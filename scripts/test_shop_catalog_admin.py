"""In-memory catalog and admin integration tests."""
import os
from types import SimpleNamespace

os.environ.setdefault("BOT_TOKEN", "123456:TEST_TOKEN_FOR_CATALOG")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from bot.keyboards import shop
from database.models import AdminAuditLog, AdminRole, ShopItem, SystemSetting, User, EconomyTransaction
from web.dependencies import generate_csrf_token, get_current_admin, get_db
from web.routers.admin import economy

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        for model in (SystemSetting, ShopItem, AdminAuditLog, User, EconomyTransaction):
            await conn.run_sync(model.__table__.create)
    async with AsyncSession(engine, expire_on_commit=False) as session:
        yield session
    await engine.dispose()


async def test_live_packages(db):
    from services.shop_catalog import CREDIT_PACKAGES, packages, save_package

    assert CREDIT_PACKAGES is shop.CREDIT_PACKAGES
    rows = await packages(db)
    assert rows == [dict(p, is_active=True, total_credits=p["credits"] + p["bonus"]) for p in CREDIT_PACKAGES]
    await save_package(db, "starter_pack_99", title="Старт", price=101, credits=310, bonus=7, is_active=True)
    await db.commit()
    starter = (await packages(db))[0]
    assert starter["total_credits"] == 317 and starter["price"] == 101
    assert starter["perks"][1:] == CREDIT_PACKAGES[0]["perks"][1:]
    assert "317" in starter["short_desc"] and "300" not in starter["perks"][0]
    assert CREDIT_PACKAGES[0]["credits"] == 300


def callbacks(markup):
    data = [b.callback_data for row in markup.inline_keyboard for b in row]
    assert all(len(value.encode()) <= 64 for value in data)
    return data


async def test_keyboard_quotes(db):
    from services.shop_catalog import packages

    assert "shop:deposit_pack:starter_pack_99:99:300" in callbacks(shop.deposit_credits_keyboard())
    assert callbacks(shop.deposit_credits_keyboard(packages=[])) == ["shop:main"]
    assert "shop:starter_already_bought" in callbacks(shop.deposit_credits_keyboard(True))
    rows = await packages(db)
    rows[0]["is_active"] = False
    assert callbacks(shop.deposit_credits_keyboard(packages=rows))[0] == "shop:deposit_pack:credits_100:99:100"
    item = ShopItem(code="a" * 40, price_credits=100, price_rub=1000000, category="consumable")
    assert callbacks(shop.shop_item_detail_keyboard(item, 100))[:2] == [
        f"shop:buy:{item.code}:100", f"shop:buy_rub:{item.code}:1000000"]
    item.code = "я" * 50
    assert callbacks(shop.shop_item_detail_keyboard(item, 100)) == ["shop:cat:consumable"]


@pytest_asyncio.fixture
async def client(db):
    app = FastAPI()
    app.include_router(economy.router, prefix="/admin")
    app.dependency_overrides[get_db] = lambda: db
    token = generate_csrf_token("synthetic")

    @app.middleware("http")
    async def csrf(request, call_next):
        request.state.csrf_token = token
        return await call_next(request)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="https://test") as http:
        assert (await http.get("/admin/economy")).status_code == 302
        admin = SimpleNamespace(role=AdminRole.superadmin, login="test", id=1)
        app.dependency_overrides[get_current_admin] = lambda: admin
        http.cookies.set("admin_token", "synthetic")
        yield http, token, admin


async def test_admin_packages(db, client):
    from services.shop_catalog import packages

    http, token, admin = client
    url = "/admin/economy/packages/edit"
    data = dict(code="credits_300", price=223, title="Пробный", credits=350, bonus=50)
    assert (await http.post(url, data=data)).status_code == 403
    data["csrf_token"] = token
    admin.role = "viewer"
    assert (await http.post(url, data=data)).status_code == 403
    admin.role = AdminRole.superadmin
    for bad in (dict(price=0), dict(code="new"), dict(bonus=-1), dict(title=" "), dict(credits=-1)):
        assert "error=" in (await http.post(url, data=data | bad)).headers["location"]
    assert await db.scalar(select(SystemSetting)) is None
    assert "success=" in (await http.post(url, data=data)).headers["location"]
    assert not any(p["code"] == data["code"] for p in await packages(db))
    page = await http.get("/admin/economy")
    assert url in page.text and "Пробный" in page.text and token in page.text
    assert (await db.scalar(select(AdminAuditLog))).target_id == data["code"]
    await http.post(url, data=data | {"is_active": "on"})
    assert "shop:deposit_pack:credits_300:223:400" in callbacks(shop.deposit_credits_keyboard(packages=await packages(db)))
    setting = await db.scalar(select(SystemSetting))
    setting.value = '{"price":true}'
    await db.commit()
    assert not any(p["code"] == data["code"] for p in await packages(db))


async def test_item_validation_and_audit(db, client):
    http, token, _ = client
    base = "/admin/economy/items/"
    data = dict(code="custom_like", title="Лайки", bonus_type="superlike", price_credits=20,
                price_rub="29", bonus_value=3, csrf_token=token)
    for bad in (dict(bonus_type="unsupported"), dict(price_credits=0), dict(price_rub="-5"),
                dict(bonus_value=0), dict(code="x:y"), dict(code="a" * 51), dict(code="credits_100"),
                dict(category="cosmetic", bonus_type="frame"), dict(duration_days="bad")):
        assert "error=" in (await http.post(base + "add", data=data | bad)).headers["location"]
    assert await db.scalar(select(ShopItem)) is None
    assert "success=" in (await http.post(base + "add", data=data)).headers["location"]
    item = await db.scalar(select(ShopItem))
    data.update(item_id=item.id, is_active="on", price_credits=80)
    assert "error=" in (await http.post(base + "edit", data=data | {"bonus_type": "bad"})).headers["location"]
    await db.refresh(item)
    assert item.price_credits == 20
    assert "success=" in (await http.post(base + "edit", data=data)).headers["location"]
    await db.refresh(item)
    assert item.price_credits == 80 and item.is_active
    await http.post(base + "toggle", data=data)
    await db.refresh(item)
    assert not item.is_active
    assert sorted(await db.scalars(select(AdminAuditLog.action))) == [
        "add_shop_item", "edit_shop_item", "toggle_shop_item"]
