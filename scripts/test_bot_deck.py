"""Offline deck checks: no Telegram requests or database connections."""
import sys
import os
os.environ.setdefault('BOT_TOKEN', '123456:TEST_FEED')
os.environ.setdefault('DATABASE_URL', 'sqlite+aiosqlite:///:memory:')
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot.handlers import browse
from database.models import ModeEnum, SwipeAction


def buttons(call):
    return [button.callback_data for row in call.kwargs['reply_markup'].inline_keyboard
            for button in row]


class Deck(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = AsyncMock()
        self.db = AsyncMock()
        self.user = NS(id=101, mode=ModeEnum.dating, superlike_balance=2,
                       profile=NS(is_complete=True, career_is_complete=True))
        self.next = self.enterContext(patch.object(browse, 'get_next_profile', return_value=None))

    async def test_empty(self):
        await browse.send_next_card(self.bot, 101, self.user, self.db)
        self.next.assert_awaited_once()
        self.assertFalse(self.next.await_args.kwargs.get('skipped_only'))
        self.assertTrue({'settings:filters', 'settings:ref_link', 'preview:projects:0',
                         'deck:review'} <= set(buttons(self.bot.send_message.await_args)))

    async def test_review_once(self):
        cb = AsyncMock()
        cb.message.chat.id = 101
        with patch.object(browse, 'send_next_card', AsyncMock()):
            await browse.review_skipped(cb, self.user, self.db)
        self.next.side_effect = [NS(user_id=99), None, None]
        await browse._deck_candidate(self.db, self.user, [])
        await browse.send_next_card(self.bot, 101, self.user, self.db)
        assert self.next.await_args.kwargs['exclude_ids'] == {99}
        assert self.next.await_args.kwargs['skipped_only']
        assert 'top:swipe_next' in buttons(self.bot.send_message.await_args)
        await browse.send_next_card(self.bot, 101, self.user, self.db)
        assert not self.next.await_args.kwargs.get('skipped_only')

    async def test_projects(self):
        self.user.mode = ModeEnum.projects
        with patch.object(browse, 'get_projects_feed', return_value=[]):
            await browse.send_next_card(self.bot, 101, self.user, self.db)
        self.next.assert_not_awaited()
        self.assertIn('projects:create', buttons(self.bot.send_message.await_args))


if __name__ == '__main__':
    unittest.main()
