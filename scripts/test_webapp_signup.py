"""Регистрация в Mini App: реальный multipart, БД и сохранение файла без Telegram."""
import io
from datetime import datetime

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database.models import Base, Profile, User
from web.routers import webapp
from web.utils import uploads

URL = "/api/webapp/signup"
FIELDS = {"name": " Оля ", "age": "20", "year": "3", "major": " Физика ",
          "preference": "private", "consent": "true"}


def photo():
    buf = io.BytesIO()
    Image.new("RGB", (40, 45), "blue").save(buf, "JPEG")
    return {"photo": ("photo.jpg", buf.getvalue(), "image/jpeg")}


@pytest_asyncio.fixture
async def mini(tmp_path, monkeypatch):
    folder = tmp_path / "avatars"
    monkeypatch.setattr(uploads, "UPLOAD_DIR", str(folder))
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'mini.db').as_posix()}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        db.add(User(id=401, consent_given=False))
        await db.commit()
    app = FastAPI()
    app.include_router(webapp.router)

    async def get_db():
        async with sessions() as db:
            yield db

    async def student():
        async with sessions() as db:
            return await db.get(User, 401)

    app.dependency_overrides[webapp.get_db] = get_db
    app.dependency_overrides[webapp.get_current_student] = student
    try:
        transport = ASGITransport(app=app, raise_app_exceptions=False)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            yield client, sessions, folder
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_signup_requires_consent_fields_and_a_real_photo(mini):
    client, sessions, folder = mini
    for bad in [{"consent": "false"}, {"age": "17"}, {"age": "61"}, {"major": "  "},
                {"year": "7"}, {"preference": "invalid"}, {"name": "О"}]:
        assert (await client.post(URL, data=FIELDS | bad, files=photo())).status_code in (400, 422)
    assert (await client.post(URL, data=FIELDS)).status_code in (400, 422)
    bad_file = {"photo": ("bad.jpg", b"not a photo", "image/jpeg")}
    assert (await client.post(URL, data=FIELDS, files=bad_file)).status_code in (400, 422)
    async with sessions() as db:
        assert not (await db.get(User, 401)).consent_given
        assert await db.scalar(select(Profile)) is None
    assert not list(folder.glob("*"))


@pytest.mark.asyncio
@pytest.mark.parametrize("pref", ["private", "female:all"])
async def test_signup_saves_once_and_is_available_to_bot(mini, pref):
    client, sessions, folder = mini
    res = await client.post(URL, data=FIELDS | {"preference": pref}, files=photo())
    assert res.status_code == 200 and res.json()["status"] == "ok"
    assert res.json()["is_complete"] is True
    assert (await client.post(URL, data=FIELDS | {"name": "Другая"}, files=photo())).status_code == 409
    async with sessions() as db:
        from database.crud import get_user
        u = await get_user(db, 401)
        assert u and u.consent_given and u.consent_at
        p = u.profile
        assert p and p.is_complete and p.is_visible is (pref != "private")
        assert (p.name, p.age, p.year, p.major) == ("Оля", 20, 3, "Физика")
        assert (p.gender, p.target_gender) == ((None, None) if pref == "private" else ("female", "all"))
        assert p.photos == [p.avatar_file_id] and not p.career_is_complete and not p.project_is_complete
        saved, = folder.iterdir()
        assert p.avatar_file_id == "/static/uploads/avatars/" + saved.name
        assert saved.read_bytes() == photo()["photo"][1]


@pytest.mark.asyncio
async def test_signup_keeps_existing_gallery_and_consent(mini):
    client, sessions, folder = mini
    async with sessions() as db:
        user = await db.get(User, 401)
        user.consent_given = True
        user.consent_at = datetime(2026, 1, 2)
        db.add(Profile(user_id=401, name="Оля", is_complete=False, is_visible=False,
                       photos=["tg1", "tg2"], avatar_file_id="tg1", career_is_complete=True))
        await db.commit()
    assert (await client.post(URL, data=FIELDS)).status_code == 200
    async with sessions() as db:
        assert (await db.get(User, 401)).consent_at == datetime(2026, 1, 2)
        p = (await db.scalars(select(Profile))).one()
        assert p.is_complete and p.career_is_complete and not p.is_visible
        assert p.photos == ["tg1", "tg2"] and p.avatar_file_id == "tg1"
    assert not list(folder.glob("*"))


@pytest.mark.asyncio
async def test_signup_db_failure_does_not_confirm_or_leave_file(mini, monkeypatch):
    from sqlalchemy.ext.asyncio import AsyncSession
    client, sessions, folder = mini

    async def fail(self):
        raise RuntimeError("write failed")

    monkeypatch.setattr(AsyncSession, "commit", fail)
    res = await client.post(URL, data=FIELDS, files=photo())
    assert res.status_code >= 500
    async with sessions() as db:
        assert not (await db.get(User, 401)).consent_given
        assert await db.scalar(select(Profile)) is None
    assert not list(folder.glob("*"))

@pytest.mark.asyncio
async def test_existing_invitation_credited_once_without_opening_chat(mini):
    client, sessions, _ = mini
    async with sessions() as db:
        db.add(User(id=402, superlike_balance=0))
        user = await db.get(User, 401)
        user.referrer_id = 402
        await db.commit()
    for status in (200, 409):
        assert (await client.post(URL, data=FIELDS, files=photo())).status_code == status
    async with sessions() as db:
        invited, friend = await db.get(User, 401), await db.get(User, 402)
        assert invited.referral_rewarded and invited.credits_balance == 30
        assert friend.credits_balance == 50 and friend.superlike_balance == 3
