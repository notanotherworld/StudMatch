"""Application cohorts by submission date, with milestones retained after exit."""

from datetime import datetime, timedelta, timezone
from sqlalchemy import select, func, case
from sqlalchemy.orm import aliased
from .models import (
    User,
    Project as P,
    ProjectApplication as A,
    ProjectApplicationHistory as H,
)

MSK = timezone(timedelta(hours=3))
STATES = {
    "draft": "Черновики",
    "review": "На проверке",
    "open": "Открыт набор",
    "paused": "Пауза",
    "filled": "Команда собрана",
    "completed": "Завершены",
    "blocked": "Заблокированы",
    "archived": "Архив",
}


def state_column():
    return func.coalesce(
        P.details["_state"].as_string(),
        case(
            (P.is_active.is_(False), "archived"),
            (P.details["recruitment"].as_string() == "closed", "filled"),
            (P.details["recruitment"].as_string() == "paused", "paused"),
            else_="open",
        ),
    )


async def report(db, days):
    now = datetime.now(MSK)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(
        days=days - 1
    )
    owner = aliased(User)
    candidate = aliased(User)
    projects = (
        select(P.id.label("pid"), P.title, state_column().label("state"), P.created_at)
        .join(owner, owner.id == P.user_id)
        .where(owner.is_fake.is_not(True))
        .subquery()
    )
    states = dict(
        (
            await db.execute(
                select(projects.c.state, func.count()).group_by(projects.c.state)
            )
        ).all()
    )
    new = await db.scalar(
        select(func.count())
        .select_from(projects)
        .where(
            projects.c.created_at.between(
                start.astimezone(timezone.utc), now.astimezone(timezone.utc)
            )
        )
    )
    base = (
        select(
            A.id,
            A.project_id,
            A.candidate_id,
            A.status,
            A.created_at,
            A.role,
            projects.c.title,
        )
        .join(projects, projects.c.pid == A.project_id)
        .join(candidate, candidate.id == A.candidate_id)
        .where(candidate.is_fake.is_not(True))
    )
    members, teams = (
        await db.execute(
            base.with_only_columns(
                func.count(A.id), func.count(func.distinct(A.project_id))
            ).where(A.status == "joined")
        )
    ).one()

    def reached(status):
        return select(H.id).where(H.application_id == A.id, H.status == status).exists()

    cohort = (
        base.add_columns(
            case((reached("joined") | (A.status == "joined"), 1), else_=0).label(
                "joined"
            ),
            case(
                (
                    reached("invited")
                    | A.status.in_(["joined", "invited"])
                    | reached("joined"),
                    1,
                ),
                else_=0,
            ).label("invited"),
        )
        .where(
            A.created_at.between(
                start.astimezone(timezone.utc), now.astimezone(timezone.utc)
            )
        )
        .subquery()
    )
    c = cohort.c
    total, people, invited, joined = (
        await db.execute(
            select(
                func.count(c.id),
                func.count(func.distinct(c.candidate_id)),
                func.sum(c.invited),
                func.sum(c.joined),
            )
        )
    ).one()
    count = func.count(c.id)
    top = (
        await db.execute(
            select(c.project_id, c.title, count, func.sum(c.joined))
            .group_by(c.project_id, c.title)
            .order_by(count.desc(), c.project_id)
            .limit(10)
        )
    ).all()
    roles = (
        await db.execute(
            select(c.role, count)
            .group_by(c.role)
            .order_by(count.desc(), c.role)
            .limit(10)
        )
    ).all()
    if db.get_bind().dialect.name == "sqlite":
        day = func.date(c.created_at, "+3 hours")
    else:
        day = func.date(func.timezone("Europe/Moscow", c.created_at))
    daily = {str(k): v for k, v in await db.execute(select(day, count).group_by(day))}
    dates = [start.date() + timedelta(days=i) for i in range(days)]
    return dict(
        days=days,
        total=total,
        people=people,
        invited=invited or 0,
        joined=joined or 0,
        members=members,
        teams=teams,
        new=new,
        states=states,
        labels=STATES,
        top=top,
        roles=roles,
        daily=[(dt.strftime("%d.%m"), daily.get(str(dt), 0)) for dt in dates],
        peak=max(daily.values(), default=1),
    )
