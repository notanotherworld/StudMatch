import pytest
from fastapi import HTTPException
from database.crud import get_user
from database.models import UserPrivacy
from web.routers import webapp as api
from scripts.test_webapp_gallery import gallery

A, B, C = [f"AgACAgI_fake_image_00{i}" for i in range(3)]


async def seed(db, photos):
    user = await get_user(db, 88)
    p = user.profile
    p.photos, p.avatar_file_id = photos, photos[0]
    p.is_visible = p.is_complete = True
    db.add(UserPrivacy(user_id=88, private_photos=[B, "obsolete"]))
    await db.commit()
    return user


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [[], [C]])
async def test_delete_public(gallery, extra):
    async with gallery() as db:
        user = await seed(db, [A, B] + extra)
        await api.webapp_delete_profile_photo(api.PhotoDeleteRequest(index=0, photo_url=api.resolve_photo_url(A)), user, db)
    async with gallery() as db:
        u = await get_user(db, 88)
        assert u.profile.avatar_file_id == (C if extra else None)
        assert u.profile.photos == extra + [B]
        assert u.profile.is_visible == u.profile.is_complete == bool(extra)
        assert u.privacy.private_photos == [B]


@pytest.mark.asyncio
async def test_public_photo_restores_readiness_not_visibility(gallery):
    async with gallery() as db:
        u = await seed(db, [A,B])
        u.profile.age, u.profile.year, u.profile.major = 21, 2, 'Физика'
        await db.commit()
        await api.webapp_delete_profile_photo(api.PhotoDeleteRequest(index=0, photo_url=A), u, db)
        await api.webapp_set_primary_photo(api.PhotoSetPrimaryRequest(index=0, photo_url=B, confirm_public=True), u, db)
        assert u.profile.is_complete and not u.profile.is_visible


@pytest.mark.asyncio
async def test_identity_consent(gallery):
    async with gallery() as db:
        user = await seed(db, [A, B])
        for action, model in [(api.webapp_delete_profile_photo, api.PhotoDeleteRequest),
                              (api.webapp_set_primary_photo, api.PhotoSetPrimaryRequest)]:
            for url in [None, api.resolve_photo_url(A)]:
                with pytest.raises(HTTPException) as error:
                    await action(model(index=1, photo_url=url), user, db)
                assert error.value.status_code == 409
        data = dict(index=1, photo_url=api.resolve_photo_url(B))
        with pytest.raises(HTTPException):
            await api.webapp_set_primary_photo(api.PhotoSetPrimaryRequest(**data), user, db)
        await api.webapp_set_primary_photo(api.PhotoSetPrimaryRequest(**data, confirm_public=True), user, db)
    async with gallery() as db:
        u = await get_user(db, 88)
        assert u.profile.photos == [B, A]
        assert not u.privacy.private_photos


def test_bot_keyboard():
    from bot.keyboards.swipe import photo_privacy_keyboard
    button = photo_privacy_keyboard([B], [B]).inline_keyboard[0][0]
    assert "🔒" in button.text
    assert button.callback_data != photo_privacy_keyboard([A], [A]).inline_keyboard[0][0].callback_data


@pytest.mark.asyncio
async def test_private_main_ui(gallery):
    from scripts.test_campus_ui import mini_app
    async with gallery() as db:
        await seed(db, [A, B])
    urls = list(map(api.resolve_photo_url, [A, B]))
    raw = [dict(id=pid, url=url, is_private=pid == B, is_main=pid == A)
           for pid, url in zip([A, B], urls)]
    async with mini_app(photos=urls, raw_photos=raw) as (page, posts, _):
        async def submit(route):
            posts.append(route.request.post_data_json)
            async with gallery() as db:
                user = await get_user(db, 88)
                result = await api.webapp_set_primary_photo(api.PhotoSetPrimaryRequest(**posts[-1]), user, db)
            await route.fulfill(json=result)

        await page.route("**/photos/set-primary", submit)
        button = page.locator('.gallery-cell-primary-btn[data-primary-index="1"]')
        await page.evaluate("window.confirm = text => {window.question = text; return false}")
        await button.click()
        assert "всем" in (await page.evaluate("window.question || ''"))
        assert not posts
        await page.evaluate("window.confirm = () => true")
        async with page.expect_response("**/photos/set-primary"):
            await button.click()
        assert posts == [dict(index=1, photo_url=urls[1], confirm_public=True)]
    async with gallery() as db:
        assert (await get_user(db, 88)).profile.avatar_file_id == B


@pytest.mark.asyncio
async def test_hidden_first(gallery):
    from bot.handlers.browse import _visible_photos
    async with gallery() as db:
        await seed(db, [B])
    async with gallery() as db:
        user = await get_user(db, 88)
        assert not await _visible_photos(db, 88, [B])
        assert not await api._public_photo(db, user.profile)
        result = await api.webapp_get_privacy(user, db)
        assert result["photos"][0]["is_private"]
        assert not result["photos"][0]["is_main"]
        with pytest.raises(HTTPException):
            await api.webapp_toggle_photo_privacy(api.PhotoToggleRequest(photo_id=B), user, db)
        result = await api.webapp_toggle_photo_privacy(api.PhotoToggleRequest(photo_id=B, expected_private=True), user, db)
        assert result["private_photos"] == []


@pytest.mark.asyncio
async def test_removed_hidden_career_alias(gallery):
    async with gallery() as db:
        user = await seed(db, [A, B])
        user.profile.career_avatar_file_id = B
        await db.commit()
        await api.webapp_delete_profile_photo(api.PhotoDeleteRequest(index=1, photo_url=B), user, db)
    async with gallery() as db:
        user = await get_user(db, 88)
        assert not user.privacy.private_photos
        assert user.profile.career_avatar_file_id is None


@pytest.mark.asyncio
async def test_bot_replay(gallery, monkeypatch):
    from aiogram import Bot, Dispatcher
    from aiogram.types import Update
    from unittest.mock import AsyncMock
    from bot.handlers import settings
    from bot.keyboards.swipe import photo_privacy_keyboard
    from aiogram import Router
    router = Router()
    for handler in settings.router.callback_query.handlers:
        router.callback_query.handlers.append(handler)
    dp = Dispatcher()
    dp.include_router(router)
    bot = Bot('123456:offline')
    monkeypatch.setattr(Bot, '__call__', AsyncMock(return_value=True))
    callback = photo_privacy_keyboard([A, B], []).inline_keyboard[1][0].callback_data
    update = Update.model_validate(dict(update_id=22, callback_query={
        'id': '1', 'chat_instance': '1', 'data': callback,
        'from': dict(id=88, is_bot=False, first_name='Test'),
        'message': dict(message_id=7, date=1, chat=dict(id=88, type='private'))}))
    async with gallery() as db:
        user = await seed(db, [A, B])
    async with gallery() as db:
        user = await get_user(db, 88)
        await dp.feed_update(bot, update, user=user, db=db)
        assert B in user.privacy.private_photos
        assert 'изменилась' in Bot.__call__.call_args.args[0].text
    await bot.session.close()


@pytest.mark.asyncio
async def test_bot_keep_never_promotes_hidden(gallery):
    from unittest.mock import AsyncMock
    from bot.handlers.profile import _save_media_and_complete
    async with gallery() as db:
        user = await seed(db, [B])
        user.profile.avatar_file_id = None
        user.profile.is_complete = user.profile.is_visible = False
        await db.commit()
        state = AsyncMock()
        state.get_data.return_value = {"editing_media_from_settings": True}
        await _save_media_and_complete([B], None, AsyncMock(), state, user, db)
    async with gallery() as db:
        u = await get_user(db, 88)
        assert u.profile.avatar_file_id is None
        assert not u.profile.is_complete and not u.profile.is_visible


@pytest.mark.asyncio
async def test_gallery_http(gallery):
    import httpx
    from fastapi import FastAPI
    async with gallery() as db:
        await seed(db, [A, B])

    async def session():
        async with gallery() as db:
            yield db

    async def student():
        async with gallery() as db:
            return await get_user(db, 88)

    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.get_db] = session
    app.dependency_overrides[api.get_current_student] = student
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://test") as client:
        url = "/api/webapp/profile/photos"
        data = dict(index=0, photo_url=api.resolve_photo_url(A))
        res = await client.request("DELETE", url, json=data)
        assert res.status_code == 200 and res.json()["no_public_photo"] is True
        assert (await client.request("DELETE", url, json=data)).status_code == 409
        data.update(photo_url=api.resolve_photo_url(B))
        assert (await client.post(url + "/set-primary", json=data)).status_code == 409
        data.update(confirm_public=True)
        assert (await client.post(url + "/set-primary", json=data)).status_code == 200
    async with gallery() as db:
        user = await get_user(db, 88)
        assert not user.privacy.private_photos and user.profile.avatar_file_id == B
        assert not user.profile.is_visible
