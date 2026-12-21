import pytest
from test_deck_ui import deck
from test_academy_api import URL, client, sessions, register  # noqa: F401


@pytest.mark.asyncio
async def test_real_academy(client, sessions):
    mutations = []
    async def api(path, query, req):
        if path == 'academy':
            res = await client.request(req.method, URL, content=req.post_data_buffer,
                                       headers={'Content-Type':'application/json'})
            return dict(res.json(), code=res.status_code)
        if req.method == 'POST':
            mutations.append(path)

    async with deck(api, academy=True) as page:
        await page.get_by_text('Начать знакомство', exact=True).click()
        await page.locator('[data-goal="projects"]').click()
        await page.locator('.ai-primary').click()
        await page.get_by_text('Лайкнуть вправо →', exact=True).click()
        await page.get_by_text('Показать пример диалога', exact=True).click()
        await page.locator('.ai-demo').wait_for()
        await page.locator('.ai-primary').click()
        await page.get_by_text('Зарегистрироваться', exact=True).click()
        await page.locator('#signupDialog').wait_for()
        assert not any('swipe' in path or 'messages' in path for path in mutations)
        assert (await client.get(URL)).json()['earned'] == 0
        await register(sessions)
        await page.route('**/api/**', lambda route: route.fallback() if '/academy' in route.request.url else route.fulfill(json={'status':'ok','user':{'id':88,'is_complete':True,'mode':'dating'},'token':'offline','profiles':[],'stories':[],'items':[]}))
        await page.reload()
        await page.locator('#smCookieBannerNecessary').evaluate('el=>el.click()')
        for i in range(1,6):
            await page.locator(f'.tour-panel progress[value="{i}"]').wait_for()
            await page.locator('.tour-controls button[autofocus]').click()
        await page.locator('.tour-panel').wait_for(state='detached')
        result=(await client.get(URL)).json()
        assert result['step']=='done' and result['earned']==25 and result['balance']==32