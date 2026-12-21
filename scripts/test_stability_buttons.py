"""Telegram callback regressions: real routers, SQLite, no Telegram transport."""
import pytest
import pytest_asyncio
from aiogram import Bot, Dispatcher
from aiogram.types import Update
from aiogram.methods import AnswerCallbackQuery
from bot.handlers import applications, browse, shop, rating
from database import project_notices
from database.models import User, ShopItem
from scripts.test_skip_cooldown import deck

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def tap(deck, monkeypatch):
    db, _ = deck
    user = await db.get(User, 1)
    bot = Bot('123456:offline_fixture')
    dp = Dispatcher()
    calls = []

    async def send(self, method, **kwargs):
        calls.append(method)
        return True

    monkeypatch.setattr(Bot, '__call__', send)
    routers = [applications.router, browse.router, shop.router, rating.router, browse.obsolete_router]
    for router in routers:
        dp.include_router(router)

    async def click(data):
        calls.clear()
        message = dict(message_id=7, date=1700000000, chat=dict(id=1, type='private'), text='test')
        person = dict(id=1, is_bot=False, first_name='Test')
        if data.startswith('/'):
            event = {'message': {**message, 'from': person, 'text': data}}
        else:
            event = {'callback_query': {'id': '1', 'from': person, 'chat_instance': 'x',
                                        'data': data, 'message': message}}
        await dp.feed_update(bot, Update.model_validate(dict(update_id=1, **event)), db=db, user=user)
        if not data.startswith('/'):
            assert sum(isinstance(c, AnswerCallbackQuery) for c in calls) == 1, data
        return [btn.callback_data for c in calls if getattr(c, 'reply_markup', None)
                for row in c.reply_markup.inline_keyboard for btn in row]

    click.state = dp.fsm.get_context(bot=bot, chat_id=1, user_id=1)
    try:
        yield click
    finally:
        await bot.session.close()
        for router in routers:
            dp.sub_routers.remove(router)
            router._parent_router = None


async def test_alerts_and_draft(deck, tap):
    db, _ = deck
    await tap.state.set_data({'draft': 'abcdef123456'})
    menu = await tap('/projectalerts')
    assert await tap('pa:home') == menu
    assert await tap('palert:home') == menu
    await tap(next(k for k in menu if k.endswith(':mode:daily')))
    await tap('pa:quiet:22:8')
    await tap('pa:weekly:1')
    await tap('pa:weekly:invalid')
    opts = await project_notices.settings(db, 1)
    assert (opts['mode'], opts['start'], opts['end'], opts['weekly']) == ('daily', 22, 8, True)
    assert await tap.state.get_data() == {'draft': 'abcdef123456'}
    await tap('pa:abcdef123456:cancel')
    assert not await tap.state.get_data()


@pytest.mark.parametrize('data', ['top:noop', 'noop', 'obsolete:button', 'pa:quiet:23:9'])
async def test_ack(tap, data):
    await tap(data)


@pytest.mark.parametrize('action,kind,code', [('swipe:rewind', 'rewind', 'rewind'),
                                            ('swipe:superlike:2', 'superlike', 'superlike_1')])
async def test_quick_purchase(deck, tap, action, kind, code):
    db, _ = deck
    user = await db.get(User, 1)
    user.credits_balance = 100
    user.superlike_balance = 0
    item = ShopItem(code=code, title='Pack', price_credits=37, bonus_type=kind, bonus_value=1)
    db.add(item)
    await db.commit()
    menu = await tap(action)
    assert f'shop:item:{code}' in menu
    quote = f'shop:buy:{code}:37'
    assert quote in await tap(menu[0])
    assert quote in await tap(f'shop:buy:{code}')
    item.price_credits = 41
    await db.commit()
    fresh = f'shop:buy:{code}:41'
    assert fresh in await tap(quote)
    await db.refresh(user)
    assert user.credits_balance == 100
    await tap(fresh)
    await tap(fresh)
    await db.refresh(user)
    assert user.credits_balance == 59
    item.is_active = False
    await db.commit()
    assert fresh not in await tap(f'shop:buy:{code}')
