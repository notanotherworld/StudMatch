import os
from pathlib import Path

import pytest


@pytest.mark.asyncio
async def test_chat_actions_browser():
    pw = pytest.importorskip('playwright.async_api')
    async with pw.async_playwright() as driver:
        browser = await driver.chromium.launch(executable_path=os.getenv('CHROMIUM_EXECUTABLE'))
        page = await browser.new_page()
        await page.route('**/*', lambda route: route.fulfill(content_type='text/html', body='<div id="row"><div class="chat-bubble"><div class="chat-bubble-text">Привет</div><div class="chat-bubble-footer"></div></div></div><div id="chatInputBar"><textarea id="chatInputText"></textarea></div>'))
        await page.goto('https://test/')
        await page.add_script_tag(path=str(Path(__file__).parents[1] / 'web/static/webapp/chat-actions.js'))
        await page.evaluate("""() => {
          window.personalChat = {uid:'1',room:{key:'1:a',url:'/a/messages'}};
          chatActions.switchRoom(personalChat.room);
          chatActions.render({id:'m',text:'Привет',is_mine:true},row);
        }""")
        await page.get_by_role('button', name='Действия').click(timeout=1500)
        await page.get_by_text('Ответить').click()
        assert await page.evaluate('chatActions.payload()') == {'reply_to_id': 'm'}
        await page.fill('textarea', 'черновик')
        await page.evaluate('chatActions.switchRoom(null); chatInputText.value=""; chatActions.switchRoom({key:"1:b"})')
        assert await page.input_value('textarea') == ''
        await page.evaluate('chatActions.switchRoom(personalChat.room)')
        assert await page.input_value('textarea') == 'черновик'
        await page.evaluate('chatActions.sent()')
        assert await page.evaluate('chatActions.payload()') == {}
        await page.evaluate("""() => {
          chatActions.render({id:'m',text:'Привет',is_mine:true},row);
          window.personalChat.api = async (url, opts) => {
            window.requested = [url, opts.method, opts.body];
            return {status:'ok', type:'message_changed', message_id:'m',
                    fields:opts.method==='DELETE' ? {deleted_at:'now',text:'Сообщение удалено'} : JSON.parse(opts.body)};
          };
        }""")
        page.set_default_timeout(2500)
        actions = page.get_by_role('button', name='Действия')
        await actions.click()
        await page.get_by_text('Изменить').click()
        await page.get_by_label('Текст сообщения').fill('Новый текст')
        await page.get_by_text('Сохранить').click()
        assert await page.inner_text('.chat-bubble-text') == 'Новый текст'
        assert await page.evaluate('requested.slice(0,2)') == ['/a/messages/m', 'PATCH']
        await actions.click()
        await page.get_by_text('Удалить', exact=True).click()
        await page.get_by_text('Отмена').click()
        assert await page.inner_text('.chat-bubble-text') == 'Новый текст'
        await actions.click()
        await page.get_by_text('Удалить', exact=True).click()
        await page.get_by_text('Удалить у обоих').click()
        assert await page.inner_text('.chat-bubble-text') == 'Сообщение удалено'
        assert await actions.count() == 0
        await browser.close()
