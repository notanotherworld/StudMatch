import io

import httpx
import pytest
import pytest_asyncio
from fastapi import FastAPI
from PIL import Image

from database.crud import get_user
from scripts.test_safe_gallery import A, B, C, seed
from scripts.test_webapp_gallery import gallery
from web.routers import webapp as api

URL = '/api/webapp/profile/photos'
urls = list(map(api.resolve_photo_url, [A, B, C]))
snapshot = dict(photos=urls, private=[False, True, False])


@pytest_asyncio.fixture
async def client(gallery):
    async with gallery() as db:
        owner = await seed(db, [A, B, C])

    async def session():
        async with gallery() as db:
            yield db

    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.get_db] = session
    app.dependency_overrides[api.get_current_student] = lambda: owner
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='https://test') as http:
        yield http


@pytest.mark.asyncio
async def test_reorder(client, gallery):
    for order in [[0, 0, 2], [1, 0, 2], [0, 1, 3], [0, 1]]:
        assert (await client.post(URL + '/reorder', json=dict(snapshot, order=order))).status_code == 409
    change = dict(snapshot, order=[2, 0, 1])
    assert (await client.post(URL + '/reorder', json=change)).status_code == 200
    assert (await client.post(URL + '/reorder', json=change)).status_code == 409
    async with gallery() as db:
        user = await get_user(db, 88)
        assert user.profile.photos == [C, A, B]
        assert user.profile.avatar_file_id == C
        assert user.privacy.private_photos == [B]


def picture():
    out = io.BytesIO()
    Image.new('RGB', (160, 80), 'blue').save(out, 'JPEG')
    return out.getvalue()


@pytest.mark.asyncio
async def test_decode(client):
    files = {'photo': ('fake.jpg', picture()[:-24], 'image/jpeg')}
    assert (await client.post(URL, files=files)).status_code == 400


@pytest.mark.asyncio
async def test_private_replace(client, gallery, tmp_path):
    import json
    files = {'photo': ('photo.jpg', picture() + b'private metadata', 'image/jpeg')}

    async def replace(state):
        return await client.post(URL + '/replace', files=files,
                                 data={'snapshot': json.dumps(state), 'index': 1})

    assert (await replace(dict(snapshot, private=[False]*3))).status_code == 409
    result = await replace(snapshot)
    assert result.status_code == 200
    new = result.json()['photos'][1]
    assert (await replace(snapshot)).status_code == 409
    assert b'private metadata' not in (tmp_path / new.split('/')[-1]).read_bytes()
    async with gallery() as db:
        user = await get_user(db, 88)
        assert user.profile.photos == [A, new, C]
        assert user.privacy.private_photos == [new]
        assert user.profile.avatar_file_id == A
        from bot.handlers.browse import _visible_photos
        assert await _visible_photos(db, 88, user.profile.photos) == [A, C]

@pytest.mark.asyncio
@pytest.mark.parametrize('action', ['crop', 'replace', 'move'])
async def test_gallery_browser(client, gallery, tmp_path, action):
    from scripts.test_campus_ui import mini_app
    raw = [dict(id=pid, url=url, is_private=pid == B, is_main=pid == A)
           for pid, url in zip([A, B, C], urls)]
    async with mini_app(photos=urls, raw_photos=raw) as (page, posts, _):
        async def submit(route):
            req = route.request
            response = await client.post(req.url, content=req.post_data_buffer,
                                         headers={'content-type': req.headers['content-type']})
            posts.append(response.status_code)
            await route.fulfill(status=response.status_code, json=response.json())

        await page.route('**/profile/photos/*', submit)
        await page.route('**/webapp/photo/*', lambda route: route.fulfill(body=picture(), content_type='image/jpeg'))
        await page.locator('.gallery-manage').click(timeout=3000)
        dialog = page.locator('dialog.gallery-tools')
        await dialog.locator('[data-slot="1"]').click()
        assert await dialog.locator('[data-left]').is_disabled()
        await dialog.locator('[data-cancel]').click()
        assert not posts
        await page.locator('.gallery-manage').click()
        await dialog.locator('[data-slot="1"]').click()
        if action == 'move':
            await dialog.locator('[data-right]').click()
        else:
            if action == 'replace':
                await dialog.locator('input[type=file]').set_input_files(
                    dict(name='new.jpg', mimeType='image/jpeg', buffer=picture()))
            else:
                await dialog.locator('[data-crop]').click()
                await dialog.locator('canvas').wait_for()
                await dialog.locator('[data-zoom]').fill('2')
            await dialog.locator('[data-save]').click()
        await dialog.wait_for(state='detached', timeout=5000)
        assert posts == [200]
    async with gallery() as db:
        user = await get_user(db, 88)
        if action == 'move':
            assert user.profile.photos == [A, C, B]
        else:
            new = user.profile.photos[1]
            assert user.privacy.private_photos == [new]
            with Image.open(tmp_path / new.split('/')[-1]) as image:
                assert image.size == ((40, 40) if action == 'crop' else (160, 80))
