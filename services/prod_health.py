"""Readiness excludes downstream workers: Compose starts the bot after web."""
import asyncio
import time

import aiohttp
from redis.asyncio import Redis
from sqlalchemy import text

from bot.config import settings
from database.session import engine

TIMEOUT = 2.0


async def postgres():
    async with engine.connect() as conn:
        return await conn.scalar(text('SELECT 1')) == 1


def redis_client():
    return Redis.from_url(settings.REDIS_URL, socket_connect_timeout=1, socket_timeout=1)


async def redis_ping():
    async with redis_client() as client:
        return await client.ping()


async def minio():
    scheme = 'https' if settings.MINIO_SECURE else 'http'
    url = f'{scheme}://{settings.MINIO_ENDPOINT}/minio/health/ready'
    async with aiohttp.ClientSession(trust_env=False) as client:
        async with client.get(url, allow_redirects=False) as response:
            return response.status == 200


def core():
    return {'PostgreSQL': postgres, 'Redis': redis_ping, 'MinIO': minio}


async def probe(name, check):
    start = time.monotonic()
    try:
        ok = await asyncio.wait_for(check(), TIMEOUT)
    except Exception:
        ok = False
    return {'name': name, 'status': 'OK' if ok else 'ERROR',
            'latency_ms': round((time.monotonic() - start) * 1000),
            'details': '', 'error': None if ok else 'Проверка не пройдена'}


async def collect(checks):
    return await asyncio.gather(*(probe(k, v) for k, v in checks.items()))


async def ready():
    return all(row['status'] == 'OK' for row in await collect(core()))


async def poll_heartbeat(make_request, bot, method):
    from aiogram.methods import GetUpdates
    result = await make_request(bot, method)
    if isinstance(method, GetUpdates):
        try:
            async with asyncio.timeout(0.5), redis_client() as client:
                await client.set(f'health:poll:{bot.id}', '1', ex=90)
        except Exception:
            pass  # Never discard updates on telemetry failure. The key expires.
    return result


async def polling():
    keys = [f'health:poll:{bot_id}' for bot_id in settings.bot_tokens_by_id]
    async with redis_client() as client:
        return bool(keys) and await client.exists(*keys) == len(keys)


async def backup():
    from bot.services.backup_health import healthy
    return await asyncio.to_thread(healthy)


async def smtp():
    reader, writer = await asyncio.open_connection(settings.SMTP_HOST, settings.SMTP_PORT,
                                                   ssl=settings.SMTP_PORT == 465)
    try:
        return (await reader.readline()).startswith(b'220')
    finally:
        writer.close()


async def telegram():
    async with aiohttp.ClientSession() as session:
        async with session.get('https://api.telegram.org', allow_redirects=False) as response:
            return response.status in (200, 301, 302)


async def diagnostics(bot=None, db=None):
    from datetime import datetime, timezone
    start = time.monotonic()
    checks = {**core(), 'Bot polling': polling, 'Telegram API': telegram}
    if settings.SMTP_HOST:
        checks['SMTP'] = smtp
    checks['Backup'] = backup
    rows = await collect(checks)
    rows.insert(0, dict(name='Web', status='OK', latency_ms=0, details='', error=None))
    return dict(services=rows, overall_status='OK' if all(r['status']=='OK' for r in rows) else 'ERROR',
                timestamp=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                total_time_ms=round((time.monotonic()-start)*1000))


if __name__ == '__main__':
    result = asyncio.run(probe('Polling', polling))
    raise SystemExit(0 if result['status'] == 'OK' else 1)
