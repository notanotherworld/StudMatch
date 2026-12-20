import pytest
from sqlalchemy import event, select
from database import scouting, visibility
from database.models import Profile, UserPrivacy
from scripts.test_deck_ui import deck
from test_webapp_signup import mini

pytestmark = pytest.mark.asyncio
URL = '/api/webapp/profile/preview/'


async def test_audiences(mini):
    client, sessions, _ = mini
    async with sessions() as db:
        db.add(Profile(user_id=401, name='Оля', age=20, year=3, major='Физика',
                       is_visible=True, is_complete=True, career_is_complete=True,
                       goal='Знакомства', career_goal='Аналитик', project_role='QA',
                       photos=['openpic', 'secretpic'], project_bio='secretbio'))
        db.add(UserPrivacy(user_id=401, hide_age=True, hide_course=True,
                           private_photos=['secretpic'], allow_employer_access=False))
        await db.commit()
        writes = []

        @event.listens_for(db.bind.sync_engine, 'before_cursor_execute')
        def audit(conn, cursor, statement, *args):
            if not statement.lstrip().upper().startswith('SELECT'):
                writes.append(statement)

        async def see(role):
            writes.clear()
            response = await client.get(URL + role)
            assert response.status_code == 200, response.text
            assert not writes
            assert 'secret' not in response.text
            card = response.json()['card']
            assert not {'age', 'year', 'email', 'tg_username', 'user_id', 'match_score'} & card.keys()
            return card

        assert (await see('student'))['goal'] == 'Знакомства'
        assert (await see('matched'))['name'] == 'Оля'
        assert not await see('employer') and not await see('founder')
        (await db.scalar(select(UserPrivacy))).allow_employer_access = True
        await db.commit()
        await scouting.toggle(db, 401, True)
        hr = await see('employer')
        assert hr['career_goal'] == 'Аналитик' and 'goal' not in hr
        assert await see('founder') == {'roles': ['qa']}
        await visibility.settings(db, 401, visibility.Change(pause='24h'))
        for role in ('student', 'employer', 'founder'):
            assert not await see(role)
        assert (await see('matched'))['name'] == 'Оля'
        assert (await client.get(URL + 'other')).status_code == 422


async def test_preview_browser(mini):
    client, sessions, _ = mini
    async with sessions() as db:
        db.add(Profile(user_id=401, name='Оля', is_visible=True, is_complete=True, project_role='QA'))
        await db.commit()
        await scouting.toggle(db, 401, True)

    async def api(path, query, req):
        if path.startswith('profile/preview/'):
            assert req.method == 'GET'
            return (await client.get('/api/webapp/' + path)).json()

    async with deck(api) as page:
        await page.set_viewport_size(dict(width=320, height=568))
        await page.click('[data-tab="profile"]')
        await page.click('#btnMyPreviewTop', timeout=3000)
        dialog = page.locator('dialog[open]#audiencePreview')
        for role, expected in [('student', 'Оля'), ('matched', 'мэтч'), ('employer', 'недоступна'), ('founder', 'qa')]:
            await dialog.locator(f'[data-audience="{role}"]').click()
            await dialog.locator('article').get_by_text(expected, exact=False).first.wait_for(timeout=3000)
            assert await dialog.evaluate('d=>d.scrollWidth<=d.clientWidth && d.offsetWidth<=innerWidth')
        assert 'Оля' not in await dialog.inner_text()
        await page.keyboard.press('Escape')
        assert not await dialog.count()
