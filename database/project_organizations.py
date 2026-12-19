"""Organization projects: mandates are independent of HR access and student verification."""

from datetime import datetime, timezone, timedelta
from sqlalchemy import select, delete, func, or_, and_
from .models import (
    ProjectRepresentative as Rep,
    ProjectAffiliation as Link,
    Employer as E,
    University as U,
    User,
    Project as P,
    ProjectExposure as View,
    ProjectApplication as App,
    ProjectApplicationHistory as History,
)
from .project_metrics import MSK, state_column
from .project_lifecycle import state, available
from .applications import _lock

KINDS = {"company": "Компания", "university": "Вуз"}
ROLES = {"publisher": "Представитель", "analyst": "Аналитик"}


def check(ok, msg="Действие недоступно. Обновите список"):
    if not ok:
        raise ValueError(msg)


def directory():
    return (
        select(Rep, func.coalesce(E.company_name, U.name).label("name"))
        .select_from(Rep)
        .join(User, User.id == Rep.user_id)
        .outerjoin(E, E.id == Rep.employer_id)
        .outerjoin(U, U.id == Rep.university_id)
    )


def active():
    return and_(
        User.is_active.is_(True),
        User.is_fake.is_not(True),
        User.consent_given.is_(True),
        or_(E.is_active.is_(True), U.is_active.is_(True)),
    )


def scope(rep):
    return (
        Rep.employer_id == rep.employer_id
        if rep.employer_id is not None
        else Rep.university_id == rep.university_id
    )


def kind(rep):
    return "company" if rep.employer_id is not None else "university"


def official():
    return (
        directory()
        .join(Link, Link.representative_id == Rep.id)
        .join(P, P.id == Link.project_id)
        .where(
            active(),
            Rep.role == "publisher",
            Rep.user_id == P.user_id,
            Link.status == "approved",
            Link.approved_at.is_not(None),
            state_column().not_in(["blocked", "draft", "review", "archived"]),
        )
    )


def project_ids(code):
    check(code in KINDS)
    return (
        official()
        .where(
            (Rep.employer_id if code == "company" else Rep.university_id).is_not(None)
        )
        .with_only_columns(Link.project_id)
        .correlate(None)
    )


async def labels(db, ids):
    if not ids:
        return {}
    return {
        pid: dict(kind=kind(rep), name=name, label=KINDS[kind(rep)] + " · " + name)
        for rep, name, pid in await db.execute(
            official().add_columns(Link.project_id).where(Link.project_id.in_(ids))
        )
    }


async def grant(db, code, oid, uid, role):
    check(code in KINDS and role in ROLES and 0 < oid < 2**31 and 0 < uid < 2**63)
    entity = E if code == "company" else U
    check(
        await db.scalar(
            select(entity.is_active).where(entity.id == oid).with_for_update()
        ),
        "Организация недоступна",
    )
    check(
        await db.scalar(
            select(User.id)
            .where(
                User.id == uid,
                User.is_active.is_(True),
                User.is_fake.is_not(True),
                User.consent_given.is_(True),
            )
            .with_for_update()
        ),
        "Пользователь недоступен",
    )
    rep = Rep(
        user_id=uid,
        role=role,
        employer_id=oid if entity == E else None,
        university_id=oid if entity == U else None,
    )
    check(
        not await db.scalar(select(Rep.id).where(Rep.user_id == uid, scope(rep))),
        "Полномочия уже выданы",
    )
    db.add(rep)
    await db.flush()
    key = rep.id
    await db.commit()
    return key


async def revoke(db, key):
    row = await db.scalar(select(Rep).where(Rep.id == key).with_for_update())
    check(row)
    await db.execute(delete(Link).where(Link.representative_id == key))
    await db.delete(row)
    await db.commit()


async def access(db, key, uid=None):
    row = (
        await db.execute(
            directory()
            .where(Rep.id == key, active())
            .with_for_update(of=Rep)
            .execution_options(populate_existing=True)
        )
    ).first()
    check(row and (uid is None or uid == row[0].user_id), "Нет полномочий")
    return row


async def detach(db, pid):
    await db.execute(delete(Link).where(Link.project_id == pid))


async def submit(db, uid, pid, key):
    p = await _lock(db, pid)
    check(
        p.user_id == uid
        and await available(db, p)
        and not (p.details or {}).get("_full"),
        "Нужен собственный проект с открытым набором",
    )
    rep, _ = await access(db, key, uid)
    check(rep.role == "publisher", "Аналитику доступен только отчёт")
    old = await db.scalar(select(Link).where(Link.project_id == pid))
    if old:
        check(old.status == "rejected", "Сначала снимите текущую привязку")
        await detach(db, pid)
    row = Link(project_id=pid, representative_id=key)
    db.add(row)
    await db.flush()
    rid = row.id
    await db.commit()
    return rid


async def decide(db, rid, action, uid=None):
    pid = await db.scalar(select(Link.project_id).where(Link.id == rid))
    check(pid)
    p = await _lock(db, pid)
    check(uid is None or (p.user_id == uid and action == "remove"))
    key = await db.scalar(select(Link.representative_id).where(Link.id == rid))
    check(key)
    if action == "approve":
        rep, _ = await access(db, key, p.user_id)
        check(
            rep.role == "publisher"
            and await available(db, p)
            and not (p.details or {}).get("_full")
        )
    row = await db.scalar(
        select(Link)
        .where(Link.id == rid)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    check(row)
    if action == "remove":
        await db.delete(row)
    else:
        check(row.status == "pending" and action in ("approve", "reject"))
        row.status = "approved" if action == "approve" else "rejected"
        if action == "approve":
            row.approved_at = datetime.now(timezone.utc)
    await db.commit()


async def stats(db, uid, key, days):
    check(days in (7, 14, 30))
    rep, name = await access(db, key, uid)
    now = datetime.now(timezone.utc)
    since = (
        now.astimezone(MSK).replace(hour=0, minute=0, second=0, microsecond=0)
        - timedelta(days=days - 1)
    ).astimezone(timezone.utc)
    cohort = (
        official()
        .where(scope(rep))
        .with_only_columns(
            P.id.label("pid"),
            Link.approved_at.label("start"),
            state_column().label("state"),
        )
        .subquery()
    )
    g = cohort.c
    projects, completed = (
        await db.execute(
            select(
                func.count(), func.count().filter(g.state == "completed")
            ).select_from(cohort)
        )
    ).one()
    views, unique = (
        await db.execute(
            select(func.count(), func.count(func.distinct(View.viewer)))
            .select_from(View)
            .join(cohort, g.pid == View.project_id)
            .join(User, User.id == View.viewer)
            .where(
                User.is_fake.is_not(True),
                View.sent_at >= g.start,
                View.viewed.between(since, now),
            )
        )
    ).one()
    events = dict(
        (
            await db.execute(
                select(History.status, func.count())
                .select_from(History)
                .join(App, App.id == History.application_id)
                .join(cohort, g.pid == App.project_id)
                .join(User, User.id == App.candidate_id)
                .where(
                    User.is_fake.is_not(True),
                    History.created_at >= g.start,
                    History.created_at.between(since, now),
                )
                .group_by(History.status)
            )
        ).all()
    )
    return dict(
        name=name,
        kind=kind(rep),
        days=days,
        projects=projects,
        completed=completed,
        views=views,
        unique=unique,
        applications=events.get("pending", 0),
        invited=events.get("invited", 0),
        joined=events.get("joined", 0),
    )


async def dashboard(db, uid):
    roles = [
        dict(id=str(rep.id), name=name, kind=kind(rep), role=rep.role)
        for rep, name in await db.execute(
            directory().where(Rep.user_id == uid, active()).order_by(Rep.id)
        )
    ]
    projects = []
    if any(role["role"] == "publisher" for role in roles):
        names = {role["id"]: role["name"] for role in roles}
        for p, link in await db.execute(
            select(P, Link)
            .outerjoin(Link, Link.project_id == P.id)
            .where(P.user_id == uid)
            .order_by(P.created_at.desc())
        ):
            if link or state(p) == "open":
                projects.append(
                    dict(
                        id=str(p.id),
                        title=p.title,
                        request=str(link.id) if link else None,
                        status=link.status if link else None,
                        name=names.get(str(link.representative_id), "Недоступно")
                        if link
                        else None,
                    )
                )
    return dict(roles=roles, projects=projects)
