"""Bounded, anonymous telemetry shared by polling and admin via Redis."""
import asyncio
import json
import logging
import math
import time
from collections import defaultdict
from bot.middlewares.retry import retries
from datetime import datetime, timezone

from bot.config import settings
from bot.middlewares.throttling import get_redis
from bot.services.interactive import spawn

logger = logging.getLogger(__name__)
PREFIX = 'studmatch:perf:v1:'
LIMITS = {'samples': 5000, 'probes': 1440, 'events': 200}


def utc(ts):
    return datetime.fromtimestamp(ts, timezone.utc).strftime('%d.%m.%Y %H:%M:%S')


async def record(kind, row):
    try:
        key = PREFIX + kind
        pipe = get_redis().pipeline()
        pipe.lpush(key, json.dumps(row, ensure_ascii=False))
        pipe.ltrim(key, 0, LIMITS[kind] - 1)
        await asyncio.wait_for(pipe.execute(), 1)
    except Exception:
        logger.debug('Metrics store unavailable')


class Timing:
    async def __call__(self, handler, event, data):
        fn = getattr(data.get('handler'), 'callback', handler)
        name = getattr(fn, '__name__', 'handler')
        # Only allow literal names from matched Command filters, never arguments.
        command = getattr(data.get('command'), 'command', None)
        for entry in getattr(data.get('handler'), 'filters', None) or ():
            allowed = getattr(entry.callback, 'commands', ())
            if command and isinstance(allowed, (tuple, list)) and command in allowed:
                name = f'/{command} · {name}'
                break
        # Never use raw text, command arguments, callback values or user IDs.
        start = time.perf_counter()
        token = retries.set(0)
        failed = True
        try:
            result = await handler(event, data)
            failed = False
            return result
        finally:
            row = dict(ts=int(time.time()), name=name, failed=failed,
                       ms=round((time.perf_counter() - start) * 1000, 1), retries=retries.get())
            retries.reset(token)
            spawn(record, 'samples', row, limited=False)


def summary(rows):
    values = sorted(x['ms'] for x in rows)
    n = len(rows)
    return dict(n=n, pct=[values[math.ceil(n * q / 100) - 1] for q in (50, 95, 99)],
                failures=sum(x['failed'] for x in rows), retries=sum(x['retries'] for x in rows))


async def snapshot():
    async def read(kind):
        raw = await get_redis().lrange(PREFIX + kind, 0, LIMITS[kind] - 1)
        return [json.loads(v) for v in raw]
    try:
        samples, probes, events = await asyncio.wait_for(asyncio.gather(*(read(k) for k in LIMITS)), 2)
    except Exception:
        return dict(unavailable=True, events=[], probes=[], commands=[], samples=0)
    groups = defaultdict(list)
    for row in samples:
        groups[row['name']].append(row)
    commands = [dict(name=k, **summary(v)) for k, v in groups.items()]
    commands.sort(key=lambda x: -x['pct'][1])
    for item in events + probes:
        item['date'] = utc(item['ts'])
    return dict(unavailable=False, events=events, probes=probes[:60][::-1],
                latest=probes[0] if probes else None, samples=len(samples),
                stale=not probes or time.time() - probes[0]['ts'] > 150,
                total=summary(samples) if samples else None, commands=commands)


LABELS = {'WARN': '⚠️ Telegram API: предупреждение', 'ERROR': '🚨 Telegram API: повторные сбои',
          'OK': '✅ Telegram API: связь восстановлена'}


async def notify(bot, row):
    from database.models import Admin
    from database.session import AsyncSessionLocal
    from sqlalchemy import select
    ids = set(settings.admin_ids or [])
    try:
        async with asyncio.timeout(3), AsyncSessionLocal() as db:
            result = await db.scalars(select(Admin.tg_user_id).where(
                Admin.is_active.is_(True), Admin.tg_user_id.is_not(None)))
            ids.update(result.all())
    except Exception:
        logger.warning('Using configured alert recipients')
    text = (f"{LABELS[row['state']]}\n{utc(row['ts'])} UTC · {row['ms']} мс"
            f"\nНеудачных проверок: {row['failures'] or row['preceding_failures']} · Эпизод: {row['duration']} с")
    async def deliver(uid):
        try:
            await bot.send_message(uid, text)
        except Exception:
            logger.warning('Telegram performance alert not delivered')
    await asyncio.gather(*(deliver(uid) for uid in ids))


class Monitor:
    def __init__(self):
        self.state = 'OK'
        self.failures = 0
        self.since = 0
        self.clock = time.monotonic()
        self.cpu = time.process_time()

    async def resources(self):
        import os
        from database.session import AsyncSessionLocal
        from sqlalchemy import text

        async def db_ping():
            async with AsyncSessionLocal() as db:
                await db.execute(text('SELECT 1'))

        async def timed(fn):
            start = time.monotonic()
            try:
                await asyncio.wait_for(fn(), 2)
                return round((time.monotonic() - start) * 1000, 2)
            except Exception:
                return None

        now, used = time.monotonic(), time.process_time()
        cpu = round(100 * (used - self.cpu) / max(0.001, now - self.clock), 1)
        self.clock, self.cpu = now, used
        rss = None
        try:
            with open('/proc/self/statm', encoding='ascii') as handle:
                rss = round(int(handle.read().split()[1]) * os.sysconf('SC_PAGE_SIZE') / 1048576, 1)
        except (OSError, ValueError, IndexError, AttributeError):
            pass
        start = time.monotonic()
        await asyncio.sleep(0.05)
        lag = round(max(0, time.monotonic() - start - 0.05) * 1000, 1)
        db, redis = await asyncio.gather(timed(db_ping), timed(lambda: get_redis().ping()))
        return dict(cpu=cpu, rss=rss, lag=lag, db=db, redis=redis)

    async def tick(self, bot):
        start = time.monotonic()
        error = None
        try:
            await asyncio.wait_for(bot.get_me(), 12)
        except Exception as exc:
            error = type(exc).__name__
        ms = round((time.monotonic() - start) * 1000)
        now = int(time.time())
        previous_failures = self.failures
        self.failures = self.failures + 1 if error else 0
        state = 'ERROR' if self.failures >= 3 else 'WARN' if error or ms >= 2000 else 'OK'
        if self.state == 'OK':
            self.since = now
        row = dict(ts=now, ms=ms, state=state, error=error, failures=self.failures,
                   preceding_failures=previous_failures,
                   duration=max(0, now - self.since), since=self.since)
        row.update(await self.resources())
        await record('probes', row)
        if state != self.state:
            self.state = state
            await record('events', row)
            logger.info('Telegram probe transition: %s (%d ms)', state, ms)
            await notify(bot, row)

    async def run(self, bot):
        try:
            last = await asyncio.wait_for(get_redis().lrange(PREFIX + 'probes', 0, 0), 1)
            if last:
                row = json.loads(last[0])
                self.state, self.since, self.failures = row['state'], row['since'], row['failures']
        except Exception:
            logger.warning('No previous monitoring state available')
        while True:
            start = time.monotonic()
            try:
                await self.tick(bot)
            except Exception:
                logger.exception('Performance monitor failed')
            await asyncio.sleep(max(0, 60 - (time.monotonic() - start)))
