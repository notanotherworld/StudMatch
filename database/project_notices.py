"""Persistent project outbox. Claim before network I/O; no retry on ambiguous delivery."""

import html, logging
from datetime import datetime, timezone, timedelta
from uuid import UUID
from sqlalchemy import select, update, delete, func, or_
from .models import (
    ProjectNotice as N,
    ProjectNoticeSettings as S,
    User,
    Project,
    ProjectApplication as App,
    ScoutInvite,
)
from .project_lifecycle import utc, state
from .project_metrics import MSK

DEFAULT = dict(
    mode="instant", start=23, end=9, recommend=False, weekly=False, favorites=False
)
MODES = dict(
    instant="Сразу", daily="Ежедневно", weekly="По понедельникам", off="Выключены"
)
LABEL = dict(
    pending="Новый отклик",
    viewed="Основатель просмотрел заявку",
    shortlisted="Заявка на рассмотрении",
    accepted="Взаимный интерес",
    invited="Приглашение в команду · /applications",
    joined="Участник вступил в команду",
    withdrawn="Заявка отозвана",
    rejected="Заявка отклонена",
    scout="Прямое приглашение · /scout",
    complete="Проект завершён",
    full="Команда собрана",
    fresh1="Набор ещё открыт?",
    fresh2="Подтвердите актуальность",
    fresh3="Набор приостановлен из-за неактивности",
)


def now():
    return datetime.now(timezone.utc)


def insert(db):
    if db.get_bind().dialect.name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert as stmt
    else:
        from sqlalchemy.dialects.postgresql import insert as stmt
    return stmt


async def settings(db, uid):
    row = await db.get(S, uid, populate_existing=True)
    return {**DEFAULT, **(row.options if row else {})}


async def locked(db, uid):
    await db.execute(
        insert(db)(S).values(user_id=uid, options={}).on_conflict_do_nothing()
    )
    return await db.get(S, uid, populate_existing=True, with_for_update=True)


async def configure(db, uid, **patch):
    pref = await locked(db, uid)
    opts = {**DEFAULT, **pref.options, **patch}
    if opts["mode"] not in MODES or any(
        type(opts[k]) != int or not 0 <= opts[k] < 24 for k in ("start", "end")
    ):
        raise ValueError("Проверьте время")
    if not opts["favorites"]:
        opts.pop("ids", None)
    if any(opts.get(k) != pref.options.get(k, DEFAULT.get(k))
           for k in ("recommend", "weekly", "favorites", "ids", "mode")):
        pref.checked = None
        for item in await db.scalars(select(N).where(N.user_id == uid, N.handled.is_(False))):
            option = item.payload.get("option")
            if option and (not opts.get(option) or (
                option == "favorites" and str(item.project_id) not in opts.get("ids", [])
            )):
                item.handled = True
    pref.options = opts
    pref.next_due = None
    if opts["mode"] == "off":
        await db.execute(delete(N).where(N.user_id == uid, N.handled.is_(False)))
    await db.commit()
    return opts


def recipient():
    return User.is_active.is_(True) & User.deactivated.is_(False) & User.is_fake.is_not(True)


async def eligible(db, uid):
    return await db.scalar(select(User.id).where(User.id == uid, recipient()).with_for_update(read=True))


async def enqueue(db, uid, event, kind, pid=None, **data):
    if not await eligible(db, uid):
        return
    # Do not refresh the entire preference object: collection may have a dirty
    # checked timestamp in a session configured with autoflush=False.
    opts = await db.scalar(select(S.options).where(S.user_id == uid)) or {}
    option = data.get("option")
    if opts.get("mode") == "off" or (option and not opts.get(option)):
        return
    if option == "favorites" and str(pid) not in opts.get("ids", []):
        return
    await db.execute(
        insert(db)(N)
        .values(
            user_id=uid,
            event=event,
            kind=kind,
            project_id=pid,
            payload=data,
            created=now(),
            handled=False,
        )
        .on_conflict_do_nothing()
    )


async def application(db, a, p, actor):
    target = p.user_id if actor == a.candidate_id else a.candidate_id
    await enqueue(db, target, f"app:{a.id}:{a.status}", a.status, p.id, app=str(a.id))


def due(opts, last, stamp, created):
    local = stamp.astimezone(MSK)
    mode = opts["mode"]
    start, end = opts["start"], opts["end"]
    if mode == "off":
        return None
    if mode == "instant":
        target = (
            max(local, utc(last).astimezone(MSK) + timedelta(minutes=5))
            if last
            else local
        )
    else:
        period = 7 if mode == "weekly" else 1
        anchor = utc(created).astimezone(MSK)
        if last:
            anchor = max(anchor, utc(last).astimezone(MSK) + timedelta(microseconds=1))
        slot = anchor.replace(hour=18, minute=0, second=0, microsecond=0)
        if period == 7:
            slot += timedelta(days=(-anchor.weekday()) % 7)
        if slot < anchor:
            slot += timedelta(days=period)
        target = max(slot, local)
    if start != end and (target.hour - start) % 24 < (end - start) % 24:
        target = (target + timedelta(hours=(end - target.hour) % 24)).replace(
            minute=0, second=0, microsecond=0
        )
    return target.astimezone(timezone.utc)


async def last_seat(db, p):
    limits = (p.details or {}).get("openings") or {}
    if not p.required_roles or not set(p.required_roles) <= set(limits):
        return False
    counts = dict(
        (
            await db.execute(
                select(App.role, func.count())
                .where(App.project_id == p.id, App.status.in_(["joined", "invited"]))
                .group_by(App.role)
            )
        ).all()
    )
    return sum(max(0, limits[k] - counts.get(k, 0)) for k in p.required_roles) == 1


async def render(db, uid, items, opts, stamp):
    from .project_lifecycle import available, roles

    projects = {
        p.id: p
        for p in await db.scalars(
            select(Project).where(
                Project.id.in_({i.project_id for i in items if i.project_id})
            )
        )
    }
    ids = [UUID(i.payload["app"]) for i in items if "app" in i.payload]
    statuses = (
        dict(
            (await db.execute(select(App.id, App.status).where(App.id.in_(ids)))).all()
        )
        if ids
        else {}
    )
    lines = []
    buttons = []
    for i in items:
        p = projects.get(i.project_id)
        data = i.payload
        if i.project_id and (not p or state(p) == "blocked"):
            continue
        if data.get("app") and statuses.get(UUID(data["app"])) != i.kind:
            continue
        if i.kind in (
            "scout",
            "seat",
            "deadline",
            "rec",
            "invited",
        ) and not await available(db, p):
            continue
        if i.kind == "seat" and not await last_seat(db, p):
            continue
        if (
            i.kind == "deadline"
            and i.event != f"end:{p.id}:{(p.details or {}).get('deadline')}"
        ):
            continue
        if i.kind == "complete" and state(p) != "completed":
            continue
        if i.kind == "full" and not (p.details or {}).get("_full"):
            continue
        if i.kind in ("rec", "scout", "seat", "deadline") and await db.scalar(
            select(App.id).where(App.project_id == p.id, App.candidate_id == uid)
        ):
            continue
        if i.kind == "scout":
            invite = await db.get(
                ScoutInvite, UUID(data["invite"]), populate_existing=True
            )
            if (
                not invite
                or invite.status != "pending"
                or invite.role not in roles(p)
                or utc(invite.created_at) + timedelta(days=7) <= stamp
                or state(p) != "open"
            ):
                continue
        if i.kind.startswith("fresh"):
            if (p.details or {}).get("_notice") != int(i.kind[-1]):
                continue
            buttons.append(p)
        if data.get("option") and not opts.get(data["option"]):
            continue
        if data.get("option") == "favorites" and str(i.project_id) not in opts.get(
            "ids", []
        ):
            continue
        if data.get("option") and state(p) != "open":
            continue
        label = LABEL.get(i.kind, data.get("text", ""))
        if p:
            label += f" · {html.escape(p.title[:65])}"
        lines.append(label)
    if not lines:
        return None, None
    from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton

    markup = (
        InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="Подтвердить: " + p.title[:35],
                        callback_data=f"fresh:{p.id.hex}",
                    )
                ]
                for p in buttons[:4]
            ]
        )
        if buttons
        else None
    )
    from collections import Counter

    counts = Counter(lines)
    parts = [f"• {line}" + (f" ×{n}" if n > 1 else "") for line, n in counts.items()]
    text = "<b>Проекты · StudMatch</b>"
    for idx, line in enumerate(parts):
        if len(text) + len(line) > 3600 or idx >= 12:
            text += f"\nЕщё событий: {sum(list(counts.values())[idx:])}"
            break
        text += "\n" + line
    return (
        text + "\n\nМои проекты · /applications · /scout\nНастройки · /projectalerts",
        markup,
    )


async def flush(db, uid, send=None):
    active = await eligible(db, uid)
    pref = await locked(db, uid)
    stamp = now()
    opts = {**DEFAULT, **pref.options}
    # Expired events must not pull a fresh digest into an earlier slot.
    await db.execute(update(N).where(
        N.user_id == uid, N.handled.is_(False), N.created <= stamp - timedelta(days=8)
    ).values(handled=True).execution_options(synchronize_session="fetch"))
    created = await db.scalar(
        select(func.min(N.created)).where(N.user_id == uid, N.handled.is_(False))
    )
    if not created:
        pref.next_due = None
        await db.commit()
        return
    target = due(opts, pref.last_sent, stamp, created)
    if not active:
        target = None
    if target is None:
        await db.execute(delete(N).where(N.user_id == uid, N.handled.is_(False)))
        await db.commit()
        return
    if target > stamp:
        pref.next_due = target
        await db.commit()
        return
    rows = list(
        await db.scalars(
            select(N)
            .where(N.user_id == uid, N.handled.is_(False))
            .order_by(N.created.desc())
            .limit(250)
            .with_for_update()
        )
    )
    claimed = set(await db.scalars(update(N).where(
        N.user_id == uid, N.handled.is_(False), N.event.in_([x.event for x in rows])
    ).values(handled=True).returning(N.event)))
    text, markup = await render(
        db, uid, [x for x in rows if x.event in claimed], opts, stamp
    )
    pref.next_due = None
    if text:
        pref.last_sent = stamp
    await db.commit()
    if text:
        if send is None:
            from bot.utils.multi_bot import send_message_to_user as send
        try:
            await send(uid, text, db=db, reply_markup=markup)
        except Exception as exc:
            logging.warning(
                "Project notice delivery unconfirmed: %s", type(exc).__name__
            )


async def team_update(db, p, action):
    members = list(
        await db.scalars(
            select(App.candidate_id).where(
                App.project_id == p.id, App.status == "joined"
            )
        )
    )
    if action == "full":
        from collections import Counter

        counts = Counter(
            await db.scalars(
                select(App.role).where(App.project_id == p.id, App.status == "joined")
            )
        )
        limits = (p.details or {}).get("openings") or {}
        if not p.required_roles or not all(
            k in limits and counts[k] >= limits[k] for k in p.required_roles
        ):
            return
        members = [p.user_id]
    for member in members:
        await enqueue(db, member, f"{action}:{p.id}", action, p.id)


async def collect(db, uid):
    from . import crud, scouting, founder_stats, project_lifecycle as life

    stamp = now()
    if not await eligible(db, uid):
        await db.commit()
        return
    today = stamp.astimezone(MSK).date()
    pref = await locked(db, uid)
    opts = {**DEFAULT, **pref.options}
    if opts["mode"] == "off" or (
        pref.checked
        and utc(pref.checked).astimezone(MSK).date() == stamp.astimezone(MSK).date()
    ):
        await db.commit()
        return
    pref.checked = stamp
    if opts["recommend"]:
        rows = await crud.get_projects_feed(db, uid, limit=15)
        uni = await db.scalar(select(User.university_id).where(User.id == uid))
        for p in rows[:5]:
            fit = getattr(p, "compatibility", None) or {}
            if (
                utc(p.created_at) < stamp - timedelta(days=7)
                or fit.get("score", 0) < 60
                or p.user.is_fake
            ):
                continue
            local = uni and p.user.university_id == uni
            await enqueue(
                db,
                uid,
                f"rec:{p.id}",
                "rec",
                p.id,
                option="recommend",
                text=("Ваш вуз · " if local else "") + f"Подходит на {fit['score']}%",
            )
    if opts["favorites"]:
        for p in await db.scalars(
            select(Project).where(
                Project.id.in_([UUID(v) for v in opts.get("ids", [])]),
                Project.user_id != uid,
            )
        ):
            if not await life.available(db, p):
                continue
            details = p.details or {}
            end = details.get("deadline")
            if (
                end
                and today.isoformat() <= end <= (today + timedelta(days=2)).isoformat()
            ):
                await enqueue(
                    db,
                    uid,
                    f"end:{p.id}:{end}",
                    "deadline",
                    p.id,
                    option="favorites",
                    text="Набор до " + end,
                )
            if await last_seat(db, p):
                await enqueue(
                    db,
                    uid,
                    f"seat:{p.id}",
                    "seat",
                    p.id,
                    option="favorites",
                    text="В избранном осталось одно место",
                )
    if opts["weekly"]:
        week = today - timedelta(days=today.weekday())
        for p in await db.scalars(
            select(Project).where(Project.user_id == uid, Project.is_active.is_(True))
        ):
            if not await life.available(db, p):
                continue
            event = f"weekly:{p.id}:{week}"
            if await db.get(N, (uid, event)):
                continue
            report = await founder_stats.stats(db, uid, p.id, 7)
            candidates = (
                await scouting.search(db, uid, p.id)
                if life.roles(p)
                else {"people": []}
            )
            empty = [role for role in life.roles(p) if role not in report["roles"]]
            text = f"7 дней: просмотров {report['views']}, откликов {report['applications']}. В подборке кандидатов: {len(candidates['people'])}"
            if empty and len(report["roles"]) < 10:
                text += " · Без откликов: " + html.escape(empty[0][:50])
            await enqueue(db, uid, event, "summary", p.id, option="weekly", text=text)
    await db.commit()


async def pending(db):
    return list(
        await db.scalars(
            select(N.user_id)
            .join(User, User.id == N.user_id)
            .where(recipient())
            .outerjoin(S, S.user_id == N.user_id)
            .where(N.handled.is_(False), or_(S.next_due.is_(None), S.next_due <= now()))
            .group_by(N.user_id)
            .order_by(func.min(N.created))
            .limit(200)
        )
    )


async def subscribers(db):
    start = now().astimezone(MSK).replace(hour=0, minute=0, second=0, microsecond=0)
    if now() < start + timedelta(hours=10):
        return []
    return list(
        await db.scalars(
            select(S.user_id)
            .join(User, User.id == S.user_id)
            .where(
                recipient(),
                S.options["mode"].as_string() != "off",
                or_(
                    *(
                        S.options[k].as_boolean().is_(True)
                        for k in ("recommend", "favorites", "weekly")
                    )
                ),
                or_(S.checked.is_(None), S.checked < start.astimezone(timezone.utc)),
            )
            .order_by(S.checked.asc().nullsfirst(), S.user_id)
            .limit(50)
        )
    )