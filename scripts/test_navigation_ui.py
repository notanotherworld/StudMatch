import os
from pathlib import Path

import pytest
from scripts.test_deck_ui import deck


@pytest.mark.asyncio
async def test_navigation_ui():
    async def api(path, query, request):
        if path == 'account':
            return {'blocked': [], 'deactivated': False, 'deletion_pending': False}
        return None

    async with deck(api) as page:
        logo = Path(__file__).resolve().parents[1] / 'web/static/webapp/assets/studmatch_logo_full.svg'
        if logo.is_file():
            await page.route('**/studmatch_logo_full.svg*', lambda route: route.fulfill(path=logo))
            await page.eval_on_selector('.brand-header-full-logo', "e => e.src += '&test'")
        for tab in ('likes', 'matches', 'profile'):
            await page.click(f'[data-tab={tab}]')
            assert await page.locator('#bottomNavWrap [aria-current=page]').get_attribute('data-tab') == tab
            assert await page.is_visible('#screen-' + tab)
        await page.click('#profileOptions')
        row = page.locator('#phSettings .profile-menu-item:visible').last
        await row.wait_for()
        for width, height, theme in [(320, 568, 'dark'), (375, 700, 'light'), (430, 850, 'dark')]:
            await page.set_viewport_size({'width': width, 'height': height})
            await page.evaluate('''theme => {
                const root = document.documentElement;
                root.dataset.theme = theme;
                root.style.setProperty('--safe-top','24px');
                root.style.setProperty('--safe-bottom','34px');
            }''', theme)
            await page.wait_for_timeout(450)
            await row.evaluate('''el => {for(let e=el.parentElement; e; e=e.parentElement) e.scrollTop=e.scrollHeight}''')
            await page.wait_for_timeout(450)
            if os.getenv('NAV_SHOTS'):
                await page.screenshot(path=f'nav-{width}-{theme}.png')
            rect = await row.bounding_box()
            dock = await page.locator('#bottomNavWrap nav').bounding_box()
            assert rect['y'] + rect['height'] <= dock['y'] - 4, (rect, dock)
            assert dock['y'] + dock['height'] <= height - 34
            assert await page.locator('.app-header button:visible, .nav-tab-btn').evaluate_all('''buttons => buttons.every(b=>{
                const r=b.getBoundingClientRect();
                return r.left>=0 && r.right<=innerWidth && r.top>=24 && r.height>=44 && r.width>=44;
            })''')
            assert await page.locator('.mode-pill-btn span, .nav-tab-btn .nav-label').evaluate_all('''labels=>labels.every(e=>
                e.clientWidth>0 && e.scrollWidth<=e.clientWidth && e.offsetWidth<=e.parentElement.clientWidth)''')
        await page.get_by_role('button', name='Лента', exact=True).click()
        for mode in ('career', 'projects', 'dating'):
            await page.click(f'.mode-pill-btn[data-mode={mode}]')
            assert await page.locator('.mode-pill-btn[aria-pressed=true]').get_attribute('data-mode') == mode
