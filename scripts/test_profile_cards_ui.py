import pytest
from scripts.test_deck_ui import deck


@pytest.mark.asyncio
async def test_profile_cards():
    async def api(path, query, request):
        if path == 'profile':
            return {'status': 'ok', 'user': dict(id=100001, name='Анна', age=21, major='Физика', year=3, mode='dating', is_complete=True, career_is_complete=True, project_is_complete=False, rating_score=47, superlike_balance=5, rewind_count=2, is_verified=True)}

    async with deck(api) as page:
        await page.click('[data-tab="profile"]')
        await page.wait_for_selector('#profileOptions')
        assert '2 из 3' in await page.inner_text('.ph-sections')
        for theme in ('dark', 'light'):
            for width in (320, 375, 390, 430):
                await page.set_viewport_size(dict(width=width, height=844))
                await page.click('#profileOptions')
                search = page.get_by_role('searchbox')
                await search.fill('ТЕМА')
                await page.select_option('#appTheme', theme)
                assert not await page.is_visible('#btnOpenSupport')
                await search.fill('рекрутер')
                assert await page.is_visible('#btnOpenHrLinkModal')
                await search.fill('неттакогопункта')
                assert await page.get_by_text('Ничего не найдено').is_visible()
                await page.get_by_role('button', name='Сбросить поиск').click()
                assert await page.is_visible('#btnOpenSupport') and not await search.input_value()
                for view in ('settings', 'profile'):
                    if view == 'profile':
                        await page.click('#profileReturn')
                        assert '47' in await page.inner_text('.profile-stats-row')
                    await page.wait_for_timeout(300)
                    assert await page.locator('#profileContainer').evaluate('e=>e.scrollWidth<=e.clientWidth')
                    await page.screenshot(path=f'{view}-{theme}-{width}.png')
