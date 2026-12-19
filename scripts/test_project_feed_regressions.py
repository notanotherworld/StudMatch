import uuid
from unittest.mock import AsyncMock
import pytest
from scripts.test_skip_cooldown import deck  # noqa: F401
from database import crud
from database.models import Project, User, SwipeAction, ModeEnum
from web.routers import webapp as api


async def setup(db, monkeypatch):
    monkeypatch.setattr(api, 'check_webapp_rate_limit', AsyncMock())
    u = await db.get(User, 1)
    await db.refresh(u, ['profile'])
    p = Project(user_id=2, title='Test', pitch='pitch', description='desc')
    db.add(p)
    await db.commit()
    return u, p


@pytest.mark.asyncio
async def test_skip_not_application(deck, monkeypatch):
    db, _ = deck
    u, p = await setup(db, monkeypatch)
    for action in (SwipeAction.skip, SwipeAction.like):
        await crud.create_swipe(db, 1, 2, action, ModeEnum.projects, to_project_id=p.id)
        card = (await api.webapp_projects_feed(student=u, db=db, catalog=True))['projects'][0]
        assert card['is_swiped'] == (action == SwipeAction.like)
        assert not await crud.get_projects_feed(db, 1)


@pytest.mark.asyncio
@pytest.mark.parametrize('decision', [SwipeAction.like, SwipeAction.skip])
async def test_only_pending(deck, monkeypatch, decision):
    db, _ = deck
    u, p = await setup(db, monkeypatch)
    await crud.create_swipe(db, 1, 2, SwipeAction.like, ModeEnum.projects, to_project_id=p.id)
    assert len(await crud.get_project_candidates(db, p.id)) == 1
    await crud.founder_swipe_candidate(db, 2, 1, p.id, decision)
    assert not await crud.get_project_candidates(db, p.id)


@pytest.mark.asyncio
async def test_two_candidates(deck, monkeypatch):
    db, _ = deck
    u, p = await setup(db, monkeypatch)
    db.add(User(id=3))
    for uid in (1, 3):
        await crud.create_swipe(db, uid, 2, SwipeAction.like, ModeEnum.projects, to_project_id=p.id)
    for uid in (1, 3):
        assert await crud.founder_swipe_candidate(db, 2, uid, p.id, SwipeAction.like)
    assert not await crud.get_project_candidates(db, p.id)


@pytest.mark.asyncio
async def test_pages(deck, monkeypatch):
    db, clock = deck
    u, p = await setup(db, monkeypatch)
    p.created_at = clock.instant
    from datetime import datetime, timezone
    (await db.get(User,2)).last_active_at = datetime.now(timezone.utc)
    for i in range(31):
        db.add(Project(user_id=2, title=str(i), pitch='pitch', description='desc'))
    await db.commit()
    async def page(**kwargs):
        return await api.webapp_projects_feed(student=u, db=db, catalog=True, **kwargs)
    first = await page()
    assert first['has_more']
    second = await page(cursor=first['next_cursor'])
    assert not second['has_more']
    assert len({x['id'] for x in first['projects'] + second['projects']}) == 32
    p.required_roles = ['Frontend']
    await db.commit()
    assert (await page(role='front'))['projects'][0]['id'] == str(p.id)


@pytest.mark.asyncio
async def test_failed_swipe_and_more():
    from scripts.test_deck_ui import deck as browser
    posts = []
    async def api_stub(path, query, request):
        if path == 'feed':
            return {'profiles': []}
        if path == 'projects/feed':
            second = 'cursor' in query
            return {'projects': [{'id': 'b' if second else 'a', 'title': 'Second' if second else 'First',
                    'stage':'idea', 'required_roles':[], 'founder':{'name':'Test'}}],
                    'has_more':not second, 'next_cursor': None if second else 'next'}
        if path == 'projects/swipe':
            posts.append(request.post_data_json)
            return {'code':503, 'detail':'offline'}
    async with browser(api_stub) as page:
        await page.locator('#projectsDeckBtn').click()
        button = page.locator('.project-card-swipe .project-like').last
        await button.click()
        async def submit_failure():
            await page.locator('#projectApplication [type=submit]').click()
            await page.locator('#projectApplication [role=alert]').wait_for()
            await page.locator('#applyCancel').click()
        await submit_failure()
        await page.wait_for_timeout(800)
        assert len(posts) == 1 and await button.is_visible()
        await page.locator('#btnProjectsSubnavFeed').click()
        await page.locator('#projectsFeedList').get_by_text('Second', exact=True).first.wait_for()
        assert await page.locator('#projectsFeedList').get_by_text('First', exact=True).count() == 1
        first = page.locator('.project-catalog-card').first
        await first.locator('[data-action=details]').click()
        assert await page.locator('#detailLikeBtn').is_visible()
        await page.locator('#detailLikeBtn').click()
        await submit_failure()
        await page.wait_for_timeout(500)
        assert len(posts) == 2
        assert await first.locator('[data-action=apply]').is_enabled()


@pytest.mark.asyncio
async def test_replay(deck, monkeypatch):
    from fastapi import BackgroundTasks
    from bot.utils import multi_bot
    db, _ = deck
    u, p = await setup(db, monkeypatch)
    send = AsyncMock()
    monkeypatch.setattr(multi_bot, 'send_message_to_user', send)
    monkeypatch.setattr(api, 'track_daily_quest_event', AsyncMock())
    tasks = BackgroundTasks()
    for action in ('like','like','skip'):
        req = api.ProjectSwipeRequest(project_id=str(p.id), action=action)
        await api.webapp_projects_swipe(req, student=u, db=db, background_tasks=tasks)
    assert len(tasks.tasks) == 1 and not send.await_count
    assert len(await crud.get_project_candidates(db, p.id)) == 1
