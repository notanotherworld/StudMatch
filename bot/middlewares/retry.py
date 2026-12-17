"""Bounded Telegram transport. Never replay a possibly delivered write."""
import asyncio
import logging
import socket
from contextvars import ContextVar

import aiohttp
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.session.middlewares.base import BaseRequestMiddleware
from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter, TelegramServerError

logger = logging.getLogger(__name__)

retries = ContextVar('telegram_retries', default=0)

TOTALS = {
    'AnswerCallbackQuery': 3, 'AnswerPreCheckoutQuery': 3, 'GetMe': 5,
    'SendMessage': 8, 'EditMessageText': 5, 'EditMessageReplyMarkup': 5,
    'DeleteMessage': 5, 'SendPhoto': 15, 'SendMediaGroup': 25,
    'SendVideo': 45, 'SendDocument': 45, 'GetFile': 8,
}


class TelegramConnector(aiohttp.TCPConnector):
    async def _resolve_host(self, host, port, traces=None):
        # aiohttp rotates cached DNS results. Prefer IPv6 even on cache hits,
        # retaining every IPv4 candidate for Happy Eyeballs.
        addresses = await super()._resolve_host(host, port, traces=traces)
        if host == 'api.telegram.org':
            return sorted(addresses, key=lambda a: a['family'] != socket.AF_INET6)
        return addresses


class TelegramSession(AiohttpSession):
    async def make_request(self, bot, method, timeout=None):
        name = type(method).__name__
        # aiogram adds the session default to polling_timeout. Keep the
        # server-side wait plus headroom, not the ordinary request budget.
        if name == 'GetUpdates':
            total = (method.timeout or 0) + 10
        else:
            total = min(self.timeout, TOTALS.get(name, 15))
        if timeout is not None and timeout > 0:
            total = min(total, timeout)
        budget = aiohttp.ClientTimeout(total=total, connect=3, sock_connect=3)
        return await super().make_request(bot, method, timeout=budget)


def before_send(error):
    # aiogram wraps aiohttp exceptions using implicit exception chaining.
    cause = error.__cause__ or error.__context__
    if isinstance(cause, aiohttp.ClientSSLError):
        return False
    # Older aiohttp lacks a distinct connect timeout: fail closed there.
    return isinstance(cause, aiohttp.ClientConnectorError) or isinstance(
        cause, getattr(aiohttp, "ConnectionTimeoutError", ())
    )


class RetryRequestMiddleware(BaseRequestMiddleware):
    def __init__(self, max_retries: int = 2, delay: float = 0.25):
        self.max_retries = max(0, max_retries)
        self.delay = delay

    async def __call__(self, make_request, bot, method):
        name = type(method).__name__
        polling = name == 'GetUpdates'
        read = name.startswith('Get')
        limit = min(self.max_retries, 2 if read else 1)
        if name in ('AnswerCallbackQuery', 'AnswerPreCheckoutQuery'):
            limit = 0
        for attempt in range(limit + 1):
            if attempt:
                retries.set(retries.get() + 1)
            try:
                return await make_request(bot, method)
            except TelegramRetryAfter as exc:
                # Explicit rejection, not an ambiguous delivery. Polling must
                # also respect the cooldown before dispatcher reconnects.
                if polling:
                    await asyncio.sleep(exc.retry_after + 0.5)
                    raise
                if attempt >= limit or exc.retry_after > 2:
                    raise
                await asyncio.sleep(exc.retry_after + 0.5)
            except (TelegramNetworkError, TelegramServerError) as exc:
                if polling:
                    logger.debug('Telegram long-polling cycle reconnect via dispatcher')
                    raise
                if attempt >= limit or not (read or before_send(exc)):
                    logger.warning('Telegram %s stopped after %d attempt(s): %s',
                                   name, attempt + 1, type(exc).__name__)
                    raise
                logger.warning('Telegram network glitch on %s; retry %d/%d', name, attempt + 1, limit)
                await asyncio.sleep(self.delay * (2 ** attempt))


def create_resilient_bot_session(timeout: float = 60.0, max_retries: int = 2) -> AiohttpSession:
    session = TelegramSession(timeout=timeout)
    session._connector_type = TelegramConnector
    # Race TCP connections, not HTTP requests. Only the winning socket sends the method.
    session._connector_init.update(
        family=socket.AF_UNSPEC,
        happy_eyeballs_delay=0.25,
        interleave=1,
        keepalive_timeout=180.0,
        enable_cleanup_closed=True,
    )
    session.middleware(RetryRequestMiddleware(max_retries=max_retries))
    return session


# Do not route a possibly accepted write through a different bot or format.
STOP_FALLBACK = (TelegramNetworkError, TelegramServerError, TelegramRetryAfter)
