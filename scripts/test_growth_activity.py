from datetime import datetime, UTC, timedelta
import pytest
from sqlalchemy import select
from scripts.test_webapp_signup import mini
from database.models import (
    User,
    Profile,
    Payment,
    PaymentProduct,
    GrowthPartner,
    GrowthReferral,
    GrowthEntry,
)
from database import crud
from services import growth

pytestmark = pytest.mark.asyncio


async def setup(sessions):
    start = datetime.now(UTC) - timedelta(days=7)
    async with sessions() as db:
        db.add(User(id=402, consent_given=True))
        await db.flush()
        db.add(GrowthPartner(user_id=402, approved_at=start))
        await db.flush()
        assert await growth.claim(db, 402, 401, start)
        u = await db.get(User, 401)
        u.consent_given = True
        u.email_verified = True
        db.add(Profile(user_id=401, is_complete=True, name="Test"))
        await db.commit()
    return start


async def test_days(mini):
    _, sessions, _ = mini
    t = await setup(sessions)
    async with sessions() as db:
        for n in (1, 1, 2):
            await growth.activity(db, 401, t + timedelta(days=n))
        await db.commit()
    async with sessions() as db:
        assert not (await db.get(GrowthReferral, 401)).activated_at
        await crud.record_new_swipe_progress(db, 401, crud.SwipeAction.skip)
        await db.commit()
    async with sessions() as db:
        assert (await db.get(GrowthReferral, 401)).activated_at


@pytest.mark.parametrize(
    "snapshot",
    [
        None,
        {"kind": "item", "code": "local", "bonus_type": "premium", "bonus_value": 30},
    ],
)
async def test_capture(mini, snapshot, monkeypatch):
    from bot.utils import dynamic_settings
    from unittest.mock import AsyncMock

    monkeypatch.setattr(
        dynamic_settings, "get_payment_products_catalog", AsyncMock(return_value=[])
    )
    _, sessions, _ = mini
    await setup(sessions)
    async with sessions() as db:
        db.add(
            Payment(
                user_id=401,
                amount_rub=100,
                product=PaymentProduct.premium_1m,
                yookassa_payment_id="fixture",
                snapshot=snapshot,
            )
        )
        await db.commit()
        await crud.confirm_payment(db, "fixture")
    async with sessions() as db:
        assert (await db.scalars(select(GrowthEntry.delta))).all() == [1500]
        await crud.process_payment_refund(db, "fixture")
    async with sessions() as db:
        assert sorted((await db.scalars(select(GrowthEntry.delta))).all()) == [
            -1500,
            1500,
        ]


async def test_real_view_and_replay(mini):
    from database import deck_metrics
    from database.models import ModeEnum, GrowthDay

    _, sessions, _ = mini
    await setup(sessions)
    async with sessions() as db:
        token = deck_metrics.ticket("offline", 401, 402, ModeEnum.dating)
        assert await deck_metrics.register(db, "offline", 401, token)
        assert await deck_metrics.register(db, "offline", 401, token)
        assert len((await db.scalars(select(GrowthDay))).all()) == 1
        assert not (await db.get(GrowthReferral, 401)).activated_at


async def test_demo(mini):
    _, sessions, _ = mini
    await setup(sessions)
    async with sessions() as db:
        db.add(
            Payment(
                user_id=401,
                amount_rub=100,
                product=PaymentProduct.premium_1m,
                yookassa_payment_id="demo-1",
                snapshot={
                    "kind": "item",
                    "code": "local",
                    "bonus_type": "premium",
                    "bonus_value": 30,
                },
            )
        )
        await db.commit()
        await crud.confirm_payment(db, "demo-1")
        assert not await db.scalar(select(GrowthEntry))


async def test_tier_from_verified_users(mini):
    _, sessions, _ = mini
    start = await setup(sessions)
    async with sessions() as db:
        for uid in range(500, 525):
            db.add(
                User(id=uid, referrer_id=402, consent_given=True, email_verified=True)
            )
        await db.flush()
        for uid in range(500, 525):
            db.add(Profile(user_id=uid, is_complete=True, name="Test"))
            db.add(
                GrowthReferral(
                    buyer_id=uid,
                    partner_id=402,
                    joined=start,
                    activated_at=start + timedelta(days=3),
                )
            )
        await db.commit()
        for code in ("first", "second"):
            db.add(
                Payment(
                    user_id=401,
                    amount_rub=100,
                    product=PaymentProduct.premium_1m,
                    yookassa_payment_id=code,
                    snapshot={
                        "kind": "item",
                        "code": "local",
                        "bonus_type": "premium",
                        "bonus_value": 30,
                    },
                )
            )
            await db.commit()
            await crud.confirm_payment(db, code)
            (await db.get(User, 500)).deactivated = True
            await db.commit()
    async with sessions() as db:
        assert sorted((await db.scalars(select(GrowthEntry.delta))).all()) == [
            1500,
            1700,
        ]
