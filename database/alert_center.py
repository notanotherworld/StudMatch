"""Personal Telegram alerts. Store counts only; claim before network I/O."""
import logging
from datetime import datetime, timezone, timedelta
from sqlalchemy import select, update
from .models import User, AlertCenter as Center, ProjectNotice, ProjectNoticeSettings
from .project_notices import due, insert, MODES, utc, recipient, eligible as _eligible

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


async def discard_pending(db, uid):
    """Called under the account lock, in the same transaction as the pause."""
    await db.execute(update(Center).where(Center.user_id == uid).values(
        counts={}, oldest=None, next_due=None))
    await db.execute(update(ProjectNoticeSettings).where(
        ProjectNoticeSettings.user_id == uid).values(next_due=None))
    await db.execute(update(ProjectNotice).where(
        ProjectNotice.user_id == uid, ProjectNotice.handled.is_(False)).values(handled=True))


async def immediate(db, uid, key):
    """After the domain action commits, authorize one direct send or count it."""
    if key not in LABELS or not await _eligible(db, uid):
        return False
    row = await _lock(db, uid)
    opts = {**DEFAULT, **row.options}
    stamp = now()
    enabled = opts[key] and opts['mode'] != 'off'
    direct = enabled and opts['mode'] == 'instant' and due(opts, None, stamp, stamp) <= stamp
    if row.oldest and utc(row.oldest) <= stamp - timedelta(days=8):
        row.counts = {}
        row.oldest = row.next_due = None
    if enabled and not direct:
        row.counts = {**row.counts, key: row.counts.get(key, 0) + 1}
        _schedule(row, opts, stamp)
    await db.commit()
    return direct


async def pending(db):
    return list(await db.scalars(select(Center.user_id).join(User, User.id == Center.user_id)
                                 .where(recipient(), Center.next_due <= now())
                                 .order_by(Center.next_due, Center.user_id).limit(250)))


async def flush(db, uid, send=None):
    active = await _eligible(db, uid)
    row = await db.get(Center, uid, populate_existing=True, with_for_update=True)
    stamp = now()
    if row and (not active or not row.oldest or utc(row.oldest) <= stamp - timedelta(days=8)):
        row.counts = {}
    if not row or not row.counts:
        if row:
            row.oldest = row.next_due = None
        await db.commit()
        return
    opts = {**DEFAULT, **row.options}
    _schedule(row, opts, stamp)
    if row.next_due and row.next_due > stamp:
        await db.commit()
        return
    lines = []
    if row.next_due:
        lines = [f'{label}: {row.counts[k]}' for k, label in LABELS.items() if opts[k] and row.counts.get(k)]
    # Conditional claim also guards databases where FOR UPDATE is ignored.
    values = dict(counts={}, oldest=None, next_due=None)
    if lines:
        values['last_sent'] = stamp
    claimed = await db.scalar(update(Center).where(
        Center.user_id == uid, Center.oldest == row.oldest
    ).values(**values).returning(Center.user_id).execution_options(synchronize_session='fetch'))
    await db.commit()
    if claimed is not None and lines:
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

async def reminder_allowed(session_factory, uid):
    """Time-sensitive reminders are skipped, not replayed after quiet hours."""
    async with session_factory() as db:
        if not await _eligible(db, uid):
            return False
        opts = await settings(db, uid)
        stamp = now()
        return opts['mode'] != 'off' and due({**opts, 'mode': 'instant'}, None, stamp, stamp) <= stamp


async def claim_job(session_factory, job, day=None):
    """Atomic, durable claim before sending. Weekly jobs use the local Monday."""
    from .models import SystemSetting
    from .project_metrics import MSK
    if day is None:
        today = now().astimezone(MSK).date()
        day = (today - timedelta(days=today.weekday())).isoformat()
    async with session_factory() as db:
        statement = insert(db)(SystemSetting).values(key=f'scheduler_last_run:{job}', value=day)
        claimed = await db.scalar(statement.on_conflict_do_update(
            index_elements=[SystemSetting.key], set_={'value': day},
            where=SystemSetting.value < day).returning(SystemSetting.key))
        await db.commit()
        return claimed is not None