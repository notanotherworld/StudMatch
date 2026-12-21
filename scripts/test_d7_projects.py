import os
from pathlib import Path

import pytest
from scripts.test_deck_ui import deck


@pytest.mark.asyncio
async def test_catalog_mobile():
    async def api(path, query, request):
        if path == 'feed':
            return {'profiles': []}
        if path == 'projects/feed':
            return {'projects': [dict(
                id='water', title='Лаборатория чистой воды', stage='mvp',
                conditions='Частичная занятость', required_roles=['Backend', 'Дизайнер интерфейсов'],
                pitch='Собираем карту качества воды в городе',
                description='Помогите жителям находить проверенные источники.',
                founder={'name': 'София Орлова'},
                details=dict(hours=8, category='Наука', skills=['Python', 'ГеоинформационныеТехнологии']),
                compatibility=dict(score=86, reasons=['Нужна роль: Backend'], warnings=[])),
                dict(id='team', title='Карта кампуса', pitch='Ищем аудитории', stage='idea',
                     required_roles=[], founder={'name': 'Анна'}, is_matched=True),
                dict(id='sent', title='Научный клуб', pitch='Обсуждаем статьи', stage='idea',
                     required_roles=[], founder={'name': 'Лев'}, is_swiped=True)]}

    async with deck(api) as page:
        await page.click('#projectsDeckBtn')
        await page.click('#btnProjectsSubnavFeed')
        card = page.locator('.project-catalog-card').first
        await card.wait_for()
        for theme in ('light', 'dark'):
            await page.evaluate('t => document.documentElement.dataset.theme = t', theme)
            for width in (320, 390, 430):
                await page.set_viewport_size(dict(width=width, height=844))
                await page.evaluate('document.fonts.ready')
                for status in ('.pending', '.in-team'):
                    button = page.locator('#projectsFeedList .btn-project-apply' + status)
                    assert await button.is_disabled()
                    assert await button.evaluate('e => getComputedStyle(e).opacity === "1" && e.scrollWidth <= e.clientWidth')
                assert await card.locator('h4').evaluate('(e) => e.clientWidth >= e.closest(".project-catalog-card").clientWidth - 40')
                for selector in ('.project-stage-badge', '.project-roles-tags > *', '.px-facts span', '.project-conditions-badge'):
                    assert await card.locator(selector).evaluate_all('''els => els.length && els.every(e =>
                        parseFloat(getComputedStyle(e).fontSize) >= 13 && e.scrollWidth <= e.clientWidth + 1 &&
                        e.getBoundingClientRect().right <= innerWidth)'''), selector
                await page.click('#pxFilters')
                if os.getenv('D7_SHOTS'):
                    await page.screenshot(path=Path(os.environ['D7_SHOTS']) / f'filters-{theme}-{width}.png', animations='disabled')
                await page.locator('#pxForm [name=hours]').fill('8')
                assert await page.locator('#pxForm .px-scroll').evaluate('e => e.scrollWidth <= e.clientWidth')
                await page.click('#pxForm [type=submit]')
                await page.locator('#pxFilters').filter(has_text='1').wait_for()
                # Same filters keep the previous cards visible until refresh finishes.
                await page.wait_for_selector('#projectsFeedList[aria-busy=false] .project-catalog-card')
                await card.wait_for()
                assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                if os.getenv('D7_SHOTS'):
                    await page.screenshot(path=Path(os.environ['D7_SHOTS']) / f'{theme}-{width}.png', animations='disabled')
                    await card.screenshot(path=Path(os.environ['D7_SHOTS']) / f'card-{theme}-{width}.png', animations='disabled')
