import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from scripts.test_skip_cooldown import deck  # noqa: F401
from database import crud
from database.models import Admin, AdminRole, AdminAuditLog, User, Profile, SwipeAction
from web.routers.admin import health as routes


@pytest.mark.asyncio
async def test_admin_policy(deck):
    db, clock = deck
    app = FastAPI()
    app.include_router(routes.router, prefix='/admin')
    app.dependency_overrides[routes.get_db] = lambda: db
    url = '/admin/recommendations'
    admin = Admin(id=1, login='demo', password_hash='unused', role=AdminRole.moderator)
    db.add(admin)
    from datetime import timedelta
    db.add(User(id=3, is_active=True, boost_until=clock.instant + timedelta(days=1)))
    db.add(Profile(user_id=3, name='Third', is_complete=True, avatar_file_id='photo'))
    await db.commit()
    await crud.create_swipe(db, 2, 1, SwipeAction.like)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='https://test') as client:
        assert (await client.get(url)).status_code in (302, 303, 401, 403, 307)
        app.dependency_overrides[routes.get_current_admin] = lambda: admin
        client.cookies.set('admin_token', 'test')
        data = dict(csrf_token=routes.generate_csrf_token('test'), action='reset')
        assert (await client.post(url, data=data)).status_code == 403
        admin.role = AdminRole.superadmin
        assert (await client.post(url, data={'action':'reset'})).status_code == 403
        response = await client.get(url)
        assert response.status_code == 200 and 'Алгоритм рекомендаций' in response.text
        chart = await client.get(url + '?days=7')
        assert chart.text.count('class="daybar"') == 14
        assert (await client.get(url + '?days=999')).status_code == 422
        from database.feed_policy import DEFAULT, KEY
        from database.models import SystemSetting
        data.update(DEFAULT, action='save', slot0='boost', tags=47, day0=2)
        assert (await client.post(url, data=dict(data, day0=8))).status_code == 422
        assert (await client.post(url, data=dict(data, slot1='bad'))).status_code == 422
        assert (await client.post(url, data=data)).status_code == 303
        assert (await db.get(SystemSetting, KEY)) is not None
        assert 'value="47"' in (await client.get(url)).text
        assert (await client.get(url + '?mode=career')).status_code == 200
        assert (await crud.get_next_profile(db, 1)).user_id == 3
        assert (await crud.get_profile_batch(db, 1))[0].user_id == 3
        await crud.create_swipe(db, 1, 3, SwipeAction.skip)
        clock.instant += timedelta(hours=25)
        assert await crud.get_next_profile(db, 1, exclude_ids={2}) is None
        assert (await client.post(url, data=dict(data, action='reset'))).status_code == 303
        assert (await crud.get_next_profile(db, 1)).user_id == 2
        assert (await crud.get_next_profile(db, 1, exclude_ids={2})).user_id == 3
        assert len((await db.scalars(select(AdminAuditLog))).all()) == 2
