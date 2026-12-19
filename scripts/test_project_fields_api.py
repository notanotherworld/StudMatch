import pytest
from pydantic import ValidationError
from web.routers import webapp as api


BASE = dict(title='Project', pitch='Pitch', description='Description')


def test_normalization():
    p = api.ProjectCreateRequest(**BASE, required_roles='Бэкенд, backend, Моя роль',
        details={'skills':['JS', 'JavaScript', 'Питон', 'Custom'], 'openings': {'backend': 2}})
    assert p.required_roles == ['Backend', 'Моя роль']
    assert p.details.skills == ['JavaScript', 'Python', 'Custom']
    assert p.details.openings == {'Backend': 2}
    assert api.ProjectCreateRequest(**BASE).details is None


@pytest.mark.parametrize('bad', [{'hours':169}, {'team_size':0}, {'deadline':'2026-02-31'},
    {'recruitment':'unknown'}, {'start_date':'2027-01-02', 'end_date':'2027-01-01'},
    {'openings':{'Backend':0}}, {'openings':{'Unknown':2}}, {'hours':True}])
def test_bad_data(bad):
    with pytest.raises(ValidationError):
        api.ProjectCreateRequest(**BASE, required_roles=['Backend'], details=bad)


@pytest.mark.parametrize('schema', [api.ProfileUpdateRequest, api.ProjectProfileUpdateRequest])
def test_profile(schema):
    with pytest.raises(ValidationError):
        schema(project_preferences={'portfolio':['javascript:alert(1)']})
    data = schema(project_preferences={'portfolio':['https://example.org/project'], 'hours':6,
                                      'roles':['фронтенд', 'Frontend']})
    assert data.project_preferences.roles == ['Frontend']


@pytest.mark.asyncio
async def test_contract(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    app = FastAPI()
    app.include_router(api.router)
    user = SimpleNamespace(id=42)
    db = AsyncMock()
    app.dependency_overrides[api.get_current_student] = lambda: user
    app.dependency_overrides[api.get_db] = lambda: db
    monkeypatch.setattr(api, 'get_user_projects', AsyncMock(return_value=[]))
    create = AsyncMock(return_value=SimpleNamespace(id='p'))
    monkeypatch.setattr(api, 'create_project', create)
    profile = SimpleNamespace(project_bio=None)
    monkeypatch.setattr(api, 'get_or_create_profile', AsyncMock(return_value=profile))
    async with AsyncClient(transport=ASGITransport(app=app),base_url='https://test') as client:
        directory = await client.get('/api/webapp/projects/directory')
        assert directory.status_code == 200 and 'JavaScript' in directory.json()['skills']
        result = await client.post('/api/webapp/projects',json={**BASE,'details':{'skills':['js'],'deadline':'2030-01-02'}})
        assert result.status_code == 200
        assert create.await_args.kwargs['details'] == {'skills':['JavaScript'],'deadline':'2030-01-02'}
        result = await client.post('/api/webapp/profile/project', json={'project_role':'бэкенд',
            'project_skills':'JS, Питон', 'project_preferences':{'hours':5}})
        assert result.json()['project_preferences'] == {'hours':5}
        assert profile.project_role == 'Backend' and profile.project_skills == 'JavaScript, Python'
        await client.post('/api/webapp/profile/project',json={'project_bio':'test'})
        assert profile.project_preferences == {'hours':5}


def test_bot_card():
    from bot.handlers.browse import _build_project_caption
    from database.models import Project
    project = Project(**BASE, stage='idea', required_roles=['Backend'])
    project.details = {'hours':8, 'category':'<IT>', 'skills':['Python'], 'deadline':'2030-01-01'}
    caption = _build_project_caption(project)
    assert 'Python' in caption and '&lt;IT&gt;' in caption and '2030-01-01' in caption
