import asyncio
import pytest
from test_deck_ui import deck

pytestmark = pytest.mark.asyncio

async def test_offline_never_queues_checkout():
    from test_shop_flow_ui import Store
    store = Store()
    async with deck(store) as p:
        for selector in ['#openShopBtn','#tabShopPacks','#btnBuyStarterPack']:
            await p.click(selector)
        await p.evaluate("Object.defineProperty(navigator,'onLine',{value:false,configurable:true})")
        await p.click('#btnSpendConfirmSubmit')
        await p.wait_for_timeout(300)
        assert not store.posts
        assert not await p.evaluate("Object.values(localStorage).some(x=>x.includes('request_id'))")

async def test_feed_reconnect():
    async def api(path,q,req):
        if path=='feed':return {'profiles':[]}
    async with deck(api) as p:
        await p.evaluate("Object.defineProperty(navigator,'onLine',{value:false,configurable:true})")
        await p.click('#pillCareer')
        await p.click('#pillDating')
        await p.wait_for_selector('#cardDeck [data-ux=offline]')
        await p.evaluate("delete navigator.onLine;window.dispatchEvent(new Event('online'))")
        await p.wait_for_selector('#deckEmpty',timeout=2000)
        assert not await p.is_visible('#cardDeck [data-ux=offline]')
LIKES = '.nav-tab-btn[data-tab="likes"]'

async def test_error_retry():
    failed = True
    async def api(path,q,req):
        if path=='incoming_likes':
            return {'code':503,'detail':'Service unavailable'} if failed else {'likes':[], 'count':0}
    async with deck(api) as p:
        await p.click(LIKES)
        await p.wait_for_timeout(450)
        assert await p.is_visible('#likesContainer [data-ux=error]')
        assert not await p.is_visible('#likesPremiumBanner')
        failed=False
        await p.click('#likesContainer [data-ux] button')
        await p.wait_for_selector('.likes-empty-state')
        assert not await p.is_visible('#likesContainer [data-ux]')
async def test_offline_return():
    seen=[]
    async def api(path,q,req):
        if path=='incoming_likes':
            seen.append(req.method)
            return {'likes':[]}
    async with deck(api) as p:
        await p.evaluate("Object.defineProperty(navigator,'onLine',{value:false,configurable:true});window.dispatchEvent(new Event('offline'))")
        await p.click(LIKES)
        assert await p.is_visible('#uxConnection')
        await p.wait_for_selector('#likesContainer [data-ux=offline]')
        before=len(seen)
        await p.evaluate("delete navigator.onLine;window.dispatchEvent(new Event('online'))")
        await p.wait_for_selector('.likes-empty-state')
        assert seen[before:]==['GET']

async def test_slow_timeout():
    gate=asyncio.Event()
    async def api(path,q,req):
        if path=='incoming_likes':
            return {'likes':[]}
    async with deck(api) as p:
        async def hold(route):
            await gate.wait()
            await route.fulfill(json={'likes':[]})
        await p.route('**/incoming_likes',hold)
        try:
            await p.click(LIKES)
            await p.wait_for_selector('[data-ux=loading]')
            await p.wait_for_selector('[data-ux=slow]',timeout=6500)
            await p.wait_for_selector('[data-ux=error]',timeout=8500)
        finally:
            gate.set()
