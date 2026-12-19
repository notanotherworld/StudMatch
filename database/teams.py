from collections import Counter
from datetime import datetime, timezone
import re
from sqlalchemy import select, or_
from . import applications as apps, project_lifecycle as life
from .models import Project, Profile, ProjectApplication as App


def candidates(ids):
    return select(Project).where(
        or_(
            Project.user_id.in_(ids),
            Project.id.in_(
                select(App.project_id).where(
                    App.status == "joined", App.candidate_id.in_(ids)
                )
            ),
        )
    )


async def load(db, projects):
    groups = {p.id: {} for p in projects}
    if groups:
        for a in await db.scalars(
            select(App)
            .where(
                App.project_id.in_(groups.keys()), App.status.in_(["joined", "invited"])
            )
            .execution_options(populate_existing=True)
        ):
            groups[a.project_id][a.candidate_id] = a
    return groups


def info(p):
    return (p.details or {}).get("_team", {})


async def career_map(db, ids):
    out = {}
    if not ids:
        return out
    projects = [
        p
        for p in await db.scalars(candidates(ids))
        if life.state(p) == "completed" and info(p).get("visible")
    ]
    groups = await load(db, projects)
    allowed = set(ids)
    for p in projects:
        for uid in allowed.intersection(info(p)["visible"]):
            a = groups[p.id].get(uid)
            if uid == p.user_id or (a and a.status == "joined"):
                out.setdefault(uid, []).append(
                    dict(
                        project_id=str(p.id),
                        title=p.title,
                        role=a.role if a else "Основатель",
                    )
                )
    return out


async def career_projects(db, uid):
    return (await career_map(db, [uid])).get(uid, [])


async def list_teams(db, uid, pid=None):
    stmt = candidates([uid])
    if pid:
        stmt = stmt.where(Project.id == pid)
    projects = list(
        await db.scalars(
            stmt.order_by(Project.created_at.desc()).execution_options(
                populate_existing=True
            )
        )
    )
    groups = await load(db, projects)
    ids = {p.user_id for p in projects} | {
        a.candidate_id
        for g in groups.values()
        for a in g.values()
        if a.status == "joined"
    }
    names = (
        dict(
            (
                await db.execute(
                    select(Profile.user_id, Profile.name).where(
                        Profile.user_id.in_(ids)
                    )
                )
            ).all()
        )
        if ids
        else {}
    )
    result = []
    for p in projects:
        team = info(p)
        g = groups[p.id]
        roles = {
            p.user_id: "Основатель",
            **{k: a.role for k, a in g.items() if a.status == "joined"},
        }
        if uid not in roles:
            continue
        members = [
            dict(
                id=k,
                name=names.get(k) or "Студент",
                role=v,
                cofounder=k in team.get("co", []),
            )
            for k, v in roles.items()
        ]
        counts = Counter(a.role for a in g.values())
        limits = (p.details or {}).get("openings") or {}
        history = (
            []
            if "events" in team
            else [
                dict(
                    action="joined",
                    name=names.get(k) or "Студент",
                    role=a.role,
                    at=a.updated_at.isoformat(),
                )
                for k, a in g.items()
                if a.status == "joined"
            ]
        )
        result.append(
            dict(
                project_id=str(p.id),
                title=p.title,
                owner_id=p.user_id,
                members=members,
                lifecycle=life.state(p),
                openings=limits,
                remaining={k: max(0, n - counts[k]) for k, n in limits.items()},
                history=history + team.get("events", []),
                chat=team.get("chat", ""),
                portfolio=uid in team.get("visible", []),
            )
        )
    from .project_reputation import enrich
    await enrich(db, uid, result)
    return result


async def get_team(db, uid, pid):
    rows = await list_teams(db, uid, pid)
    if not rows:
        raise ValueError("Нет доступа к команде")
    return rows[0]


async def change(
    db, uid, pid, action, *, target=None, role="", enabled=None, openings=None, chat=""
):
    p = await apps._lock(db, pid)
    g = (await load(db, [p]))[pid]
    owner = p.user_id == uid

    def require(ok):
        if not ok:
            raise ValueError(
                "Действие недоступно. Проверьте права, статус и свободные места."
            )

    require(
        owner
        or (uid in g and g[uid].status == "joined" and action in ("leave", "portfolio"))
    )
    team = dict(info(p))
    co = set(team.get("co", []))
    visible = set(team.get("visible", []))
    now = datetime.now(timezone.utc)
    state = life.state(p)
    if action == "leave":
        target = uid
    a = g.get(target)
    limits = (p.details or {}).get("openings") or {}
    counts = Counter(x.role for x in g.values())
    if action == "portfolio":
        require(type(enabled) is bool and (not enabled or state == "completed"))
        (visible.add if enabled else visible.discard)(uid)
    elif action in ("remove", "leave", "promote", "demote", "role"):
        require(
            a
            and a.status == "joined"
            and target != p.user_id
            and (action == "leave" or state not in ("blocked", "completed"))
        )
        if action in ("remove", "leave"):
            apps._record(
                db, a, uid, "withdrawn" if action == "leave" else "rejected", now
            )
            co.discard(target)
            visible.discard(target)
        elif action == "role":
            role = role.strip()
            require(
                0 < len(role) <= 100
                and (
                    role == a.role or role not in limits or counts[role] < limits[role]
                )
            )
            a.role = role
        else:
            (co.add if action == "promote" else co.discard)(target)
    elif action == "complete":
        require(state in ("open", "paused", "filled"))
        life.stamp(p, "completed")
    elif action == "chat":
        require(
            not chat
            or re.fullmatch(
                r"https://t[.]me/(?:[A-Za-z0-9_]{5,32}|[+][A-Za-z0-9_-]{8,100})", chat
            )
        )
        team["chat"] = chat
    elif action == "openings":
        require(
            state in ("open", "paused", "filled")
            and openings
            and set(limits) <= set(openings) <= set(p.required_roles or [])
            and all(
                type(n) is int and max(1, counts[k]) <= n <= 100
                for k, n in openings.items()
            )
        )
        p.details = dict(p.details or {}, openings=openings)
    else:
        require(False)
    if action != "portfolio":
        name = await db.scalar(
            select(Profile.name).where(Profile.user_id == (target or uid))
        )
        team["events"] = (
            team.get("events", [])
            + [
                dict(
                    action=action,
                    name=name or "Студент",
                    role=a.role if a else "",
                    at=now.isoformat(),
                )
            ]
        )[-50:]
    team.update(co=sorted(co), visible=sorted(visible))
    p.details = dict(p.details or {}, _team=team)
    await life.capacity(db, p)
    if action == 'complete':
        from .project_notices import team_update
        await team_update(db,p,'complete')
    await db.commit()
