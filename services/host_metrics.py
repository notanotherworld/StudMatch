"""Read only the bounded snapshot, never the Docker API."""
from datetime import datetime, timezone
import json
import os
import time

LIMITS = {'CPU': (80, 95), 'RAM': (85, 95), 'Swap': (50, 80), 'Disk': (80, 90)}
SERVICES = ('web', 'bot', 'postgres', 'redis', 'minio', 'backup')
STATES = ('healthy', 'running', 'starting', 'unhealthy', 'exited', 'paused',
          'restarting', 'created', 'dead', 'removing', 'missing')


def percent(value, maximum=100):
    if value is None:
        return '—'
    if type(value) not in (float, int) or not 0 <= value <= maximum:
        raise ValueError
    return f'{value:g}%'


def snapshot():
    try:
        with open(os.getenv('HOST_METRICS_FILE', '/run/studmatch-metrics/metrics.json'), 'rb') as src:
            data = src.read(65537)
        if len(data) > 65536:
            return None
        rows = json.loads(data)
        if not isinstance(rows, list) or not 1 <= len(rows) <= 60:
            return None
        now = int(time.time())
        previous = 0
        history = []
        for row in rows:
            ts = row['ts']
            if type(ts) is not int or not previous < ts <= now:
                return None
            previous = ts
            stamp = datetime.fromtimestamp(ts, timezone.utc).strftime('%d.%m %H:%M:%S')
            values = [percent(row[k]) for k in LIMITS]
            services = []
            containers = row['containers']
            if containers is not None:
                if not isinstance(containers, dict):
                    return None
                for name in SERVICES:
                    state, cpu, ram = containers.get(name, ['missing', None, None])
                    if state not in STATES:
                        return None
                    status = 'OK' if state in ('healthy', 'running') else 'CRIT'
                    if state == 'starting' or (status == 'OK' and (cpu is None or ram is None)):
                        status = 'WARN'
                    services.append((name, state, percent(cpu, 1000000), percent(ram), status))
            history.append((stamp, values, services))
        cards = []
        for name, (warn, critical) in LIMITS.items():
            value = rows[-1][name]
            if value is None:
                status = 'Отключён' if name == 'Swap' else 'Нет данных'
            else:
                status = 'CRIT' if value >= critical else 'WARN' if value >= warn else 'OK'
            cards.append((name, percent(value), status, warn, critical))
        return dict(stamp=stamp, stale=now-ts > 180, cards=cards,
                    services=services, history=history[::-1])
    except (OSError, ValueError, TypeError, KeyError, RecursionError, OverflowError):
        return None
