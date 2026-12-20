import os
import pytest
from scripts.test_shop_flow_ui import Store, deck


@pytest.mark.asyncio
@pytest.mark.parametrize('theme', ['dark','light'])
@pytest.mark.parametrize('width', [320,390,430])
async def test_market_readability(width, theme):
    store = Store()
    store.balance = 145

    async def api(path,q,req):
        if path == 'economy/wallet':
            return dict(status='success', active=[dict(title='Premium',end='2030-01-02T03:00:00Z')],
                        rows=[dict(id='abc',title='Задание',amount=10,balance=40,state=None,date='2026-01-02T03:00:00Z')])
        data = await store(path,q,req)
        if path == 'economy/overview':
            data['quests'] = [dict(key='a',title='Посмотрите 15 анкет',current_progress=15,
                                  target_progress=15,is_ready=True,is_claimed=False,reward_credits=17)]
            data['packages'][0]['title']='Студенческий'
            data['packages'][1]['title']='Выпускник'
            data['packages'][2]['title']='Первокурсник'
        if path == 'economy/shop/catalog':
            data['items'][0].update(title='Буст анкеты',description='На 24 часа',icon='⚡')
        return data

    async with deck(api) as page:
        await page.set_viewport_size(dict(width=width,height=640 if width==320 else 844))
        await page.evaluate('t=>document.documentElement.dataset.theme=t',theme)
        issues=[]
        for view,btn,target,minimum in [('catalog','#openShopBtn','.shop-item-desc',14),
                                        ('packs','#tabShopPacks','.btn-buy-credit-pack',16),
                                        ('quests','#tabShopQuests','.shop-quest-title',15),
                                        ('wallet','#walletOpen','#walletHistory summary',15)]:
            await page.click(btn)
            await page.wait_for_selector(target)
            await page.wait_for_timeout(350)
            if os.getenv('D8_SCREEN'):
                await page.screenshot(path=f'{view}-{theme}-{width}.png')
            for selector,size in [(target,minimum),('#shopBalanceDisplay',18)]:
                if not await page.locator(selector).first.evaluate('(e,n)=>parseFloat(getComputedStyle(e).fontSize)>=n',size):
                    issues.append(selector)
            if view == 'packs':
                assert await page.locator('.btn-buy-credit-pack:disabled').first.evaluate('e=>getComputedStyle(e).opacity==="1"')
            if not await page.locator('#shopModal .shop-modal-body').evaluate('e=>e.scrollWidth<=e.clientWidth+1'):
                issues.append(view)
        assert not issues, issues
        assert not store.posts
