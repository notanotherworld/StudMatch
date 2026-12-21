"""Revalidate saved cards and invitations after a privacy change."""
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from bot.handlers import browse
from database import crud, scouting, vacancy_crud, visibility
from database.models import (AccountBlock, Employer, EmployerRecruiter, ModeEnum,
                             Profile, ProjectApplication, Swipe, User, Vacancy, VacancySwipe)
from scripts.test_application_domain import project
from scripts.test_skip_cooldown import deck  # noqa: F401
from services import vacancy_matching as hr
from web.routers import webapp

pytestmark = pytest.mark.asyncio
STATES = ['blocked', 'reverse', 'deactivated', 'hidden', 'paused']


async def restrict(db, state):
    if state in ('blocked', 'reverse'):
        owner = 1 if state == 'blocked' else 2
        db.add(AccountBlock(owner_id=owner, target_id=3 - owner))
    elif state == 'deactivated':
        (await db.get(User, 1)).deactivated = True
    elif state == 'owner_off':
        (await db.get(User, 2)).deactivated = True
    elif state == 'hidden':
        (await db.scalar(select(Profile).where(Profile.user_id == 1))).is_visible = False
    elif state == 'paused':
        await visibility.settings(db, 1, visibility.Change(pause='indefinite'))
    await db.commit()


@pytest.mark.parametrize('state', STATES)
async def test_stale_actions(deck, state, monkeypatch):
    db, _ = deck
    actor = await db.get(User, 2)
    actor.mode = ModeEnum.dating
    actor.superlike_balance = 2
    await restrict(db, state)
    result = await crud.transfer_superlike_rating(db, 2, 1)
    assert not result['success'] and actor.superlike_balance == 2
    monkeypatch.setattr(webapp, 'check_webapp_rate_limit', AsyncMock())
    monkeypatch.setattr(webapp, 'track_daily_quest_event', AsyncMock())
    with pytest.raises(HTTPException) as exc:
        await webapp.webapp_swipe(webapp.WebAppSwipeRequest(target_id=1, action='like'), actor, db)
    assert exc.value.status_code == 404
    callback = AsyncMock(data='incoming:skip:1:dating')
    await browse._save_and_advance(callback, actor, db, 'superlike', 1)
    await browse.process_incoming_skip(callback, actor, db)
    assert not await db.scalar(select(Swipe)) and actor.superlike_balance == 2


@pytest.mark.parametrize('state', STATES + ['owner_off'])
@pytest.mark.parametrize('pending', [False, True])
async def test_scout(deck, state, pending):
    db, _ = deck
    p = await project(db)
    (await db.scalar(select(Profile).where(Profile.user_id == 1))).project_role = 'Backend'
    await visibility.settings(db, 1, visibility.Change(employers=False, dating=False))
    await scouting.toggle(db, 1, True)
    person, = (await scouting.search(db, 2, p.id))['people']
    args = (db, 2, p.id, person['key'], 'Backend', 'invite')
    if pending:
        await scouting.send(*args)
        item, = (await scouting.inbox(db, 1))['inbox']
    await restrict(db, state)
    if pending:
        assert (await scouting.inbox(db, 1)) == {'enabled': True, 'inbox': []}
        with pytest.raises((ValueError, PermissionError)):
            await scouting.answer(db, 1, item['id'], 'join')
        assert not await db.scalar(select(ProjectApplication))
    else:
        assert not (await scouting.search(db, 2, p.id))['people']
        with pytest.raises((ValueError, PermissionError)):
            await scouting.send(*args)


@pytest.mark.parametrize('state', STATES)
async def test_hr(deck, state):
    db, _ = deck
    employer = Employer(id=7, company_name='A', contact_name='A', login='a', password_hash='unused')
    recruiter = EmployerRecruiter(employer_id=7, tg_user_id=2, display_name='HR')
    vacancy = Vacancy(employer_id=7, title='QA', short_pitch='QA', description='QA')
    db.add_all([employer, recruiter, vacancy])
    await visibility.settings(db, 1, visibility.Change(projects=False, career=False))
    assert [u.id for u in (await vacancy_crud.list_candidates_for_vacancy_feed(db, vacancy.id))[0]] == [1]
    await restrict(db, state)
    assert not (await vacancy_crud.list_candidates_for_vacancy_feed(db, vacancy.id))[0]
    with pytest.raises((hr.ForbiddenError, hr.NotFoundError)):
        await hr.perform_vacancy_swipe(db, vacancy_id=vacancy.id, candidate_user_id=1,
            actor_side='hr', action='skip', actor_employer_id=7,
            actor_recruiter_id=recruiter.id, send_notifications=False)
    assert not await db.scalar(select(VacancySwipe))
