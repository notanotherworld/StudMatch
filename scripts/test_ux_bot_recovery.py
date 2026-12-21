from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

import pytest
from bot.handlers import browse as b, vacancies as v
from database import crud


def actions(call):
    return {button.callback_data for row in call.kwargs['reply_markup'].inline_keyboard for button in row}


@pytest.mark.asyncio
@pytest.mark.parametrize('screen,source,retry', [
    ('dating', (b, '_deck_candidate'), 'top:swipe_next'),
    ('projects', (b, 'get_projects_feed'), 'top:swipe_next'),
    ('likes', (crud, 'get_incoming_likes_count'), 'profile:incoming_likes'),
    ('matches', (crud, 'get_user_matches'), 'match:list'),
    ('vacancies', (v, 'get_vacancies_feed_for_student'), 'vswipe:next'),
])
async def test_read_recovery(screen, source, retry):
    bot = AsyncMock()
    event = NS(bot=bot, chat=NS(id=1), answer=bot.send_message)
    user = NS(mode=b.ModeEnum.projects if screen == 'projects' else b.ModeEnum.dating,
              id=1, is_premium=False)
    db = AsyncMock()
    empty = {'dating': (None, False), 'likes': 0, 'vacancies': {}}.get(screen, [])
    with patch.object(*source, new=AsyncMock(side_effect=[TimeoutError('SECRET'), empty])) as read:
        for failed in (True, False):
            if screen == 'likes':
                await b.show_incoming_likes_entry(event, user, db)
            elif screen == 'matches':
                await b.show_my_matches(event, user, db)
            elif screen == 'vacancies':
                await v._send_next_vacancy_card(bot, 1, user, db)
            else:
                await b.send_next_card(bot, 1, user, db)
            call = bot.send_message.await_args
            text = call.kwargs.get('text') or call.args[-1]
            assert 'SECRET' not in text
            assert {'settings:main_menu', retry} <= actions(call)
            assert ('не удалось' in text.lower()) == failed
            if not failed:
                expected = {'dating': 'settings:filters', 'likes': 'match:list',
                            'matches': 'top:swipe_next', 'projects': 'plist:menu',
                            'vacancies': 'vfilter:menu'}
                assert expected[screen] in actions(call)
                assert 'buy:premium_1m' not in actions(call)
        assert read.await_count == 2
        db.commit.assert_not_awaited()
        db.execute.assert_not_awaited()
