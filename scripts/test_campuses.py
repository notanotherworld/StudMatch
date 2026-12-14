"""Университет в анкете отделён от фильтров поиска; никаких внешних сервисов."""

import io

import pytest
import pytest_asyncio
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database.crud import get_or_create_user, get_user, get_next_profile
from database.migrations import ensure_database_schema
from database.models import Base, User, University, UserPrivacy, Profile
from web.routers import webapp

pytestmark = pytest.mark.asyncio
API = "/api/webapp/"


@pytest_asyncio.fixture
async def campus(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock
    from bot.utils import dynamic_settings
    from web.utils import uploads

    monkeypatch.setattr(dynamic_settings, "get_system_setting", AsyncMock(return_value="false"))
    monkeypatch.setattr(webapp, "check_webapp_rate_limit", AsyncMock())
    monkeypatch.setattr(uploads, "UPLOAD_DIR", str(tmp_path / "uploads"))
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        db.add_all(
            [
                University(id=i, name=n, short_name=s, city="Москва", email_domains="", is_active=i != 12)
                for i, n, s in [
                    (8, "Мой институт", "МИ"),
                    (10, "Университет имени Пирогова", "РНИМУ"),
                    (12, "Пирогова закрытый", "РНИМУ-2"),
                ]
            ]
        )
        db.add(User(id=401, university_id=8))
        await db.commit()
    app = FastAPI()
    app.include_router(webapp.router)

    async def get_db():
        async with sessions() as db:
            yield db

    async def student(db=Depends(webapp.get_db)):
        return await get_user(db, 401)

    app.dependency_overrides[webapp.get_db] = get_db
    app.dependency_overrides[webapp.get_current_student] = student
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield client, sessions
    finally:
        await engine.dispose()


async def test_user_has_no_implicit_school(campus):
    _, sessions = campus
    async with sessions() as db:
        assert (await get_or_create_user(db, 900)).university_id is None
        assert (await get_or_create_user(db, 900, "nick")).university_id is None
        assert (await get_or_create_user(db, 401)).university_id == 8


async def test_directory_aliases_reset_and_pagination(campus):
    client, sessions = campus
    async with sessions() as db:
        (await db.get(University, 10)).aliases = "Пироговка, Второй Мед, РГМУ"
        await db.commit()
    for query in ("пИроГОВкА", "ВТОРОЙмед", "р.н.и.м.у.", "пирогова", "ргму"):
        response = await client.get(API + "universities", params={"q": query})
        assert response.status_code == 200
        rows = response.json()["items"]
        assert [x["id"] for x in rows] == [10]
        assert "email_domains" not in rows[0] and "Пироговка" in rows[0]["aliases"]
    pages = [
        (await client.get(API + "universities", params={"limit": 1, "offset": n})).json() for n in range(2)
    ]
    assert [page["has_more"] for page in pages] == [True, False]
    assert {page["items"][0]["id"] for page in pages} == {8, 10}
    assert (await client.get(API + "universities", params={"q": "%_"})).json()["items"] == []


@pytest.mark.parametrize("verified, extra, status, expected", [
    (False, {}, 200, 8),
    (False, {"clear_university": "true"}, 200, None),
    (True, {"clear_university": "true"}, 400, 8),
])
async def test_signup_existing_university(campus, verified, extra, status, expected):
    client, sessions = campus
    async with sessions() as db:
        (await db.get(User, 401)).email_verified = verified
        db.add(Profile(user_id=401, name="Анна", is_complete=False, avatar_file_id="pic"))
        await db.commit()
    data = dict(name="Анна", age=21, major="Право", year=4, preference="private", consent="true")
    assert (await client.post(API + "signup", data={**data, **extra})).status_code == status
    async with sessions() as db:
        assert (await db.get(User, 401)).university_id == expected


async def test_signup_selection_does_not_verify_and_cannot_override_verified(campus):
    client, sessions = campus
    data = dict(name="Анна", age=21, major="стомат", year=4, preference="private", consent="true")
    buf = io.BytesIO()
    Image.new("RGB", (40, 45), "blue").save(buf, "JPEG")
    for ident, expected in [(12, 400), (100, 400), (10, 200)]:
        resp = await client.post(
            API + "signup",
            data={**data, "university_id": ident},
            files={"photo": ("me.jpg", buf.getvalue(), "image/jpeg")},
        )
        assert resp.status_code == expected
    async with sessions() as db:
        owner = await get_user(db, 401)
        assert owner.university_id == 10 and not owner.email_verified
        assert owner.profile.major == "Стоматология" and not owner.profile.is_visible
    assert (await client.get(API + "profile")).json()["user"]["university_id"] == 10
    url = API + "profile"
    assert (await client.post(url, json={"university_id": 8})).is_success
    assert (await client.get(url)).json()["user"]["university_short"] == "МИ"
    async with sessions() as db:
        (await db.get(User, 401)).email_verified = True
        await db.commit()
    for bad in [None, 10]:
        assert (await client.post(url, json={"university_id": bad})).status_code in (400, 409)
    user = (await client.get(url)).json()["user"]
    assert user["university_id"] == 8 and user["university_locked"]


async def test_people_feed_exact_courses_aliases_and_reset(campus):
    client, sessions = campus
    async with sessions() as db:
        db.add(Profile(user_id=401, name="Кто ищет", year=3, major="Право", is_complete=True))
        (await db.get(University, 10)).aliases = "Пироговка, РГМУ"
        for uid, univ, year, major in [
            (1, 10, 2, "стоматологический факультет"),
            (2, 10, 4, "СТОМАТОЛОГИЯ"),
            (3, 10, 3, "Стоматология"),
            (4, 8, 2, "Стоматология"),
            (5, 10, 2, "Право"),
            (6, 10, 4, None),
            (7, 10, None, "Стоматология"),
            (9, 10, 2, "Стоматология"),
            (11, 10, 4, "Стоматология"),
            (13, 10, 2, "стомат"),
        ]:
            db.add(User(id=uid, university_id=univ, is_active=True))
            db.add(
                Profile(
                    user_id=uid,
                    name="Иван",
                    avatar_file_id="pic",
                    age=21,
                    year=year,
                    major=major,
                    is_complete=True,
                    is_visible=uid != 9,
                )
            )
        db.add(UserPrivacy(user_id=11, hide_course=True))
        await db.commit()
    url = API + "filters"
    assert (
        await client.post(url, json={"university_id": 10, "years": [4, 2, 4], "major": "стомат"})
    ).is_success
    saved = (await client.get(url)).json()
    assert saved["years"] == [2, 4] and saved["university_short"] == "РНИМУ"
    for bad in (
        {"years": [1, 7]},
        {"years": [True]},
        {"years": [0]},
        {"university_id": 12},
        {"university_id": 999},
    ):
        assert (await client.post(url, json=bad)).status_code in (400, 422)
    async with sessions() as db:
        viewer = await get_user(db, 401)
        assert viewer.university_id == 8 and viewer.profile.year == 3 and viewer.profile.major == "Право"
        seen = set()
        for _ in range(12):
            item = await get_next_profile(db, 401, exclude_ids=seen)
            if item is None:
                break
            seen.add(item.user_id)
        assert seen == {1, 2, 13}
    feed = (await client.get(API + "feed")).json()["profiles"]
    assert {row["user_id"] for row in feed} == {1, 2, 13}
    assert all(row["university"] == "РНИМУ" and row["year"] in (2, 4) for row in feed)
    networking = (await client.get(API + "career/feed")).json()["candidates"]
    assert {row["user_id"] for row in networking} == {1, 2, 13}
    by_alias = await client.get(API + "career/feed", params={"q": "ПИРОГОВКА"})
    assert {row["user_id"] for row in by_alias.json()["candidates"]} == {1, 2, 13}
    by_other = await client.get(API + "career/feed", params={"q": "Мой институт"})
    assert not by_other.json()["candidates"]
    assert (await client.post(url, json={"major": "мед"})).is_success
    assert {row["user_id"] for row in (await client.get(API + "feed")).json()["profiles"]} == {1, 2, 13}
    assert (await client.post(url, json={"major": "%_"})).is_success
    assert not (await client.get(API + "feed")).json()["profiles"]
    assert (await client.post(url, json={"university_id": None, "years": [], "major": "all"})).is_success
    reset = (await client.get(url)).json()
    assert reset["years"] == [] and reset["university_id"] is None and reset["major"] == "all"
    async with sessions() as db:
        item = await get_next_profile(db, 401, exclude_ids={1, 2, 3, 5, 6, 7, 9, 11, 13})
        assert item.user_id == 4
    assert (await client.post(url, json={"min_year": 2, "max_year": 3})).is_success
    assert (await client.get(url)).json()["years"] == [2, 3]


async def test_runtime_seed_preserves_existing_schools_and_admin_edits():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "CREATE TABLE universities (id INTEGER PRIMARY KEY, name TEXT, short_name TEXT, "
                    "city TEXT, email_domains TEXT, is_active BOOLEAN)"
                )
            )
            await conn.execute(
                text("INSERT INTO universities VALUES(71,'Старое название','РУДН','Москва','@test.local',1)")
            )
        await ensure_database_schema(engine)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        async with sessions() as db:
            rows = (await db.scalars(select(University))).all()
            assert len([u for u in rows if u.short_name == "РУДН"]) == 1
            assert (await db.get(University, 71)).email_domains == "@test.local"
            from database.campuses import search_universities

            # Название Долгопрудного содержит случайную подстроку «рудн».
            assert [u.id for u in await search_universities(db, "рудн")] == [71]
            assert [u.short_name for u in await search_universities(db, "долгопр")] == ["МФТИ"]
            assert len(await search_universities(db, "Петербург")) >= 3
            (item,) = await search_universities(db, "Пироговка")
            assert not item.email_domains
            item.aliases = "Другой"
            item.is_active = False
            await db.commit()
        await ensure_database_schema(engine)
        async with sessions() as db:
            assert not await search_universities(db, "Пироговка")
            assert (await db.get(University, item.id)).aliases == "Другой"
            assert len((await db.scalars(select(University))).all()) == len(rows)
    finally:
        await engine.dispose()


async def test_medical_group_includes_legacy_short_forms(campus):
    client, sessions = campus
    async with sessions() as db:
        db.add(Profile(user_id=401, name="Кто ищет", year=3, major="Право", is_complete=True))
        for uid, major in [
            (81, "стом"), (82, "Стомфак"), (83, "лечфак"), (84, "Педиатрия"), (85, "Медиа"),
            (86, "БИОЛОГИЯ"), (87, "биофак"), (88, "Микробиология"), (89, "Стоматология"),
        ]:
            db.add(User(id=uid, university_id=10))
            db.add(Profile(user_id=uid, name="Оля", year=2, age=21, major=major, avatar_file_id="pic",
                           is_complete=True, is_visible=True))
        await db.commit()
    for query, expected in [("стомат", {81, 82, 89}), ("мед", {81, 82, 83, 84, 89}),
                            ("Биология", {86, 87})]:
        assert (await client.post(API + "filters", json={"major": query})).is_success
        feed = (await client.get(API + "feed")).json()["profiles"]
        assert {p["user_id"] for p in feed} == expected
