"""Read-only ambassador progress; conversion is active / registered in percent."""

from datetime import UTC, datetime, timedelta, timezone

from sqlalchemy import func, select

from database.models import (
    GrowthEntry as Entry,
    GrowthPartner as Partner,
    GrowthReferral as Ref,
    PartnerApplication as App,
    Payment,
    Profile,
    University,
    User,
)
from services.growth import eligible

MSK = timezone(timedelta(hours=3))
BADGES = (
    (1, "Первый шаг"),
    (10, "Команда"),
    (25, "Организатор"),
    (50, "Наставник"),
    (100, "Лидер"),
    (250, "Легенда"),
)


def referrals(now):
    active = (
        (Ref.activated_at <= now)
        & User.email_verified
        & select(Profile.user_id)
        .where(Profile.user_id == User.id, Profile.is_complete)
        .exists()
    )
    return (
        select(
            Ref.partner_id,
            Ref.buyer_id,
            Ref.joined,
            Ref.activated_at,
            active.label("active"),
        )
        .join(User, User.id == Ref.buyer_id)
        .where(eligible(), User.consent_given, User.referrer_id == Ref.partner_id)
        .subquery()
    )


def ranked(rows):
    result = []
    for pos, (score, label, me) in enumerate(sorted(rows, key=lambda row: -row[0]), 1):
        if not result or score != result[-1]["score"]:
            rank = pos
        if label is None:
            label = "Вы" if me else f"Амбассадор №{pos}"
        result.append(dict(label=label, score=score, me=me, rank=rank))
    return result


async def standings(db, uid, refs, now):
    scores = (
        select(refs.c.partner_id, func.count().label("score"))
        .where(refs.c.active)
        .group_by(refs.c.partner_id)
        .subquery()
    )
    query = (
        select(
            Partner.user_id,
            University.id,
            University.name,
            func.coalesce(scores.c.score, 0),
        )
        .select_from(Partner)
        .join(User, User.id == Partner.user_id)
        .outerjoin(scores, scores.c.partner_id == Partner.user_id)
        .outerjoin(App, (App.user_id == Partner.user_id) & (App.status == "approved"))
        .outerjoin(University, University.id == App.campus)
        .where(
            Partner.enabled, Partner.approved_at <= now, eligible(), User.consent_given
        )
        .order_by(Partner.user_id)
    )
    people, teams = [], {}
    campus = mine = None
    for pid, school, name, score in await db.execute(query):
        people.append((score, None, pid == uid))
        if pid == uid:
            campus, mine = name, school
        if school is not None:
            teams[school] = (teams.get(school, (0,))[0] + score, name)
    return dict(
        campus=campus,
        people=ranked(people),
        teams=ranked(
            (score, name, school == mine) for school, (score, name) in teams.items()
        ),
    )


async def overview(db, uid, *, now=None):
    now = now or datetime.now(UTC)
    refs = referrals(now)
    bought = (
        select(Entry.payment_id)
        .join(Payment, Payment.id == Entry.payment_id)
        .where(
            Entry.partner_id == uid,
            Payment.user_id == refs.c.buyer_id,
            Entry.refunded == 0,
            Entry.paid <= now,
        )
        .exists()
    )
    today = now.astimezone(MSK).date()
    monday = today - timedelta(days=today.weekday())
    counts, dates = [], []
    for offset in range(today.weekday() + 1):
        date = monday + timedelta(days=offset)
        dates.append(date.isoformat())
        start = datetime.combine(date, datetime.min.time(), MSK).astimezone(UTC)
        end = start + timedelta(days=1)
        for event, condition in (
            (refs.c.joined, refs.c.joined <= now),
            (refs.c.activated_at, refs.c.active),
        ):
            counts.append(func.count().filter(condition, event >= start, event < end))
    registered, active, buyers, *daily = (
        await db.execute(
            select(
                func.count(),
                func.count().filter(refs.c.active),
                func.count().filter(bought),
                *counts,
            )
            .select_from(refs)
            .where(refs.c.partner_id == uid)
        )
    ).one()
    days = [
        dict(date=date, registered=reg, active=act)
        for date, reg, act in zip(dates, daily[::2], daily[1::2], strict=True)
    ]
    return dict(
        **await standings(db, uid, refs, now),
        weekly=dict(
            start=dates[0], registered=sum(daily[::2]), active=sum(daily[1::2])
        ),
        badges=[
            dict(name=name, goal=goal, earned=active >= goal) for goal, name in BADGES
        ],
        analytics=dict(
            days=days,
            buyers=buyers,
            conversion=round(100 * active / registered, 1) if registered else 0,
        ),
    )
