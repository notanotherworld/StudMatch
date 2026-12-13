"""Проверки сохранения и показа галереи Mini App без реальных запросов к Telegram."""
import asyncio
import io
from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest
import pytest_asyncio
from fastapi import HTTPException, Request, UploadFile
from PIL import Image
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database.crud import get_user
from database.models import Base, Profile, User, UserPrivacy
from web.routers import webapp
from web.utils import uploads


@pytest_asyncio.fixture
async def gallery(tmp_path, monkeypatch):
    monkeypatch.setattr(uploads, "UPLOAD_DIR", str(tmp_path))
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'gallery.db').as_posix()}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with sessions() as db:
            db.add_all([User(id=88, is_active=True), Profile(user_id=88, name="Test", photos=[])])
            await db.commit()
        yield sessions
    finally:
        await engine.dispose()


def _image(width):
    file = io.BytesIO()
    Image.new("RGB", (width, 25), "blue").save(file, format="JPEG")
    file.seek(0)
    return UploadFile(filename=f"photo-{width}.jpg", file=file)


@pytest.mark.asyncio
async def test_gallery_roundtrip_preserves_bot_photos_and_visibility(gallery):
    photos = ["AgACAgI_fake_image_001", "AgACAgI_fake_image_002", "AgACAgI_fake_image_003"]
    async with gallery() as db:
        user = await get_user(db, 88)
        user.profile.photos = photos
        user.profile.avatar_file_id = photos[0]
        db.add(UserPrivacy(user_id=88, private_photos=[photos[1]]))
        await db.commit()
    async with gallery() as db:
        user = await get_user(db, 88)
        assert user.profile.photos == photos
        assert user.privacy.private_photos == [photos[1]]
        result = await webapp.webapp_upload_profile_photo(photo=_image(33), student=user, db=db)
        assert result["photos"] == [f"/api/webapp/photo/{p}" for p in photos] + [result["photo_url"]]
    async with gallery() as db:
        user = await get_user(db, 88)
        assert user.profile.photos == photos + [result["photo_url"]]
        assert user.profile.avatar_file_id == photos[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("existing_count, expected_saved", [(0, 3), (5, 1)])
async def test_concurrent_uploads_do_not_overwrite_gallery(gallery, tmp_path, existing_count, expected_saved):
    old = [f"AgACAgI_fake_image_{i:03d}" for i in range(existing_count)]
    async with gallery() as db:
        user = await get_user(db, 88)
        user.profile.photos = old
        user.profile.avatar_file_id = old[0] if old else None
        await db.commit()
    barrier = asyncio.Barrier(3)

    async def upload(i):
        async with gallery() as db:
            user = await get_user(db, 88)
            await barrier.wait()  # Все запросы уже получили прежнюю анкету.
            try:
                return await webapp.webapp_upload_profile_photo(photo=_image(20 + i), student=user, db=db)
            except HTTPException as exc:
                assert exc.status_code == 400 and "максимум 6" in exc.detail
                return None

    responses = await asyncio.gather(*(upload(i) for i in range(3)))
    added = [r["photo_url"] for r in responses if r]
    assert len(set(added)) == expected_saved
    assert len(list(tmp_path.glob("*.jpg"))) == expected_saved
    async with gallery() as db:
        profile = (await get_user(db, 88)).profile
        assert len(profile.photos) == len(old) + expected_saved
        assert profile.photos[:len(old)] == old
        assert set(profile.photos[len(old):]) == set(added)
        assert profile.avatar_file_id == profile.photos[0]


@pytest.mark.asyncio
async def test_gallery_proxy_recovers_transient_failures(tmp_path, monkeypatch):
    # По одной ошибке на поиск, скачивание и HTTP 200 с обрезанным JPEG.
    ids = [f"AgACAgI_photo_test_{i}" for i in range(4)]
    images = {key: _image(40 + i).file.read() for i, key in enumerate(ids)}
    failed = set()

    @asynccontextmanager
    async def get(url, **kwargs):
        lookup = "getFile?" in url
        key = url.rsplit("=", 1)[-1] if lookup else url.rsplit("/", 1)[-1]
        if key == ids[1] and lookup and key not in failed:
            failed.add(key)
            raise asyncio.TimeoutError
        if key == ids[2] and not lookup and key not in failed:
            failed.add(key)
            yield SimpleNamespace(status=503, headers={})
            return
        if key == ids[3] and not lookup and key not in failed:
            failed.add(key)

            async def incomplete():
                return images[key][:-20]

            yield SimpleNamespace(status=200, headers={"Content-Type": "image/jpeg"}, read=incomplete)
            return

        async def metadata():
            return {"ok": True, "result": {"file_path": f"photos/{key}"}}

        async def read():
            return images[key]

        yield SimpleNamespace(status=200, json=metadata, headers={"Content-Type": "image/jpeg"}, read=read)

    @asynccontextmanager
    async def session():
        yield SimpleNamespace(get=get)

    monkeypatch.setattr(webapp, "PHOTO_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(webapp, "settings", SimpleNamespace(all_bot_tokens=["test"]))
    monkeypatch.setattr(webapp.aiohttp, "ClientSession", session)
    request = Request({"type": "http", "client": ("127.0.0.1", 12345)})
    results = await asyncio.gather(*(webapp.webapp_photo_proxy(key, request) for key in ids))
    assert [r.status_code for r in results] == [200] * len(ids)
    assert [r.body for r in results] == list(images.values())
    assert len(list(tmp_path.glob("*.jpg"))) == len(ids)

@pytest.mark.asyncio
async def test_gallery_proxy_only_fetches_same_image_once(tmp_path, monkeypatch):
    calls = []
    image = _image(31).file.read()

    @asynccontextmanager
    async def get(url, **kwargs):
        calls.append("lookup" if "getFile?" in url else "download")
        await asyncio.sleep(0)

        async def metadata():
            return {"ok": True, "result": {"file_path": "photos/image.jpg"}}

        async def read():
            return image

        yield SimpleNamespace(status=200, json=metadata, headers={}, read=read)

    @asynccontextmanager
    async def session():
        yield SimpleNamespace(get=get)

    monkeypatch.setattr(webapp, "PHOTO_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(webapp, "settings", SimpleNamespace(all_bot_tokens=["test"]))
    monkeypatch.setattr(webapp.aiohttp, "ClientSession", session)
    request = Request({"type": "http", "client": ("127.0.0.1", 12345)})
    results = await asyncio.gather(*(
        webapp.webapp_photo_proxy("AgACAgI_same_gallery_image", request) for _ in range(3)
    ))
    assert all(r.status_code == 200 for r in results)
    assert calls == ["lookup", "download"]
    assert next(tmp_path.glob("*.jpg")).read_bytes() == image


def test_gallery_accepts_padded_jpeg_but_rejects_missing_end_marker(tmp_path):
    jpeg = _image(47).file.read()
    padded = jpeg + b"\x00"
    cache = tmp_path / "padded.jpg"
    cache.write_bytes(padded)
    with Image.open(cache) as image:
        image.load()
        assert image.width == 47
    assert webapp._gallery_image_type(padded) == "image/jpeg"
    assert webapp._gallery_image_type(str(cache)) == "image/jpeg"
    assert webapp._gallery_image_type(jpeg[:-2]) is None


@pytest.mark.asyncio
async def test_gallery_replaces_truncated_cached_photo(tmp_path, monkeypatch):
    import hashlib

    key = "AgACAgI_cached_test_001"
    image = _image(47).file.read()
    cache = tmp_path / (hashlib.md5(key.encode()).hexdigest() + ".jpg")
    cache.write_bytes(image[:-20])  # Старый кэш мог прерваться до конца JPEG.
    calls = []

    async def fetch(session, url, *, download):
        calls.append(download)
        return (image, "image/jpeg") if download else "photos/restored.jpg"

    monkeypatch.setattr(webapp, "PHOTO_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(webapp, "settings", SimpleNamespace(all_bot_tokens=["test"]))
    monkeypatch.setattr(webapp, "_telegram_photo_get", fetch)
    request = Request({"type": "http", "client": ("127.0.0.1", 12345)})
    response = await webapp.webapp_photo_proxy(key, request)
    assert cache.read_bytes() == image
    assert response.status_code == 200
    cached = await webapp.webapp_photo_proxy(key, request)
    assert cached.status_code == 200 and calls == [False, True]


@pytest.mark.asyncio
async def test_unavailable_photo_is_not_a_successful_puzzle_redirect(tmp_path, monkeypatch):
    async def unavailable(*args, **kwargs):
        return None

    monkeypatch.setattr(webapp, "PHOTO_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(webapp, "settings", SimpleNamespace(all_bot_tokens=["test"]))
    monkeypatch.setattr(webapp, "_telegram_photo_get", unavailable)
    request = Request({"type": "http", "client": ("127.0.0.1", 12345)})
    response = await webapp.webapp_photo_proxy("AgACAgI_gallery_offline", request)
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"
    assert "location" not in response.headers
    assert not list(tmp_path.iterdir())
