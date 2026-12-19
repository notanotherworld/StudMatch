"""Exercise the private team router offline, replacing only Telegram and the service."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage, StorageKey
from aiogram.types import Message

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bot.handlers import applications as app


class Teams(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.pid = uuid4()
        self.uid = 9223372036854775807
        self.member = dict(id=self.uid, name='<Ира>', role='QA', cofounder=False)
        self.team = dict(project_id=str(self.pid), owner_id=7, title='<Test>', lifecycle='open',
                         members=[self.member], history=[dict(action='joined', name='Пётр', role='QA', at='2026-01-01')],
                         openings={'QA': 2}, remaining={'QA': 1}, chat='https://t.me/test', portfolio=False)
        self.api = NS(list_teams=AsyncMock(return_value=[self.team]), get_team=AsyncMock(return_value=self.team),
                      change=AsyncMock())
        modules = patch.dict(sys.modules, {'database': NS(teams=self.api)})
        modules.start()
        self.addCleanup(modules.stop)
        self.user = NS(id=7)
        self.state = FSMContext(MemoryStorage(), StorageKey(1, 7, 7))
        self.reply = AsyncMock()
        self.msg = Message(message_id=1, date=1, chat=dict(id=7, type='private'), text='/teams')
        answer = patch.object(Message, 'answer', self.reply)
        answer.start()
        self.addCleanup(answer.stop)

    async def send(self, data=None):
        event = NS(data=data, message=self.msg, answer=AsyncMock()) if data else self.msg
        await app.router.propagate_event('callback_query' if data else 'message', event, db=None,
                                         user=self.user, state=self.state, raw_state=await self.state.get_state(), bot=None)
        return event

    def button(self, label):
        rows = self.reply.call_args.kwargs['reply_markup'].inline_keyboard
        buttons = [b for row in rows for b in row if b.callback_data]
        self.assertTrue(all(len(b.callback_data.encode()) <= 64 for b in buttons))
        return next((b.callback_data for b in buttons if label in b.text), None)

    async def panel(self):
        await self.send()
        self.api.list_teams.assert_awaited_with(None, self.user.id)
        await self.send(self.button('Test'))
        self.api.get_team.assert_awaited_with(None, self.user.id, self.pid)
        for text in ('&lt;Ира&gt;', 'QA', 'Пётр', 'https://t.me/test'):
            self.assertIn(text, self.reply.call_args.args[0])

    async def click(self, label):
        data = self.button(label)
        self.assertIsNotNone(data, label)
        return await self.send(data)

    async def test_owner(self):
        await self.panel()
        await self.click('Ира')
        await self.click('Назначить')
        self.api.change.assert_awaited_once_with(None, 7, self.pid, 'promote', target=self.uid)
        self.member['cofounder'] = True
        await self.click('Ира')
        await self.click('Снять')
        self.api.change.assert_awaited_with(None, 7, self.pid, 'demote', target=self.uid)
        await self.click('Ира')
        await self.click('Исключить')
        self.assertEqual(self.api.change.await_count, 2)
        await self.click('Подтвердить')
        self.api.change.assert_awaited_with(None, 7, self.pid, 'remove', target=self.uid)
        await self.click('Завершить')
        self.assertEqual(self.api.change.await_count, 3)
        await self.click('Подтвердить')
        self.api.change.assert_awaited_with(None, 7, self.pid, 'complete')

    async def test_member(self):
        self.user.id = self.uid
        self.member['cofounder'] = True
        await self.panel()
        self.assertIsNone(self.button('Ира'))
        self.assertIsNone(self.button('Завершить'))
        await self.send(f'tm:complete:{self.pid.hex}')
        self.api.change.assert_not_called()
        await self.click('Выйти')
        await self.click('Подтвердить')
        self.api.change.assert_awaited_with(None, self.uid, self.pid, 'leave')
        self.team['lifecycle'] = 'completed'
        await self.panel()
        await self.click('Добавить в портфолио')
        self.api.change.assert_awaited_with(None, self.uid, self.pid, 'portfolio', enabled=True)
        self.team['portfolio'] = True
        await self.panel()
        await self.click('Убрать из портфолио')
        self.api.change.assert_awaited_with(None, self.uid, self.pid, 'portfolio', enabled=False)

    async def test_edit(self):
        await self.panel()
        for label, action, text, kwargs in [
            ('Роль', 'role', 'Dev', dict(role='Dev', target=self.uid)),
            ('Изменить чат', 'chat', 'https://t.me/new', dict(chat='https://t.me/new')),
            ('Места', 'openings', 'QA: 3\nDev: 1', dict(openings={'QA': 3, 'Dev': 1})),
        ]:
            if action == 'role':
                await self.click('Ира')
            await self.click(label)
            if action == 'openings':
                self.msg = self.msg.model_copy(update={'text': 'QA: -1'})
                await self.send()
                self.assertEqual(self.api.change.await_count, 2)
            self.msg = self.msg.model_copy(update={'text': text})
            await self.send()
            self.api.change.assert_awaited_with(None, 7, self.pid, action, **kwargs)
            self.assertIsNone(await self.state.get_state())

    async def test_private(self):
        await self.panel()
        self.msg = self.msg.model_copy(update={'chat': NS(type='group')})
        self.reply.reset_mock()
        await self.send()
        await self.send(f'tm:view:{self.pid.hex}')
        self.reply.assert_not_called()


if __name__ == '__main__':
    unittest.main()
