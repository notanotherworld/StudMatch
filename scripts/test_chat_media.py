import base64
import io
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image
from test_chat_api import chat, api


@pytest.mark.asyncio
async def test_private_attachment(chat, tmp_path, monkeypatch):
    from web.services import chat_media
    root = tmp_path / 'private'
    root.mkdir()

    async def store(key, data, mime):
        assert key.startswith(f'chat-media/{mid}/')
        (root / key.split('/')[-1]).write_bytes(data)

    async def retrieve(key):
        return (root / key.split('/')[-1]).read_bytes()

    monkeypatch.setattr(chat_media, 'store', store)
    monkeypatch.setattr(chat_media, 'retrieve', retrieve)
    sessions, client, mid, url = chat
    endpoint = url + '/media'
    app = client._transport.app
    if not any(route.path == chat_media.PATH for route in app.routes):
        chat_media.install(app.router)
    data = {'client_message_id': str(uuid.uuid4())}

    async def upload(content, mime='image/png'):
        return await client.post(endpoint, data=data, files={'file': ('../file', content, mime)})

    assert (await upload(b'<svg/>')).status_code == 415
    buf = io.BytesIO()
    Image.new('RGB', (12, 12)).save(buf, format='PNG')
    first = await upload(buf.getvalue())
    assert first.status_code == 200, first.text
    msg = first.json()['message']
    assert msg['msg_type'] == 'photo' and 'media_key' not in msg
    assert (await upload(buf.getvalue())).json()['message'] == msg
    assert (await upload(buf.getvalue() + b'x')).status_code == 409
    assert len(list(root.iterdir())) == 1
    api.chat_manager.broadcast_to_match.assert_awaited_once_with(str(mid), {'type':'new_message','message':msg})
    history = (await client.get(url)).json()['messages'][0]
    assert history['id'] == msg['id'] and 'media_key' not in history
    path = endpoint + '/' + msg['id']
    result = await client.get(path)
    assert 'no-store' in result.headers['cache-control']
    assert Image.open(io.BytesIO(base64.b64decode(result.json()['data']))).size == (12, 12)
    app = client._transport.app
    for uid, code in [(102, 200), (103, 403)]:
        app.dependency_overrides[api.get_current_student] = lambda: SimpleNamespace(id=uid)
        assert (await client.get(path)).status_code == code
    assert (await upload(buf.getvalue())).status_code == 403
    app.dependency_overrides[api.get_current_student] = lambda: SimpleNamespace(id=101)
    monkeypatch.setattr(api, 'contact_allowed', AsyncMock(return_value=False))
    assert (await client.get(path)).status_code == 403
    assert (await upload(buf.getvalue())).status_code == 403
    assert history['media_type'] == msg['media_type'] == result.json()['media_type'] == 'image/jpeg'
