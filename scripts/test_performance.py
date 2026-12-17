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
    bot = SimpleNamespace(get_me=AsyncMock(side_effect=[TimeoutError('PRIVATE')]*4 + [True]*5))
    monitor = p.Monitor()
    for _ in range(9):
        await monitor.tick(bot)
    assert send.await_count == 2
    assert [row['state'] for row in (await p.snapshot())['events']] == ['OK', 'WARN', 'ERROR']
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



def test_noise_cooldown_and_critical():
    from bot.services.performance import Monitor
    m = Monitor()
    def step(i, ms=130, error=None):
        return m.observe(1800000000 + i * 60, ms, error)
    assert step(0, 6885)['alert'] is False
    assert not step(1)['alert']
    assert not step(11, 6885)['alert']
    for i in range(12, 15):
        assert not step(i, 6885)['alert']
    assert step(15, 6885)['alert']
    for i in range(16, 20):
        assert not step(i)['alert']
    assert step(20)['alert']
    for i in range(21, 26):
        assert not step(i, 6885)['alert']
    for i in range(26, 28):
        assert not step(i, 10000, 'TimeoutError')['alert']
    critical = step(28, 10000, 'TimeoutError')
    assert critical['alert'] and critical['state'] == 'ERROR'
    assert not step(29, 10000, 'TimeoutError')['alert']


@pytest.mark.asyncio
async def test_daily_once(monkeypatch):
    from bot.services import performance as p
    from datetime import datetime, timezone
    store = Store()
    store.set = AsyncMock(side_effect=[True, None])
    monkeypatch.setattr(p, 'get_redis', lambda: store)
    send = AsyncMock()
    monkeypatch.setattr(p, 'send_admins', send)
    now = int(datetime(2026, 12, 16, 6, tzinfo=timezone.utc).timestamp())
    for age in [10, 70, 90000]:
        await p.record('probes', dict(ts=now-age, ms=100 if age == 10 else 6885, error=None))
    await p.daily(None, now-60)
    send.assert_not_awaited()
    await p.daily(None, now)
    await p.daily(None, now+60)
    send.assert_awaited_once()
    assert 'Проверок: 2' in send.await_args.args[1]
    assert store.set.await_args.kwargs['nx'] is True


@pytest.mark.asyncio
async def test_restart_and_silent_recovery(monkeypatch):
    from bot.services import performance as p
    store = Store()
    monkeypatch.setattr(p, 'get_redis', lambda: store)
    m = p.Monitor()
    for i in range(10):
        row = m.observe(1800000000 + 60*i, 3300 if i < 5 else 110, None)
        await p.record('probes', row)
    fresh = p.Monitor()
    await fresh.restore()
    for i in range(10, 20):
        row = fresh.observe(1800000000 + 60*i, 3300 if i < 15 else 110, None)
        assert not row['alert']
    assert row['state'] == 'OK'
    for i in range(60, 65):
        row = fresh.observe(1800000000 + 60*i, 3300, None)
    assert row['state'] == 'WARN' and row['alert']
