"""Offline Chromium: project publication, owner controls and reporting."""
import pytest
from test_deck_ui import deck


@pytest.mark.asyncio
async def test_project_lifecycle():
    own = dict(id=7, founder={'id': 100001}, title='Климат', stage='idea', pitch='Экология',
               lifecycle='open', pitchdeck_url='/api/webapp/project-materials/100001/12345678-1234-1234-1234-123456789abc.pdf')
    actions = []
    creates = []

    async def api(path, query, request):
        if path == 'projects/my':
            return dict(status='ok', projects=[own])
        if path == 'projects/feed':
            return dict(status='ok', projects=[own, dict(own, id=8, founder={'id': 99})])
        if path == 'projects':
            creates.append(request.post_data_json)
            return dict(status='ok')
        if path.endswith('/action'):
            action = request.post_data_json['action']
            if action == 'report':
                creates.append(request.post_data_json)
            actions.append((path, request.method, action))
            if action not in ('confirm', 'report'):
                own['lifecycle'] = action
            return dict(status='ok', lifecycle=own['lifecycle'])

    async with deck(api) as page:
        await page.click('#pillProjects')
        await page.click('#btnProjectsSubnavMy')
        await page.wait_for_selector('.project-my-card')
        assert 'Набор открыт' in await page.inner_text('.project-my-card')
        await page.click('[data-life="confirm"]')
        await page.click('[data-life="paused"]')
        await page.wait_for_selector('[data-life="open"]')
        assert actions == [('projects/7/action', 'POST', a) for a in ('confirm', 'paused')]
        await page.click('#btnMyCreateProject')
        for key in ('Title', 'Pitch', 'Desc'):
            await page.fill('#projectInput' + key, 'Исследование климата')
        await page.click('#draftProjectBtn')
        await page.wait_for_selector('#projectCreateModal', state='hidden')
        assert creates[0]['draft'] is True
        await page.click('#btnProjectsSubnavFeed')
        for pid in (7, 8):
            await page.click(f'.project-catalog-card[data-project-id="{pid}"] [data-action="details"]')
            assert await page.get_attribute('#detailDeckLink', 'href') == own['pitchdeck_url']
            assert await page.is_visible('#reportProjectBtn') == (pid == 8)
            if pid == 7:
                await page.click('#projectDetailsCloseBtn')
        page.on('dialog', lambda d: d.accept('Спам'))
        await page.click('#reportProjectBtn')
        await page.wait_for_selector('#projectDetailsModal', state='hidden')
        assert creates[-1].get("reason") == "Спам"
        assert actions[2:] == [('projects/8/action', 'POST', 'report')]
