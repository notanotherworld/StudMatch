from datetime import timedelta
from unittest.mock import AsyncMock

import pytest

from database import crud
from database.models import Payment, PaymentProduct, PaymentStatus, User
from scripts.test_skip_cooldown import deck

pytestmark = pytest.mark.asyncio


async def buy(db, tag, kind, value, legacy=False):
    product = PaymentProduct.premium_1m if kind == 'premium' else PaymentProduct.boost_24h
    db.add(Payment(user_id=1, yookassa_payment_id=tag, product=product, amount_rub=100,
                   snapshot=None if legacy else dict(kind='item', code=tag, bonus_type=kind, bonus_value=value)))
    await db.commit()
    assert await crud.confirm_payment(db, tag)
    db.expunge_all()


@pytest.mark.parametrize('kind,unit', [('premium', timedelta(days=1)), ('boost', timedelta(hours=1))])
@pytest.mark.parametrize('gap', [0, 3, 10])
@pytest.mark.parametrize('first', ['old', 'new'])
async def test_replay(deck, kind, unit, gap, first):
    db, clock = deck
    start = clock.instant
    await buy(db, 'old', kind, 7)
    clock.instant += gap * unit
    await buy(db, 'new', kind, 30)
    field = kind + '_until'
    for _ in range(2):
        await crud.process_payment_refund(db, first)
        db.expunge_all()
        expected = clock.instant + 30 * unit if first == 'old' else start + 7 * unit
        assert crud._to_utc_aware(getattr(await db.get(User, 1), field)) == (expected if expected > clock.instant else None)
    await crud.process_payment_refund(db, 'new' if first == 'old' else 'old')
    db.expunge_all()
    assert getattr(await db.get(User, 1), field) is None


@pytest.mark.parametrize('kind', ['premium','boost'])
async def test_legacy_then_independent(deck, monkeypatch, kind):
    db, clock = deck
    import bot.utils.dynamic_settings as settings
    monkeypatch.setattr(settings, 'get_payment_products_catalog', AsyncMock(return_value=[]))
    await buy(db,'legacy',kind,30,legacy=True)
    clock.instant += timedelta(days=40)
    await buy(db,'second',kind,7)
    field = kind + '_until'
    expected = getattr(await db.get(User,1),field)
    await crud.process_payment_refund(db,'legacy')
    db.expunge_all()
    assert getattr(await db.get(User,1),field) == expected


async def test_unrelated_extension(deck):
    db, clock = deck
    await buy(db,'one','premium',30)
    u = await db.get(User,1)
    u.premium_until += timedelta(days=5)
    await db.commit()
    clock.instant += timedelta(days=3)
    await crud.process_payment_refund(db,'one')
    db.expunge_all()
    assert crud._to_utc_aware((await db.get(User,1)).premium_until) == clock.instant + timedelta(days=2)
