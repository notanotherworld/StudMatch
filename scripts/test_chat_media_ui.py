import base64
import os
from pathlib import Path

import pytest


@pytest.mark.asyncio
async def test_record_and_retry():
    pw = pytest.importorskip('playwright.async_api')
    from web.services.chat_media import prepare
    async with pw.async_playwright() as driver:
        browser = await driver.chromium.launch(executable_path=os.getenv('CHROMIUM_EXECUTABLE'),
            args=['--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream'])
        page = await browser.new_page()
        html = '<input type=file id=chatImageInput><button id=chatVoiceBtn>Запись</button><button id=chatImageBtn>Фото</button>'
        await page.route('**/*', lambda route: route.fulfill(content_type='text/html', body=html))
        await page.goto('https://localhost/')
        page.set_default_timeout(4000)
        await page.evaluate('''() => {
          window.sent=[]; window.personalChat={room:{key:'test',url:'/messages'},uid:'1',
            api:async (url,{body})=>{
              const file=body.get('file'), bytes=new Uint8Array(await file.arrayBuffer());
              sent.push([body.get('client_message_id'),file.type,btoa(String.fromCharCode(...bytes))]);
              return sent.length===1 ? {status:'error'} : {status:'ok',message:{id:123}};
            },receive:m=>window.received=m.id};
        }''')
        await page.add_script_tag(path=str(Path(__file__).resolve().parents[1]/'web/static/webapp/chat-media.js'))
        await page.evaluate('chatMedia.switchRoom(personalChat.room)')
        await page.click('#chatVoiceBtn')
        await page.get_by_text('Остановить').wait_for()
        await page.wait_for_timeout(500)
        await page.get_by_text('Остановить').click()
        await page.get_by_text('Отправить').click()
        await page.get_by_text('Повторить').click()
        await page.wait_for_function('window.received===123')
        first, retry = await page.evaluate('sent')
        assert first == retry
        assert prepare(base64.b64decode(first[2]), first[1].split(';')[0])[0] == 'voice'
        await page.evaluate('''() => {
          const el=document.createElement('div'); el.innerHTML='<div class="chat-bubble-text"></div>';
          document.body.append(el);
          personalChat.api=async url => {
            if(url!=='/messages/media/456') throw Error(url);
            return {media_type:'image/png', data:document.createElement('canvas').toDataURL().split(',')[1]};
          };
          chatMedia.render({id:456,msg_type:'photo',media_type:'image/png'},el);
        }''')
        await page.get_by_text('Открыть фото').click()
        await page.wait_for_function("document.querySelector('img.cm-inline')?.naturalWidth > 0")
        await page.click('img.cm-inline')
        assert await page.locator('dialog img').is_visible()
        await page.evaluate('chatMedia.switchRoom(null)')
        assert not await page.locator('dialog').is_visible()
        assert not await page.locator('#chatVoiceBtn').is_visible()
        await browser.close()
