import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from web.main import app
from web.dependencies import get_current_admin


@pytest.mark.asyncio
async def test_public_contract(monkeypatch):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test') as client:
        live = await client.get('/health/live')
        assert live.status_code == 200 and live.json() == {'status': 'ok'}
        from services import prod_health as probes
        for name in ('postgres', 'redis_ping', 'minio'):
            monkeypatch.setattr(probes, name, AsyncMock(return_value=True))
        ready = await client.get('/health/ready')
        assert ready.status_code == 200 and ready.json() == live.json()
        probes.redis_ping.side_effect = RuntimeError('private')
        failed = await client.get('/health/ready')
        assert failed.status_code == 503 and failed.json() == {'status': 'unavailable'}
        assert failed.headers['cache-control'] == 'no-store'


@pytest.mark.asyncio
async def test_workers(monkeypatch):
    from services import prod_health as probes
    from aiogram.methods import GetUpdates, GetMe
    from types import SimpleNamespace
    client = AsyncMock()
    client.__aenter__.return_value = client
    monkeypatch.setattr(probes, 'redis_client', lambda: client)
    bot = SimpleNamespace(id=123456)
    monkeypatch.setattr(probes, 'settings', SimpleNamespace(bot_tokens_by_id={bot.id: 'test'}))
    call = AsyncMock(return_value=[])
    await probes.poll_heartbeat(call, bot, GetMe())
    with pytest.raises(RuntimeError):
        await probes.poll_heartbeat(AsyncMock(side_effect=RuntimeError()), bot, GetUpdates())
    client.set.assert_not_called()
    assert await probes.poll_heartbeat(call, bot, GetUpdates()) == []
    client.set.assert_awaited_once_with('health:poll:123456', '1', ex=90)
    client.exists.return_value = 0
    assert not await probes.polling()
    client.exists.return_value = 1
    assert await probes.polling()
    client.exists.assert_awaited_with('health:poll:123456')


def test_backup_freshness():
    from bot.services import backup_health
    from datetime import datetime, timezone, timedelta
    now = datetime.now(timezone.utc)
    item = {'status': 'ok', 'offsite_ok': True, 'timestamp_utc': now.isoformat()}
    assert backup_health.fresh(item, now)
    for hours in (-40, 1):
        assert not backup_health.fresh(dict(item, timestamp_utc=(now + timedelta(hours=hours)).isoformat()), now)
    for bad in (None, {}, dict(item, offsite_ok=False), dict(item, status='partial'), dict(item, timestamp_utc='bad')):
        assert not backup_health.fresh(bad, now)


def test_compose():
    compose = Path('docker-compose.yml').read_text(encoding='utf8')
    assert '/admin/login' not in compose and '/health/ready' in compose
    assert 'services.prod_health' in compose and 'bot.services.backup_health' in compose


@pytest.mark.asyncio
async def test_protected_diagnostics(monkeypatch):
    from services import prod_health as probes
    from types import SimpleNamespace
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test') as client:
        denied = await client.get('/admin/health/services')
        assert denied.status_code in (302, 303, 307, 401, 403)
        for name in ('redis_ping', 'minio', 'polling', 'backup', 'telegram', 'smtp'):
            monkeypatch.setattr(probes, name, AsyncMock(return_value=True))
        monkeypatch.setattr(probes, 'TIMEOUT', 0.1)
        monkeypatch.setattr(probes, 'polling', lambda: asyncio.sleep(10))
        probes.backup.side_effect = ValueError('private-token')
        monkeypatch.setitem(app.dependency_overrides, get_current_admin, lambda: SimpleNamespace(username='admin'))
        client.cookies.set('admin_token', 'dummy')
        response = await asyncio.wait_for(client.get('/admin/health/services'), 2)
        assert response.status_code == 200 and 'private-token' not in response.text
        rows = {row['name']: row['status'] for row in response.json()['services']}
        for key in ('Web', 'PostgreSQL', 'Redis', 'MinIO', 'Telegram API'):
            assert rows[key] == 'OK'
        assert rows['Bot polling'] == rows['Backup'] == 'ERROR'
        page = await client.get('/admin/health')
        assert page.status_code == 200 and 'Bot polling' in page.text and 'private-token' not in page.text
