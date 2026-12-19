"""Server-owned project metadata; never expose private keys through the public DTO."""

import ipaddress
import json
import re
import uuid
from datetime import datetime, timezone, timedelta
from urllib.parse import urlsplit
from sqlalchemy import select, func, case
from .models import Project, User, SystemSetting, ProjectApplication as App
from .project_availability import moscow_today

KEY = "projects_activity_days"
DEFAULT = [3, 7, 14, 30]


async def policy(db):
    row = await db.get(SystemSetting, KEY)
    return json.loads(row.value) if row else DEFAULT.copy()


async def set_policy(db, values):
    if (
        len(values) != 4
        or any(type(n) is not int or not 1 <= n <= 365 for n in values)
        or list(values) != sorted(set(values))
    ):
        raise ValueError("Укажите четыре возрастающих срока от 1 до 365 дней")
    await db.merge(SystemSetting(key=KEY, value=json.dumps(values)))
    await db.commit()


def public(p):
    return {k: v for k, v in (p.details or {}).items() if not k.startswith("_")}


def state(p):
    d = p.details or {}
    return d.get("_state") or (
        "archived"
        if not p.is_active
        else {"closed": "filled", "paused": "paused"}.get(d.get("recruitment"), "open")
    )


def roles(p):
    return [
        r
        for r in p.required_roles or []
        if r not in (p.details or {}).get("_taken", [])
    ]


def stamp(p, target, **extra):
    p.is_active = target not in ("archived", "completed")
    p.details = dict(
        p.details or {},
        _state=target,
        _version=uuid.uuid4().hex,
        recruitment={
            "open": "open",
            "filled": "closed",
            "completed": "closed",
            "archived": "closed",
        }.get(target, "paused"),
        **extra,
    )


def check_link(value):
    if (
        not value
        or re.fullmatch(
            r"/api/webapp/project-materials/[0-9]+/[a-f0-9-]{36}[.](pdf|jpe?g|png)",
            value,
        )
        or re.fullmatch(
            r"/static/uploads/projects/[0-9]+_[a-f0-9]+[.](pdf|jpe?g|png)", value
        )
    ):
        return
    bad = ValueError("Нужна публичная ссылка HTTP или HTTPS")
    if any(ch.isspace() or ord(ch) < 32 or ch == chr(92) for ch in value):
        raise bad
    url = urlsplit(value)
    host = (url.hostname or "").rstrip(".")
    if (
        url.scheme not in ("http", "https")
        or url.username is not None
        or not host
        or url.port == 0
    ):
        raise bad
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        if (
            "." not in host
            or not re.fullmatch(r"[\w.-]+", host)
            or not host.split(".")[-1][0].isalpha()
            or host.endswith((".local", ".internal", ".localhost"))
        ):
            raise bad from None
    else:
        if not addr.is_global:
            raise bad


async def validate(db, p):
    for value, maximum in [(p.title, 200), (p.pitch, 300), (p.description, 10000)]:
        if not value.strip() or len(value) > maximum:
            raise ValueError("Проверьте длину названия, питча и описания")
    if (
        len(p.demo_url or "") > 300
        or len(p.cover_url or "") > 300
        or len(p.conditions or "") > 100
        or len(p.stage or "") > 50
    ):
        raise ValueError("Слишком длинное поле проекта")
    for link in (p.demo_url, p.pitchdeck_url, p.cover_url):
        check_link(link)
        if (
            link
            and link.startswith("/")
            and not link.startswith(
                (
                    f"/api/webapp/project-materials/{p.user_id}/",
                    f"/static/uploads/projects/{p.user_id}_",
                )
            )
        ):
            raise ValueError("Выберите собственный файл")

    def key(v):
        return " ".join(v.casefold().split())

    with db.no_autoflush:
        others = (
            await db.scalars(
                select(Project).where(Project.user_id == p.user_id, Project.id != p.id)
            )
        ).all()
    if sum(bool(o.is_active) for o in others) >= 3:
        raise ValueError("Можно иметь до трёх активных проектов")
    if any(
        (o.is_active or state(o) == "blocked") and key(o.title) == key(p.title)
        for o in others
    ):
        raise ValueError("Проект с таким названием уже есть")
    if (
        not p.created_at
        and sum(
            utc(o.created_at) > datetime.now(timezone.utc) - timedelta(days=1)
            for o in others
        )
        >= 6
    ):
        raise ValueError("Дневной лимит создания проектов исчерпан")


def utc(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


async def capacity(db, p):
    limits = (p.details or {}).get("openings") or {}
    await db.flush()
    counts = dict(
        (
            await db.execute(
                select(App.role, func.count())
                .where(App.project_id == p.id, App.status.in_(["joined", "invited"]))
                .group_by(App.role)
            )
        ).all()
    )
    taken = [k for k, n in limits.items() if counts.get(k, 0) >= n]
    p.details = dict(
        p.details or {},
        _taken=taken,
        _full=bool(p.required_roles and set(p.required_roles) <= set(taken)),
    )


async def locked(db, pid):
    p = await db.scalar(
        select(Project)
        .where(Project.id == pid)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not p:
        raise ValueError("Проект не найден")
    return p


async def act(db, uid, pid, action, reason=""):
    await db.scalar(select(User.id).where(User.id == uid).with_for_update())
    p = await locked(db, pid)
    current, d = state(p), p.details or {}
    if action == "report":
        if p.user_id == uid or current != "open" or not 1 <= len(reason.strip()) <= 500:
            raise ValueError("Жалоба недоступна или не указана причина")
        reports = dict(d.get("_reports", {}))
        if str(uid) in reports:
            raise ValueError("Жалоба уже отправлена")
        reports[str(uid)] = reason.strip()
        p.details = dict(d, _reports=reports, _version=uuid.uuid4().hex)
    elif p.user_id != uid or current == "blocked":
        raise ValueError("Действие недоступно")
    elif action == "confirm" and current in ("open", "paused"):
        stamp(
            p,
            "open" if d.get("_auto") else current,
            _auto=False,
            _notice=0,
            _confirmed=datetime.now(timezone.utc).isoformat(),
        )
    elif action == "review" and current in ("draft", "archived", "completed"):
        await validate(db, p)
        stamp(p, "review", _requested="open")
    elif action == "archived" or (
        current in ("open", "paused", "filled")
        and action in ("open", "paused", "filled", "completed")
    ):
        stamp(p, action, _auto=False)
    else:
        raise ValueError("Этот переход недоступен")
    if action=='completed':
        from .project_notices import team_update
        await team_update(db,p,'complete')
    result = state(p)
    await db.commit()
    return result


async def moderate(db, project_id, action, reason, version):
    p = await locked(db, project_id)
    d = p.details or {}
    if d.get("_version", "") != version:
        raise ValueError("Карточка изменилась. Обновите страницу")
    if action == "approve" and state(p) in ("blocked", "review"):
        await validate(db, p)
        stamp(
            p,
            d.get("_requested", "open"),
            _reason="",
            _reports={},
            _auto=False,
            _notice=0,
        )
    elif action == "block" and reason.strip():
        stamp(p, "blocked", _reason=reason.strip()[:500], _reports={},
              _requested=state(p) if state(p) in ('paused','filled') else d.get('_requested','open'))
    elif action == "dismiss" and d.get("_reports"):
        p.details = dict(d, _reports={}, _version=uuid.uuid4().hex)
    else:
        raise ValueError("Проверьте статус и причину решения")
    await db.commit()


def activity(days):
    now = datetime.now(timezone.utc)
    latest = case(
        (User.last_active_at > Project.created_at, User.last_active_at),
        else_=Project.created_at,
    )
    confirmed = Project.details["_confirmed"].as_string()

    def recent(n):
        cutoff = now - timedelta(days=n)
        return (latest >= cutoff) | (func.coalesce(confirmed, "") >= cutoff.isoformat())

    return recent(days[-1]), case((recent(days[0]), 0), else_=1)


async def available(db, p):
    from .project_availability import is_recruiting

    valid, _ = activity(await policy(db))
    return is_recruiting(p) and bool(
        await db.scalar(
            select(User.is_active)
            .select_from(Project)
            .join(User, Project.user_id == User.id)
            .where(Project.id == p.id, valid)
        )
    )


async def sweep(db):
    _, remind, verify, pause = await policy(db)
    now = datetime.now(timezone.utc)
    messages = []
    rows = await db.execute(
        select(Project, User.last_active_at)
        .join(User, Project.user_id == User.id)
        .where(
            User.is_active.is_(True),
            Project.is_active.is_(True),
            func.coalesce(Project.details["_state"].as_string(), "open") == "open",
        )
        .order_by(Project.id)
        .with_for_update(of=Project, skip_locked=True)
        .execution_options(populate_existing=True)
    )
    for p, last in rows:
        d = p.details or {}
        if state(p) != "open" or (d.get("deadline") or "9999") < moscow_today():
            continue
        latest = max(
            utc(p.created_at),
            utc(last or p.created_at),
            datetime.fromisoformat(d["_confirmed"])
            if d.get("_confirmed")
            else utc(p.created_at),
        )
        age = (now - latest).total_seconds() / 86400
        level = 3 if age > pause else 2 if age >= verify else 1 if age >= remind else 0
        if not level:
            if d.get("_notice"):
                p.details = dict(d, _notice=0)
            continue
        if level <= d.get("_notice", 0):
            continue
        if level == 3:
            stamp(p, "paused", _auto=True, _notice=3)
        else:
            p.details = dict(d, _notice=level)
        from .project_notices import enqueue
        await enqueue(db,p.user_id,f'fresh:{p.id}:{level}:{now.date()}',f'fresh{level}',p.id)
        messages.append((p.user_id, p.title, level, p.id))
    await db.commit()
    return messages
