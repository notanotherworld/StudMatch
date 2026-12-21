from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from database.models import Payment, PaymentProduct, PaymentStatus


@pytest.mark.parametrize(
    "count,percent",
    [
        (0, 15),
        (24, 15),
        (25, 17),
        (49, 17),
        (50, 20),
        (99, 20),
        (100, 22),
        (249, 22),
        (250, 25),
        (999, 25),
    ],
)
def test_rate(count, percent):
    from services.ambassador import rate

    assert rate(count) == percent


START = datetime(2024, 2, 29, 12, tzinfo=UTC)


def order():
    return Payment(
        id=uuid4(),
        user_id=12,
        amount_rub=Decimal("99.90"),
        status=PaymentStatus.succeeded,
        product=PaymentProduct.premium_1m,
        yookassa_payment_id="synthetic",
    )


def simulate(payment, **changes):
    from services.ambassador import Preview, Referral

    book = Preview()
    terms = {
        "ambassador": 11,
        "buyer": 12,
        "approved": START - timedelta(days=1),
        "joined": START,
    }
    terms.update(changes)
    return book, Referral(**terms)


def test_replay_upgrade_refunds():
    p = order()
    b, r = simulate(p)
    assert b.record(p, r, START, 0) == 1499
    assert b.record(p, r, START, 250) == 0
    assert b.record(order(), r, START + timedelta(days=1), 250) == 2498
    assert b.refund(p.id, 1) == -1
    assert b.refund(p.id, 1) == 0
    assert b.refund(p.id, 5000) == -749
    assert b.refund(p.id, 9990) == -749
    assert b.refund(p.id, 9990) == 0
    with pytest.raises(ValueError):
        b.refund(p.id, 9991)


@pytest.mark.parametrize(
    "change",
    [{"ambassador": 12}, {"buyer": 13}, {"approved": START + timedelta(days=1)}],
)
def test_ineligible(change):
    p = order()
    b, r = simulate(p, **change)
    assert not b.record(p, r, START, 50)


@pytest.mark.parametrize(
    "status", [PaymentStatus.pending, PaymentStatus.canceled, PaymentStatus.refunded]
)
def test_unpaid(status):
    p = order()
    p.status = status
    b, r = simulate(p)
    assert not b.record(p, r, START, 50)


def test_cutoff():
    p = order()
    b, r = simulate(p)
    end = datetime(2025, 2, 28, 12, tzinfo=UTC)
    assert not b.record(p, r, end, 50)
    assert not b.record(p, r, START - timedelta(seconds=1), 50)
    assert b.record(p, r, end - timedelta(microseconds=1), 50) == 1998
