"""Linux host only. Install a trusted copy outside the app bind mount."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

SERVICES = ('web', 'bot', 'postgres', 'redis', 'minio', 'backup')


def docker(*args):
    return subprocess.check_output(
        ['/usr/bin/docker', '--host=unix:///var/run/docker.sock', *args],
        timeout=10, text=True, stderr=subprocess.DEVNULL,
    )


def containers():
    result = {key: ['missing', None, None] for key in SERVICES}
    running = []
    for line in docker('ps', '-a', '--filter', 'name=studmatch-', '--format',
                       '{{.Names}} {{.State}} {{.Status}}').splitlines():
        name, state, *status = line.split()
        key = name.removeprefix('studmatch-')
        if key not in result or name != 'studmatch-' + key:
            continue
        if state == 'running':
            running.append(name)
            if status and status[-1].strip('()') in ('healthy', 'unhealthy', 'starting'):
                state = status[-1].strip('()')
        result[key][0] = state
    if running:
        try:
            stats = docker('stats', '--no-stream', '--format',
                           '{{.Name}} {{.CPUPerc}} {{.MemPerc}}', *running)
            for line in stats.splitlines():
                name, cpu, ram = line.split()
                if name in running:
                    result[name.removeprefix('studmatch-')][1:] = [
                        float(cpu.rstrip('%')), float(ram.rstrip('%'))]
        except (OSError, subprocess.SubprocessError, ValueError):
            pass  # Keep state even if counters are unavailable.
    return result


def collect(proc=Path('/proc'), disk='/'):
    def counters():
        # Guest ticks are already included in user/nice.
        ticks = list(map(int, (proc / 'stat').read_text().splitlines()[0].split()[1:9]))
        return sum(ticks), ticks[3] + ticks[4]

    total, idle = counters()
    time.sleep(1)
    end, resting = counters()
    mem = {line.split(':')[0]: int(line.split()[1])
           for line in (proc / 'meminfo').read_text().splitlines()}
    usage = shutil.disk_usage(disk)
    try:
        states = containers()
    except (OSError, subprocess.SubprocessError, ValueError):
        states = None
    return {
        'ts': int(time.time()), 'containers': states,
        'CPU': round(100 * (1 - (resting - idle) / (end - total)), 1) if end > total else None,
        'RAM': round(100 * (1 - mem['MemAvailable'] / mem['MemTotal']), 1),
        'Swap': round(100 * (1 - mem['SwapFree'] / mem['SwapTotal']), 1) if mem['SwapTotal'] else None,
        'Disk': round(100 * usage.used / (usage.used + usage.free), 1),
    }


def publish(path, row):
    try:
        history = json.loads(path.read_bytes())
        history = [s for s in history if 0 < row['ts'] - s['ts'] < 86400]
    except (FileNotFoundError, ValueError, TypeError, KeyError):
        history = []
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
    try:
        temp.write_text(json.dumps(history[-59:] + [row], allow_nan=False), encoding='ascii')
        temp.chmod(0o644)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


if __name__ == '__main__':
    publish(Path('/var/lib/studmatch-metrics/metrics.json'), collect())
