import asyncio

import pytest
from sqlalchemy import event

from database.models import ChatMessage, Match, ModeEnum, Profile, User
from scripts.test_chat_api import chat  # noqa: F401
from web.routers import webapp as api


@pytest.mark.asyncio
async def test_list_query_budget(chat):
    sessions, client, mid, _ = chat
    statements = []

    async def fetch():
        statements.clear()
        response = await client.get('/api/webapp/matches?mode=dating')
        assert response.status_code == 200
        return response.json()['matches'], len(statements)

    async with sessions() as db:
        privacy = await api.get_or_create_user_privacy(db, 102)
        privacy.hide_age = True
        privacy.private_photos = ['secret']
        db.add_all([Profile(user_id=102, age=21, photos=['secret', 'public']),
                    ChatMessage(match_id=mid, sender_id=102, text='incoming'),
                    ChatMessage(match_id=mid, sender_id=101, text='outgoing')])
        await db.commit()
        event.listen(db.bind.sync_engine, 'before_cursor_execute',
                     lambda *args: statements.append(args[2]))
        one, small = await fetch()
        assert one[0]['age'] is None and one[0]['unread_count'] == 1
        assert one[0]['photo_url'] == api.resolve_photo_url('public')
        for uid in range(103, 123):
            db.add_all([User(id=uid), Profile(user_id=uid, name='Test'),
                        Match(user1_id=uid, user2_id=101, mode=ModeEnum.dating)])
        await db.commit()
        many, large = await fetch()
        assert len(many) == 21
        assert all(not row['last_message'] and not row['unread_count']
                   for row in many if row['user_id'] != 102)
        assert large == small, (small, large)


@pytest.mark.asyncio
async def test_notification_off_request_path(chat, monkeypatch):
    _, client, mid, url = chat
    entered, release, finished = asyncio.Event(), asyncio.Event(), asyncio.Event()
    calls = []

    async def blocked(*args):
        calls.append(args)
        entered.set()
        await release.wait()
        finished.set()

    monkeypatch.setattr(api, 'notify_partner_about_message', blocked)
    request = asyncio.create_task(client.post(url, json={'text': 'hello'}))
    try:
        await asyncio.wait_for(entered.wait(), 3)
        response = await asyncio.wait_for(asyncio.shield(request), 1)
        assert response.status_code == 200 and not finished.is_set()
        assert calls == [(102, 'Собеседник', 'hello', str(mid))]
    finally:
        release.set()
        await request
        await asyncio.wait_for(finished.wait(), 2)


@pytest.mark.asyncio
async def test_notification_capacity_timeout_and_failure(monkeypatch):
    from web import chat_performance as worker

    monkeypatch.setattr(worker, '_pending', set())
    monkeypatch.setattr(worker, '_MAX_PENDING', 1)
    monkeypatch.setattr(worker, '_TIMEOUT', 0.05)
    attempts = []

    async def stalled():
        attempts.append('stalled')
        await asyncio.Event().wait()

    async def broken():
        attempts.append('broken')
        raise RuntimeError('unavailable')

    assert worker.schedule_notification(stalled)
    assert not worker.schedule_notification(broken)
    await asyncio.wait_for(asyncio.gather(*worker._pending), 2)
    assert worker.schedule_notification(broken)
    await asyncio.gather(*worker._pending)
    assert not worker._pending and attempts == ['stalled', 'broken']
