from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from database import crud
from database.models import AccountBlock, ModeEnum, Profile, Swipe, SwipeAction, User, UserInventoryItem
from scripts.test_skip_cooldown import deck
from scripts.test_application_domain import project
from web.routers import webapp as api

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize('case', ['closed', 'inactive', 'full', 'reserved', 'blocked', 'project',
                                  'hidden', 'deactivated', 'other_mode', 'profile'])
async def test_rewind(deck, monkeypatch, case):
    db, clock = deck
    actor = await db.get(User, 1)
    p = await project(db) if case in ('closed', 'inactive', 'full', 'reserved', 'blocked', 'project') else None
    actor.mode = ModeEnum.projects if p else ModeEnum.dating
    item = UserInventoryItem(user_id=1, item_code='rewind', quantity=2)
    db.add(item)
    await db.commit()
    await crud.create_swipe(db, 1, 2, SwipeAction.skip,
                            mode=ModeEnum.career if case == 'other_mode' else actor.mode,
                            to_project_id=p.id if p else None)
    if case == 'closed':
        p.details = dict(p.details, recruitment='closed')
    if case == 'inactive':
        p.is_active = False
    if case == 'full':
        p.details = dict(p.details, _full=True)
    if case == 'reserved':
        from database.models import ProjectApplication
        db.add(ProjectApplication(project_id=p.id, candidate_id=3, role='Backend', status='invited',
                                  created_at=clock.instant, updated_at=clock.instant))
    if case == 'blocked':
        db.add(AccountBlock(owner_id=2, target_id=1))
    if case == 'hidden':
        (await db.scalar(select(Profile).where(Profile.user_id == 2))).is_visible = False
    if case == 'deactivated':
        (await db.get(User, 2)).deactivated = True
    await db.commit()
    monkeypatch.setattr(api, 'check_economy_rate_limit_async', AsyncMock(return_value=True))
    if case == 'other_mode':
        assert not (await crud.rewind_last_swipe(db, 1))[0]
    else:
        result = await api.webapp_economy_rewind(actor, db)
        if case in ('project', 'profile'):
            assert result['ok'] and result['rewind_count'] == 1
            card = result['reverted_profile']
            assert card['user_id'] == 2
            if p:
                assert card['id'] == str(p.id)
            assert await db.scalar(select(Swipe.id)) is None
            return
        assert not result['ok'] and not result.get('reverted_profile')
    assert await db.scalar(select(Swipe.id)) is not None
    assert await db.scalar(select(UserInventoryItem.quantity)) == 2


async def test_bot_exact_card_and_error(deck, monkeypatch):
    from aiogram import Bot, Dispatcher
    from aiogram.types import Update
    from bot.handlers import browse

    db, clock = deck
    actor = await db.get(User, 1)
    actor.mode = ModeEnum.dating
    db.add(UserInventoryItem(user_id=1, item_code='rewind', quantity=2))
    await db.commit()
    await crud.create_swipe(db, 1, 2, SwipeAction.skip)
    picker = AsyncMock(return_value=(None, False))
    monkeypatch.setattr(browse, '_deck_candidate', picker)
    bot = Bot('123456:offline')
    bot.session = AsyncMock()
    dp = Dispatcher()
    dp.callback_query.handlers.extend(browse.router.callback_query.handlers)
    update = Update.model_validate({'update_id': 1, 'callback_query': {
        'id': '1', 'chat_instance': '1', 'data': 'swipe:rewind',
        'from': {'id': 1, 'is_bot': False, 'first_name': 'Test'},
        'message': {'message_id': 1, 'date': 1, 'chat': {'id': 1, 'type': 'private'}}}})
    await dp.feed_update(bot, update, user=actor, db=db)
    picker.assert_not_awaited()
    assert 'swipe:like:2' in str(bot.session.await_args_list)
    bot.session.reset_mock()
    await dp.feed_update(bot, update, user=actor, db=db)
    assert 'Нет предыдущих' in str(bot.session.await_args_list)
    assert 'shop:buy' not in str(bot.session.await_args_list)


async def test_ui_no_local_fallback():
    from scripts.test_deck_ui import TOP, deck as browser, profile, skip
    replies = [None, profile(7)]

    async def route(path, query, request):
        if path == 'feed':
            return {'profiles': [profile(1), profile(2)]}
        if path == 'swipe':
            return {'status': 'ok'}
        if path == 'economy/rewind':
            return {'ok': True, 'reverted_profile': replies.pop(0)}

    async with browser(route) as page:
        await skip(page, 1)
        await page.locator(f'{TOP}[data-user-id="2"]').wait_for()
        for uid in (2, 7):
            await page.locator(f'{TOP} [data-action="rewind"]').click()
            async with page.expect_response('**/economy/rewind') as response:
                await page.get_by_text('Откатить анкету', exact=True).click()
            await (await response.value).finished()
            await page.wait_for_timeout(200)
            assert await page.locator(TOP).get_attribute('data-user-id') == str(uid)
