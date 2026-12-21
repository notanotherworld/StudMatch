"""Internal simulation only. No public endpoints, payout rights or automatic backfill.
Caller owns transaction; supply trusted registration and settlement timestamps.
"""

from datetime import UTC
from sqlalchemy import select, func, update
from database.models import (
    GrowthPartner,
    GrowthReferral,
    GrowthEntry,
    User,
    Profile,
    Payment,
)
from services.ambassador import Preview, Referral, Snapshot


def utc(value):
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def eligible():
    return User.is_active & ~User.deactivated & ~User.is_fake


async def claim(db, partner, buyer, joined):
    """Only at first registration, never from existing referral history."""
    if partner == buyer or joined.utcoffset() is None:
        return False
    if not await db.scalar(
        select(GrowthPartner.user_id)
        .join(User, User.id == GrowthPartner.user_id)
        .where(
            GrowthPartner.user_id == partner,
            GrowthPartner.enabled,
            GrowthPartner.approved_at <= joined,
            eligible(),
        )
    ):
        return False
    result = await db.execute(
        update(User)
        .where(
            User.id == buyer,
            eligible(),
            ~User.consent_given,
            User.consent_at.is_(None),
            ~User.referral_rewarded,
            User.referrer_id.is_(None),
            ~select(Profile.user_id)
            .where(Profile.user_id == buyer, Profile.is_complete)
            .exists(),
        )
        .values(referrer_id=partner)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        return False
    db.add(GrowthReferral(buyer_id=buyer, partner_id=partner, joined=utc(joined)))
    await db.flush()
    return True


async def lock_payment(db, pid):
    await db.flush()
    return await db.scalar(
        select(Payment)
        .where(Payment.id == pid)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def append(db, pid, snap, returned, delta):
    db.add(
        GrowthEntry(
            payment_id=pid,
            partner_id=snap.ambassador,
            paid=snap.paid,
            percent=snap.percent,
            gross=snap.gross,
            refunded=returned,
            delta=delta,
        )
    )
    await db.flush()
    return delta


async def settle(db, pid, paid):
    p = await lock_payment(db, pid)
    if not p or await db.get(GrowthEntry, (pid, 0)):
        return 0
    link = await db.scalar(
        select(GrowthReferral)
        .join(User, User.id == GrowthReferral.buyer_id)
        .where(
            User.id == p.user_id,
            eligible(),
            User.consent_given,
            User.referrer_id == GrowthReferral.partner_id,
        )
    )
    if not link:
        return 0
    approved = await db.scalar(
        select(GrowthPartner.approved_at)
        .join(User, User.id == GrowthPartner.user_id)
        .where(User.id == link.partner_id, eligible(), GrowthPartner.enabled)
    )
    if not approved:
        return 0
    active = await db.scalar(
        select(func.count())
        .select_from(GrowthReferral)
        .join(User, User.id == GrowthReferral.buyer_id)
        .where(
            GrowthReferral.partner_id == link.partner_id,
            GrowthReferral.activated_at <= paid,
            eligible(),
            User.consent_given,
        )
    )
    preview = Preview()
    delta = preview.record(
        p,
        Referral(link.partner_id, p.user_id, utc(approved), utc(link.joined)),
        paid,
        active,
    )
    if pid not in preview.orders:
        return 0
    return await append(db, pid, preview.orders[pid], 0, delta)


async def reverse(db, pid, cumulative):
    await lock_payment(db, pid)
    last = await db.scalar(
        select(GrowthEntry)
        .where(GrowthEntry.payment_id == pid)
        .order_by(GrowthEntry.refunded.desc())
        .limit(1)
    )
    if not last:
        return 0
    snap = Snapshot(last.partner_id, last.gross, last.percent, last.paid)
    if type(cumulative) is not int or not 0 <= cumulative <= snap.gross:
        raise ValueError("Invalid refund")
    if cumulative <= last.refunded:
        return 0
    return await append(
        db, pid, snap, cumulative, snap.net(cumulative) - snap.net(last.refunded)
    )
