import os
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio

os.environ.setdefault('TESTING', '1')
os.environ.setdefault('BOT_TOKEN', '123456:TEST_PERF')
os.environ.setdefault('DATABASE_URL', 'sqlite+aiosqlite:///:memory:')
from bot.services import health_checker as health


@pytest.mark.asyncio
async def test_unused_smtp(monkeypatch):
    monkeypatch.setattr(health.settings, 'SMTP_USER', '')
    monkeypatch.setattr(health.settings, 'SMTP_PASSWORD', '')
    monkeypatch.setattr('socket.create_connection', lambda *a, **k: pytest.fail('SMTP attempted'))
    assert (await health.check_smtp())['status'] == 'SKIP'


@pytest_asyncio.fixture(autouse=True)
async def local_db(monkeypatch):
    from database import session
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    engine = create_async_engine('sqlite+aiosqlite://')
    monkeypatch.setattr(session, 'AsyncSessionLocal', async_sessionmaker(engine))
    try:
        yield
    finally:
        await engine.dispose()


class Store:
    def __init__(self):
        self.rows = {}

    def pipeline(self):
        return self

    def lpush(self, key, value):
        self.rows.setdefault(key, []).insert(0, value)

    def ltrim(self, key, first, last):
        self.rows[key] = self.rows[key][first:last+1]

    async def execute(self):
        return []

    async def lrange(self, key, first, last):
        return self.rows.get(key, [])[first:last+1]


@pytest.mark.asyncio
async def test_monitor_transitions_and_page(monkeypatch):
    from bot.services import performance as p
    from web.routers.admin import health as routes
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    store = Store()
    monkeypatch.setattr(p, 'get_redis', lambda: store)
    send = AsyncMock()
    monkeypatch.setattr(p, 'notify', send)
    bot = SimpleNamespace(get_me=AsyncMock(side_effect=[TimeoutError('PRIVATE')]*4 + [True, True]))
    monitor = p.Monitor()
    for _ in range(6):
        await monitor.tick(bot)
    assert send.await_count == 3
    assert [row['state'] for row in (await p.snapshot())['events']] == ['OK', 'ERROR', 'WARN']
    assert 'PRIVATE' not in str(store.rows)
    async def start_handler(event, data):
        return 42
    data = {'handler': SimpleNamespace(callback=start_handler)}
    event = SimpleNamespace(text='/start private_arg')
    assert await p.Timing()(start_handler, event, data) == 42
    await asyncio.sleep(0.05)
    assert 'private_arg' not in str(store.rows)
    app = FastAPI()
    app.include_router(routes.router, prefix='/admin')
    async with AsyncClient(transport=ASGITransport(app=app), base_url='https://test') as client:
        response = await client.get('/admin/performance')
        assert response.status_code in (302, 303, 307, 401, 403)
        client.cookies.set('admin_token', 'TEST_ONLY')
        app.dependency_overrides[routes.get_current_admin] = lambda: SimpleNamespace(id=1)
        response = await client.get('/admin/performance')
        assert response.status_code == 200 and 'start_handler' in response.text
        assert 'href="/admin/performance"' in response.text and 'nav-text">Производительность' in response.text
        assert 'P95' in response.text and 'PRIVATE' not in response.text


@pytest.mark.asyncio
async def test_real_dispatch_and_percentiles(monkeypatch):
    from aiogram import Bot, Dispatcher
    from aiogram.filters import Command
    from aiogram.types import Update
    from bot.services import performance as p
    store = Store()
    monkeypatch.setattr(p, 'get_redis', lambda: store)
    dp = Dispatcher()
    dp.message.middleware(p.Timing())

    @dp.message(Command('menu'))
    async def open_menu(message):
        return 'ok'

    update = Update.model_validate({'update_id': 1, 'message': {'message_id': 1, 'date': 1,
        'chat': {'id': 42, 'type': 'private'}, 'from': {'id': 42, 'first_name': 'Sample', 'is_bot': False},
        'text': '/menu private_arg'}})
    async with Bot('123456:TEST_PERF') as bot:
        assert await dp.feed_update(bot, update) == 'ok'
    await asyncio.sleep(0.03)
    assert (await p.snapshot())['commands'][0]['name'] == '/menu · open_menu'
    assert 'private_arg' not in str(store.rows)
    assert p.summary([dict(ms=i, retries=0, failed=False) for i in range(1, 101)])['pct'] == [50, 95, 99]


@pytest.mark.asyncio
async def test_process_metrics_and_outage(monkeypatch):
    from bot.services import performance as p
    redis = AsyncMock()
    redis.lrange.side_effect = ConnectionError()
    monkeypatch.setattr(p, 'get_redis', lambda: redis)
    assert (await p.snapshot())['unavailable']
    monitor = p.Monitor()
    data = await monitor.resources()
    assert data['lag'] >= 0 and data['cpu'] >= 0 and data['redis'] >= 0
