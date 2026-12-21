"""Track signed student grants separately from public session identifiers."""
import hashlib
import json
import time
import uuid

from fastapi import HTTPException
from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError

from database.models import MiniSession


def ended():
    return HTTPException(401, 'Сессия завершена', headers={'X-Session-Ended': '1'})


async def require_session(db, claims, *, issuing=False):
    now = int(time.time())
    if claims.get('role') != 'student' or int(claims.get('exp') or 0) <= now:
        raise ended()
    uid = int(claims['user_id'])
    # Pre-migration JWTs have no unique grant ID. Adopt on first authenticated use.
    fingerprint = hashlib.sha256(json.dumps(claims, sort_keys=True).encode()).hexdigest()
    query = select(MiniSession.id, MiniSession.revoked).where(
        MiniSession.fingerprint == fingerprint, MiniSession.user_id == uid)
    row = (await db.execute(query)).first()
    if not row:
        if claims.get('managed') and not issuing:
            raise ended()
        sid = uuid.uuid4().hex
        if db.get_bind().dialect.name == 'sqlite':
            # SQLite savepoints may become the outer transaction. Finish the
            # adoption write before either request starts its vacancy swipe.
            from sqlalchemy.dialects.sqlite import insert
            stmt = insert(MiniSession).values(id=sid, user_id=uid, fingerprint=fingerprint,
                                              created_at=now, expires_at=int(claims['exp']))
            await db.execute(stmt.on_conflict_do_nothing(index_elements=['fingerprint']))
            await db.execute(delete(MiniSession).where(MiniSession.expires_at <= now))
            await db.commit()
            row = (await db.execute(query)).first()
            if not row or row.revoked:
                raise ended()
            return row.id
        try:
            # Concurrent first requests may adopt the same grant. Roll back only
            # the insert so the caller's authenticated User stays loaded.
            async with db.begin_nested():
                db.add(MiniSession(id=sid, user_id=uid, fingerprint=fingerprint,
                                   created_at=now, expires_at=int(claims['exp'])))
                await db.flush()
        except IntegrityError:
            row = (await db.execute(query)).first()
        else:
            await db.execute(delete(MiniSession).where(MiniSession.expires_at <= now))
            await db.commit()
            return sid
    if not row or row.revoked:
        raise ended()
    return row.id


async def active_sessions(db, uid, current):
    rows = await db.scalars(select(MiniSession).where(
        MiniSession.user_id == uid, MiniSession.revoked.is_(False),
        MiniSession.expires_at > int(time.time())).order_by(MiniSession.created_at.desc()))
    return [dict(id=row.id, current=row.id == current, created_at=row.created_at,
                 expires_at=row.expires_at) for row in rows]


async def revoke(db, uid, sid):
    result = await db.execute(update(MiniSession).where(
        MiniSession.id == sid, MiniSession.user_id == uid,
        MiniSession.revoked.is_(False)).values(revoked=True))
    await db.commit()
    if not result.rowcount:
        raise HTTPException(404, 'Сессия не найдена')


async def socket_active(ws, factory):
    sid = getattr(ws, 'mini_session_id', None)
    if not sid:
        return True  # employer connection
    async with factory() as db:
        from database.models import User
        if await db.scalar(select(MiniSession.id).join(User, User.id == MiniSession.user_id).where(
                User.is_active.is_(True), User.deactivated.is_(False),
                MiniSession.id == sid, MiniSession.revoked.is_(False),
                MiniSession.expires_at > int(time.time()))):
            return True
    await ws.close(code=1008)
    return False
