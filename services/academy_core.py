"""Server-owned Academy progression and transactional lesson rewards."""
from datetime import datetime, timedelta, timezone
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, update

from database.crud import add_user_credits
from database.models import AcademyProgress, AcademyGuide, AcademyEvent, Profile, User

LESSONS = frozenset(range(1, 11))
ENABLED = LESSONS
SCENARIOS = {
    'dating': (None, 'like', 'consent'), 'projects': (6, 'role', 'apply'),
    'career': (7, 'vacancies', 'permission'), 'store': (8, 'price', 'confirm'),
    'activity': (9, 'quests', 'streak'), 'privacy': (10, 'visibility', 'block'),
}
HINTS = frozenset('dating career projects likes matches chat profile verify wallet stars quests streak wheel store premium rating gifts notifications privacy filters vacancies gallery'.split())


class GuideAction(BaseModel):
    model_config = ConfigDict(extra='forbid')
    hint: str | None = None
    topic: str | None = None
    step: int | None = None
    answer: str | None = None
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



RELEASE = 'academy-1'


async def milestones(db, uid, channel, *items):
    """Store first occurrences; no message, profile or free-form event payloads."""
    from sqlalchemy.dialects.postgresql import insert as pg_insert
    from sqlalchemy.dialects.sqlite import insert as sqlite_insert
    insert = sqlite_insert if db.get_bind().dialect.name == 'sqlite' else pg_insert
    now = datetime.now(timezone.utc)
    values = {}
    for kind, step in [('launch', ''), ('active', ''), *items]:
        key = kind + ':' + (now.date().isoformat() if kind == 'active' else step)
        values[key] = dict(user_id=uid, channel=channel, kind=kind, step=step, event_key=key, created_at=now)
    await db.execute(insert(AcademyEvent).values(list(values.values())).on_conflict_do_nothing(
        index_elements=['user_id','event_key']))


async def record_visit(db, uid, channel, kind='launch'):
    if kind not in {'launch','welcome','signup_start','signup_complete','active'}:
        raise ValueError('Unknown Academy milestone')
    await milestones(db, uid, channel, (kind, ''))
    await db.commit()


async def settle(db, user, state, channel='bot'):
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
    if due:
        events = [('lesson', str(n)) for n in sorted(due)]
        if state.premium_granted:
            events.append(('complete',''))
        await milestones(db, user.id, channel, *events)
    return snapshot(state, balance, len(due) * REWARD)






def guide_data(state, guide, balance, awarded=0):
    return dict(**snapshot(state, balance, awarded), positions=guide.positions if guide else {},
                seen=guide.seen if guide else [], premium_granted=bool(state and state.premium_granted))

async def guide_status(student, db, channel='bot'):
    balance, state, guide = (await db.execute(select(User.credits_balance, AcademyProgress, AcademyGuide)
        .outerjoin(AcademyProgress, AcademyProgress.user_id == User.id)
        .outerjoin(AcademyGuide, AcademyGuide.user_id == User.id).where(User.id == student.id))).one()
    return guide_data(state, guide, balance)

async def guide_action(body: GuideAction, student, db, channel='bot'):
    uid = student.id
    if db.get_bind().dialect.name == 'sqlite':
        await db.execute(update(User).where(User.id == uid).values(credits_balance=User.credits_balance))
    user = await db.get(User, uid, with_for_update=True, populate_existing=True)
    if not await db.scalar(select(Profile.is_complete).where(Profile.user_id == uid)):
        raise HTTPException(403, 'Сначала заполни анкету')
    state = await db.get(AcademyProgress, uid)
    guide = await db.get(AcademyGuide, uid) or AcademyGuide(user_id=uid, positions={}, seen=[])
    awarded, balance = 0, user.credits_balance
    if body.hint is not None:
        if body.hint not in HINTS or body.model_fields_set != {'hint'}:
            raise HTTPException(422, 'Неизвестная подсказка')
        guide.seen = sorted(set(guide.seen) | {body.hint})
    else:
        topic, step = body.topic, body.step
        if topic not in SCENARIOS or step not in (0, 1):
            raise HTTPException(422, 'Неизвестное задание')
        if step != guide.positions.get(topic, 0):
            raise HTTPException(409, 'Обнови прогресс')
        lesson, *answers = SCENARIOS[topic]
        if body.answer != answers[step]:
            raise HTTPException(422, 'Попробуй ещё раз')
        guide.positions = {**guide.positions, topic: step+1}
        await milestones(db, uid, channel, ('practice', f'{topic}:{step}'))
        if lesson and step == 1:
            if state is None:
                state = AcademyProgress(user_id=uid, step='welcome', goals=[], completed=[],
                                         paid=[], skipped=True, premium_granted=False)
                db.add(state)
            state.completed = sorted(set(state.completed) | {lesson})
            result = await settle(db, user, state, channel)
            awarded, balance = result['awarded'], result['balance']
    db.add(guide)
    result = guide_data(state, guide, balance, awarded)
    await db.commit()
    return result

async def academy_status(student, db, channel='bot'):
    balance, state = (await db.execute(
        select(User.credits_balance, AcademyProgress)
        .outerjoin(AcademyProgress, AcademyProgress.user_id == User.id)
        .where(User.id == student.id))).one()
    return snapshot(state, balance)

async def academy_action(body: Action, student, db, channel='bot'):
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
    previous = state.step
    advance(state, body, registered)
    if body.action != 'signup':
        await milestones(db, uid, channel, (body.action, previous), ('welcome',''))
    db.add(state)
    result = await settle(db, user, state, channel) if registered else snapshot(state, user.credits_balance)
    await db.commit()
    return result