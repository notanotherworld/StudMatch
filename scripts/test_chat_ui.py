"""Personal chat, offline Chromium with controlled socket events."""
from uuid import UUID
import pytest
from test_deck_ui import deck


def msg(i, mine=False):
    return dict(id=str(UUID(int=i)), text=f'row {i}', sender_id=100001 if mine else 42,
                is_mine=mine, created_at_iso=f'2026-01-01T10:{i:02}:00Z')


async def start(page):
    await page.evaluate("""() => {
      window.framesSent = [];
      window.WebSocket = class {
        static OPEN = 1;
        constructor() { window.sock = this; this.readyState = 1; }
        send(s) { framesSent.push(JSON.parse(s)); }
        close() { this.readyState = 3; this.onclose({code:1006}); }
      };
      window.emit = data => sock.onmessage({data:JSON.stringify(data)});
      return openChat('a');
    }""")
    await page.evaluate('sock.onopen()')


@pytest.mark.asyncio
async def test_history():
    calls = []

    async def api(path, query, request):
        if path == 'matches/a/messages':
            calls.append(query)
            rows = [msg(1)] if 'before_id' in query else [msg(i) for i in range(2, 52)]
            if 'after_id' in query:
                rows = [msg(52, True)]
            return dict(partner=dict(id=42), messages=rows, has_more=not query)

    async with deck(api) as page:
        await start(page)
        await page.locator('#chatScreenModal.personal-chat #chatVoiceBtn').wait_for()
        assert await page.locator('#chatImageBtn').is_visible()
        assert await page.evaluate('Boolean(window.chatActions && window.chatMedia)')
        assert await page.locator('#chatMessagesInner .chat-day').count() == 1
        await page.wait_for_timeout(300)
        assert {'after_id': [msg(51)['id']]} in calls
        await page.wait_for_selector('.chat-msg-row.outgoing')
        sent = await page.evaluate('framesSent')
        ids = lambda kind: {i for f in sent if f['type'] == kind for i in f['message_ids']}
        assert msg(2)['id'] in ids('delivered') - ids('read')
        assert msg(51)['id'] in ids('read')
        await page.evaluate('chatMessagesContainer.scrollTop = 0')
        row = page.get_by_text('row 2', exact=True)
        y = (await row.bounding_box())['y']
        await page.click('#chatOlder')
        await page.get_by_text('row 1', exact=True).wait_for()
        assert abs((await row.bounding_box())['y'] - y) < 2
        assert {'before_id': [msg(2)['id']]} in calls
        await page.evaluate('m=>emit({type:"new_message",message:m})',msg(52,True))
        assert await page.locator('.chat-msg-row.outgoing').count()==1
        mark=page.locator('.outgoing .chat-read-status')
        await page.evaluate('id=>emit({type:"read",reader_id:100001,message_ids:[id]})',msg(52)['id'])
        assert await mark.text_content()=='✓'
        await page.evaluate('id=>emit({type:"read",reader_id:42,message_ids:[id]})',msg(52)['id'])
        assert await mark.get_attribute('title')=='Прочитано'
        await page.set_viewport_size({'width': 320,'height': 410})
        await page.locator('#chatScreenModal.chat-compact').wait_for()
        for control in ['chatInputText','chatImageBtn','chatVoiceBtn','chatSendBtn']:
            box = await page.locator('#'+control).bounding_box()
            assert box and box['x']>=0 and box['x']+box['width']<=321 and box['y']+box['height']<=411, (control,box)
