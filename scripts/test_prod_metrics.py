import json
import time
from unittest.mock import AsyncMock

import httpx
import pytest


def test_collect(tmp_path, monkeypatch):
    from scripts import collect_host_metrics as c
    (tmp_path / 'meminfo').write_text('MemTotal: 100 kB\nMemAvailable: 15 kB\nSwapTotal: 0 kB\nSwapFree: 0 kB')
    stat = tmp_path / 'stat'
    stat.write_text('cpu 100 0 0 100 0 0 0 0 30')
    monkeypatch.setattr(c.time, 'sleep', lambda _: stat.write_text('cpu 190 0 0 110 0 0 0 0 60'))
    def docker(*args):
        if args[0] == 'ps':
            return 'studmatch-web running Up 5 minutes (healthy)\nstudmatch-bot exited\nother running Up 5 minutes (healthy)'
        return 'studmatch-web 125.20% 75.00%'
    monkeypatch.setattr(c, 'docker', docker)
    row = c.collect(tmp_path, tmp_path)
    assert row['CPU'] == 90 and row['RAM'] == 85 and row['Swap'] is None
    assert 0 <= row['Disk'] <= 100
    assert row['containers']['web'] == ['healthy', 125.2, 75]
    assert row['containers']['bot'][0] == 'exited'
    assert row['containers']['redis'][0] == 'missing'
    assert 'other' not in str(row)
    path = tmp_path / 'metrics.json'
    c.publish(path, row)
    c.publish(path, dict(row, ts=row['ts'] + 60))
    assert len(json.loads(path.read_text())) == 2
    monkeypatch.setattr(c, 'docker', lambda *_: open(tmp_path / 'absent'))
    assert c.collect(tmp_path, tmp_path)['containers'] is None


@pytest.mark.asyncio
async def test_admin_metrics(monkeypatch, tmp_path):
    from fastapi import FastAPI
    from web.routers.admin import health
    app = FastAPI()
    app.include_router(health.router, prefix='/admin')
    diag = AsyncMock(return_value={'overall_status': 'OK', 'services': []})
    monkeypatch.setattr(health, 'run_full_diagnostics', diag)
    path = tmp_path / 'metrics.json'
    monkeypatch.setenv('HOST_METRICS_FILE', str(path))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test') as client:
        async def page():
            resp = await client.get('/admin/health')
            assert resp.status_code == 200
            return resp.text
        assert (await client.get('/admin/health')).status_code in (302, 303, 307, 401, 403)
        diag.assert_not_called()
        client.cookies.set('admin_token', 'test')
        app.dependency_overrides[health.get_current_admin] = lambda: 'admin'
        html = await page()
        assert '/admin/health' in html and 'Метрики недоступны' in html
        now = int(time.time())
        row = dict(ts=now-300, CPU=31, RAM=85, Disk=95, Swap=None, containers=None)
        path.write_text(json.dumps([row]))
        stale = await page()
        assert 'Данные устарели' in stale and 'Данные Docker недоступны' in stale
        path.write_text(json.dumps([row, dict(row, ts=now, CPU=80, containers={'web':['unhealthy', 123, 80]})]))
        html = await page()
        for label in ('31%', '80%', 'WARN', 'CRIT', 'unhealthy', '123%', 'Отключён'):
            assert label in html
        for bad in ('{', '[null]', '[]', json.dumps([dict(row, CPU=101)])):
            path.write_text(bad)
            assert 'Метрики недоступны' in await page()


def test_boundaries(tmp_path, monkeypatch):
    from services import host_metrics as m
    path = tmp_path / 'metrics.json'
    monkeypatch.setenv('HOST_METRICS_FILE', str(path))
    monkeypatch.setattr(m.time, 'time', lambda: 1000)
    for age, field, expected in [(180, 0, 'WARN'), (181, 1, 'CRIT')]:
        data = {key: thresholds[field] for key, thresholds in m.LIMITS.items()}
        path.write_text(json.dumps([dict(data, ts=1000-age, containers=None)]))
        report = m.snapshot()
        assert report['stale'] == (age > 180)
        assert [card[2] for card in report['cards']] == [expected] * 4
    path.write_bytes(b' ' * 65537)
    assert m.snapshot() is None
