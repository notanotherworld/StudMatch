import pytest
from test_deck_ui import deck

pytestmark = pytest.mark.asyncio


async def test_profile_draft():
    writes = []
    async def api(path, query, req):
        if path == 'profile' and req.method == 'POST':
            writes.append(req.post_data_json)
            return {'status': 'ok', 'profile': {'major': 'Химия'}}

    async with deck(api) as p:
        p.on('dialog', lambda dialog: dialog.accept())
        await p.click('.nav-tab-btn[data-tab="profile"]')
        await p.click('#btnMyEditTop')
        await p.fill('#editDatingName', 'Секрет')
        await p.fill('#editDatingMajor', 'Химия')
        await p.click('#profileEditCloseBtn')
        await p.click('#btnMyEditTop')
        assert await p.input_value('#editDatingMajor') == 'Физика'
        assert await p.get_by_role('button', name='Восстановить', exact=True).is_visible()
        await p.get_by_role('button', name='Восстановить', exact=True).click()
        assert await p.input_value('#editDatingMajor') == 'Химия'
        assert 'Секрет' not in await p.evaluate('JSON.stringify(sessionStorage)')
        assert not writes
        await p.click('#saveProfileEditBtn')
        await p.locator('#profileEditModal').wait_for(state='hidden')
        assert writes[0]['major'] == 'Химия' and 'name' not in writes[0]
        assert 'Химия' not in await p.evaluate('JSON.stringify(sessionStorage)')


@pytest.mark.parametrize('kind,field,close,reopen', [
    ('career', '#careerInputGoal', '#careerEditCloseBtn', '#careerComposerCard'),
    ('projects', '#projectInputTitle', '#projectCreateCloseBtn', '#matchesCreate'),
    ('signup', '#signupMajor', '#signupClose', '#btnMyEditTop'),
])
async def test_reopen(kind, field, close, reopen):
    async def api(path, query, req):
        if kind == 'signup' and path in ('auth', 'profile'):
            return {'status': 'ok', 'token': 'offline', 'user': {
                'id': 88442211, 'name': 'Тест', 'is_complete': False, 'mode': 'dating'}}
        if path == 'matches': return {'matches': []}
        if path == 'career/feed': return {'candidates': []}
        if path == 'projects/feed': return {'projects': []}

    async with deck(api) as p:
        if kind == 'career':
            await p.click('#pillCareer')
            await p.click('#btnCareerSubnavNetworking')
            await p.click(reopen)
        elif kind == 'projects':
            await p.click('#pillProjects')
            await p.click('.nav-tab-btn[data-tab=matches]')
            await p.click(reopen)
        else:
            await p.fill('#signupName', 'Секрет')
        await p.fill(field, 'Инженерия')
        await p.click(close)
        if kind == 'signup':
            await p.click('.nav-tab-btn[data-tab=profile]')
        await p.click(reopen)
        assert await p.input_value(field) != 'Инженерия'
        assert await p.get_by_role('button', name='Восстановить', exact=True).is_visible()
        data = await p.evaluate('JSON.stringify(sessionStorage)')
        assert 'Инженерия' in data and '88442211' not in data and 'Секрет' not in data
        assert 'Инженерия' not in await p.evaluate('JSON.stringify(localStorage)')
        await p.get_by_role('button', name='Удалить черновик').click()
        assert 'Инженерия' not in await p.evaluate('JSON.stringify(sessionStorage)')
        assert await p.input_value(field) != 'Инженерия'


async def test_account_and_changed_record():
    user = dict(id=100001, name='Анна', age=21, major='Физика', year=3,
                mode='dating', is_complete=True)

    async def api(path, query, req):
        if path in ('auth', 'profile'):
            return dict(status='ok', user=user, token='offline')

    async with deck(api) as p:
        async def edit():
            await p.click('.nav-tab-btn[data-tab=profile]')
            await p.click('#btnMyEditTop')
            await p.wait_for_selector('#editDatingMajor')

        p.on('dialog', lambda dialog: dialog.accept())
        await edit()
        await p.fill('#editDatingMajor', 'Химия')
        await p.select_option('#editDatingYear', '5')
        user.update(major='Биология')
        await p.reload()
        await edit()
        restore = p.get_by_role('button', name='Восстановить', exact=True)
        await restore.click()
        assert await p.input_value('#editDatingYear') == '5'
        assert await p.input_value('#editDatingMajor') == 'Биология'
        user['id'] = 999993
        await p.reload()
        await edit()
        assert not await restore.is_visible()
        assert await p.input_value('#editDatingYear') == '3'
        await p.fill('#editDatingMajor', 'Геология')
        assert 'Геология' in await p.evaluate('JSON.stringify(sessionStorage)')
        await p.click('#profileEditCloseBtn')
        await p.click('#profileOptions')
        await p.click('#btnLogoutProfile')
        await p.get_by_text('Сессия завершена.', exact=False).wait_for()
        assert not await p.evaluate("Object.keys(sessionStorage).some(k => k.startsWith('sm:forms:'))")
