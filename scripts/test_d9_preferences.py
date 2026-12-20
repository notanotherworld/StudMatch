import os
from pathlib import Path
import pytest
from scripts.test_deck_ui import deck, TOP, profile


@pytest.mark.asyncio
@pytest.mark.parametrize('width', [320,390,430])
async def test_personalization(width):
    async def api(path,q,req):
        if path == 'feed':
            return {'profiles':[profile(1)]}

    async with deck(api) as page:
        await page.set_viewport_size(dict(width=width,height=780))
        async def open_settings():
            await page.click('[data-tab="profile"]')
            await page.click('#profileOptions')
            await page.wait_for_selector('#appTheme')

        await open_settings()
        assert await page.locator('#appTheme option[value=amoled]').count() == 1
        await page.select_option('#appTheme','amoled')
        await page.select_option('#readingSize','large')
        await page.click('[data-pref=contrast]')
        logo = Path(__file__).resolve().parents[1]/'web/static/webapp/assets/studmatch_logo_full.svg'
        await page.route('**/studmatch_logo_full.svg*', lambda route: route.fulfill(path=logo))
        await page.reload()
        await page.locator(TOP).wait_for()
        await open_settings()
        assert await page.input_value('#appTheme') == 'amoled'
        assert await page.input_value('#readingSize') == 'large'
        assert await page.is_checked('[data-pref=contrast]')
        assert await page.eval_on_selector('body','e=>getComputedStyle(e).backgroundColor') == 'rgb(0, 0, 0)'
        assert await page.eval_on_selector('.app-pref small','e=>parseFloat(getComputedStyle(e).fontSize)>=16')
        await page.locator('#readingSize').scroll_into_view_if_needed()
        await page.wait_for_timeout(350)
        assert await page.eval_on_selector('#phSettings','e=>e.scrollWidth<=e.clientWidth+1')
        if os.getenv('D9_SCREEN'):
            await page.screenshot(path=f'amoled-{width}.png')
        await page.emulate_media(reduced_motion='reduce')
        await page.wait_for_selector('html.app-no-motion',state='attached')
        await page.emulate_media(reduced_motion='no-preference')
        await page.wait_for_selector('html:not(.app-no-motion)',state='attached')
        await page.select_option('#appTheme','light')
        assert await page.get_attribute('html','data-theme')=='light'
        assert await page.eval_on_selector('body','e=>getComputedStyle(e).backgroundColor') != 'rgb(0, 0, 0)'
        await page.select_option('#readingSize','normal')
        await page.click('[data-pref=contrast]')
        assert await page.eval_on_selector('.app-pref small','e=>parseFloat(getComputedStyle(e).fontSize)')==14
