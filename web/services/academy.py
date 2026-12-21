"""Server-owned Academy progression and transactional lesson rewards."""
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, update

from database.crud import add_user_credits
from database.models import AcademyProgress, Profile, User

LESSONS = frozenset(range(1, 11))
ENABLED = frozenset(range(1, 6))
REWARD = 5
NEXT = {
    'welcome': ('goals', None), 'match': ('signup', 4),
    'tour_modes': ('tour_card', None), 'tour_card': ('tour_actions', None),
    'tour_actions': ('tour_filters', None), 'tour_filters': ('tour_nav', 5),
    'tour_nav': ('done', None),
}


class Action(BaseModel):
    model_config = ConfigDict(extra='forbid')
    action: Literal['next', 'goals', 'swipe', 'signup', 'skip', 'resume']
    goals: list[Literal['dating', 'career', 'projects', 'browse']] | None = None
    expected_step: str | None = None


def snapshot(state, balance, awarded=0):
    return dict(started=state is not None, step=state.step if state else 'welcome',
                goals=state.goals if state else [], completed=state.completed if state else [],
                skipped=state.skipped if state else False, balance=balance,
                earned=len(state.paid) * REWARD if state else 0, awarded=awarded)


def advance(state, body, registered):
    action = body.action
    if action in ('skip', 'resume'):
        state.skipped = action == 'skip'
        return
    if action == 'signup' and registered:
        lesson = 2
        if state.step == 'signup':
            state.step = 'tour_modes'
    elif state.skipped:
        raise HTTPException(409, 'academy_paused')
    elif action == 'next' and state.step in NEXT:
        state.step, lesson = NEXT[state.step]
    elif action == state.step == 'goals' and body.goals:
        if 'browse' in body.goals and len(set(body.goals)) > 1:
            raise HTTPException(422, 'Выбери цели или ознакомительный просмотр')
        state.goals = list(dict.fromkeys(body.goals))
        state.step, lesson = 'swipe', 1
    elif action == state.step == 'swipe':
        state.step, lesson = 'match', 3
    else:
        raise HTTPException(409, 'invalid_academy_step')
    if lesson in ENABLED:
        state.completed = sorted(set(state.completed) | {lesson})


async def settle(db, user, state):
    due = (set(state.completed) & ENABLED) - set(state.paid)
    balance = user.credits_balance
    for lesson in sorted(due):
        balance = await add_user_credits(db, user.id, REWARD, 'academy',
            f'Академия: урок {lesson}', reference_id=f'academy:{lesson}', auto_commit=False)
    state.paid = sorted(set(state.paid) | due)
    if LESSONS.issubset(state.completed) and not state.premium_granted:
        now = datetime.now(timezone.utc)
        until = user.premium_until or now
        if until.tzinfo is None:
            until = until.replace(tzinfo=timezone.utc)
        user.premium_until = max(now, until) + timedelta(days=10)
        state.premium_granted = True
    return snapshot(state, balance, len(due) * REWARD)


def install(router):
    from web.routers import webapp

    @router.get('/api/webapp/academy')
    async def academy_status(student=Depends(webapp.get_current_student), db=Depends(webapp.get_db)):
        balance, state = (await db.execute(
            select(User.credits_balance, AcademyProgress)
            .outerjoin(AcademyProgress, AcademyProgress.user_id == User.id)
            .where(User.id == student.id))).one()
        return snapshot(state, balance)

    @router.post('/api/webapp/academy')
    async def academy_action(body: Action, student=Depends(webapp.get_current_student), db=Depends(webapp.get_db)):
        # Lock the existing parent even on first enrolment. SQLite ignores FOR UPDATE.
        uid = student.id
        if db.get_bind().dialect.name == 'sqlite':
            await db.execute(update(User).where(User.id == uid).values(credits_balance=User.credits_balance))
        user = await db.get(User, uid, with_for_update=True, populate_existing=True)
        state = await db.get(AcademyProgress, uid)
        if body.expected_step is not None and body.expected_step != (state.step if state else 'welcome'):
            raise HTTPException(409, 'stale_academy_step')
        registered = await db.scalar(select(Profile.is_complete).where(Profile.user_id == uid))
        if state is None:
            state = AcademyProgress(user_id=uid, step='welcome', goals=[], completed=[],
                                    paid=[], skipped=False, premium_granted=False)
        advance(state, body, registered)
        db.add(state)
        result = await settle(db, user, state) if registered else snapshot(state, user.credits_balance)
        await db.commit()
        return result
