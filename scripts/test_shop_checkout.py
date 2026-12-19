"""Offline checkout tests with a file-backed, disposable database."""
import asyncio
import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as Obj
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.types import ARRAY

os.environ.setdefault("BOT_TOKEN", "123456:TEST_TOKEN_CHECKOUT")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite://")
from database.models import Base, Payment, ShopItem, User

pytestmark = pytest.mark.asyncio


@compiles(ARRAY, "sqlite")
def _array(t, compiler, **kw):
    return "JSON"


class Fake:
    def __init__(self):
        self.posts = []
        self.gets = []
        self.remote = Obj(id="yk-1", status="pending", amount=Obj(value="99.00", currency="RUB"),
                          confirmation=Obj(confirmation_url="https://pay.example/1"))
        self.lost = False

    def create(self, data, idempotency_key):
        self.posts.append((data, idempotency_key))
        if self.lost:
            raise TimeoutError
        return self.remote

    def find_one(self, key):
        self.gets.append(key)
        return self.remote


@pytest_asyncio.fixture
async def shop(tmp_path, monkeypatch):
    from services import shop_checkout as api
    fake = Fake()
    monkeypatch.setattr(api, "_provider", lambda: fake)
    monkeypatch.setattr(api.settings, "YOOKASSA_SHOP_ID", "offline")
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path.as_posix()}/shop.db")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with sessions() as db:
            db.add_all([User(id=1), ShopItem(code="boost_24h", title="Boost", bonus_type="boost",
                                             bonus_value=24, price_rub=99)])
            await db.commit()
            yield api, db, fake, sessions
    finally:
        await engine.dispose()


async def test_item_replay(shop):
    api, db, fake, sessions = shop
    key = uuid4()
    result = await api.create(db, 1, "boost_24h", 99, key, item=True)
    assert result["ok"] and result["payment_status"] == "pending"
    assert result["payment_url"] == "https://pay.example/1"
    assert (await api.create(db, 1, "boost_24h", 99, key, item=True)) == result
    assert not (await api.create(db, 1, "premium_7d", 99, key, item=True))["ok"]
    assert len(fake.posts) == 1
    body, pid = fake.posts[0]
    assert pid == result["payment_id"]
    assert body["metadata"] == {"user_id": "1", "product": "boost_24h", "payment_id": pid}
    async with sessions() as other:
        payment = await other.get(Payment, UUID(pid))
        assert payment.snapshot["bonus_value"] == 24 and payment.snapshot["kind"] == "item"
        assert payment.request_id == key


async def test_pack_race_and_settlement(shop):
    api, db, fake, sessions = shop
    assert not (await api.create(db, 1, "credits_100", 1, uuid4()))["ok"]
    assert not (await api.create(db, 1, "credits_100", 99, uuid4(), 101))["ok"]
    assert not fake.posts
    keys = [uuid4(), uuid4()]

    async def buy(key):
        async with sessions() as session:
            return await api.create(session, 1, "credits_100", 99, key, 100)

    a, b = await asyncio.gather(*(buy(k) for k in keys))
    assert a == b and a["ok"] and len(fake.posts) == 1
    pid = a["payment_id"]
    assert (await api.pending(db, 1)) == [a]
    assert not await api.pending(db, 2)
    assert not (await api.check(db, 2, pid))["ok"] and not fake.gets
    fake.remote.status = "succeeded"
    assert (await api.check(db, 1, pid))["is_succeeded"]
    assert (await api.check(db, 1, pid))["is_succeeded"]
    for key in keys:
        assert (await buy(key))["is_succeeded"]
    assert not await api.pending(db, 1)
    assert fake.gets == ["yk-1"] and len(fake.posts) == 1
    async with sessions() as other:
        assert (await other.get(User, 1)).credits_balance == 100


async def test_unknown_post_resume(shop):
    api, db, fake, _ = shop
    fake.lost = True
    key = uuid4()
    result = await api.create(db, 1, "credits_100", 99, key)
    assert not result["ok"] and result["payment_status"] == "pending"
    fake.lost = False
    assert (await api.check(db, 1, result["payment_id"]))["payment_url"]
    assert len(fake.posts) == 2 and fake.posts[0] == fake.posts[1]


async def test_old_unknown_post_not_reissued(shop):
    api, db, fake, _ = shop
    fake.lost = True
    result = await api.create(db, 1, "credits_100", 99, uuid4())
    p = await db.scalar(select(Payment))
    p.created_at = datetime.now(timezone.utc) - timedelta(days=2)
    await db.commit()
    assert not (await api.check(db, 1, result["payment_id"]))["ok"]
    assert not (await api.create(db, 1, "credits_100", 99, uuid4()))["ok"]
    assert len(fake.posts) == 1


@pytest.mark.parametrize("field,value", [("value", "99.01"), ("currency", "USD"), ("id", "wrong")])
async def test_validation_then_cancel(shop, field, value):
    api, db, fake, _ = shop
    pid = (await api.create(db, 1, "credits_100", 99, uuid4()))["payment_id"]
    fake.remote.status = "succeeded"
    obj = fake.remote if field == "id" else fake.remote.amount
    old = getattr(obj, field)
    setattr(obj, field, value)
    assert not (await api.check(db, 1, pid))["ok"]
    setattr(obj, field, old)
    fake.remote.status = "canceled"
    result = await api.check(db, 1, pid)
    assert result["payment_status"] == "canceled" and not result["payment_url"]
    assert not await api.pending(db, 1)
    assert (await db.get(User, 1)).credits_balance == 0


async def test_production_no_demo(shop, monkeypatch):
    api, db, fake, _ = shop
    monkeypatch.setattr(api, "_provider", lambda: None)
    monkeypatch.setattr(api.settings, "DEBUG", False)
    monkeypatch.delenv("DEBUG", raising=False)
    monkeypatch.delenv("TESTING", raising=False)
    assert not (await api.create(db, 1, "credits_100", 99, None))["ok"]
    assert not await db.scalar(select(Payment))
    monkeypatch.setenv("TESTING", "true")
    assert (await api.create(db, 1, "credits_100", 99, None))["auto_completed"]
    assert (await db.get(User, 1)).credits_balance == 100
