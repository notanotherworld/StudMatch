"""Offline project editor: real template and JS, intercepted API only."""
import pytest

from test_deck_ui import deck


@pytest.mark.asyncio
async def test_project_editor_round_trip():
    writes = []

    async def api(path, query, request):
        if path == 'projects/directory':
            return {'categories': ['Наука'], 'roles': ['Автор'], 'skills': ['SQL']}
        if path in ('projects/feed', 'projects/my'):
            projects = [dict(writes[-1][1], id=7, founder={'id': 100001})] if writes else []
            return {'status': 'ok', 'projects': projects}
        if path in ('projects', 'projects/7'):
            writes.append((request.method, request.post_data_json))
            return {'status': 'ok'}

    async with deck(api) as page:
        await page.click('#pillProjects')
        await page.click('#btnProjectsSubnavMy')
        await page.click('#btnMyCreateProject')
        for key in ('Title', 'Pitch', 'Desc'):
            await page.fill('#projectInput' + key, 'Исследование климата')
        assert await page.locator('#projectExtras').count() == 1
        await page.click('#projectExtras summary')
        await page.wait_for_selector('#projectCategories option[value="Наука"]', state='attached')
        await page.fill('#projectInputRoles', 'Автор, Эколог')
        await page.fill('#projectInputConditions', 'Стипендия')
        details = dict(category='Наука', skills=['SQL', 'Картография'], openings={'Эколог': 2},
                       experience='Без опыта', format='Гибрид', hours=8, city='Омск', university='ОмГУ',
                       start_date='2030-03-01', end_date='2030-05-01', deadline='2030-02-20',
                       team_size=4, recruitment='paused')
        values = dict(details, skills='SQL, Картография', openings='Эколог: 2')

        def field(key):
            return page.locator(f'[data-project-field="{key}"]')

        for key, value in values.items():
            if key == 'recruitment':
                await field(key).select_option(value)
            else:
                await field(key).fill(str(value))
        for key, bad in [('hours', '169'), ('team_size', '1.5'), ('openings', 'Эколог: 0'),
                         ('end_date', '2030-01-01')]:
            await field(key).fill(bad)
            await page.click('#saveProjectBtn')
            assert await field(key).evaluate('el => el === document.activeElement')
            assert not writes
            await field(key).fill(str(values[key]))
        await page.click('#saveProjectBtn')
        await page.wait_for_selector('#projectCreateModal', state='hidden')
        method, payload = writes[0]
        assert method == 'POST' and payload['details'] == details
        assert payload['required_roles'] == ['Автор', 'Эколог'] and payload['conditions'] == 'Стипендия'
        await page.click('#btnProjectsSubnavFeed')
        await page.click('.project-catalog-card [data-action="details"]')
        text = await page.inner_text('#detailProjectExtras')
        for value in ('Эколог: 2', 'Картография', 'ОмГУ', 'Приостановлен', '01.03.2030'):
            assert value in text
        await page.click('#detailEditProjectBtn')
        for key, value in values.items():
            assert await field(key).input_value() == str(value)
        await field('city').fill('')
        await page.click('#saveProjectBtn')
        await page.wait_for_selector('#projectCreateModal', state='hidden')
        del details['city']
        assert writes[1] == ('PUT', dict(payload, details=details))
