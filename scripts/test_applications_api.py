"""HTTP contract, opt-in and delivery tests. SQLite only; no external calls."""
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import database
from database.models import User, Project
from scripts.test_skip_cooldown import deck  # noqa: F401
from web.routers import webapp as api


@pytest.mark.asyncio
async def test_application_routes(deck, monkeypatch):
    db, _ = deck
    project = Project(user_id=2, title='Demo', pitch='pitch', description='desc')
    db.add(project)
    candidate = await db.get(User, 1)
    await db.refresh(candidate, ['profile'])
    candidate.profile.career_goal = 'private career'
    candidate.profile.career_portfolio_url = 'https://example.org/a'
    candidate.profile.career_resume_url = 'private resume'
    candidate.profile.project_preferences = {'portfolio':['https://example.org/b']}
    owner = await db.get(User, 2)
    await db.commit()
    record = dict(id=str(uuid.uuid4()), title='Demo', project_id=str(project.id), owner_id=2,
                  candidate_id=1, share_career=False, share_portfolio=False, status='pending',
                  role='Backend', message='Hi')
    service = SimpleNamespace(submit=AsyncMock(return_value=dict(record, changed=True)),
        list_mine=AsyncMock(return_value=[record]), list_for_project=AsyncMock(return_value=[record]),
        transition=AsyncMock(return_value=dict(record, status='invited', changed=True)), ApplicationError=ValueError)
    monkeypatch.setattr(database, 'applications', service, raising=False)
    notify = AsyncMock()
    monkeypatch.setattr(api, '_notify_project_founder', notify)
    monkeypatch.setattr(api, 'check_webapp_rate_limit', AsyncMock())
    monkeypatch.setattr(api, 'track_daily_quest_event', AsyncMock())
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.get_db] = lambda: db
    app.dependency_overrides[api.get_current_student] = lambda: candidate
    async with AsyncClient(transport=ASGITransport(app=app),base_url='https://test/api/webapp/') as client:
        data = dict(project_id=str(project.id), action='like', role='Backend', comment='Hi')
        res = await client.post('projects/swipe',json=data)
        assert res.status_code == 200 and res.json()['application']['id'] == record['id']
        assert service.submit.await_args.kwargs['role'] == 'Backend'
        assert not service.submit.await_args.kwargs['share_career']
        assert not service.submit.await_args.kwargs['share_portfolio']
        assert notify.await_count == 1
        assert (await client.post('projects/swipe',json=dict(data,share_career='yes'))).status_code == 422
        assert (await client.get('applications')).json()['applications'][0]['status'] == 'pending'
        url = f'projects/{project.id}/applications'
        assert (await client.get(url)).status_code == 403
        app.dependency_overrides[api.get_current_student] = lambda: owner
        response = await client.get(url)
        assert 'private career' not in response.text and 'example.org' not in response.text
        record.update(share_career=True,share_portfolio=True)
        response = await client.get(url)
        assert 'private career' in response.text and 'example.org/b' in response.text
        assert 'private resume' not in response.text
        record['status'] = 'withdrawn'
        response = await client.get(url)
        assert 'private career' not in response.text and 'example.org' not in response.text
        endpoint = 'applications/' + record['id'] + '/status'
        assert (await client.post(endpoint,json={'status':'invited'})).status_code == 200
        assert notify.await_args.args[0] == 1
        assert service.transition.await_args.args[1] == 2
        service.transition.side_effect = ValueError('Недоступно')
        assert (await client.post(endpoint,json={'status':'invited'})).status_code == 409
        assert notify.await_count == 2


@pytest.mark.asyncio
async def test_real_joins(deck, monkeypatch):
    db, _ = deck
    project = Project(user_id=2,title='Demo',pitch='pitch',description='desc',required_roles=['Backend'],
                      details={'openings': {'Backend':1}})
    db.add(project)
    candidate = await db.get(User, 1)
    await db.refresh(candidate, ['profile'])
    candidate.profile.career_goal = 'private career'
    owner = await db.get(User, 2)
    await db.commit()
    notify = AsyncMock()
    monkeypatch.setattr(api, '_notify_project_founder', notify)
    monkeypatch.setattr(api, 'check_webapp_rate_limit', AsyncMock())
    monkeypatch.setattr(api, 'track_daily_quest_event', AsyncMock())
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.get_db] = lambda: db
    app.dependency_overrides[api.get_current_student] = lambda: candidate
    async with AsyncClient(transport=ASGITransport(app=app),base_url='https://test/api/webapp/') as client:
        data = dict(project_id=str(project.id), action='like', role='Backend', comment='Hi')
        res = await client.post('projects/swipe',json=data)
        assert res.status_code == 200, res.text
        row = res.json()['application']
        assert row['status'] == 'pending'
        assert (await client.get('applications')).json()['applications'][0]['id'] == row['id']
        endpoint = 'applications/' + row['id'] + '/status'
        assert (await client.post(endpoint,json={'status':'accepted'})).status_code in (403,409)
        app.dependency_overrides[api.get_current_student] = lambda: owner
        response = await client.get(f'projects/{project.id}/applications')
        assert response.json()['applications'][0]['candidate']['name'] == candidate.profile.name
        assert 'private career' not in response.text
        for status in ('viewed','shortlisted','accepted','invited'):
            res = await client.post(endpoint,json={'status':status})
            assert res.status_code == 200 and res.json()['application']['status'] == status, res.text
        app.dependency_overrides[api.get_current_student] = lambda: candidate
        res = await client.post(endpoint,json={'status':'joined'})
        assert res.status_code == 200, res.text
        assert (await client.get('applications')).json()['applications'][0]['status'] == 'joined'
        assert notify.await_count == 6
