"""Short-lived tasks owned by the polling process, not by the request session."""
import asyncio
import logging

logger = logging.getLogger(__name__)
_tasks = set()
_slots = asyncio.Semaphore(4)


def spawn(fn, *args, limited=True, **kwargs):
    async def run():
        try:
            if limited:
                async with _slots:
                    await fn(*args, **kwargs)
            else:
                await fn(*args, **kwargs)
        except Exception as exc:
            logger.warning('Background %s failed: %s', getattr(fn, '__name__', 'job'), type(exc).__name__)

    task = asyncio.create_task(run())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def drain():
    if _tasks:
        _, pending = await asyncio.wait(tuple(_tasks), timeout=5)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)


# Shared across the web worker (admin broadcasts) and polling process.
ACTIVITY = 'studmatch:interactive:v1'


async def mark_active():
    from bot.middlewares.throttling import get_redis
    try:
        await asyncio.wait_for(get_redis().set(ACTIVITY, '1', px=750), 0.15)
    except Exception:
        logger.debug('Activity marker unavailable')


async def yield_to_users():
    from bot.middlewares.throttling import get_redis
    try:
        for _ in range(10):  # bounded pause: campaigns still progress under load
            if not await asyncio.wait_for(get_redis().exists(ACTIVITY), 0.15):
                break
            await asyncio.sleep(0.1)
    except Exception:
        logger.debug('Broadcast priority marker unavailable')
