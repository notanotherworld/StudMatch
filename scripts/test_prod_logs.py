import json
import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient


@pytest.mark.asyncio
async def test_request_id():
    from web.main import app
    async with AsyncClient(transport=ASGITransport(app=app), base_url='https://test') as client:
        result = await client.get('/robots.txt?token=PRIVATE', headers={'X-Request-ID': 'PRIVATE'})
        assert re.fullmatch('[a-f0-9]{32}', result.headers.get('x-request-id', ''))

@pytest.mark.asyncio
async def test_safe_events(tmp_path, monkeypatch):
    import io
    from aiogram import Bot, Dispatcher
    from aiogram.types import Update
    from fastapi import FastAPI
    from services import prod_logs as logs
    from web.main import internal_error
    from web.routers.admin import health

    monkeypatch.setattr(logs, 'DB', tmp_path / 'history.db')
    monkeypatch.setattr(logs, 'LIMIT', 2)
    stream = io.StringIO()
    root = logging.getLogger()
    monkeypatch.setattr(root, 'handlers', [])
    monkeypatch.setattr(root, 'level', root.level)
    for name in ['uvicorn', 'uvicorn.access', 'uvicorn.error']:
        logger = logging.getLogger(name)
        for key in ['handlers', 'propagate', 'disabled']:
            monkeypatch.setattr(logger, key, getattr(logger, key))
    # Alembic fileConfig can disable loggers created before a migration test.
    monkeypatch.setattr(logs._log, 'disabled', False)
    logs.configure('web', stream)
    logging.getLogger('uvicorn.error').error('PRIVATE %s', 'token')
    app = FastAPI()
    app.add_middleware(logs.RequestLog)
    app.add_exception_handler(Exception, internal_error)
    app.include_router(health.router, prefix='/admin')

    @app.get('/fail/{value}')
    async def fail(value: str):
        logging.warning('PRIVATE %s', value)
        raise ValueError(value)

    async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url='https://test') as client:
        result = await client.get('/fail/PRIVATE?auth=PRIVATE')
        uid = result.headers['x-request-id']
        assert result.status_code == 500
        logs.configure('bot', stream)
        dp = Dispatcher()
        dp.update.outer_middleware(logs.update_log)

        @dp.message()
        async def handler(message):
            raise RuntimeError(message.text)

        update = Update.model_validate({'update_id': 12345678, 'message': {'message_id': 1, 'date': 1,
            'chat': {'id': 12345678, 'type': 'private'}, 'text': 'PRIVATE'}})
        async with Bot('123456:PRIVATE') as bot:
            with pytest.raises(RuntimeError):
                await dp.feed_update(bot, update)
        assert logs._trace.get() is None
        rows = logs.history()
        assert len(rows) == 2 and rows[0]['service'] == 'bot' and rows[1]['request_id'] == uid
        assert rows[0]['request_id'] != uid and all(row['latency_ms'] >= 0 for row in rows)
        assert all(row in list(map(json.loads, stream.getvalue().splitlines())) for row in rows)
        assert 'PRIVATE' not in stream.getvalue() and '12345678' not in stream.getvalue()
        assert b'PRIVATE' not in logs.DB.read_bytes()
        response = await client.get('/admin/health')
        assert response.status_code in (302, 303, 307, 401, 403) and uid not in response.text
        async def diagnostics(*args, **kwargs):
            return {'services': []}
        monkeypatch.setattr(health, 'run_full_diagnostics', diagnostics)
        app.dependency_overrides[health.get_current_admin] = lambda: SimpleNamespace(id=1)
        client.cookies.set('admin_token', 'TEST_ONLY')
        response = await client.get('/admin/health')
        assert response.status_code == 200 and uid in response.text
        assert 'no-store' in response.headers['cache-control']


def test_rotation():
    source = Path('docker-compose.yml').read_text(encoding='utf8')
    services = re.split(r'^  \w+:$', source.split('services:')[1].split('\nnetworks:')[0], flags=re.M)[1:]
    assert services and all('logging: *rotation' in item for item in services)
    assert 'max-size:' in source and 'max-file:' in source

def test_shared_storage():
    assert Path('docker-compose.yml').read_text(encoding='utf8').count('error_history:/home/appuser/studmatch-errors') == 2
