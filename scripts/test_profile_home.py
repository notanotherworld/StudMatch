import pytest
from scripts.test_deck_ui import deck

@pytest.mark.asyncio
@pytest.mark.parametrize('width,theme', [(320,'dark'),(390,'light')])
async def test_profile_navigation(width,theme):
    user=dict(id=100001,name='Алина' if width==390 else 'Александра-Екатерина',age=21,year=3,major='Дизайн',mode='dating',credits_balance=145,is_complete=True,photos=['/static/webapp/icons/profile.svg'],goal='Ищу команду для творческих проектов.',is_verified=True)
    async def api(path,q,req):
        if path in ('profile','auth'):
            return dict(status='ok',user=user,token='offline')
    async with deck(api) as page:
        from pathlib import Path
        logo = Path(__file__).resolve().parents[1]/'web/static/webapp/assets/studmatch_logo_full.svg'
        await page.route('**/studmatch_logo_full.svg*',lambda route:route.fulfill(path=logo))
        await page.evaluate("document.querySelector('.brand-header-full-logo').src+='&reload=1'")
        await page.set_viewport_size(dict(width=width,height=568 if width==320 else 844))
        await page.evaluate('t=>document.documentElement.dataset.theme=t',theme)
        await page.click('[data-tab="profile"]')
        await page.wait_for_selector('#btnMyEditTop')
        assert await page.is_visible('#profileOptions')
        assert not await page.is_visible('#btnLogoutProfile')
        for name in ['home','settings']:
            if name=='settings':
                await page.click('#profileOptions')
                await page.wait_for_selector('#btnLogoutProfile')
            await page.wait_for_timeout(400)
            assert await page.eval_on_selector('#profileContainer','el=>el.scrollWidth<=el.clientWidth+1')
            import os
            if os.getenv('PROFILE_SCREEN'):
                await page.screenshot(path=f'{name}{width}.png')
        await page.click('#profileReturn')
        await page.click('[data-profile-section="career"]')
        await page.wait_for_selector('#profileEditModal.active')
        assert await page.is_visible('[data-edit-tab="career"].active')
