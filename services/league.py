"""Standings in Moscow calendar time. Rebuild previous ranks for today's visible pool."""

from datetime import UTC, datetime, time, timedelta, timezone
from decimal import Decimal

from sqlalchemy import func, select

from database import visibility
from database.account import available_to
from database.models import LeagueEvent as E
from database.models import LeaguePrize as Prize
from database.models import Profile, University, User

MSK = timezone(timedelta(hours=3))
TIERS = (
    (0, "Новичок"),
    (100, "Бронзовая"),
    (300, "Серебряная"),
    (700, "Золотая"),
    (1500, "Бриллиантовая"),
    (3000, "Мастер"),
    (6000, "Легенда StudMatch"),
)


def tier(peak):
    level = sum(peak >= threshold for threshold, _ in TIERS)
    return {
        "level": level,
        "title": TIERS[level - 1][1],
        "peak": peak,
        "next": TIERS[level][0] if level < len(TIERS) else None,
    }


def pool():
    return (
        User.is_active
        & ~User.deactivated
        & ~User.is_fake
        & Profile.is_complete
        & Profile.is_visible
        & visibility.permitted("dating")
    )


def eligible():
    return pool() & User.consent_given


async def history(db, uid, school, ids, now):
    result = {i: {} for i in {*ids, uid}}
    peak = await db.scalar(select(func.max(E.after)).where(E.user_id == uid))
    current = await db.scalar(
        select(Profile.rating_score).where(Profile.user_id == uid)
    )
    for days in (1, 7, 30):
        cutoff = now - timedelta(days=days)
        last = (
            select(
                E.user_id,
                E.after,
                func.row_number()
                .over(partition_by=E.user_id, order_by=(E.at.desc(), E.id.desc()))
                .label("seq"),
            )
            .where(E.at <= cutoff)
            .subquery()
        )
        order = (
            last.c.after.desc(),
            User.email_verified.desc(),
            User.created_at,
            User.id,
        )
        q = (
            select(User.id, func.row_number().over(order_by=order).label("pos"))
            .join(Profile, Profile.user_id == User.id)
            .join(last, last.c.user_id == User.id)
            .where(last.c.seq == 1, pool(), available_to(uid))
        )
        if school is not None:
            q = q.where(User.university_id == school)
        ranked = q.subquery()
        ranks = dict(
            (
                await db.execute(select(ranked).where(ranked.c.id.in_(list(result))))
            ).all()
        )
        for i in result:
            result[i][str(days)] = ranks.get(i)
    return result, tier(max(0, current or 0, peak or 0))


def midnight(day):
    return datetime.combine(day, time.min, MSK).astimezone(UTC)


async def standings(db, start, end):
    # Sum signed changes, including reversals. Baselines never create points.
    q = (
        select(E.user_id, E.before, E.after, E.at, E.id)
        .join(User, User.id == E.user_id)
        .join(Profile, Profile.user_id == User.id)
        .where(
            eligible(),
            E.at >= midnight(start),
            E.at < midnight(end),
            E.before != E.after,
        )
        .order_by(E.at, E.id)
    )
    totals = {}
    reached = {}
    for uid, before, after, at, event in await db.execute(q):
        net = totals.get(uid, Decimal(0)) + Decimal(str(after)) - Decimal(str(before))
        totals[uid] = net
        reached.setdefault((uid, round(net, 1)), (at, event))
    gains = {uid: round(net, 1) for uid, net in totals.items() if round(net, 1) > 0}
    order = sorted(gains, key=lambda i: (-gains[i], reached[i, gains[i]]))
    return [{"user_id": i, "gain": float(gains[i])} for i in order]


async def overview(db, uid, now):
    today = now.astimezone(MSK).date()
    monday = today - timedelta(days=today.weekday())
    month = today.replace(day=1)
    data = {"status": "ok", "prizes": [], "winners": []}
    visible = (
        select(User.id, Profile.name)
        .join(Profile, User.id == Profile.user_id)
        .where(eligible(), available_to(uid))
    )
    for kind, start, end in [
        ("week", monday, monday + timedelta(days=7)),
        ("month", month, (month + timedelta(days=32)).replace(day=1)),
    ]:
        rows = await standings(db, start, end)
        top = rows[:50]
        names = dict(
            (
                await db.execute(
                    visible.where(User.id.in_([r["user_id"] for r in top]))
                )
            ).all()
        )
        items = [
            {
                "rank": n,
                "name": names[r["user_id"]] or "Студент",
                "gain": r["gain"],
                "me": r["user_id"] == uid,
            }
            for n, r in enumerate(top, 1)
            if r["user_id"] in names
        ]
        data[kind] = {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "items": items,
        }
    avg = func.avg(Profile.rating_score)
    count = func.count(User.id)
    schools = (
        select(University.name, University.short_name, avg, count)
        .select_from(University)
        .join(User, User.university_id == University.id)
        .join(Profile, Profile.user_id == User.id)
        .where(University.is_active, eligible(), available_to(uid))
        .group_by(University.id, University.name, University.short_name)
        .having(count >= 5)
        .order_by(avg.desc(), count.desc(), University.id)
        .limit(50)
    )
    data["schools"] = [
        {
            "rank": n,
            "name": short or name,
            "score": round(float(score or 0), 1),
            "count": size,
        }
        for n, (name, short, score, size) in enumerate(await db.execute(schools), 1)
    ]
    public = visible.subquery()
    for key in ("winners", "prizes"):
        q = select(Prize, public.c.name).outerjoin(public, public.c.id == Prize.user_id)
        if key == "winners":
            q = q.where(Prize.rank <= 3, public.c.id.is_not(None))
        else:
            q = q.where(Prize.user_id == uid)
        for p, name in await db.execute(
            q.order_by(Prize.start.desc(), Prize.kind, Prize.rank).limit(150)
        ):
            data[key].append(
                {
                    "kind": p.kind,
                    "start": p.start.isoformat(),
                    "rank": p.rank,
                    "name": name or "Вы",
                    "gain": p.gain,
                    "days": p.days,
                    "credits": p.credits,
                    "superlikes": p.superlikes,
                    "me": p.user_id == uid,
                }
            )
    return data
