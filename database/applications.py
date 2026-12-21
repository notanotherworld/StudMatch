"""Project applications shared by Telegram and Mini App. Serialize writes per project."""
from datetime import datetime, timezone
from sqlalchemy import select, or_, func, update
from database import visibility
from .models import (Project, ProjectApplication as App, ProjectApplicationHistory,
                     User, Profile, Match, ModeEnum, Swipe, SwipeAction)
from .project_availability import moscow_today


class ApplicationError(ValueError):
    pass


PENDING = ('pending', 'viewed', 'shortlisted')
POSITIVE = (SwipeAction.like, SwipeAction.superlike)
STEPS = {
    'pending': {'viewed', 'shortlisted', 'accepted', 'rejected', 'invited'},
    'viewed': {'shortlisted', 'accepted', 'rejected', 'invited'},
    'shortlisted': {'accepted', 'rejected', 'invited'},
    'accepted': {'invited'}, 'invited': {'joined'},
}


def _data(a, p, changed=False):
    return dict(id=str(a.id), project_id=str(p.id), title=p.title, owner_id=p.user_id,
                candidate_id=a.candidate_id, role=a.role, message=a.message, status=a.status,
                created_at=a.created_at.isoformat(), updated_at=a.updated_at.isoformat(),
                share_career=a.share_career, share_portfolio=a.share_portfolio,
                match_id=str(a.match_id) if a.match_id else None, changed=changed)


def _record(db, a, actor, status, now):
    db.add(ProjectApplicationHistory(application_id=a.id, actor_id=actor, previous_status=a.status,
                                     status=status, created_at=now))
    a.status, a.updated_at = status, now


async def _new(db, p, uid, role, message, now, status='pending', match_id=None, **flags):
    a = App(project_id=p.id, candidate_id=uid, role=role, message=message or '', created_at=now,
            updated_at=now, status=status, match_id=match_id, **flags)
    db.add(a)
    await db.flush()
    db.add(ProjectApplicationHistory(application_id=a.id, actor_id=uid if status == 'pending' else None,
                                     status=status, created_at=now))
    return a


async def _lock(db, pid):
    if db.bind.dialect.name == 'sqlite':
        # Acquire a writer lock before checking history; SQLite ignores FOR UPDATE.
        await db.execute(update(Project).where(False).values(id=Project.id))
    p = await db.scalar(select(Project).where(Project.id == pid).with_for_update().execution_options(populate_existing=True))
    if not p:
        raise ApplicationError('Проект не найден')
    return p


async def _swipe(db, pid, uid, target):
    return await db.scalar(select(Swipe).where(Swipe.to_project_id == pid, Swipe.from_user_id == uid,
                                              Swipe.to_user_id == target))


async def _match(db, p, uid):
    return await db.scalar(select(Match).where(Match.project_id == p.id, Match.mode == ModeEnum.projects,
        or_(Match.user1_id == uid, Match.user2_id == uid)))


def _role(p, role):
    roles = p.required_roles or list((p.details or {}).get('openings', {}))
    value = (role or '').strip() or (roles[0] if roles else 'Участник')
    if (roles and value not in roles) or len(value) > 100:
        raise ApplicationError('Выберите актуальную роль проекта')
    return value


async def _ensure(db, p, uid):
    a = await db.scalar(select(App).where(App.project_id == p.id, App.candidate_id == uid)
                        .execution_options(populate_existing=True))
    if a or uid == p.user_id:
        return a
    swipe = await _swipe(db, p.id, uid, p.user_id)
    match = await _match(db, p, uid)
    if not match and (not swipe or swipe.action not in POSITIVE):
        return None
    response = await _swipe(db, p.id, p.user_id, uid)
    status = 'accepted' if match or (response and response.action in POSITIVE) else 'rejected' if response else 'pending'
    return await _new(db, p, uid, _role(p, None), swipe.comment if swipe else '',
                      swipe.created_at if swipe else match.created_at, status, match.id if match else None)


async def _capacity(db, p, role, exclude=None):
    from .project_lifecycle import available
    if not await available(db,p):
        raise ApplicationError('Набор закрыт или приостановлен')
    if p.required_roles and role not in p.required_roles:
        raise ApplicationError('Эта роль больше не доступна')
    limit = (p.details or {}).get('openings', {}).get(role)
    if limit is not None:
        taken = await db.scalar(select(func.count()).select_from(App).where(App.project_id == p.id,
            App.role == role, App.status.in_(['joined', 'invited']), App.id != exclude))
        if taken >= limit:
            raise ApplicationError('На эту роль нет свободных мест')


async def submit(db, user_id, project_id, *, role=None, message=None, share_career=False,
                 share_portfolio=False, superlike=False):
    p = await _lock(db, project_id)
    if p.user_id == user_id:
        raise ApplicationError('Нельзя откликнуться на свой проект')
    existing = await _ensure(db, p, user_id)
    if existing:
        result = _data(existing, p)
        await db.commit()
        return result
    value = _role(p, role)
    if len(message or '') > 1000:
        raise ApplicationError('Сообщение длиннее 1000 символов')
    await _capacity(db, p, value)
    if superlike:
        charged = await db.execute(update(User).where(User.id == user_id, User.superlike_balance > 0)
                                   .values(superlike_balance=User.superlike_balance - 1))
        if not charged.rowcount:
            raise ApplicationError('Нет доступных суперлайков')
        await db.execute(update(Profile).where(Profile.user_id == p.user_id)
                         .values(rating_score=func.coalesce(Profile.rating_score, 0) + 1))
    now = datetime.now(timezone.utc)
    s = await _swipe(db, p.id, user_id, p.user_id)
    new_swipe = s is None
    if not s:
        s = Swipe(from_user_id=user_id, to_user_id=p.user_id, to_project_id=p.id, mode=ModeEnum.projects)
        db.add(s)
    s.action = SwipeAction.superlike if superlike else SwipeAction.like
    s.comment, s.created_at, s.skip_count = message, now, 0
    a = await _new(db, p, user_id, value, message, now, share_career=share_career, share_portfolio=share_portfolio)
    from .project_notices import application
    await application(db, a, p, user_id)
    result = _data(a, p, True)
    result['new_swipe'] = new_swipe
    if new_swipe:
        from .crud import record_new_swipe_progress
        await record_new_swipe_progress(db, user_id, s.action)
    await db.commit()
    return result


def _expired(p):
    d = p.details or {}
    return d.get("_state") in ("completed","filled") or (not p.is_active and d.get("_state")!="archived") or d.get('recruitment') == 'closed' or bool(d.get('deadline') and d['deadline'] < moscow_today())


async def record_join(db, p, a, actor_id, now):
    team = dict((p.details or {}).get('_team', {}))
    name = await db.scalar(select(Profile.name).where(Profile.user_id == actor_id))
    event = dict(action='joined', name=name or 'Студент', role=a.role, at=now.isoformat())
    team['events'] = (team.get('events', []) + [event])[-50:]
    p.details = dict(p.details or {}, _team=team)


async def transition(db, actor_id, application_id, status):
    pid = await db.scalar(select(App.project_id).where(App.id == application_id))
    p = await _lock(db, pid)
    a = await db.get(App, application_id, populate_existing=True)
    if not a or actor_id != (a.candidate_id if status in ('withdrawn', 'joined') else p.user_id):
        raise ApplicationError('Нет прав на это действие')
    if a.status == status:
        result = _data(a, p)
        await db.commit()
        return result
    if a.status not in STEPS or (status != 'withdrawn' and status not in STEPS[a.status]):
        raise ApplicationError('Статус уже изменился. Обновите список')
    now = datetime.now(timezone.utc)
    if _expired(p) and status != 'withdrawn':
        _record(db, a, None, 'expired', now)
        await db.commit()
        raise ApplicationError('Набор завершён')
    if status == 'invited' and not await visibility.allowed(db, a.candidate_id, 'projects'):
        raise ApplicationError('Кандидат не принимает приглашения')
    if status in ('accepted', 'invited', 'joined'):
        await _capacity(db, p, a.role, a.id)
    if status in ('accepted', 'rejected', 'invited'):
        s = await _swipe(db, pid, p.user_id, a.candidate_id)
        if not s:
            s = Swipe(from_user_id=p.user_id, to_user_id=a.candidate_id, to_project_id=pid, mode=ModeEnum.projects)
            db.add(s)
        s.action = SwipeAction.skip if status == 'rejected' else SwipeAction.like
        s.created_at = now
        if status != 'rejected' and not a.match_id:
            match = await _match(db, p, a.candidate_id)
            if not match:
                left, right = sorted((p.user_id, a.candidate_id))
                match = Match(user1_id=left, user2_id=right, project_id=pid, mode=ModeEnum.projects,
                              user1_tg_approved=left == p.user_id, user2_tg_approved=right == p.user_id)
                db.add(match)
                await db.flush()
            a.match_id = match.id
    _record(db, a, actor_id, status, now)
    from .project_notices import application
    await application(db, a, p, actor_id)
    if status == 'joined':
        from .project_notices import team_update
        await team_update(db, p, 'full')
    if status == 'joined':
        await record_join(db, p, a, actor_id, now)
    if status in ('invited','joined','withdrawn'):
        from .project_lifecycle import capacity
        await capacity(db,p)
    result = _data(a, p, True)
    await db.commit()
    return result


async def find_application(db, user_id, project_id):
    p = await _lock(db, project_id)
    a = await _ensure(db, p, user_id)
    result = _data(a, p) if a else None
    await db.commit()
    return result


async def _rows(db, user_id, pid=None):
    # Only import previously unrepresented pairs; never infer opt-in from old swipes.
    from sqlalchemy import case
    pairs = select(Project.id, Swipe.from_user_id).join(Swipe, Swipe.to_project_id == Project.id).where(
        Swipe.to_user_id == Project.user_id, Swipe.from_user_id != Project.user_id, Swipe.action.in_(POSITIVE))
    other = case((Match.user1_id == Project.user_id, Match.user2_id), else_=Match.user1_id)
    matches = select(Project.id, other).join(Match, Match.project_id == Project.id).where(Match.mode == ModeEnum.projects)
    if pid:
        if await db.scalar(select(Project.user_id).where(Project.id == pid)) != user_id:
            raise ApplicationError('Нет прав на этот проект')
        pairs, matches = pairs.where(Project.id == pid), matches.where(Project.id == pid)
    else:
        pairs, matches = pairs.where(Swipe.from_user_id == user_id), matches.where(other == user_id)
    src = pairs.union(matches).subquery()
    first, second = src.c
    missing = select(first, second).where(~select(App.id).where(App.project_id == first, App.candidate_id == second).exists())
    for key, uid in (await db.execute(missing.order_by(first))).all():
        await _ensure(db, await _lock(db, key), uid)
    await db.flush()
    stmt = select(App, Project).join(Project, Project.id == App.project_id).where(
        App.project_id == pid if pid else App.candidate_id == user_id).order_by(App.updated_at.desc())
    result = []
    for a, p in (await db.execute(stmt)).all():
        if a.status in STEPS and _expired(p):
            a = await db.get(App, a.id, with_for_update=True, populate_existing=True)
            if a.status in STEPS:
                _record(db, a, None, 'expired', datetime.now(timezone.utc))
        result.append(_data(a, p))
    await db.commit()
    return result


async def list_mine(db, user_id):
    return await _rows(db, user_id)


async def list_for_project(db, owner_id, project_id):
    return await _rows(db, owner_id, project_id)


async def page_statuses(db, user_id, project_ids):
    return dict((await db.execute(select(App.project_id, App.status).where(
        App.candidate_id == user_id, App.project_id.in_(project_ids)))).all())
