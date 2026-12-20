"""Personal Telegram alerts. Store counts only; claim before network I/O."""
import logging
from datetime import datetime, timezone
from sqlalchemy import select
from .models import AlertCenter as Center, User
from .project_notices import due, insert, MODES

LABELS = dict(likes='Лайки', matches='Мэтчи', messages='Сообщения', gifts='Подарки')
DEFAULT = dict(mode='instant', start=0, end=0, **dict.fromkeys(LABELS, True))


def now():
    return datetime.now(timezone.utc)


async def settings(db, uid):
    row = await db.get(Center, uid, populate_existing=True)
    return {**DEFAULT, **(row.options if row else {})}


async def _lock(db, uid):
    await db.execute(insert(db)(Center).values(user_id=uid, options={}, counts={}).on_conflict_do_nothing())
    return await db.get(Center, uid, populate_existing=True, with_for_update=True)


def _schedule(row, opts, stamp):
    if not row.counts:
        row.oldest = row.next_due = None
    else:
        row.oldest = row.oldest or stamp
        last = None if opts['mode'] == 'instant' else row.last_sent
        row.next_due = due(opts, last, stamp, row.oldest)


async def configure(db, uid, **patch):
    for key, value in patch.items():
        if key not in DEFAULT or type(value) is not type(DEFAULT[key]):
            raise ValueError('Некорректная настройка')
        if (key == 'mode' and value not in MODES) or (key in ('start', 'end') and not 0 <= value < 24):
            raise ValueError('Проверьте режим и время')
    row = await _lock(db, uid)
    row.options = opts = {**DEFAULT, **row.options, **patch}
    row.counts = {k: v for k, v in row.counts.items() if opts[k] and opts['mode'] != 'off'}
    _schedule(row, opts, now())
    await db.commit()
    return opts


async def _eligible(db, uid):
    return await db.scalar(select(User.id).where(User.id == uid, User.is_active.is_(True), User.deactivated.is_(False), User.is_fake.is_not(True)))


async def immediate(db, uid, key):
    """After the domain action commits, authorize one direct send or count it."""
    if key not in LABELS or not await _eligible(db, uid):
        return False
    row = await _lock(db, uid)
    opts = {**DEFAULT, **row.options}
    stamp = now()
    enabled = opts[key] and opts['mode'] != 'off'
    direct = enabled and opts['mode'] == 'instant' and due(opts, None, stamp, stamp) <= stamp
    if enabled and not direct:
        row.counts = {**row.counts, key: row.counts.get(key, 0) + 1}
        _schedule(row, opts, stamp)
    await db.commit()
    return direct


async def pending(db):
    return list(await db.scalars(select(Center.user_id).where(Center.next_due <= now())
                                 .order_by(Center.next_due, Center.user_id).limit(250)))


async def flush(db, uid, send=None):
    row = await db.get(Center, uid, populate_existing=True, with_for_update=True)
    if not row or not row.counts:
        await db.commit()
        return
    opts = {**DEFAULT, **row.options}
    stamp = now()
    _schedule(row, opts, stamp)
    if row.next_due and row.next_due > stamp:
        await db.commit()
        return
    lines = []
    if row.next_due and await _eligible(db, uid):
        lines = [f'{label}: {row.counts[k]}' for k, label in LABELS.items() if opts[k] and row.counts.get(k)]
    row.counts = {}
    row.oldest = row.next_due = None
    if lines:
        row.last_sent = stamp
    await db.commit()
    if lines:
        if send is None:
            from bot.utils.multi_bot import send_message_to_user as send
        try:
            await send(uid, '🔔 Сводка StudMatch\n' + '\n'.join(lines), db=db)
        except Exception as exc:
            logging.warning('Alert summary failed: %s', type(exc).__name__)


async def send_match(uid, text, **kwargs):
    from database.session import AsyncSessionLocal
    from bot.utils.multi_bot import send_message_to_user
    async with AsyncSessionLocal() as db:
        if await immediate(db, uid, 'matches'):
            await send_message_to_user(uid, text, db=db, **kwargs)
