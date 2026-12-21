"""Personal chat receipts and worker fanout."""
import asyncio
import json
import logging
import uuid
from contextlib import suppress

from sqlalchemy import func, or_, update

from database.models import ChatMessage


async def receipt(db, match_id, peer, kind, raw):
    if not isinstance(raw, list) or not 1 <= len(raw) <= 100:
        return []
    try:
        ids = list(dict.fromkeys(uuid.UUID(value) for value in raw))
    except (ValueError, TypeError, AttributeError):
        return []
    msg = ChatMessage
    changed = msg.delivered_at.is_(None)
    values = {'delivered_at': func.coalesce(msg.delivered_at, func.now())}
    if kind == 'read':
        changed = or_(changed, msg.is_read.is_(False))
        values['is_read'] = True
    result = await db.scalars(update(msg).where(
        msg.match_id == match_id, msg.sender_id == peer, msg.id.in_(ids), changed
    ).values(**values).returning(msg.id))
    updated = set(result)
    await db.commit()
    return [str(key) for key in ids if key in updated]


log = logging.getLogger(__name__)
CHANNEL = 'studmatch:personal-chat:v1'


class WorkerEvents:
    def __init__(self):
        self._redis = self._listener = None
        self._seen = {}

    async def start(self, client):
        if self._listener or client is None:
            return
        self._redis = client
        ready = asyncio.Event()
        self._listener = asyncio.create_task(self._listen(ready))
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(ready.wait(), 0.5)

    async def stop(self):
        if self._listener:
            self._listener.cancel()
            with suppress(asyncio.CancelledError):
                await self._listener
        self._listener = self._redis = None
        self._seen.clear()

    def _remember(self, key):
        if key in self._seen:
            return False
        self._seen[key] = None
        if len(self._seen) > 4096:
            del self._seen[next(iter(self._seen))]
        return True

    async def _listen(self, ready):
        delay = 1
        while True:
            sub = None
            try:
                sub = self._redis.pubsub()
                await sub.subscribe(CHANNEL)
                ready.set()
                delay = 1
                while True:
                    frame = await sub.get_message(ignore_subscribe_messages=True, timeout=1)
                    if not frame or frame['type'] != 'message':
                        continue
                    try:
                        data = json.loads(frame['data'])
                        key = uuid.UUID(data['id']).hex
                        room = str(uuid.UUID(data['room']))
                        event = data['event']
                    except (KeyError, TypeError, ValueError, AttributeError):
                        continue
                    if isinstance(event, dict) and self._remember(key):
                        await self._local(room, event)
            except Exception:
                ready.set()
                log.warning('Chat subscription unavailable; retry in %ss', delay)
            finally:
                if sub is not None:
                    with suppress(Exception):
                        await asyncio.wait_for(sub.aclose(), 1)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30)

    async def _publish(self, room, event):
        if self._redis is None:
            return
        key = uuid.uuid4().hex
        self._remember(key)
        try:
            payload = json.dumps(dict(id=key, room=room, event=event), default=str)
            await asyncio.wait_for(self._redis.publish(CHANNEL, payload), .4)
        except Exception:
            log.debug('Chat publish failed; local delivery only', exc_info=True)
