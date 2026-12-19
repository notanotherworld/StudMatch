"""Offline mobile Chromium tests for team management."""
import pytest
from test_deck_ui import deck


@pytest.mark.asyncio
async def test_team_management():
    owner = dict(id=100001, name='Анна', role='Менеджер', avatar_url=None, cofounder=False)
    peer = dict(id=42, name='Иван <И>', role='Дизайн', cofounder=False,
                avatar_url='/static/webapp/icons/people.svg')
    team = dict(project_id='7', owner_id=owner['id'], title='Маяк', lifecycle='open',
                members=[owner, peer], openings={'Дизайн': 2}, remaining={'Дизайн': 1},
                chat='https://t.me/team_test', portfolio=False,
                history=[dict(action='joined', name='Пётр', role='Тест', at='2026-03-01')])
    posts = []

    async def api(path, query, request):
        if path == 'projects/my':
            return dict(status='ok', projects=[dict(id=7, stage='idea', pitch='Тест', **team)])
        if path == 'teams':
            return dict(status='ok', teams=[team] if not posts or posts[-1]['action'] != 'leave' else [])
        if path == 'projects/7/team' and request.method == 'POST':
            data = request.post_data_json
            posts.append(data)
            if data['action'] in ('promote', 'demote'):
                peer['cofounder'] = data['action'] == 'promote'
            if data['action'] == 'complete':
                team['lifecycle'] = 'completed'
            if data['action'] == 'portfolio':
                team['portfolio'] = data['enabled']
            return dict(status='ok')
        if path == 'profile' and team['portfolio']:
            return dict(status='ok', user=dict(owner, age=21, is_complete=True, mode='projects',
                                               career_projects=[dict(title='Маяк', project_id='7', role='Менеджер')]))

    async with deck(api) as page:
        await page.click('#pillProjects')
        await page.click('#btnProjectsSubnavMy')
        await page.click('.project-my-card [data-action=team]')
        panel = page.locator('#founderCandidatesList')
        await panel.get_by_text('Иван <И>', exact=True).wait_for()
        assert await panel.locator('img[src$="people.svg"]').count()
        assert 'Пётр' in await panel.text_content()
        assert await panel.locator('a').get_attribute('href') == team['chat']

        async def act(action, **fields):
            button = panel.locator(f'[data-team-action={action}]')
            async with page.expect_response(lambda res: res.url.endswith('/teams')):
                await button.click()
            assert posts[-1] == dict(action=action, **fields)

        page.once('dialog', lambda d: d.dismiss())
        await panel.locator('[data-team-action=remove]').click()
        assert not posts
        page.on('dialog', lambda d: d.accept())
        await act('promote', target=42)
        await act('demote', target=42)
        await panel.locator('[name=role]').fill('Аналитик')
        await act('role', target=42, role='Аналитик')
        await panel.locator('[name=chat]').fill('https://t.me/new_team')
        await act('chat', chat='https://t.me/new_team')
        await panel.locator('[name=positions]').first.fill('3')
        await act('openings', openings={'Дизайн': 3})
        await act('remove', target=42)
        await act('complete')
        await act('portfolio', enabled=True)
        await panel.get_by_text('Убрать из портфолио').wait_for()
        await page.click('#founderCandidatesCloseBtn')
        await page.click('[data-tab=profile]')
        await page.locator('#profileContainer').get_by_text('Маяк — Менеджер').wait_for()
        team.update(owner_id=42, lifecycle='open')
        await page.click('[data-tab=explore]')
        await page.click('#pillProjects')
        await page.click('#btnProjectsSubnavMy')
        await page.click('#pxTeams')
        await panel.locator('[data-team-action=leave]').wait_for()
        assert not await panel.locator('[data-team-action=remove]').count()
        await act('leave')
        await panel.get_by_text('У вас пока нет команд').wait_for()
