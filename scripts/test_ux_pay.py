import pytest
from uuid import uuid4
from scripts.test_shop_checkout import shop
from scripts.test_shop_flow_ui import Store, deck

pytestmark = pytest.mark.asyncio


async def test_lookup(shop):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from web.routers import webapp as web
    from database.models import User, ShopReceipt
    api, db, fake, _ = shop
    app = FastAPI()
    app.include_router(web.router)
    app.dependency_overrides[web.get_db] = lambda: db
    keys = [uuid4(), uuid4(), uuid4()]
    for key in keys[:2]:
        payment = await api.create(db, 1, 'credits_100', 99, key, 100)
    db.add(ShopReceipt(user_id=1, request_id=keys[2], code='boost', price=61))
    await db.commit()
    calls = (len(fake.posts), len(fake.gets))
    async with AsyncClient(transport=ASGITransport(app=app), base_url='https://test') as client:
        async def lookup(key):
            return await client.get('/api/webapp/economy/shop/lookup', params={'request_id': str(key)})
        assert (await lookup(keys[0])).status_code in (401, 403)
        for uid in (2, 1):
            app.dependency_overrides[web.get_current_student] = lambda: User(id=uid)
            for key in keys:
                result = (await lookup(key)).json()
                if uid == 2:
                    assert result == (await lookup(uuid4())).json()
                elif key == keys[2]:
                    assert result['item_code'] == 'boost' and result['price'] == 61
                else:
                    assert result['payment_id'] == payment['payment_id']
    assert calls == (len(fake.posts), len(fake.gets))


@pytest.mark.parametrize('pack', [False, True])
async def test_uncertain(pack):
    store = Store()
    store.balance = 98
    store.result = dict(status='error', code=503)
    found = False

    async def api(path, query, req):
        if path == 'economy/shop/lookup':
            assert req.method == 'GET'
            key = store.posts[0][1]['request_id']
            assert query['request_id'] == [key]
            if not found:
                return dict(status='success', found=False)
            return dict(status='success', found=True, request_id=key, **(
                dict(payment_id='pid', pack_code='intro', amount_rub=42, payment_status='succeeded')
                if pack else dict(item_code='boost_new', price=61)))
        return await store(path, query, req)

    async with deck(api) as page:
        buy = '#btnBuyStarterPack' if pack else '.btn-buy-shop-item'
        async def enter():
            await page.click('#openShopBtn')
            if pack:
                await page.click('#tabShopPacks')
        await enter()
        await page.click(buy)
        await page.click('#btnSpendConfirmSubmit')
        check = '.shop-payment button:text("Проверить покупку")'
        await page.wait_for_selector(check)
        await page.reload()
        await enter()
        await page.wait_for_selector(check)
        assert await page.is_disabled(buy)
        found = True
        await page.click(check)
        await page.wait_for_selector(buy + ':enabled')
        assert len(store.posts) == 1 and not await page.is_visible('.shop-payment')


async def test_timeout_pending_reload_and_failure():
    store = Store()
    lost = []

    async def api(path, query, req):
        if path == 'economy/shop/lookup':
            return dict(status='success', found=True, request_id=lost[0]['request_id'],
                        payment_id='pay1', pack_code='intro', amount_rub=42,
                        payment_status='pending', payment_url='https://pay.test/one')
        if path.endswith('/pending'):
            return dict(status='error', code=503)
        return await store(path, query, req)

    async with deck(api) as page:
        async def timeout(route):
            lost.append(route.request.post_data_json)
            await route.abort('timedout')
        await page.route('**/payments/create-pack', timeout)
        await page.click('#openShopBtn')
        await page.click('#tabShopPacks')
        await page.click('#btnBuyStarterPack')
        await page.click('#btnSpendConfirmSubmit')
        await page.click('.shop-payment button:text("Проверить покупку")')
        await page.wait_for_selector('.shop-payment button:text("К оплате")')
        assert not await page.evaluate('links.length')
        store.result = dict(status='error', code=503)
        await page.reload()
        await page.click('#openShopBtn')
        await page.click('#tabShopPacks')
        await page.wait_for_selector('.shop-payment button:text("Проверить оплату")')
        assert await page.is_disabled('#btnBuyStarterPack')
        store.result = dict(status='success', payment_id='pay1', payment_status='failed')
        await page.click('.shop-payment button:text("Проверить оплату")')
        await page.wait_for_selector('#btnBuyStarterPack:enabled')
        assert len(lost) == 1 and all(k == 'check-status' for k, _ in store.posts)
