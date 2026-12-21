"""Opaque invitations. Only accept trusted Telegram launches. Caller commits."""

import secrets
import re
from datetime import datetime, UTC
from sqlalchemy import select, update
from database.models import InviteCode, User, Profile
from services.growth import claim, eligible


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
