"""Offline student vacancies: narrow screens and theme switching."""
import os
from pathlib import Path

import pytest
from scripts.test_deck_ui import deck


@pytest.mark.asyncio
@pytest.mark.parametrize('width', [320, 390])
async def test_career_mobile(width):
    vacancy = dict(id=17, company_name='Лаборатория данных', title='Стажёр — аналитик данных',
                   salary_min=65000, salary_max=95000, city='Санкт-Петербург', work_format='remote',
                   employment_type='part_time', required_skills=['Python', 'SQL', 'Tableau'],
                   matching_skills=['Python'], short_pitch='Исследуйте поведение пользователей и проверяйте гипотезы вместе с командой.')

    async def api(path, query, request):
        if path == 'vacancies/feed':
            return dict(items=[] if query.get('only_paid') else [vacancy], career_is_complete=True)

    async with deck(api) as page:
        await page.set_viewport_size(dict(width=width, height=740))
        await page.click('#pillCareer')
        root = page.locator('#careerVacanciesView')
        card = root.locator('.vacancy-swipe-card')
        surfaces = set()
        for theme in ('light', 'dark'):
            await page.evaluate('t => document.documentElement.dataset.theme = t', theme)
            await card.wait_for()

            async def capture(state):
                if os.getenv('D7_SHOTS'):
                    await page.screenshot(path=Path(os.environ['D7_SHOTS']) / f'{theme}-{width}-{state}.png', animations='disabled')

            await capture('feed')
            surfaces.add(await card.evaluate('e => getComputedStyle(e).background'))
            for selector, size in [('.vacancy-salary-pill', 16), ('.vacancy-skill-chip', 13),
                                   ('.vacancy-meta-chip', 13), ('.vacancy-pitch-text', 15)]:
                assert await card.locator(selector).first.evaluate('''(e,n) => e.clientWidth > 0 &&
                    parseFloat(getComputedStyle(e).fontSize) >= n && e.scrollWidth <= e.clientWidth+1''', size), selector
            assert await card.locator('.vac-action-btn').evaluate_all('''buttons => buttons.length === 5 && buttons.every(b => {
                const r=b.getBoundingClientRect(); return r.width>=44 && r.height>=44 && r.left>=0 && r.right<=innerWidth && r.bottom<=innerHeight
            })''')
            await page.click('#vacToggleFiltersBtn')
            await page.check('#vacFilterPaidOnly')
            await capture('filters')
            assert await root.locator('#vacFilterControls').evaluate('e => e.scrollWidth <= e.clientWidth+1')
            await page.click('#vacApplyFiltersBtn')
            await page.wait_for_selector('#vacancyDeckEmpty')
            await capture('empty')
            await page.click('#vacResetFiltersBtn')
            await card.wait_for()
        assert len(surfaces) == 2
