"""Offline native project application tests. No settings, network or real database."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot.handlers import applications as app


class Applications(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.pid, self.aid = uuid4(), uuid4()
        self.row = dict(id=str(self.aid), project_id=str(self.pid), owner_id=7, candidate_id=9,
                        title='<Test>', role='QA', message='Hi', status='pending', changed=True,
                        share_career=False, share_portfolio=False, created_at='2026-01-01')
        self.profile = NS(name='Alice', career_goal='secret', career_portfolio_url='private')
        self.api = NS(submit=AsyncMock(return_value=self.row), transition=AsyncMock(),
                      list_for_project=AsyncMock(return_value=[self.row]), list_mine=AsyncMock(return_value=[self.row]),
                      find_application=AsyncMock(return_value=None), ApplicationError=ValueError)
        self.notify = AsyncMock()
        modules = patch.dict(sys.modules, {'database': NS(applications=self.api),
            'database.crud': NS(get_user=AsyncMock(return_value=NS(profile=self.profile)),
                                get_project=AsyncMock(return_value=NS(required_roles=['QA'], title='Test', user_id=7))),
            'bot.utils.multi_bot': NS(send_message_to_user=self.notify)})
        modules.start()
        self.addCleanup(modules.stop)
        self.cb = NS(message=NS(answer=AsyncMock(), edit_text=AsyncMock()), answer=AsyncMock(), bot=object())
        self.db = object()

    async def test_consent(self):
        for career in (False, True):
            for portfolio in (False, True):
                self.row.update(share_career=career, share_portfolio=portfolio)
                text = await app.card(self.db, self.row, True)
                self.assertEqual('secret' in text, career)
                self.assertEqual('private' in text, portfolio)
                self.assertIn('Alice', text)
                self.assertIn('&lt;Test&gt;', text)


if __name__ == '__main__':
    unittest.main()
