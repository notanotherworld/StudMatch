"""Allowlist only: never interpolate log messages, arguments or exception text."""
import json
import sqlite3
from contextlib import closing
from pathlib import Path
import logging
import time
from contextvars import ContextVar
from datetime import datetime, timezone
from uuid import uuid4

from starlette.datastructures import MutableHeaders

_trace = ContextVar('trace', default=None)
_log = logging.getLogger('studmatch')


class RequestLog:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        uid = uuid4().hex
        scope.setdefault('state', {})['request_id'] = uid
        token = _trace.set((uid, time.monotonic()))
        status = 500

        async def respond(message):
            nonlocal status
            if message['type'] == 'http.response.start':
                status = message['status']
                MutableHeaders(scope=message)['X-Request-ID'] = uid
            await send(message)

        try:
            await self.app(scope, receive, respond)
        except Exception:
            status = 500
            raise
        finally:
            try:
                _log.log(logging.ERROR if status >= 500 else logging.INFO, 'http',
                         extra={'http_status': status})
            finally:
                _trace.reset(token)

DB = Path.home() / 'studmatch-errors' / 'history.sqlite'
LIMIT = 200


def history():
    if not DB.exists():
        return []
    try:
        with closing(sqlite3.connect(DB, timeout=.1)) as db:
            return [json.loads(row[0]) for row in db.execute(
                'SELECT payload FROM errors ORDER BY rowid DESC LIMIT ?', (LIMIT,))]
    except (sqlite3.Error, ValueError):
        return None


def _save(payload):
    DB.parent.mkdir(mode=0o700, exist_ok=True)
    with closing(sqlite3.connect(DB, timeout=.05)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS errors (payload TEXT NOT NULL)')
        db.execute('INSERT INTO errors VALUES (?)', (payload,))
        db.execute('DELETE FROM errors WHERE rowid NOT IN '
                   '(SELECT rowid FROM errors ORDER BY rowid DESC LIMIT ?)', (LIMIT,))


class SafeConsole(logging.StreamHandler):
    def __init__(self, service, stream):
        super().__init__(stream)
        self.service = service

    def emit(self, record):
        trace = _trace.get()
        row = dict(timestamp=datetime.now(timezone.utc).isoformat(timespec='seconds'),
                   service=self.service, level=record.levelname, event='log',
                   request_id=trace[0] if trace else uuid4().hex,
                   latency_ms=round((time.monotonic() - trace[1]) * 1000, 2) if trace else None)
        if record.name == _log.name and record.msg in ('http', 'update'):
            row['event'] = record.msg
            if record.msg == 'http':
                row['status'] = record.http_status
        if record.exc_info:
            row['error'] = next((cls.__name__ for cls in (TimeoutError, ConnectionError,
                ValueError, TypeError, RuntimeError, OSError) if isinstance(record.exc_info[1], cls)), 'Exception')
        payload = json.dumps(row)
        if record.levelno >= logging.ERROR:
            try:
                _save(payload)
            except (OSError, sqlite3.Error):
                row['history_unavailable'] = True
                payload = json.dumps(row)
        try:
            self.stream.write(payload + '\n')
            self.flush()
        except (ValueError, OSError):
            pass  # logging.handleError would disclose the original record


def configure(service, stream=None):
    logging.basicConfig(level=logging.INFO, handlers=[SafeConsole(service, stream)], force=True)
    for name in ('uvicorn', 'uvicorn.error', 'uvicorn.access'):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
        logger.disabled = name == 'uvicorn.access'


async def update_log(handler, event, data):
    token = _trace.set((uuid4().hex, time.monotonic()))
    try:
        result = await handler(event, data)
    except Exception:
        _log.exception('update')
        raise
    else:
        _log.info('update')
        return result
    finally:
        _trace.reset(token)
