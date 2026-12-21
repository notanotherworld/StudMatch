# StudMatch: Linux host metrics (optional)

Requires Python 3.9+, cron, flock, /usr/bin/docker and a local rootful Docker daemon.
Docker access is root-equivalent. Never mount the socket, Docker config or a Docker
proxy into the application. Install from a **reviewed, trusted release outside the
writable checkout**; never execute a script from the app bind mount as root.

As root, from the trusted release:

```sh
install -d -o root -g root -m 0755 /var/lib/studmatch-metrics /usr/local/libexec
install -o root -g root -m 0755 scripts/collect_host_metrics.py /usr/local/libexec/studmatch-metrics.py
/usr/bin/python3 -I /usr/local/libexec/studmatch-metrics.py
/usr/bin/python3 -m json.tool /var/lib/studmatch-metrics/metrics.json
```

Install `/etc/cron.d/studmatch-metrics` (root:root 0644, final newline):

```cron
* * * * * root /usr/bin/flock -n /var/lib/studmatch-metrics/collector.lock /usr/bin/timeout 45 /usr/bin/python3 -I /usr/local/libexec/studmatch-metrics.py
```

Add this entry **only to web.volumes**, keeping the existing app volume, in
the persistent Compose configuration. Mount the directory, not the file: each
sample replaces the file atomically. Do not serve this directory as static files.

```yaml
      - /var/lib/studmatch-metrics:/run/studmatch-metrics:ro
```

During an approved rollout recreate web to apply the mount. Check `/admin/health`
as an administrator twice a minute apart: timestamps should advance, history
should grow, and six Compose names should match. Refresh the page, not the
service diagnostics button. The file is locally readable and contains only
numeric usage, timestamps, fixed service labels and states. No DB or network
export. Retention: last 60 samples within 24 hours at write time. Old files
remain visible as stale after 180 seconds; check cron and filesystem permissions.
Missing or invalid files show unavailable. Docker failure leaves host values
visible; missing expected containers are critical. `running` does not prove
readiness. No new alerts are sent.

Host CPU is a one-second busy sample excluding idle and iowait, RAM uses
MemAvailable, swap shows disabled if absent, disk is `/` excluding reserved
blocks from available space. Thresholds are inclusive in services/host_metrics.py.
Container CPU may exceed 100% and RAM is relative to the container limit.

Rollback: remove the cron entry, wait for the last invocation to finish,
remove the read-only volume and recreate web. Remove the installed script and
snapshot if no longer needed. The page then shows unavailable.
