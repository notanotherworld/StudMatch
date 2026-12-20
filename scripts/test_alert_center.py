from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock
import pytest
from scripts.test_skip_cooldown import deck  # noqa:F401
from scripts.test_team_api import client_for
from database.models import User
from database import project_notices as projects

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize('mode,days', [('daily', 1), ('weekly', 7)])
async def test_center(deck, monkeypatch, mode, days):
    db, _ = deck
    original = await projects.configure(db, 1, mode='off', recommend=True)
    url = 'alert-center'
    async with client_for(db, await db.get(User, 1), monkeypatch) as client:
        opts = dict(mode=mode, start=17, end=8, likes=False)
        assert (await client.post(url, json=opts)).status_code == 200
        assert (await client.post(url, json={'start':24})).status_code == 422
        assert (await client.get(url)).json()['options']['likes'] is False
    assert await projects.settings(db, 1) == original
    from database import alert_center as c
    stamp = datetime(2026, 1, 5, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(c, 'now', lambda: stamp)
    for key in ('likes','messages','messages','gifts'):
        assert not await c.immediate(db, 1, key)
    await c.configure(db, 1, gifts=False)
    await c.configure(db, 1, gifts=True)
    send = AsyncMock(side_effect=TimeoutError())
    stamp += timedelta(hours=16, minutes=59)
    await c.flush(db, 1, send)
    send.assert_not_awaited()
    stamp += timedelta(minutes=1)
    assert 1 in await c.pending(db)
    await c.flush(db, 1, send)
    await c.flush(db, 1, send)
    send.assert_awaited_once()
    text = send.await_args.args[1]
    assert 'Сообщения: 2' in text and 'Подарки' not in text and 'Лайки' not in text
    assert not await c.immediate(db, 1, 'matches')
    stamp += timedelta(days=days-1)
    await c.flush(db, 1, send)
    assert send.await_count == 1
    stamp += timedelta(days=1)
    await c.flush(db, 1, send)
    assert send.await_count == 2


async def test_delivery(deck, monkeypatch):
    from database import alert_center as c, session
    from sqlalchemy.ext.asyncio import async_sessionmaker
    from bot.utils import multi_bot
    from bot.handlers import browse
    from web.routers import webapp
    from database.models import ModeEnum, SwipeAction, AlertCenter
    db, _ = deck
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    monkeypatch.setattr(session, 'AsyncSessionLocal', factory)
    monkeypatch.setattr(webapp, 'AsyncSessionLocal', factory)
    send = AsyncMock()
    monkeypatch.setattr(multi_bot, 'send_message_to_user', send)
    monkeypatch.setattr(browse, 'send_like_notification', send)
    stamp = datetime(2026, 1, 5, 20, tzinfo=timezone.utc)
    monkeypatch.setattr(c, 'now', lambda: stamp)
    await c.configure(db, 1, start=23, end=8)
    await webapp._notify_gift_recipient_bg(1, 'secret')
    await webapp.notify_partner_about_message(1, 'name', 'private', 'chat')
    await browse._deliver_like(None, 2, 1, ModeEnum.dating, SwipeAction.like)
    await c.send_match(1, 'match')
    send.assert_not_awaited()
    assert (await db.get(AlertCenter, 1, populate_existing=True)).counts == dict.fromkeys(c.LABELS, 1)
    stamp += timedelta(hours=9)
    await c.flush(db, 1)
    send.assert_awaited_once()
    assert 'private' not in send.await_args.args[1]
    await c.send_match(1, 'match')
    assert send.await_count == 2
    await c.configure(db, 1, mode='off')
    await c.send_match(1, 'muted')
    assert send.await_count == 2
