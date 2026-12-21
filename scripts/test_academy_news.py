import pytest
from test_deck_ui import deck
from test_academy_api import URL, client, sessions, register

@pytest.mark.asyncio
async def test_release(client,sessions):
    await register(sessions)
    async def api(path,query,req):
        if path.startswith('academy'):
            res=await client.request(req.method,'/api/webapp/'+path,content=req.post_data_buffer,headers={'Content-Type':'application/json'})
            return dict(res.json(),code=res.status_code)
    async with deck(api,academy='registered') as page:
        await page.set_viewport_size({'width':320,'height':568})
        await page.locator('.nav-tab-btn[data-tab="profile"].academy-unread').click()
        await page.locator('#academyNewsLink').click()
        await page.locator('#academyNews[open]').wait_for()
        assert await page.locator('#academyNews').evaluate('el=>el.scrollWidth<=el.clientWidth')
        await page.locator('#academyNewsRead').click()
        await page.locator('#academyNews[open]').wait_for(state='hidden')
        assert not (await client.post(URL+'/visit',json={'kind':'launch'})).json()['news']
        assert not await page.locator('#academyNewsLink').is_visible()
        assert not (await client.get(URL)).json()['started']
