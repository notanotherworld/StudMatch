import pytest
from scripts.test_deck_ui import deck, profile, TOP


@pytest.mark.asyncio
async def test_device_preferences():
    async def api(path, query, request):
        if path == 'feed':
            return {'profiles': [dict(profile(i), photos=[f'/probe-{i}.jpg']) for i in range(1, 4)]}

    async with deck(api) as page:
        async def settings():
            await page.locator('[data-tab="profile"]').click()
            await page.locator('#profileOptions').click()

        await settings()
        assert await page.locator('#appTheme').count() == 1
        await page.select_option('#appTheme', 'dark')
        assert await page.get_attribute('html', 'data-theme') == 'dark'
        await page.reload()
        await page.locator(TOP).wait_for()
        assert await page.get_attribute('html', 'data-theme') == 'dark'
        assert await page.locator('#cardDeck .swipe-card').count() == 3
        await settings()
        await page.evaluate('() => { window.buzz = []; navigator.vibrate = n => buzz.push(n); }')
        for name in ('Вибрация', 'Анимации', 'Экономия трафика'):
            await page.get_by_role('switch', name=name).click()
        assert not await page.evaluate('buzz'), await page.evaluate('buzz')
        await page.reload()
        await page.locator(TOP).wait_for()
        assert await page.locator('#cardDeck .swipe-card').count() == 1
        assert await page.locator(TOP).evaluate('el => getComputedStyle(el).transitionDuration') == '0s'
        await settings()
        await page.evaluate('() => { window.buzz = []; navigator.vibrate = n => buzz.push(n); }')
        await page.get_by_role('switch', name='Вибрация').click()
        assert await page.evaluate('buzz.length') == 1
