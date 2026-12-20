from datetime import timedelta
import pytest
from scripts.test_skip_cooldown import deck  # noqa: F401
from scripts.test_team_api import client_for
from database import crud
from database.models import ModeEnum, User

pytestmark = pytest.mark.asyncio


async def test_master_visibility(deck, monkeypatch):
    db,_=deck
    async with client_for(db, await db.get(User,2),monkeypatch) as api:
        assert (await api.post('visibility',json={'visible':False})).json()['visible'] is False
        assert not await crud.get_next_profile(db,1)
        assert (await api.post('visibility',json={'visible':True})).json()['visible'] is True
        assert await crud.get_next_profile(db,1)


async def test_paused_rewind(deck):
    from database.models import UserInventoryItem, SwipeAction
    from database import visibility
    db,_=deck
    item=UserInventoryItem(user_id=1,item_code='rewind',quantity=1)
    db.add(item)
    await crud.create_swipe(db,1,2,SwipeAction.skip)
    await visibility.settings(db,2,visibility.Change(pause='24h'))
    assert not (await crud.rewind_last_swipe(db,1))[0]
    assert item.quantity==1


async def test_controls(deck, monkeypatch):
    db, clock = deck
    async with client_for(db, await db.get(User, 2), monkeypatch) as api:
        assert (await api.get('visibility')).status_code == 200
        from database import visibility
        monkeypatch.setattr(visibility, 'datetime', clock)
        async def change(**values):
            response = await api.post('visibility', json=values)
            assert response.status_code == 200, response.text
            return response.json()
        assert (await change(dating=False))['dating'] is False
        assert not await crud.get_next_profile(db, 1, prepared=[2])
        assert await crud.get_next_profile(db, 1, ModeEnum.career)
        for period, days in [('24h', 1), ('7d', 7)]:
            assert (await change(pause=period))['paused']
            clock.instant += timedelta(days=days, seconds=-1)
            assert not await crud.get_next_profile(db, 1, ModeEnum.career)
            clock.instant += timedelta(seconds=1)
            assert await crud.get_next_profile(db, 1, ModeEnum.career)
        await change(pause='indefinite')
        clock.instant += timedelta(days=400)
        assert (await api.get('visibility')).json()['paused']
        assert not (await change(pause='resume'))['dating']
        assert await crud.get_next_profile(db, 1, ModeEnum.career)
        assert (await api.post('visibility', json={'pause':'bad'})).status_code == 422


async def test_scout_and_team(deck):
    from uuid import UUID
    from sqlalchemy import select
    from database import visibility as vis, scouting, applications as apps
    from database.models import Profile, Match
    from scripts.test_application_domain import project
    db, _ = deck
    p = await project(db)
    me = await db.scalar(select(Profile).where(Profile.user_id == 1))
    me.project_role = 'Backend'
    await db.commit()
    await vis.settings(db, 1, vis.Change(projects=True))
    assert not (await scouting.search(db, 2, p.id))['people']
    await scouting.toggle(db, 1, True)
    row, = (await scouting.search(db, 2, p.id))['people']
    await vis.settings(db, 1, vis.Change(projects=False))
    assert not (await scouting.search(db, 2, p.id))['people']
    with pytest.raises(ValueError):
        await scouting.send(db, 2, p.id, row['key'], 'Backend', 'invite')
    aid = UUID((await apps.submit(db, 1, p.id))['id'])
    with pytest.raises(apps.ApplicationError):
        await apps.transition(db, 2, aid, 'invited')
    await vis.settings(db, 1, vis.Change(projects=True))
    await apps.transition(db, 2, aid, 'invited')
    await apps.transition(db, 1, aid, 'joined')
    await vis.settings(db, 1, vis.Change(pause='indefinite'))
    assert await apps.page_statuses(db, 1, [p.id]) == {p.id: 'joined'}
    assert await db.scalar(select(Match))


async def test_hr(deck):
    from uuid import uuid4
    from database import visibility as vis, vacancy_crud
    db, _ = deck
    async def visible():
        users, _ = await vacancy_crud.list_candidates_for_vacancy_feed(db, uuid4())
        return 2 in {u.id for u in users}
    await vis.settings(db, 2, vis.Change(career=False))
    assert await visible()
    await vis.settings(db, 2, vis.Change(employers=False))
    assert not await visible()
    await crud.update_user_privacy(db, 2, allow_employer_access=False)
    await vis.settings(db, 2, vis.Change(employers=True))
    assert not await visible()


async def test_browser(deck, monkeypatch):
    from scripts.test_deck_ui import deck as browser
    db, _ = deck
    async with client_for(db, await db.get(User, 2), monkeypatch) as api:
        async def route(path, query, request):
            if path == 'visibility':
                return (await api.request(request.method, path, content=request.post_data)).json()
        async with browser(route) as page:
            await page.click('[data-tab="profile"]')
            await page.click('#btnVisibility')
            await page.click('#visibilityModal [data-channel=career]')
            await page.click('#visibilityModal [data-pause="24h"]')
            await page.wait_for_selector('#visibilityModal [data-pause=resume]')
            await page.click('#visibilityClose')
            await page.click('#btnVisibility')
            await page.click('#visibilityModal [data-pause=resume]')
            await page.wait_for_selector('#visibilityModal [data-pause=resume]',state='detached')
            await page.wait_for_selector('#visibilityModal [data-channel=career][aria-pressed=false]')
            assert not (await api.get('visibility')).json()['paused']


async def test_bot(deck, monkeypatch):
    from copy import deepcopy
    from unittest.mock import AsyncMock
    from aiogram import Bot, Dispatcher
    from aiogram.types import Update
    from bot.handlers import settings
    db, _ = deck
    dp = Dispatcher()
    dp.include_router(deepcopy(settings.router))
    bot = Bot('123456:offline')
    monkeypatch.setattr(bot.session, 'make_request', AsyncMock(return_value=True))
    user = await db.get(User, 2)
    sender = dict(id=2, first_name='A', is_bot=False)
    async with client_for(db, user, monkeypatch) as api:
        for i, data in enumerate(['visibility:open', 'visibility:career:off', 'visibility:pause:7d']):
            update = Update.model_validate(dict(update_id=i, callback_query={
                'id': str(i), 'from': sender, 'chat_instance': 'x', 'data': data,
                'message': dict(message_id=3, date=1000, chat=dict(id=2, type='private'))}))
            await dp.feed_update(bot, update, user=user, db=db)
        state = (await api.get('visibility')).json()
        assert state['paused'] and not state['career']
