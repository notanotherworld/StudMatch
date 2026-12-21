from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker
from scripts.test_skip_cooldown import deck  # noqa:F401
from scripts.test_team_api import client_for
from database import alert_center as alerts, project_notices as notices
from database.models import User, AlertCenter, ProjectNotice

pytestmark = pytest.mark.asyncio


async def test_pause_between_polls(deck, monkeypatch):
    db, _ = deck
    stamp = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)
    for module in (alerts, notices):
        monkeypatch.setattr(module, 'now', lambda: stamp)
        await module.configure(db, 1, mode='daily', start=0, end=0)
    await alerts.immediate(db, 1, 'likes')
    await notices.enqueue(db, 1, 'before', 'pending')
    await db.commit()
    async with client_for(db, await db.get(User, 1), monkeypatch) as client:
        assert (await client.post('account/deactivate')).status_code == 200
        await notices.enqueue(db, 1, 'during', 'pending')
        await db.commit()
        assert not await alerts.immediate(db, 1, 'likes')
        assert (await client.post('account/reactivate')).status_code == 200
    stamp += timedelta(hours=4)
    send = AsyncMock()
    for module in (alerts, notices):
        await module.flush(db, 1, send)
    send.assert_not_awaited()
    assert not await db.get(ProjectNotice, (1, 'during'))
    await notices.enqueue(db, 1, 'after', 'pending')
    await db.commit()
    stamp += timedelta(days=1)
    await notices.flush(db, 1, send)
    send.assert_awaited_once()

async def test_paused_queue_and_subscribers(deck, monkeypatch):
    db, _ = deck
    stamp = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)
    for module in (alerts, notices):
        monkeypatch.setattr(module, 'now', lambda: stamp)
    await notices.configure(db, 1, recommend=True)
    await notices.enqueue(db, 1, 'event', 'pending')
    await alerts.configure(db, 1, mode='daily')
    await alerts.immediate(db, 1, 'messages')
    user = await db.get(User, 1)
    user.deactivated = True
    await db.commit()
    assert 1 not in await notices.subscribers(db)
    send = AsyncMock()
    for module in (alerts, notices):
        assert 1 not in await module.pending(db)
        await module.flush(db, 1, send)
    user.deactivated = False
    await db.commit()
    stamp += timedelta(days=1)
    for module in (alerts, notices):
        await module.flush(db, 1, send)
    send.assert_not_awaited()


async def test_expired_digest_and_empty_due_row(deck, monkeypatch):
    db, _ = deck
    stamp = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(alerts, 'now', lambda: stamp)
    await alerts.configure(db, 1, mode='daily')
    await alerts.immediate(db, 1, 'messages')
    stamp += timedelta(days=10)
    send = AsyncMock()
    await alerts.flush(db, 1, send)
    send.assert_not_awaited()
    row = await db.get(AlertCenter, 1)
    row.next_due = stamp
    await db.commit()
    await alerts.flush(db, 1, send)
    assert not await alerts.pending(db)


async def test_project_option_revocation(deck):
    db, _ = deck
    await notices.configure(db, 1, recommend=True, weekly=True)
    await notices.enqueue(db, 1, 'rec', 'rec', option='recommend')
    await notices.enqueue(db, 1, 'summary', 'summary', option='weekly')
    await db.commit()
    await notices.configure(db, 1, recommend=False)
    await notices.configure(db, 1, recommend=True)
    assert (await db.get(ProjectNotice, (1, 'rec'))).handled
    assert not (await db.get(ProjectNotice, (1, 'summary'))).handled

@pytest.mark.parametrize('kind', ['rank', 'challenge'])
@pytest.mark.parametrize('blocked', ['pause', 'quiet', 'off'])
async def test_weekly_once(deck, monkeypatch, blocked, kind):
    from bot.services import weekly_notifications as weekly
    from bot.utils import multi_bot
    db, _ = deck
    monkeypatch.setattr(weekly, 'AsyncSessionLocal', async_sessionmaker(db.bind, expire_on_commit=False))
    monkeypatch.setattr(weekly, 'yield_to_users', AsyncMock())
    monkeypatch.setattr(alerts, 'now', lambda: datetime(2026, 1, 5, 21, tzinfo=timezone.utc))
    for uid in (1, 2):
        (await db.get(User, uid)).email_verified = True
    if blocked == 'pause':
        (await db.get(User, 1)).deactivated = True
    elif blocked == 'quiet':
        await alerts.configure(db, 1, start=23, end=8)
    else:
        await alerts.configure(db, 1, mode='off')
    await db.commit()
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(multi_bot, 'send_message_to_user', send)
    for _ in range(2):
        await getattr(weekly, f'run_weekly_{kind}_notifications')(None)
    assert [call.args[0] for call in send.await_args_list] == [2]


async def test_streak_job(deck, monkeypatch):
    from bot.services import scheduler
    from bot.utils import multi_bot
    import asyncio
    from types import SimpleNamespace
    db, clock = deck
    clock.instant = clock.instant.replace(hour=15)
    for uid in (1, 2):
        (await db.get(User, uid)).streak_days = 4
    await alerts.configure(db, 1, start=18, end=9)
    monkeypatch.setattr(scheduler, 'AsyncSessionLocal', async_sessionmaker(db.bind, expire_on_commit=False))
    monkeypatch.setattr(scheduler, 'yield_to_users', AsyncMock())
    monkeypatch.setattr(scheduler, 'datetime', clock)
    monkeypatch.setattr(alerts, 'now', clock.now)
    monkeypatch.setattr(scheduler, 'settings', SimpleNamespace(webapp_url='https://example.org'))
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(multi_bot, 'send_message_to_user', send)

    async def stop(delay):
        if delay == 60:
            raise asyncio.CancelledError

    monkeypatch.setattr(scheduler, 'asyncio', SimpleNamespace(sleep=stop))
    monkeypatch.setattr(scheduler, '_has_daily_job_run', AsyncMock(return_value=False), raising=False)
    monkeypatch.setattr(scheduler, '_mark_daily_job_run', AsyncMock(), raising=False)
    for _ in range(2):
        with pytest.raises(asyncio.CancelledError):
            await scheduler.streak_reminders_loop(None)
    assert [call.args[0] for call in send.await_args_list] == [2]

async def test_old_event_cannot_advance_daily_slot(deck, monkeypatch):
    db, _ = deck
    stamp = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(notices, 'now', lambda: stamp)
    await notices.configure(db, 1, mode='daily')
    await notices.enqueue(db, 1, 'old', 'pending')
    stamp += timedelta(days=10)
    await notices.enqueue(db, 1, 'new', 'pending')
    await db.commit()
    send = AsyncMock()
    await notices.flush(db, 1, send)
    send.assert_not_awaited()
    stamp += timedelta(hours=3)
    await notices.flush(db, 1, send)
    send.assert_awaited_once()


@pytest.mark.parametrize('module', [notices, alerts])
async def test_competing_drains(deck, monkeypatch, module):
    import asyncio
    db, _ = deck
    sessions = async_sessionmaker(db.bind, expire_on_commit=False)
    stamp = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(module, 'now', lambda: stamp)
    await module.configure(db, 1, mode='daily')
    if module is notices:
        await notices.enqueue(db, 1, 'new', 'pending')
        await db.commit()
    else:
        await alerts.immediate(db, 1, 'likes')
    stamp += timedelta(hours=3)
    send = AsyncMock(side_effect=TimeoutError())

    async def drain():
        async with sessions() as session:
            await module.flush(session, 1, send)

    await asyncio.gather(drain(), drain())
    await drain()
    send.assert_awaited_once()

async def test_production_no_autoflush_collection(deck, monkeypatch):
    from scripts.test_application_domain import project
    db, _ = deck
    p = await project(db)
    stamp = datetime.now(timezone.utc).replace(hour=11)
    monkeypatch.setattr(notices, 'now', lambda: stamp)
    db.autoflush = False
    await notices.configure(db, 1, favorites=True, ids=[str(p.id)])
    await notices.collect(db, 1)
    assert 1 not in await notices.subscribers(db)
    await notices.enqueue(db, 1, 'disabled', 'rec', p.id, option='recommend')
    await db.commit()
    assert not await db.get(ProjectNotice, (1, 'disabled'))


async def test_legacy_reactivation(deck, monkeypatch):
    db, _ = deck
    await notices.configure(db, 1, start=0, end=0)
    await notices.enqueue(db, 1, 'legacy', 'pending')
    user = await db.get(User, 1)
    user.deactivated = True
    await db.commit()
    async with client_for(db, user, monkeypatch) as client:
        assert (await client.post('account/reactivate')).status_code == 200
    send = AsyncMock()
    await notices.flush(db, 1, send)
    send.assert_not_awaited()