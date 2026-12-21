from sqlalchemy import select
from . import visibility
from .models import AccountBlock as Block, Profile, User


def excluded(uid):
    return select(Block.target_id).where(Block.owner_id == uid).union(
        select(Block.owner_id).where(Block.target_id == uid))


def available_to(uid):
    return User.deactivated.is_(False) & User.id.not_in(excluded(uid))


async def contact_allowed(db, uid, other):
    return bool(await db.scalar(select(User.id).where(
        User.id == other, User.is_active.is_(True), available_to(uid))))


async def profile_allowed(db, uid, other, channel):
    """Recheck a previously delivered card before acting on it."""
    if not await contact_allowed(db, uid, other):
        return False
    return bool(await db.scalar(select(Profile.user_id).where(
        Profile.user_id == other, Profile.is_visible.is_(True),
        visibility.permitted(channel, Profile.user_id))))
