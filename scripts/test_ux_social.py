import pytest
from test_deck_ui import deck

pytestmark = pytest.mark.asyncio
LIKES = '.nav-tab-btn[data-tab=likes]'
MATCHES = '.nav-tab-btn[data-tab=matches]'


async def empty(path, query, req):
    if path == 'incoming_likes': return {'likes': [], 'count': 0}
    if path == 'matches': return {'matches': []}
    if path == 'projects/feed': return {'projects': []}
    if path == 'career/feed': return {'candidates': []}
    if path == 'profile/preview/student': return {'card': {}, 'note': 'Ваша анкета'}


async def test_first_like():
    async with deck(empty) as p:
        await p.click(LIKES)
        await p.wait_for_selector('.likes-empty-state')
        assert not await p.is_visible('#likesEmptyBoostBtn')
        assert not await p.is_visible('#likesPremiumBanner')
        await p.click('#socialPreview')
        await p.wait_for_selector('#audiencePreview[open]')
        await p.keyboard.press('Escape')
        await p.click(LIKES)
        await p.click('#likesEmptyProfileBtn')
        await p.wait_for_selector('#profileEditModal.active')


@pytest.mark.parametrize('unlocked',[True,False])
async def test_filtered_likes(unlocked):
    async def api(path,q,req):
        if path=='incoming_likes':
            return {'likes':[dict(user_id=82,name='Аня',mode='dating',is_unlocked=unlocked)],'count':1}
        return await empty(path,q,req)
    async with deck(api) as p:
        await p.click(LIKES)
        await p.wait_for_selector('.like-card')
        assert await p.is_visible('#likesPremiumBanner') == (not unlocked)
        await p.click('.likes-filter-pill[data-filter=superlikes]')
        assert not await p.is_visible('#likesPremiumBanner')
        await p.click('#socialAll')
        await p.wait_for_selector('.like-card')
        assert await p.is_visible('#likesPremiumBanner') == (not unlocked)


@pytest.mark.parametrize('mode,target', [('Dating','#pillDating'),('Career','#btnCareerSubnavVacancies.active'),('Projects','#btnProjectsSubnavFeed.active')])
async def test_matches_paths(mode,target):
    async with deck(empty) as p:
        if mode!='Dating': await p.click('#pill'+mode)
        await p.click(MATCHES)
        await p.wait_for_selector('#matchesContainer h3')
        assert await p.is_visible('#matchesExplore')
        for width,theme in [(320,'dark'),(360,'light'),(390,'amoled'),(430,'light')]:
            await p.set_viewport_size(dict(width=width,height=660))
            await p.evaluate('t=>document.documentElement.dataset.theme=t',theme)
            assert await p.locator('#matchesContainer button').evaluate_all(
                'bs=>bs.length>=2 && bs.every(b=>b.offsetHeight>=44 && b.scrollWidth<=b.clientWidth+1)')
        await p.click('#matchesExplore')
        await p.wait_for_selector('#screen-explore.active')
        await p.wait_for_selector(target)


async def test_pass_last():
    writes=[]
    async def api(path,q,req):
        if path=='incoming_likes':
            return {'likes':[] if writes else [dict(user_id=82,name='Аня',mode='dating',is_unlocked=True)]}
        if path=='swipe':
            writes.append(req.post_data_json)
            return {'status':'ok'}
        return await empty(path,q,req)
    async with deck(api) as p:
        await p.click(LIKES)
        await p.click('.btn-card-pass')
        await p.click('#likesUndoBtn')
        await p.click('.btn-card-pass')
        await p.wait_for_selector('.likes-empty-state',timeout=6500)
        assert len(writes)==1 and writes[0]['action']=='skip'


async def test_first_chat_hint():
    async def api(path,q,req):
        if path=='matches':return {'matches':[dict(match_id='m',user_id=92,name='Аня')]}
        return await empty(path,q,req)
    async with deck(api) as p:
        await p.click(MATCHES)
        await p.wait_for_selector('.match-item')
        assert 'интерес' in await p.inner_text('.match-last-msg')
        assert not await p.is_visible('#matchesExplore')


@pytest.mark.parametrize('mode,button,target', [
    ('career','#matchesNetwork','#btnCareerSubnavNetworking.active'),
    ('projects','#matchesCreate','#projectCreateModal'),
    ('dating','#matchesLikes','.likes-empty-state')])
async def test_secondary(mode,button,target):
    async with deck(empty) as p:
        if mode!='dating': await p.click('#pill'+mode.title())
        await p.click(MATCHES)
        await p.click(button)
        await p.wait_for_selector(target)


async def test_undo_after_filter():
    async def api(path,q,req):
        if path=='incoming_likes':return {'likes':[dict(user_id=82,name='Аня',is_unlocked=True)]}
        return await empty(path,q,req)
    async with deck(api) as p:
        await p.click(LIKES)
        await p.click('.btn-card-pass')
        await p.click('[data-filter=dating]')
        await p.click('#likesUndoBtn')
        assert await p.is_visible('.like-card')


@pytest.mark.parametrize('mode,target',[('career','#btnCareerSubnavNetworking.active'),('projects','#btnProjectsSubnavFeed.active')])
async def test_likes_paths(mode,target):
    async with deck(empty) as p:
        await p.click(LIKES)
        await p.click('.likes-filter-pill[data-filter='+mode+']')
        await p.click('#likesEmptyExploreBtn')
        await p.wait_for_selector(target)
