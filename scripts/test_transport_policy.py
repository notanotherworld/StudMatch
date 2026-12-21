import os
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from aiogram.exceptions import TelegramNetworkError, TelegramRetryAfter
from aiogram.methods import GetUpdates, GetMe, SendMessage, SendPhoto, AnswerCallbackQuery
from aiogram.client.session.aiohttp import AiohttpSession
from bot.middlewares.retry import create_resilient_bot_session, RetryRequestMiddleware


os.environ.setdefault("TESTING", "1")
os.environ.setdefault("BOT_TOKEN", "123456:TEST_TRANSPORT")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")


@pytest.mark.asyncio
@pytest.mark.parametrize('method,limit', [
    (GetUpdates(timeout=20), 30), (GetMe(), 5), (SendMessage(chat_id=1, text='x'), 8),
    (SendPhoto(chat_id=1, photo='x'), 15), (AnswerCallbackQuery(callback_query_id='1'), 3),
])
async def test_budgets(method, limit):
    session = create_resilient_bot_session()
    with patch.object(AiohttpSession, 'make_request', new_callable=AsyncMock) as send:
        await session(None, method, timeout=80)
        budget = send.await_args.kwargs['timeout']
        assert budget.connect == budget.sock_connect == 3
        assert budget.total == limit


@pytest.mark.asyncio
@pytest.mark.parametrize('method,original,retries', [
    (SendMessage(chat_id=1, text='x'), TimeoutError(), 0),
    (SendPhoto(chat_id=1, photo='x'), aiohttp.ServerDisconnectedError(), 0),
    (SendMessage(chat_id=1, text='x'), aiohttp.ConnectionTimeoutError(), 1),
    (GetUpdates(timeout=20), TimeoutError(), 0), (GetMe(), TimeoutError(), 1),
])
async def test_replay(method, original, retries):
    err = TelegramNetworkError(method=method, message='timeout')
    err.__context__ = original
    send = AsyncMock(side_effect=[err, True])
    middleware = RetryRequestMiddleware(delay=0)
    if retries:
        assert await middleware(send, None, method)
    else:
        with pytest.raises(TelegramNetworkError):
            await middleware(send, None, method)
    assert send.await_count == 1 + retries


@pytest.mark.asyncio
async def test_flood_control():
    method = SendMessage(chat_id=1, text='x')
    error = TelegramRetryAfter(method=method, message='busy', retry_after=1)
    send = AsyncMock(side_effect=[error, True])
    with patch('bot.middlewares.retry.asyncio.sleep', new_callable=AsyncMock) as sleep:
        assert await RetryRequestMiddleware()(send, None, method)
        sleep.assert_awaited_once_with(1.5)


@pytest.mark.asyncio
async def test_no_mirror_replay():
    from bot.utils import multi_bot
    from unittest.mock import MagicMock
    first, second = MagicMock(id=1), MagicMock(id=2)
    first.send_message = AsyncMock(side_effect=TelegramNetworkError(
        method=SendMessage(chat_id=1, text='x'), message='timeout'))
    second.send_message = AsyncMock()
    with patch.object(multi_bot, '_persist_user_source_bot_id', AsyncMock()), \
         patch.object(multi_bot, 'get_running_bots', return_value=[first, second]), \
         patch.object(multi_bot, 'get_ordered_running_bots', return_value=[first, second]):
        assert await multi_bot.send_message_to_user(1, 'x', source_bot_id=1) is None
        second.send_message.assert_not_called()


@pytest.mark.asyncio
async def test_no_text_replay_after_uncertain_photo():
    from bot.handlers import browse
    from types import SimpleNamespace
    bot = AsyncMock()
    user = SimpleNamespace(id=1, mode=browse.ModeEnum.projects)
    project = SimpleNamespace(id=1, cover_url='photo')
    bot.send_photo.side_effect = TelegramNetworkError(
        method=SendPhoto(chat_id=1, photo='photo'), message='timeout')
    with patch.object(browse, 'get_projects_feed', AsyncMock(return_value=[project])), \
         patch.object(browse, 'project_caption', AsyncMock(return_value='x')), \
         patch.object(browse, '_get_photo_input', return_value='photo'):
        with pytest.raises(TelegramNetworkError):
            await browse.send_next_card(bot, 1, user, AsyncMock())
    bot.send_message.assert_not_called()


@pytest.mark.asyncio
async def test_real_disconnect_after_post_is_not_replayed():
    import asyncio
    from aiogram import Bot
    from aiogram.client.telegram import TelegramAPIServer

    received = []

    async def accept(reader, writer):
        head = await reader.readuntil(b'\r\n\r\n')
        length = int(head.lower().split(b'content-length: ')[1].splitlines()[0])
        received.append(await reader.readexactly(length))
        writer.close()  # body delivered; no HTTP response
        await writer.wait_closed()

    server = await asyncio.start_server(accept, '127.0.0.1', 0)
    async with server:
        session = create_resilient_bot_session()
        session.api = TelegramAPIServer.from_base(f'http://127.0.0.1:{server.sockets[0].getsockname()[1]}')
        async with Bot('123456:TEST_TRANSPORT', session=session) as bot:
            with pytest.raises(TelegramNetworkError):
                await bot.send_message(1, 'sample')
    assert len(received) == 1 and b'sample' in received[0]


@pytest.mark.asyncio
@pytest.mark.parametrize('address', ['127.0.0.1', '::1'])
async def test_family_fallback_and_reuse(address):
    import socket
    from aiohttp import web
    from aiogram import Bot
    from aiogram.client.telegram import TelegramAPIServer

    transports = []
    families = []

    async def get_me(request):
        transports.append(request.transport)
        return web.json_response({'ok': True, 'result': {'id': 123456, 'is_bot': True, 'first_name': 'Test'}})

    class Resolver(aiohttp.abc.AbstractResolver):
        async def resolve(self, host, port=0, family=socket.AF_INET):
            families.append(family)
            other = '::1' if address == '127.0.0.1' else '127.0.0.1'
            return [dict(hostname=host, host=ip, port=port, proto=socket.IPPROTO_TCP,
                         family=socket.AF_INET6 if ':' in ip else socket.AF_INET, flags=0)
                    for ip in (other, address)]

        async def close(self):
            pass

    app = web.Application()
    app.router.add_post('/{token}/getMe', get_me)
    runner = web.AppRunner(app)
    await runner.setup()
    try:
        site = web.TCPSite(runner, address, 0)
        try:
            await site.start()
        except OSError:
            if address == '::1':
                pytest.skip('IPv6 loopback unavailable')
            raise
        port = runner.addresses[0][1]
        session = create_resilient_bot_session(max_retries=0)
        session._connector_init['resolver'] = Resolver()
        session.api = TelegramAPIServer.from_base(f'http://telegram.test:{port}')
        async with Bot('123456:TEST_TRANSPORT', session=session) as bot:
            await bot.get_me()
            await bot.get_me()
            assert len(transports) == 2 and transports[0] is transports[1]
            assert families == [socket.AF_UNSPEC]
    finally:
        await runner.cleanup()


@pytest.mark.asyncio
async def test_telegram_prefers_ipv6_after_dns_cache_rotation():
    import socket
    session = create_resilient_bot_session()
    v4 = dict(family=socket.AF_INET, host='127.0.0.1')
    v6 = dict(family=socket.AF_INET6, host='::1')
    async with session._connector_type(**session._connector_init) as connector:
        with patch.object(aiohttp.TCPConnector, '_resolve_host', new_callable=AsyncMock) as lookup:
            lookup.side_effect = [[v4, v6], [v6, v4], [v4]]
            for expected in [[v6, v4], [v6, v4], [v4]]:
                assert await connector._resolve_host('api.telegram.org', 443) == expected
