"""Growth 2.0: offline revenue-share preview. No payouts or account writes."""

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from database.models import Payment, PaymentProduct, PaymentStatus

TIERS = ((250, 25), (100, 22), (50, 20), (25, 17), (0, 15))


def rate(active: int) -> int:
    if type(active) is not int or active < 0:
        raise ValueError("Invalid active count")
    return next(percent for threshold, percent in TIERS if active >= threshold)


@dataclass(frozen=True)
class Referral:
    # Trusted direct attribution, not an arbitrary legacy referrer_id.
    ambassador: int
    buyer: int
    approved: datetime
    joined: datetime

    def covers(self, paid: datetime) -> bool:
        if any(t.utcoffset() is None for t in (self.approved, self.joined, paid)):
            raise ValueError("Timezone required")
        start = self.joined.astimezone(UTC)
        try:
            end = start.replace(year=start.year + 1)
        except ValueError:  # leap day
            end = start.replace(year=start.year + 1, day=28)
        return self.ambassador != self.buyer and self.approved <= start <= paid < end


@dataclass(frozen=True)
class Snapshot:
    ambassador: int
    gross: int
    percent: int
    paid: datetime

    def net(self, returned: int) -> int:
        # Half up, once on the remaining purchase value in kopecks.
        return ((self.gross - returned) * self.percent + 50) // 100


class Preview:
    """Single simulation only. Caller supplies verified settlement time and count at settlement."""

    def __init__(self):
        self.orders: dict[UUID, Snapshot] = {}
        self.returned: dict[UUID, int] = {}

    def record(self, p: Payment, r: Referral, paid: datetime, active: int) -> int:
        if (
            not p.id
            or p.id in self.orders
            or p.status != PaymentStatus.succeeded
            or not p.yookassa_payment_id
            or p.user_id != r.buyer
            or not r.covers(paid)
            or not isinstance(p.product, PaymentProduct)
        ):
            return 0
        amount = Decimal(str(p.amount_rub)) * 100
        if not amount.is_finite() or amount != int(amount) or amount <= 0:
            raise ValueError("Invalid RUB amount")
        entry = Snapshot(r.ambassador, int(amount), rate(active), paid)
        self.orders[p.id] = entry
        return entry.net(0)

    def refund(self, payment_id: UUID, cumulative: int) -> int:
        entry = self.orders[payment_id]
        if type(cumulative) is not int or not 0 <= cumulative <= entry.gross:
            raise ValueError("Invalid cumulative refund")
        previous = self.returned.get(payment_id, 0)
        if cumulative <= previous:
            return 0
        self.returned[payment_id] = cumulative
        return entry.net(cumulative) - entry.net(previous)
