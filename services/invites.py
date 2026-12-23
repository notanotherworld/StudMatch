"""Opaque invitations. Only accept trusted Telegram launches. Caller commits."""

import secrets
import re
from datetime import datetime, UTC
from sqlalchemy import select, update
from database.models import InviteCode, User, Profile
from services.growth import claim, eligible


async def complete_signup(db, uid):
    """Claim both bonuses once, in the transaction saving the completed profile."""
    from bot.services.economy_service import reward_referral
    from database.crud import add_superlikes

    from services.growth import recheck
    await recheck(db,uid)
    owner = await db.scalar(
        update(User).where(
            User.id == uid, User.consent_given, ~User.referral_rewarded,
            User.referrer_id != uid,
            select(Profile.user_id).where(Profile.user_id == uid, Profile.is_complete).exists(),
        ).values(referral_rewarded=True).returning(User.referrer_id)
        .execution_options(synchronize_session='fetch')
    )
    if owner and await reward_referral(db, owner, uid, auto_commit=False):
        await add_superlikes(db, owner, 3, auto_commit=False)
        return owner
    return None


async def issue(db, uid):
    if not await db.scalar(
        select(User.id).where(User.id == uid, eligible(), User.consent_given)
    ):
        return None
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    await db.execute(
        insert(InviteCode)
        .values(user_id=uid, code="iv_" + secrets.token_urlsafe(18))
        .on_conflict_do_nothing(index_elements=["user_id"])
    )
    return await db.scalar(select(InviteCode.code).where(InviteCode.user_id == uid))


async def bind(db, buyer, token):
    opaque = re.fullmatch(r"iv_[A-Za-z0-9_-]{24}", token)
    stmt = select(User.id).where(eligible(), User.consent_given, User.id != buyer)
    if opaque:
        stmt = stmt.join(InviteCode, InviteCode.user_id == User.id).where(
            InviteCode.code == token
        )
    elif re.fullmatch(r"ref_[1-9][0-9]{0,18}", token) and int(token[4:]) < 2**63:
        stmt = stmt.where(User.id == int(token[4:]))
    else:
        return False
    owner = await db.scalar(stmt)
    if not owner:
        return False
    if opaque and await claim(db, owner, buyer, datetime.now(UTC)):
        return True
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
        .values(referrer_id=owner)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount == 1


BADGES = (
    (1, "Первый друг"),
    (3, "Своя компания"),
    (5, "Популярный студент"),
    (10, "Душа компании"),
    (25, "Лидер кампуса"),
    (50, "Звезда университета"),
    (100, "Легенда StudMatch"),
)


def badges(registered):
    """Display-only registration milestones, independent of paid partner tiers."""
    goal = next((target for target, _ in BADGES if target > registered), None)
    return {
        "next": goal,
        "remaining": goal - registered if goal else 0,
        "items": [
            {"goal": target, "name": name, "earned": registered >= target}
            for target, name in BADGES
        ],
    }


async def summary(db, uid):
    from sqlalchemy import func
    from database.models import EconomyTransaction as Tx

    invited, registered = (
        await db.execute(
            select(
                func.count(User.id), func.count(User.id).filter(User.consent_given)
            ).where(User.referrer_id == uid, User.id != uid, ~User.is_fake)
        )
    ).one()
    rewards = (
        Tx.user_id == uid,
        Tx.tx_type == "referral",
        Tx.reference_id.startswith("referral_", autoescape=True),
        Tx.amount > 0,
    )
    credits = await db.scalar(select(func.sum(Tx.amount)).where(*rewards))
    rows = await db.execute(
        select(Tx.amount, Tx.created_at)
        .where(*rewards)
        .order_by(Tx.created_at.desc(), Tx.id.desc())
        .limit(10)
    )
    return {
        "invited": invited,
        "registered": registered,
        "badges": badges(registered),
        "credits": credits or 0,
        "history": [
            {"amount": amount, "date": stamp.date().isoformat()}
            for amount, stamp in rows
        ],
    }
