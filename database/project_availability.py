"""Recruitment rules for project cards and direct applications."""
from datetime import datetime, timedelta, timezone

STOPPED_RECRUITMENT = ("paused", "closed")


def moscow_today() -> str:
    return datetime.now(timezone(timedelta(hours=3))).date().isoformat()


def is_recruiting(project) -> bool:
    """The last application day (YYYY-MM-DD) is inclusive in Moscow."""
    if not project or not project.is_active:
        return False
    details = getattr(project, "details", None) or {}
    deadline = details.get("deadline")
    return (details.get("_state", "open") == "open" and details.get("recruitment") not in STOPPED_RECRUITMENT
            and (not deadline or deadline >= moscow_today()))
