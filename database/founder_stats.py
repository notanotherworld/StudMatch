from datetime import datetime, timezone, timedelta
from uuid import uuid4
from sqlalchemy import select, func, update, case
from .models import (
    Project,
    ProjectExposure as E,
    ProjectApplication as A,
    ProjectApplicationHistory as H,
    User,
)
from .project_metrics import MSK


async def issue(db, viewer, cards, source):
    if viewer.is_fake:
        return
    now = datetime.now(timezone.utc)
    rows = []
    for card in cards:
        if card["user_id"] == viewer.id:
            continue
        from uuid import UUID

        token = uuid4()
        rows.append(
            E(
                id=token,
                project_id=UUID(card["id"]),
                viewer=viewer.id,
                source="boost" if source == "deck" and card.get("promoted") else source,
                sent_at=now,
            )
        )
        card["exposure"] = str(token)
    if rows:
        db.add_all(rows)
        await db.commit()


async def record(db, uid, token, event):
    now = datetime.now(timezone.utc)
    col = {"view": E.viewed, "save": E.saved, "detail": E.opened}[event]
    stmt = (
        update(E)
        .where(
            E.id == token,
            E.viewer == uid,
            E.sent_at >= now - timedelta(hours=6),
            E.sent_at <= now - timedelta(seconds=int(event == "view")),
        )
        .values({col: func.coalesce(col, now)})
        .execution_options(synchronize_session=False)
    )
    result = await db.execute(stmt)
    ok = result.rowcount == 1
    await db.commit()
    return ok


async def stats(db, uid, pid, days):
    if days not in (7, 14, 30):
        raise ValueError
    project = await db.get(Project, pid)
    if not project or project.user_id != uid:
        raise PermissionError
    now = datetime.now(timezone.utc)
    start = now.astimezone(MSK).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) - timedelta(days=days - 1)
    since = start.astimezone(timezone.utc)
    valid = User.is_fake.is_not(True)
    receipt = (
        select(E)
        .join(User, User.id == E.viewer)
        .where(E.project_id == pid, valid, E.sent_at >= since - timedelta(hours=6))
        .subquery()
    )
    e = receipt.c

    def amount(col):
        return func.count(case((col.between(since, now), 1)))

    deliveries, details, saves = (
        await db.execute(select(amount(e.sent_at), amount(e.opened), amount(e.saved)))
    ).one()
    views = (
        select(e.viewer, e.viewed, e.source)
        .where(e.viewed.between(since, now))
        .subquery()
    )
    v = views.c
    sources = dict(
        (await db.execute(select(v.source, func.count()).group_by(v.source))).all()
    )
    first = (
        select(v.viewer, func.min(v.viewed).label("seen")).group_by(v.viewer).subquery()
    )
    unique = await db.scalar(select(func.count()).select_from(first))
    apps = (
        select(A.id, A.candidate_id, A.created_at, A.role, A.status)
        .join(User, User.id == A.candidate_id)
        .where(A.project_id == pid, valid, A.created_at.between(since, now))
        .subquery()
    )
    a = apps.c
    converted = await db.scalar(
        select(func.count())
        .select_from(apps.join(first, first.c.viewer == a.candidate_id))
        .where(a.created_at >= first.c.seen)
    )

    def milestone(status):
        return func.count(
            case(
                (
                    select(H.id)
                    .where(H.application_id == a.id, H.status == status)
                    .exists()
                    | (a.status == status),
                    1,
                )
            )
        )

    total, invited, joined = (
        await db.execute(
            select(
                func.count(a.id), milestone("invited"), milestone("joined")
            ).select_from(apps)
        )
    ).one()
    roles = dict(
        (
            await db.execute(
                select(a.role, func.count())
                .group_by(a.role)
                .order_by(func.count().desc())
                .limit(10)
            )
        ).all()
    )

    async def series(col):
        day = (
            func.date(col, "+3 hours")
            if db.get_bind().dialect.name == "sqlite"
            else func.date(func.timezone("Europe/Moscow", col))
        )
        return {
            str(k): n
            for k, n in await db.execute(select(day, func.count()).group_by(day))
        }

    vd = await series(v.viewed)
    ad = await series(a.created_at)
    daily = [
        dict(date=str(dt), views=vd.get(str(dt), 0), applications=ad.get(str(dt), 0))
        for dt in (start.date() + timedelta(days=i) for i in range(days))
    ]
    return dict(
        title=project.title,
        days=days,
        deliveries=deliveries,
        views=sum(sources.values()),
        unique=unique,
        sources=sources,
        details=details,
        saves=saves,
        applications=total,
        converted=converted,
        invited=invited,
        joined=joined,
        roles=roles,
        daily=daily,
    )


async def prune(db):
    from sqlalchemy import delete

    await db.execute(
        delete(E).where(E.sent_at < datetime.now(timezone.utc) - timedelta(days=31))
    )
    await db.commit()
