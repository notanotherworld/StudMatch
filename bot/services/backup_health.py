"""Lightweight probe also usable in the minimal backup container."""
from datetime import datetime, timezone, timedelta

from bot.config import settings
from bot.services.backup_service import read_backup_manifest


def fresh(item, now):
    if not item or item.get('status') != 'ok' or item.get('offsite_ok') is not True:
        return False
    try:
        age = now - datetime.fromisoformat(item['timestamp_utc'])
        return timedelta(0) <= age <= timedelta(hours=settings.BACKUP_MAX_AGE_HOURS)
    except (KeyError, ValueError, TypeError, OverflowError):
        return False


def healthy():
    return settings.BACKUP_ENABLED and fresh(read_backup_manifest(), datetime.now(timezone.utc))


if __name__ == '__main__':
    raise SystemExit(0 if healthy() else 1)
