"""Feed failures and explicit recovery in the Mini App."""
import pytest
from scripts.test_deck_ui import TOP, deck, profile, skip

pytestmark = pytest.mark.asyncio


async def test_swipe_throttle_preserves_detail_and_card():
    writes = []

    async def api(path, query, request):
        if path == 'feed':
            return {'profiles': [profile(7)]}
        if path == 'swipe':
            writes.append(request.post_data_json)
            return {'code': 429, 'detail': 'Подождите 11 секунд'}

    async with deck(api) as page:
        original = await page.locator(TOP).element_handle()
        await skip(page, 7)
        await page.wait_for_function("card => !card.isConnected", arg=original)
        toast = page.locator('#appGlobalToast')
        await toast.wait_for()
        await page.locator(TOP + '[data-user-id="7"]').wait_for()
        assert 'Подождите 11 секунд' in await toast.inner_text()
        assert 'соединение' not in await toast.inner_text()
        assert len(writes) == 1


@pytest.mark.parametrize('path,buttons,box,success', [
    ('feed', [], '#cardDeck', '#cardDeck .swipe-card'),
    ('projects/feed', ['#pillProjects', '#btnProjectsSubnavFeed'], '#projectsFeedList', '#resetProjectsFiltersBtn'),
    ('vacancies/feed', ['#pillCareer'], '#vacancyCardDeck', '#vacancyDeckEmpty'),
    ('matches', ['[data-tab=matches]'], '#matchesContainer', '#matchesContainer h3'),
])
async def test_feed_recovery(path, buttons, box, success):
    failed = True

    async def api(endpoint, query, request):
        if endpoint == path and (path != 'projects/feed' or 'catalog' in query) and failed:
            return {'code': 503, 'detail': 'Сервис временно недоступен'}
        if endpoint == 'feed':
            return {'profiles': [profile(8)]}
        return {'projects': [], 'items': [], 'matches': []} if endpoint in ('projects/feed', 'vacancies/feed', 'matches') else None

    async with deck(api) as page:
        for selector in buttons:
            await page.locator(selector).click()
        panel = page.locator(box)
        await panel.get_by_text('Сервис временно недоступен', exact=False).first.wait_for(timeout=2000)
        assert not await page.is_visible(success)
        failed = False
        await panel.locator('button:visible').first.click()
        await page.locator(success).wait_for()
        assert 'Сервис временно недоступен' not in await panel.inner_text()


@pytest.mark.parametrize('mode,selector', [
    ('Career', '#vacancyCardDeck [data-vac-action=skip]'),
    ('Projects', '#cardDeck [data-action=skip]'),
])
async def test_throttle_is_not_a_daily_quota(mode, selector):
    async def api(path, query, request):
        if path in ('vacancies/feed', 'projects/feed'):
            item = {'id': '14', 'title': 'Практика'}
            return {'items': [item], 'projects': [item]}
        if path.endswith('/swipe'):
            return {'code': 429, 'detail': 'Слишком часто. Подождите 7 секунд'}

    async with deck(api) as page:
        await page.locator('#pill' + mode).click()
        original = await page.locator(selector).element_handle()
        await page.locator(selector).click()
        if mode == 'Projects':
            await page.wait_for_function("button => !button.isConnected", arg=original)
        await page.locator('#appGlobalToast').filter(has_text='Подождите 7 секунд').wait_for(timeout=2000)
        await page.locator(selector).wait_for()
        assert not await page.is_visible('#spendConfirmModal')
        if mode == 'Career':
            async def quota(route):
                await route.fulfill(status=429, json={'code': 'QUOTA_EXCEEDED', 'detail': 'Лимит на сегодня исчерпан'})

            await page.route('**/vacancies/swipe', quota)
            await page.locator(selector).click()
            await page.locator('#spendConfirmDesc').filter(has_text='Лимит на сегодня исчерпан').wait_for()
            assert await page.is_visible(selector)


async def test_disconnect_keeps_card_without_replaying_write():
    writes = []

    async def api(path, query, request):
        if path == 'feed':
            return {'profiles': [profile(7)]}

    async def disconnect(route):
        writes.append(route.request.post_data_json)
        await route.abort()

    async with deck(api) as page:
        await page.route('**/webapp/swipe', disconnect)
        original = await page.locator(TOP).element_handle()
        await skip(page, 7)
        await page.wait_for_function("card => !card.isConnected", arg=original)
        await page.locator('#appGlobalToast').filter(has_text='Проверьте соединение').wait_for()
        await page.locator(TOP + '[data-user-id="7"]').wait_for()
        assert len(writes) == 1


async def test_failed_matches_refresh_preserves_chat_until_recovery():
    failed = False

    async def api(path, query, request):
        if path == 'matches':
            if failed:
                return {'code': 503, 'detail': 'Чаты недоступны'}
            return {'matches': [{'id': 12, 'user_id': 7, 'name': 'Елена'}]}

    async with deck(api) as page:
        await page.locator('[data-tab=matches]').click()
        chats = page.locator('#matchesContainer')
        await chats.get_by_text('Елена').wait_for()
        await page.locator('[data-tab=explore]').click()
        failed = True
        await page.locator('[data-tab=matches]').click()
        await chats.get_by_text('Чаты недоступны', exact=False).wait_for()
        assert await chats.get_by_text('Елена').is_visible()
        failed = False
        await chats.locator('button').first.click()
        await chats.get_by_text('Чаты недоступны', exact=False).wait_for(state='hidden')
        await chats.get_by_text('Елена').wait_for()
