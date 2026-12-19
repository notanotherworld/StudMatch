from datetime import datetime, timezone, timedelta
from sqlalchemy import select, func
from .models import User, Project, ProjectBoost as Boost, EconomyTransaction
from .project_lifecycle import available
from .applications import _lock

PLANS = {
    "day": (24, 150),
    "three": (72, 350),
    "week": (168, 700),
    "bonus": (24, 0),
    "plus": (72, 300),
}
INFO = "Приоритет в «Для вас» при совместимости от 60%. Показы не гарантированы. При паузе или закрытии показы прекращаются, срок продолжает идти. Premium: 24 ч бесплатно раз в 7 дней и 72 ч за 300 зачётов."


def utc(dt):
    return dt.replace(tzinfo=timezone.utc) if dt and not dt.tzinfo else dt


async def options(db, uid, pid):
    p = await db.get(Project, pid)
    if not p or p.user_id != uid:
        raise ValueError("Проект недоступен")
    u = await db.get(User, uid)
    now = datetime.now(timezone.utc)
    end = utc(
        await db.scalar(
            select(func.max(Boost.expires)).where(
                Boost.project_id == pid, Boost.expires > now
            )
        )
    )
    last = utc(
        await db.scalar(
            select(func.max(Boost.started)).where(
                Boost.user_id == uid, Boost.plan == "bonus"
            )
        )
    )
    ready = last + timedelta(days=7) if last else now
    valid = (
        not u.is_fake and not (p.details or {}).get("_full") and await available(db, p)
    )
    plans = {}
    if valid and not end:
        for code, (hours, cost) in PLANS.items():
            if u.is_premium and code == "three":
                continue
            if code in ("plus", "bonus") and not u.is_premium:
                continue
            if code == "bonus" and ready > now:
                continue
            plans[code] = f"{hours} ч · " + (
                f"{cost} зачётов" if cost else "бесплатно · Premium"
            )

    def date(d):
        return d.astimezone(timezone(timedelta(hours=3))).strftime("%d.%m.%Y %H:%M МСК")

    text = f"Баланс: {u.credits_balance} зачётов. "
    if end:
        text += "Продвижение до " + date(end) + ". "
    if not valid:
        text += "Показы недоступны. Нужен открытый набор. "
    if u.is_premium and ready > now:
        text += "Следующий бонус: " + date(ready) + ". "
    return dict(
        plans=plans,
        text=text + INFO,
        balance=u.credits_balance,
        premium=u.is_premium,
        active=bool(end),
    )


async def buy(db, uid, pid, plan, key):
    p = await _lock(db, pid)
    if not p or p.user_id != uid:
        raise ValueError("Проект недоступен")
    u = await db.scalar(
        select(User)
        .where(User.id == uid)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    old = await db.get(Boost, (uid, key))
    if old:
        if old.project_id != pid or old.plan != plan:
            raise ValueError("Обновите предложение")
        await db.commit()
        return
    if plan not in (await options(db, uid, pid))["plans"]:
        raise ValueError("Предложение недоступно. Обновите меню")
    hours, cost = PLANS[plan]
    stamp = datetime.now(timezone.utc)
    if cost:
        if u.credits_balance < cost:
            raise ValueError("Недостаточно зачётов")
        u.credits_balance -= cost
        db.add(
            EconomyTransaction(
                user_id=uid,
                amount=-cost,
                balance_after=u.credits_balance,
                tx_type="purchase",
                reference_id=str(key),
                description=f"Продвижение проекта {pid} на {hours} ч",
            )
        )
    db.add(
        Boost(
            user_id=uid,
            request_id=key,
            project_id=pid,
            plan=plan,
            cost=cost,
            started=stamp,
            expires=stamp + timedelta(hours=hours),
        )
    )
    await db.commit()


async def promote(db, viewer, rows, fits, me):
    from .models import Swipe, ModeEnum
    from .project_rank import labels, ROLE

    # Keep the 30th cursor anchor and all subsequent pages organic.
    candidates = [
        p.id
        for p in rows[:29]
        if p.user_id != viewer
        and (fits[p.id] or {}).get("score", 0) >= 60
        and (
            not me["roles"]
            or me["roles"] & (labels(p.required_roles, ROLE) - labels(p._taken, ROLE))
        )
    ]
    if not candidates:
        return None
    now = datetime.now(timezone.utc)
    active = set(
        await db.scalars(
            select(Boost.project_id).where(
                Boost.project_id.in_(candidates), Boost.expires > now
            )
        )
    )
    if not active:
        return None
    recent = (
        select(Swipe.to_project_id.label("pid"), Swipe.created_at.label("at"))
        .where(
            Swipe.from_user_id == viewer,
            Swipe.mode == ModeEnum.projects,
            Swipe.to_project_id.is_not(None),
        )
        .order_by(Swipe.created_at.desc(), Swipe.id.desc())
        .limit(9)
        .subquery()
    )
    if await db.scalar(
        select(Boost.request_id)
        .join(recent, recent.c.pid == Boost.project_id)
        .where(Boost.started <= recent.c.at, Boost.expires > recent.c.at)
        .limit(1)
    ):
        return None
    for index, p in enumerate(rows[:29]):
        if p.id in active:
            rows.insert(0, rows.pop(index))
            return p.id
