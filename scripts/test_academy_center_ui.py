import pytest
from test_deck_ui import deck
from test_academy_api import URL, client, sessions, register

@pytest.mark.asyncio
async def test_profile_center(client,sessions):
    await register(sessions)
    actions=[]
    async def api(path,query,req):
        if path.startswith('academy'):
            res=await client.request(req.method,'/api/webapp/'+path,content=req.post_data_buffer,headers={'Content-Type':'application/json'})
            return dict(res.json(),code=res.status_code)
        if req.method=='POST': actions.append(path)
    async with deck(api,academy='registered') as page:
        await page.locator('[data-tab="profile"]').first.click()
        await page.locator('#academyCard').click()
        dlg=page.locator('#guideCenter')
        await dlg.get_by_text('Первые шаги',exact=True).wait_for()
        assert await dlg.locator('[data-lesson]').count()==10
        for topic,answers in [('dating',['like','consent']),('projects',['role','apply']),('career',['vacancies','permission']),('store',['price','confirm']),('activity',['quests','streak']),('privacy',['visibility','block'])]:
            await dlg.locator(f'[data-topic="{topic}"]').first.click()
            if topic=='projects':
                await dlg.locator('[data-answer]:not([data-answer="role"])').click()
                await dlg.locator('[role=status]:not(:empty)').wait_for()
            for choice in answers:
                await dlg.locator(f'[data-answer="{choice}"]').click()
            await dlg.get_by_text('К урокам',exact=True).click()
        assert (await client.get(URL)).json()['earned']==25
        await dlg.get_by_text('Справочник',exact=True).click()
        await dlg.locator('input').fill('голос')
        await dlg.locator('details:visible').first.click()
        await page.keyboard.press('Escape')
        await page.locator('[data-tab="matches"]').first.click()
        await page.locator('#academyHint button').click()
        await page.locator('#academyHint').wait_for(state='detached')
        assert 'matches' in (await client.get(URL+'/guide')).json()['seen']
        assert not any('swipe' in path or 'payment' in path for path in actions)
