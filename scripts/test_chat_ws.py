import asyncio
import time
import uuid

import pytest
import pytest_asyncio
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from database.models import Base, ChatMessage, Match, ModeEnum, User
from web.routers import webapp as app

pytestmark = pytest.mark.asyncio


class Socket:
    headers = {}

    def __init__(self, *frames):
        self.frames = iter(frames)
        self.events = []
        self.closed = None
        self.query_params = {'token': app.jwt.encode(dict(user_id=1, role='student', exp=int(time.time())+600), app.SECRET, algorithm=app.ALGORITHM)}

    async def accept(self):
        pass

    async def close(self, code):
        self.closed = code

    async def send_json(self, event):
        self.events.append(event)

    async def receive_json(self):
        frame = next(self.frames, None)
        if frame is None:
            raise app.WebSocketDisconnect()
        return await frame() if callable(frame) else frame


@pytest_asyncio.fixture
async def room(monkeypatch):
    engine = create_async_engine('sqlite+aiosqlite://')
    factory = async_sessionmaker(engine, expire_on_commit=False)
    monkeypatch.setattr(app, 'AsyncSessionLocal', factory)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    mid, other = uuid.uuid4(), uuid.uuid4()
    async with factory() as db:
        db.add_all(User(id=i) for i in [1, 2, 3])
        db.add_all(Match(id=k, user1_id=1, user2_id=i, mode=next(iter(ModeEnum))) for k,i in [(mid,2),(other,3)])
        rows = [ChatMessage(match_id=k, sender_id=i, text='x') for k,i in [(mid,2),(mid,2),(mid,2),(mid,1),(other,3)]]
        db.add_all(rows)
        await db.commit()
    try:
        yield str(mid), [str(row.id) for row in rows]
    finally:
        await engine.dispose()


async def test_exact_receipts(room):
    mid, ids = room
    ws = Socket({'type':'read'}, {'type':'read','message_ids':[ids[2]]*101},
                {'type':'read','message_ids':[ids[2], 'invalid']},
                {'type':'delivered','message_ids':[ids[0], *ids[3:]]},
                {'type':'read','message_ids':[ids[1], ids[1], *ids[3:]]},
                {'type':'read','message_ids':[ids[1]]})
    await app.websocket_chat_endpoint(ws, mid)
    assert [e for e in ws.events if e['type'] != 'user_online'] == [
        dict(type='delivered', reader_id=1, message_ids=[ids[0]]),
        dict(type='read', reader_id=1, message_ids=[ids[1]])]
    async with app.AsyncSessionLocal() as db:
        states = {str(r.id):(r.delivered_at is not None, r.is_read) for r in await db.scalars(select(ChatMessage))}
        assert [states[i] for i in ids] == [(True,False),(True,True)] + [(False,False)]*3


async def test_unmatched_sockets(room):
    mid, ids = room
    listener = Socket()
    await app.chat_manager.connect(listener, mid, 2)

    async def unmatch():
        async with app.AsyncSessionLocal() as db:
            await db.execute(delete(Match).where(Match.id == uuid.UUID(mid)))
            await db.commit()
        await app.chat_manager.broadcast_to_match(mid, {'type':'typing'})
        return {'type':'read', 'message_ids':ids}

    ws = Socket(unmatch)
    await app.websocket_chat_endpoint(ws, mid)
    assert listener.closed == ws.closed == 1008
    assert [e['type'] for e in listener.events] == ['user_online']


async def test_slow_socket(room):
    mid, _ = room
    manager = app.ChatConnectionManager()
    slow, fast = Socket(), Socket()
    release = asyncio.Event()
    received = asyncio.Event()

    async def stalled(event):
        await release.wait()

    async def ready(event):
        received.set()

    slow.send_json, fast.send_json = stalled, ready
    await manager.connect(slow, mid, 1)
    await manager.connect(fast, mid, 2)
    task = asyncio.create_task(manager.broadcast_to_match(mid, {'type':'typing'}))
    try:
        await asyncio.wait_for(received.wait(), 1)
    finally:
        release.set()
        await task


class Bus:
    def __init__(self):
        self.queues = []
        self.down = False

    def pubsub(self):
        return Subscription(self)

    async def publish(self, channel, data):
        if self.down:
            raise ConnectionError
        for queue in self.queues:
            for _ in range(2):
                queue.put_nowait({'type':'message', 'data':data})


class Subscription:
    def __init__(self, bus):
        self.bus = bus
        self.queue = asyncio.Queue()

    async def subscribe(self, channel):
        self.bus.queues.append(self.queue)

    async def get_message(self, **kwargs):
        return await self.queue.get()

    async def aclose(self):
        self.bus.queues.remove(self.queue)


async def test_worker_sync(room):
    mid, ids = room
    a, b = app.ChatConnectionManager(), app.ChatConnectionManager()
    local, remote = Socket(), Socket()
    await a.connect(local, mid, 1)
    await b.connect(remote, mid, 2)
    bus = Bus()
    event = dict(type='read', reader_id=1, message_ids=ids[:1])
    await a.start(bus)
    await b.start(bus)
    try:
        await a.broadcast_to_match(mid, event)
        await a.broadcast_to_match(mid, {'type':'typing'})
        async with asyncio.timeout(2):
            while not remote.events or remote.events[-1]['type'] != 'typing':
                await asyncio.sleep(.01)
        assert remote.events == local.events == [event, {'type':'typing'}]
        bus.down = True
        await a.broadcast_to_match(mid, event)
        assert local.events == [event, {'type':'typing'}, event]
    finally:
        await a.stop()
        await b.stop()
    assert not bus.queues


async def test_revoked_session(room):
    mid, ids = room

    async def revoke():
        async with app.AsyncSessionLocal() as db:
            await app.mini_sessions.revoke(db, 1, ws.mini_session_id)
        return {'type':'read', 'message_ids':ids}

    ws = Socket(revoke)
    await app.websocket_chat_endpoint(ws, mid)
    assert ws.closed == 1008
    assert [event['type'] for event in ws.events] == ['user_online']
    async with app.AsyncSessionLocal() as db:
        assert not await db.scalar(select(ChatMessage.id).where(ChatMessage.is_read.is_(True)))


async def test_redis_unreachable(room):
    from redis.asyncio import Redis
    client = Redis.from_url('redis://127.0.0.1:1', socket_connect_timeout=.1)
    manager = app.ChatConnectionManager()
    mid, _ = room
    ws = Socket()
    try:
        await manager.start(client)
        await manager.connect(ws, mid, 1)
        await manager.broadcast_to_match(mid, {'type':'typing'})
        assert ws.events == [{'type':'typing'}]
    finally:
        await manager.stop()
        await client.aclose()
