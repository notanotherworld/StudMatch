import pytest
from test_deck_ui import deck, profile
from test_campuses import campus, API, Profile

pytestmark = pytest.mark.asyncio


async def test_campus_empty(campus):
    client, sessions = campus
    async with sessions() as db:
        db.add(Profile(user_id=401, name='Студент', year=3, is_complete=True))
        await db.commit()
    assert (await client.post(API+'filters',json={'university_id':10,'years':[3]})).is_success
    data = (await client.get(API+'feed')).json()
    assert data['profiles']==[] and data['campus_filter'] and not data['can_review']
    assert (await client.post(API+'filters',json={'university_id':None})).is_success
    saved = (await client.get(API+'filters')).json()
    assert not saved['university_id'] and saved['years']==[3]
    from database.models import User
    async with sessions() as db:
        assert (await db.get(User,401)).university_id == 8


async def test_school_only():
    writes=[]
    async def api(path,q,req):
        if path=='feed':return {'profiles':[profile(3)] if writes else [], 'campus_filter':True,'can_review':False}
        if path=='filters' and req.method=='POST':
            writes.append(req.post_data_json)
            return {'status':'ok'}
    async with deck(api) as p:
        await p.set_viewport_size({'width':320,'height':568})
        await p.wait_for_selector('#deckEmpty')
        assert 'вуз' in await p.inner_text('#deckEmpty')
        assert not await p.is_visible('#reviewSkippedBtn')
        assert not await p.is_visible('#rewindDeckEmptyBtn')
        assert not await p.locator('.story-item[data-user-id]').count()
        await p.click('#expandCampusBtn')
        await p.wait_for_selector('.swipe-card')
        assert writes==[{'university_id':None}]


async def test_prior_skips():
    async def api(path,q,req):
        if path=='feed':return {'profiles':[], 'can_review':True}
    async with deck(api) as p:
        await p.click('#reviewSkippedBtn')
        await p.get_by_text('Пропущенных анкет больше нет').wait_for()
        assert not await p.is_visible('#reviewSkippedBtn')


@pytest.mark.parametrize('complete',[True,False])
async def test_career_empty(complete):
    async def api(path,q,req):
        if path=='vacancies/feed':return {'items':[], 'career_is_complete':complete}
        if path=='career/feed':return {'candidates':[]}
    async with deck(api) as p:
        await p.click('#pillCareer')
        await p.wait_for_selector('#vacancyDeckEmpty')
        assert 'навсегда' not in await p.inner_text('#vacancyDeckEmpty')
        assert not await p.is_visible('#vacResetFiltersBtn')
        if complete:
            await p.click('#vacNetworkBtn')
            await p.wait_for_selector('#btnCareerSubnavNetworking.active')
        else:
            await p.click('#vacProfileBtn')
            await p.wait_for_selector('#careerEditModal.active')


async def test_project_paths():
    requests=[]
    async def api(path,q,req):
        if path=='projects/feed':
            requests.append(q)
            return {'projects':[]}
    async with deck(api) as p:
        await p.click('#pillProjects')
        await p.wait_for_selector('#deckEmpty')
        assert not await p.is_visible('#resetSwipesDeckBtn')
        await p.click('#emptyCatalogBtn')
        await p.wait_for_selector('#resetProjectsFiltersBtn')
        assert 'Создать проект' in await p.inner_text('#resetProjectsFiltersBtn')
        await p.click('#pxFilters')
        await p.fill('#pxForm [name=skill]','Python')
        await p.press('#pxForm [name=skill]','Enter')
        await p.wait_for_selector('#removeSkillBtn')
        assert 'Python' in requests[-1]['filters'][0]
        await p.click('#removeSkillBtn')
        await p.wait_for_selector('#resetProjectsFiltersBtn:has-text("Создать проект")')
        assert 'Python' not in str(requests[-1])
        await p.click('#resetProjectsFiltersBtn')
        await p.wait_for_selector('#projectCreateModal')


async def test_network_filters():
    async def api(path,q,req):
        if path=='vacancies/feed':return {'items':[], 'career_is_complete':True}
        if path=='career/feed':return {'candidates':[]}
        if path=='filters':return {'status':'ok','years':[]}
    async with deck(api) as p:
        await p.click('#pillCareer')
        await p.click('#vacNetworkBtn')
        await p.click('#btnCareerNetCatalog')
        await p.wait_for_selector('#resetCareerFiltersBtn')
        assert 'Настроить фильтры' in await p.inner_text('#resetCareerFiltersBtn')
        await p.click('#resetCareerFiltersBtn')
        await p.wait_for_selector('#filterUniversity')
