"""Offline Telegram updates through the first production router, with a disposable database."""
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from aiogram import Bot, Dispatcher
from aiogram.types import Update
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bot.handlers import start
from database.models import Base, Profile, User

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def chat(monkeypatch):
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with factory() as db:
        db.add_all([User(id=88, credits_balance=7, consent_given=True), Profile(user_id=88, is_complete=True)])
        await db.commit()
    dp = Dispatcher()
    dp.include_router(deepcopy(start.router))
    bot = Bot('123456:offline')
    send = AsyncMock(return_value=True)
    monkeypatch.setattr(bot.session, 'make_request', send)
    sender = dict(id=88, first_name='A', is_bot=False)

    async def feed(data):
        send.reset_mock()
        msg = dict(message_id=3, date=1000, chat=dict(id=88, type='private'))
        if data.startswith('/'):
            event = {'message': {**msg, 'from': sender, 'text': data}}
        else:
            event = {'callback_query': {'id': '1', 'from': sender, 'chat_instance': 'x',
                                        'data': data, 'message': msg}}
        async with factory() as db:
            user = await db.get(User, 88)
            await db.refresh(user, ['profile'])
            await dp.feed_update(bot, Update.model_validate(dict(update_id=1, **event)), user=user, db=db)
        methods = [call.args[1] for call in send.await_args_list]
        if not data.startswith('/'):
            assert sum(m.__api_method__ == 'answerCallbackQuery' for m in methods) == 1
        return methods

    try:
        yield feed, factory
    finally:
        await bot.session.close()
        await engine.dispose()


def keys(method):
    return keys_from_markup(method.reply_markup)


def keys_from_markup(markup):
    return [btn.callback_data for row in markup.inline_keyboard for btn in row]


async def test_entry(chat):
    feed, _ = chat
    for command in ['/guide', '/start guide']:
        assert 'Академия' in (await feed(command))[-1].text
    for command in ['/menu', '/start']:
        card = (await feed(command))[-1]
        assert 'acad:home' in keys(card)
        assert 'Академия' in (await feed('acad:home'))[-1].text


async def test_lessons(chat):
    from services import academy_core as core
    feed, factory = chat
    card = (await feed('/guide'))[-1]

    async def click(code):
        nonlocal card
        assert 'acad:' + code in keys(card), keys(card)
        card = (await feed('acad:' + code))[-1]
        assert all(len(key.encode()) <= 64 for key in keys(card))

    await click('tour')
    await click('welcome:next')
    await click('goals:skip')
    await click('goals:resume')
    await click('goals:projects')
    assert '+5' in card.text
    for step in ['swipe:swipe', 'match:next', 'signup:signup', 'tour_modes:next', 'tour_card:next',
                 'tour_actions:next', 'tour_filters:next', 'tour_nav:next']:
        await click(step)
    await click('back')
    for topic, (_, first, second) in core.SCENARIOS.items():
        await click('topic:' + topic)
        wrong = next(k for k in keys(card) if ':0:' in k and not k.endswith(':' + first))
        assert 'ещё' in (await feed(wrong))[0].text
        await click(f'{topic}:0:{first}')
        assert 'устарел' in (await feed(f'acad:{topic}:0:{first}'))[0].text
        await click(f'{topic}:1:{second}')
        await click('back')
    assert '10/10' in card.text and 'Premium' in card.text
    async with factory() as db:
        user = await db.get(User, 88)
        until = user.premium_until
        assert user.credits_balance == 57 and until
    await click('hints')
    await click('hint:privacy')
    await click('back')
    await click('tour')
    await click('review:welcome')
    await click('review:goals')
    for bad in ['acad:privacy:1:block', 'acad:signup:signup', 'acad:__', 'acad:career:9:x']:
        assert 'устарел' in (await feed(bad))[0].text
    async with factory() as db:
        user = await db.get(User, 88)
        assert user.credits_balance == 57 and user.premium_until == until
        status = await core.guide_status(user, db)
        assert status['seen'] == ['privacy'] and status['earned'] == 50


async def test_consent_and_registration(chat):
    from sqlalchemy import select
    from bot.handlers.profile import _show_new_profile_menu
    from database.models import AcademyEvent

    feed, factory = chat
    async with factory() as db:
        user = await db.get(User, 88)
        user.consent_given = False
        profile = await db.scalar(select(Profile))
        profile.is_complete = False
        await db.commit()
    await feed('/start')
    await feed('/guide')
    await feed('acad:home')
    async with factory() as db:
        assert not await db.scalar(select(AcademyEvent))
        user = await db.get(User, 88)
        user.consent_given = True
        await db.commit()
    await feed('/start')
    async with factory() as db:
        kinds = select(AcademyEvent.kind).where(AcademyEvent.channel == 'bot')
        assert {'launch', 'signup_start'} <= set(await db.scalars(kinds))
        profile = await db.scalar(select(Profile))
        profile.is_complete = True
        await db.commit()
        await _show_new_profile_menu(AsyncMock(), await db.get(User, 88), db, 'OK')
        assert 'signup_complete' in set(await db.scalars(kinds))


async def test_context(chat):
    from uuid import uuid4
    from sqlalchemy import select
    from bot.keyboards import swipe
    from bot.handlers.academy import HINTS
    from services import academy_core as core

    feed, factory = chat
    assert set(HINTS) == core.HINTS
    cards = [swipe.swipe_card_keyboard(2), swipe.incoming_like_keyboard(2), swipe.match_keyboard(),
             swipe.career_swipe_card_keyboard(2), swipe.privacy_settings_keyboard(),
             swipe.search_filters_keyboard(age='-', university='-', years='-', major='-'),
             swipe.project_swipe_card_keyboard(uuid4()), swipe.vacancy_swipe_keyboard(uuid4())]
    for card in cards:
        code, = [btn.callback_data for row in card.inline_keyboard for btn in row
                 if (btn.callback_data or '').startswith('acad:tip:')]
        alert, = await feed(code)
        assert alert.show_alert and 0 < len(alert.text) <= 200
    async with factory() as db:
        user = await db.get(User, 88)
        data = await core.guide_status(user, db)
        assert len(data['seen']) == len(cards) and data['earned'] == 0
        assert not data['completed'] and not data['positions']
        profile = await db.scalar(select(Profile))
        user.profile = profile
        assert 'acad:home' in keys_from_markup(swipe.my_profile_keyboard(user))
