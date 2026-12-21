import uuid

import pytest
from test_chat_api import chat
from database.models import ChatMessage
from web.routers import webapp as api


@pytest.mark.asyncio
async def test_personal_actions(chat):
    sessions, client, mid, url = chat
    first = (await client.post(url, json={'text': 'original'})).json()['message']
    action = url + '/' + first['id']
    edited = await client.patch(action, json={'text': 'updated'})
    assert edited.status_code == 200, edited.text
    assert api.chat_manager.broadcast_to_match.await_args.args[1]['type'] == 'message_changed'
    reply = await client.post(url, json={'text': 'reply', 'reply_to_id': first['id']})
    assert reply.json()['message']['reply']['text'] == 'updated'
    for emoji in ('👍', '❤️', None):
        result = await client.put(action + '/reaction', json={'emoji': emoji})
        assert result.status_code == 200
        history = (await client.get(url)).json()['messages']
        item = next(m for m in history if m['id'] == first['id'])
        assert item['reactions'] == ({'101': emoji} if emoji else {})
        assert item['edited_at']
    assert (await client.delete(action)).status_code == 200
    history = await client.get(url)
    assert 'updated' not in history.text and 'original' not in history.text
    assert any(m.get('deleted_at') for m in history.json()['messages'])
    assert (await client.post(url, json={'text': 'x', 'reply_to_id': first['id']})).status_code == 404
    async with sessions() as db:
        assert 'updated' not in (await db.get(ChatMessage, uuid.UUID(first['id']))).text


@pytest.mark.asyncio
async def test_peer_and_foreign_message(chat):
    sessions, client, mid, url = chat
    key = uuid.uuid4()
    async with sessions() as db:
        db.add(ChatMessage(id=key, sender_id=102, match_id=mid, text='peer'))
        await db.commit()
    action = f'{url}/{key}'
    assert (await client.delete(action)).status_code == 403
    assert (await client.patch(action, json={'text': 'x'})).status_code == 403
    assert (await client.put(action + '/reaction', json={'emoji': '👍'})).status_code == 200
    assert (await client.post(url, json={'text': 'x', 'reply_to_id': str(uuid.uuid4())})).status_code == 404
