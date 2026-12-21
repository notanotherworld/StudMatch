"""Direct invitations never reserve seats or expose Telegram identities."""

from datetime import datetime, timezone, timedelta
from uuid import UUID
import secrets
from sqlalchemy import select, func, or_, and_, update
from . import applications as apps, project_lifecycle as life, project_rank as rank
from database import visibility
from .account import available_to, contact_allowed, profile_allowed
from .models import (
    ScoutConsent as C,
    ScoutInvite as I,
    User,
    Profile,
    Report,
    Project,
    ProjectApplication as App,
    Swipe,
    SwipeAction,
    Match,
)

LIMIT = 10
TTL = timedelta(days=7)
COOLDOWN = timedelta(days=30)
NOTICE = "Вам предложили участие в проекте. Откройте /scout или «Проекты → Мои → Поиск участников». Приглашение действует 7 дней."
CONSENT = "Разрешить основателям находить вас по проектным ролям и приглашать в команды? До принятия видны только роль, совпадения и совместимость. После вступления команда увидит ваше имя и доступное фото. Отключение отменит входящие предложения."


def now():
    return datetime.now(timezone.utc)


async def lock_user(db, uid):
    if not await db.scalar(
        select(User.id)
        .where(User.id == uid, User.is_active.is_(True), User.is_fake.is_not(True))
        .with_for_update()
    ):
        raise PermissionError


async def toggle(db, uid, enabled):
    await lock_user(db, uid)
    consent = await db.get(C, uid, populate_existing=True)
    if not consent:
        consent = C(user_id=uid)
        db.add(consent)
    if enabled:
        consent.token = consent.token or secrets.token_urlsafe(12)
    else:
        consent.token = None
        await db.execute(
            update(I)
            .where(I.candidate == uid, I.status == "pending")
            .values(status="cancelled", updated_at=now())
        )
    await db.commit()


def reported(owner, uid):
    return (
        select(Report.id)
        .where(
            or_(
                and_(Report.reporter_id == owner, Report.reported_id == uid),
                and_(Report.reporter_id == uid, Report.reported_id == owner),
            )
        )
        .exists()
    )


def eligible(p):
    owner = p.user_id
    uid = C.user_id
    return (
        select(
            C.token,
            C.user_id,
            Profile.project_role,
            Profile.project_skills,
            Profile.project_preferences,
            User.last_active_at,
            User.university_id,
        )
        .join(User, User.id == uid)
        .join(Profile, Profile.user_id == uid)
        .where(
            C.token.is_not(None),
            uid != owner,
            available_to(owner),
            select(User.id).where(User.id == owner, User.deactivated.is_(False))
            .correlate(None).exists(),
            User.is_active.is_(True),
            User.is_fake.is_not(True),
            Profile.is_visible.is_(True),
            visibility.permitted('projects'),
            Profile.is_complete.is_(True),
            ~reported(owner, uid),
            ~select(I.id)
            .where(
                I.candidate == uid,
                I.owner == owner,
                or_(
                    I.status == "blocked",
                    and_(I.status == "declined", I.updated_at > now() - COOLDOWN),
                    and_(I.status == "pending", I.created_at > now() - TTL),
                    and_(I.project_id == p.id, I.updated_at > now() - COOLDOWN),
                ),
            )
            .exists(),
            ~select(App.id)
            .where(App.project_id == p.id, App.candidate_id == uid)
            .exists(),
            ~select(Swipe.id)
            .where(
                Swipe.to_project_id == p.id,
                Swipe.from_user_id == uid,
                Swipe.action.in_([SwipeAction.like, SwipeAction.superlike]),
            )
            .exists(),
            ~select(Match.id)
            .where(
                Match.project_id == p.id,
                or_(Match.user1_id == uid, Match.user2_id == uid),
            )
            .exists(),
        )
    )


def fit(row, p, role, joined):
    me = rank.preferences(row)
    d = p.details or {}
    k = rank.key(role, rank.ROLE)
    if k not in me["roles"]:
        return None
    score = 25 if k in me["primary"] else 20
    reasons = ["Профильная роль" if score == 25 else "Желаемая роль"]

    def add(weight, known, ok, label):
        nonlocal score
        if not known:
            score += weight / 2
        elif ok:
            score += weight
            reasons.append(label)

    skills = rank.labels(d.get("skills"), rank.SKILL)
    hits = skills & me["skills"]
    if skills and me["skills"]:
        score += 25 * len(hits) / len(skills)
        if hits:
            reasons.append(f"Навыки: {len(hits)} из {len(skills)}")
    else:
        score += 12.5
    add(
        15,
        d.get("category") and me["categories"],
        rank.norm(d.get("category")) in me["categories"],
        "Общие интересы",
    )
    add(
        10,
        d.get("hours") and me["hours"],
        (me["hours"] or 0) >= (d.get("hours") or 0),
        "Хватает времени",
    )
    add(10, joined, k not in joined, "Дополнит команду")
    exp = (row.project_preferences or {}).get("experience")
    add(
        5,
        exp and d.get("experience"),
        rank.norm(exp) == rank.norm(d.get("experience")),
        "Совпадает опыт",
    )
    add(
        5,
        d.get("format") and me["format"],
        rank.key(d.get("format"), rank.FORMAT) == me["format"],
        "Подходит формат",
    )
    score += (
        5 if row.last_active_at and life.utc(row.last_active_at) > now() - TTL else 0
    )
    return dict(key=row.token, role=role, score=round(score), reasons=reasons)


async def check(db, p, uid):
    if not p or p.user_id != uid:
        raise PermissionError
    if not await life.available(db, p):
        raise ValueError("Набор недоступен")


async def search(db, uid, pid, role=None, offset=0):
    p = await db.get(Project, pid, populate_existing=True)
    await check(db, p, uid)
    roles = life.roles(p)
    if role and role not in roles:
        raise ValueError("Роль недоступна")
    joined = {
        rank.key(v, rank.ROLE)
        for v in await db.scalars(
            select(App.role).where(App.project_id == pid, App.status == "joined")
        )
    }
    people = []
    for row in await db.execute(eligible(p)):
        best = max(
            (
                item
                for r in ([role] if role else roles)
                if (item := fit(row, p, r, joined))
            ),
            key=lambda x: x["score"],
            default=None,
        )
        if best:
            people.append(best)
    people.sort(key=lambda x: (-x["score"], x["key"]))
    return dict(
        title=p.title,
        roles=roles,
        people=people[offset : offset + 10],
        more=len(people) > offset + 10,
    )


async def send(db, uid, pid, key, role, action):
    p = await apps._lock(db, pid)
    await check(db, p, uid)
    if action not in ("invite", "skip") or role not in life.roles(p):
        raise ValueError("Роль недоступна")
    await lock_user(db, uid)
    await db.scalar(select(C.user_id).where(C.token == key).with_for_update())
    row = (await db.execute(eligible(p).where(C.token == key))).first()
    if not row or not fit(row, p, role, set()):
        raise ValueError("Кандидат недоступен")
    await apps._capacity(db, p, role)
    stamp = now()
    if (
        action == "invite"
        and await db.scalar(
            select(func.count(I.id)).where(
                I.owner == uid,
                I.status != "skip",
                I.created_at > stamp - timedelta(days=1),
            )
        )
        >= LIMIT
    ):
        raise ValueError("Лимит: 10 приглашений за 24 часа")
    invite = I(
            owner=uid,
            candidate=row.user_id,
            project_id=pid,
            role=role,
            status="pending" if action == "invite" else "skip",
            created_at=stamp,
            updated_at=stamp,
        )
    db.add(invite)
    if action == 'invite':
        from .project_notices import enqueue
        await db.flush()
        await enqueue(db,row.user_id,f'scout:{invite.id}','scout',pid,invite=str(invite.id))
    await db.commit()
    return row.user_id if action == "invite" else None


async def inbox(db, uid):
    enabled = bool(await db.scalar(select(C.token).where(C.user_id == uid)))
    items = []
    if enabled and await profile_allowed(db, uid, uid, 'projects'):
        fresh, _ = life.activity(await life.policy(db))
        for i, p in await db.execute(
            select(I, Project)
            .join(Project, Project.id == I.project_id)
            .join(User, User.id == Project.user_id)
            .where(
                I.candidate == uid,
                I.owner == Project.user_id,
                available_to(uid),
                User.is_active.is_(True),
                fresh,
                I.status == "pending",
                I.created_at > now() - TTL,
                ~reported(I.owner, uid),
                ~select(App.id)
                .where(App.project_id == I.project_id, App.candidate_id == uid)
                .exists(),
            )
            .order_by(I.created_at.desc())
        ):
            from .project_availability import is_recruiting

            if not is_recruiting(p) or i.role not in life.roles(p):
                continue
            items.append(
                dict(
                    id=str(i.id),
                    title=p.title,
                    pitch=p.pitch,
                    role=i.role,
                    expires=(life.utc(i.created_at) + TTL).date().isoformat(),
                )
            )
    return dict(enabled=enabled, inbox=items)


async def answer(db, uid, ident, action):
    ident = UUID(str(ident))
    i = await db.get(I, ident)
    if not i or i.candidate != uid:
        raise PermissionError
    p = await apps._lock(db, i.project_id)
    await db.scalar(
        select(C.user_id)
        .where(C.user_id == uid, C.token.is_not(None))
        .with_for_update()
    )
    i = await db.get(I, ident, populate_existing=True, with_for_update=True)
    stamp = now()
    if i.status != "pending" or life.utc(i.created_at) < stamp - TTL:
        raise ValueError("Приглашение уже недоступно")
    if (not await contact_allowed(db, uid, i.owner)
            or not await profile_allowed(db, i.owner, uid, 'projects')):
        raise ValueError("Приглашение уже недоступно")
    if action == "join":
        await check(db, p, i.owner)
        if not await db.scalar(
            select(C.user_id)
            .join(User, User.id == C.user_id)
            .where(
                C.user_id == uid,
                C.token.is_not(None),
                User.is_active.is_(True),
                ~reported(i.owner, uid),
            )
        ):
            raise PermissionError
        if await apps._ensure(db, p, uid):
            raise ValueError("Используйте уже отправленную заявку")
        await apps._capacity(db, p, i.role)
        app = await apps._new(db, p, uid, i.role, "", stamp, status="invited")
        apps._record(db, app, uid, "joined", stamp)
        await apps.record_join(db, p, app, uid, stamp)
        await life.capacity(db, p)
        from .project_notices import application, team_update
        await application(db,app,p,uid)
        await team_update(db,p,'full')
        i.status = "joined"
    elif action == "decline":
        i.status = "declined"
    elif action in ("block", "report"):
        i.status = "blocked"
        if action == "report" and not await db.scalar(
            select(Report.id).where(
                Report.reporter_id == uid, Report.reported_id == i.owner
            )
        ):
            db.add(
                Report(
                    reporter_id=uid,
                    reported_id=i.owner,
                    reason=f"Нежелательное приглашение в проект {p.id}",
                )
            )
    else:
        raise ValueError("Неизвестное действие")
    i.updated_at = stamp
    await db.commit()
