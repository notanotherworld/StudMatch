from sqlalchemy import select
from .models import AccountBlock as Block, User


def excluded(uid):
    return select(Block.target_id).where(Block.owner_id == uid).union(
        select(Block.owner_id).where(Block.target_id == uid))


def available_to(uid):
    return User.deactivated.is_(False) & User.id.not_in(excluded(uid))


async def contact_allowed(db, uid, other):
    return bool(await db.scalar(select(User.id).where(
        User.id == other, User.is_active.is_(True), available_to(uid))))
