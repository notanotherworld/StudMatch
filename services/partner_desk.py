"""Read-only ambassador dashboard. Amounts in kopecks, never payable."""

from datetime import datetime, UTC
from sqlalchemy import select, func
from database.models import (
    GrowthEntry as Entry,
    GrowthReferral as Ref,
    GrowthPartner,
    User,
)
from services import partner_progress
from services.growth import active_count, eligible, utc
from services.ambassador import TIERS, rate


async def overview(db, uid, page):
    now = datetime.now(UTC)
    enabled = await db.scalar(
        select(GrowthPartner.enabled)
        .join(User, User.id == GrowthPartner.user_id)
        .where(
            User.id == uid,
            eligible(),
            User.consent_given,
            GrowthPartner.approved_at <= now,
        )
    )
    if not enabled:
        return None
    registered = await db.scalar(
        select(func.count())
        .select_from(Ref)
        .join(User, User.id == Ref.buyer_id)
        .where(
            Ref.partner_id == uid,
            User.referrer_id == uid,
            eligible(),
            User.consent_given,
        )
    )
    active = await active_count(db, uid, now)
    tiers = list(reversed(TIERS))
    goal = next((n for n, _ in tiers if n > active), None)
    own = Entry.partner_id == uid
    credit, refund = (
        await db.execute(
            select(
                func.sum(Entry.delta).filter(Entry.refunded == 0),
                func.sum(Entry.delta).filter(Entry.refunded > 0),
            ).where(own)
        )
    ).one()
    credit = int(credit or 0)
    refund = -int(refund or 0)
    rows = (
        await db.scalars(
            select(Entry)
            .where(own)
            .order_by(
                Entry.recorded_at.desc(), Entry.payment_id.desc(), Entry.refunded.desc()
            )
            .offset((page - 1) * 20)
            .limit(21)
        )
    ).all()
    from services.shadow_payout import wallet

    return dict(
        progress=await partner_progress.overview(db, uid, now=now),
        wallet=await wallet(db, uid),
        registered=registered,
        active=active,
        rate=rate(active),
        tiers=tiers,
        next=goal,
        credited=credit,
        reversed=refund,
        net=credit - refund,
        more=len(rows) > 20,
        history=[
            dict(
                date=utc(r.recorded_at).isoformat(),
                kind="refund" if r.refunded else "credit",
                delta=r.delta,
                percent=r.percent,
            )
            for r in rows[:20]
        ],
    )
