"""Каталог вузов: реальные формы, шаблон, CSRF и отдельная SQLite без внешних сервисов."""
import re
from datetime import datetime, timedelta, timezone

import pytest
import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database.models import Admin, AdminAuditLog, Base, Profile, University, User
from web.routers.admin import universities

URL = "/admin/universities"
pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def catalog():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    admin = Admin(id=1, login="test-admin", password_hash="unused")
    async with sessions() as db:
        db.add(admin)
        await db.commit()

    async def get_db():
        async with sessions() as db:
            yield db

    app = FastAPI()
    app.include_router(universities.router, prefix="/admin")
    app.dependency_overrides[universities.get_db] = get_db
    app.dependency_overrides[universities.get_current_admin] = lambda: admin
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test",
                           cookies={"admin_token": "test-session"}) as client:
        yield client, sessions, engine
    await engine.dispose()


def school(key, **kwargs):
    return University(id=key, name=f"Школа {key}", short_name=f"Ш{key}", city="Тула",
                      email_domains="@school.test", **kwargs)


async def test_stats_by_current_school_and_new_signup_cohort(catalog, monkeypatch):
    client, sessions, engine = catalog
    now = datetime(2026, 8, 20, 12, 30, tzinfo=timezone.utc)
    day = now - timedelta(hours=24)
    week = now - timedelta(days=7)
    earlier = timedelta(seconds=1)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(universities, "datetime", Clock, raising=False)
    async with sessions() as db:
        db.add_all([
            school(1), school(2, is_active=False), school(3),
            User(id=11, university_id=1, created_at=week, last_active_at=day,
                 profile=Profile(name="PrivateName", is_complete=True, is_visible=False)),
            User(id=12, university_id=1, created_at=week - earlier, last_active_at=day - earlier,
                 email_verified=True, profile=Profile(is_complete=True, updated_at=now)),
            User(id=13, university_id=1, created_at=now, last_active_at=None),
            User(id=14, university_id=1, created_at=week - earlier, last_active_at=week,
                 profile=Profile(is_complete=False, career_is_complete=True)),
            User(id=15, university_id=1, created_at=now, last_active_at=now,
                 is_fake=True, profile=Profile(is_complete=True)),
            User(id=21, university_id=2, created_at=week - earlier, last_active_at=week - earlier),
            User(id=31, university_id=None, created_at=day, last_active_at=now,
                 tg_username="private_handle", profile=Profile(is_complete=True)),
            # SQLite без FK: неизвестный вуз не должен потеряться или стать отдельным вузом.
            User(id=32, university_id=999, created_at=week - earlier, last_active_at=now + earlier),
        ])
        await db.commit()

    selects = []

    def record_select(conn, cursor, statement, params, context, many):
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", record_select)
    try:
        response = await client.get(URL)
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", record_select)
    assert response.status_code == 200
    assert len(selects) <= 2
    html = response.text
    assert "Текущий вуз" in html and "Без вуза" in html
    assert "24 часа" in html and "7 дней" in html and "UTC" in html
    assert "private_handle" not in html and "PrivateName" not in html
    # Всего и с анкетой; новые и из них с анкетой; активные за сутки и неделю.
    rows = re.findall(r"<tr\b[^>]*>(.*?)</tr>", html, re.S)
    counts = [[int(v) for v in re.findall(r"<td\b[^>]*>\s*(\d+)\s*</td>", row)] for row in rows]
    assert [values for values in counts if values] == [
        [4, 2, 2, 1, 1, 3], [1, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0], [2, 1, 1, 1, 1, 1],
    ]


def form(html, action):
    match = re.search(rf'<form\b[^>]*action="{re.escape(URL + action)}"[^>]*>(.*?)</form>', html, re.S)
    assert match, f"Нет формы {action}"
    return match.group(1)


def csrf(html, action):
    match = re.search(r'name="csrf_token" value="([^"]+)"', form(html, action))
    assert match, f"Нет CSRF в форме {action}"
    return match[1]


def redirected(response, result="success"):
    assert response.status_code == 302
    assert response.headers["location"].startswith(f"{URL}?{result}=")


async def test_create_without_domains_and_toggle(catalog):
    client, sessions, _ = catalog
    html = (await client.get(URL)).text
    assert "Без вуза" in html
    data = {"name": " Академия ", "short_name": " АК ", "city": " Тула ",
            "aliases": ' АКА, , Академия «Наука», ака, <script>bad()</script>, "тест" '}
    assert (await client.post(URL + "/create", data=data)).status_code == 403
    data["csrf_token"] = csrf(html, "/create")
    redirected(await client.post(URL + "/create", data=data))
    fields = form(html, "/create")
    assert 'name="aliases"' in fields
    assert not re.search(r'<input[^>]*name="email_domains"[^>]*required', fields)
    async with sessions() as db:
        uni = (await db.scalars(select(University))).one()
        assert (uni.name, uni.short_name, uni.city) == ("Академия", "АК", "Тула")
        assert uni.aliases == 'АКА,Академия «Наука»,<script>bad()</script>,"тест"'
        assert uni.is_active and uni.email_domains == ""
    html = (await client.get(URL)).text
    assert "&lt;script&gt;bad()&lt;/script&gt;" in html and "<script>bad()" not in html
    path = f"/{uni.id}/toggle"
    assert (await client.post(URL + path)).status_code == 403
    redirected(await client.post(URL + path, data={"csrf_token": csrf(html, path)}))
    async with sessions() as db:
        assert not (await db.get(University, uni.id)).is_active
        actions = (await db.scalars(select(AdminAuditLog.action).where(AdminAuditLog.admin_id == 1))).all()
        assert sorted(actions) == ["create_university", "toggle_university"]


async def test_edit_existing_aliases_can_clear_without_changing_domains(catalog):
    client, sessions, _ = catalog
    async with sessions() as db:
        db.add(school(5, aliases='Пять,Школа "5"', is_active=False))
        await db.commit()
    html = (await client.get(URL, params={"error": "<img src=x>"})).text
    assert "&lt;img src=x&gt;" in html and "<img src=x>" not in html
    path = "/5/edit"
    assert (await client.post(URL + path, data={"aliases": "новые"})).status_code == 403
    fields = form(html, path)
    assert 'name="aliases"' in fields and 'value="Пять,Школа &#34;5&#34;"' in fields
    token = csrf(html, path)
    for value, expected in [(" Пятая, 5-я ", "Пятая,5-я"), ("", None)]:
        redirected(await client.post(URL + path, data={"csrf_token": token, "aliases": value}))
        async with sessions() as db:
            uni = await db.get(University, 5)
            assert uni.aliases == expected
            assert not uni.is_active and uni.email_domains == "@school.test"
            assert uni.name == "Школа 5" and uni.city == "Тула"
    html = (await client.get(URL)).text
    assert "None" not in form(html, path)
    redirected(await client.post(URL + "/999/edit", data={"csrf_token": token, "aliases": "x"}), "error")
    async with sessions() as db:
        actions = (await db.scalars(select(AdminAuditLog.action))).all()
        assert actions == ["edit_university", "edit_university"]


async def test_domains_require_explicit_confirmation_only_when_adding(catalog):
    client, sessions, _ = catalog
    html = (await client.get(URL)).text
    data = {"name": "Школа", "short_name": "Ш", "city": "Тула", "aliases": "@alias.test",
            "email_domains": " @Example.test, @dept.Example.test, @example.test ",
            "csrf_token": csrf(html, "/create")}
    redirected(await client.post(URL + "/create", data=data), "error")
    assert 'name="domains_confirmed"' in form(html, "/create")
    data["domains_confirmed"] = "on"
    for value in ("student@site.test", "@*.test", "@site..test", "@site.test,@bad"):
        redirected(await client.post(URL + "/create", data={**data, "email_domains": value}), "error")
    redirected(await client.post(URL + "/create", data=data))
    async with sessions() as db:
        uni = (await db.scalars(select(University))).one()
        assert uni.email_domains == "@example.test,@dept.example.test"
    path = f"/{uni.id}/edit"
    html = (await client.get(URL)).text
    assert 'name="domains_confirmed"' in form(html, path)
    token = csrf(html, path)
    data = {"csrf_token": token, "aliases": "Новый", "email_domains": "@other.test"}
    redirected(await client.post(URL + path, data=data), "error")
    async with sessions() as db:
        saved = await db.get(University, uni.id)
        assert (saved.aliases, saved.email_domains) == ("@alias.test", uni.email_domains)
    redirected(await client.post(URL + path, data={**data, "email_domains": uni.email_domains}))
    redirected(await client.post(URL + path, data={"csrf_token": token, "email_domains": ""}))
    async with sessions() as db:
        saved = await db.get(University, uni.id)
        assert saved.email_domains == "" and saved.aliases == "Новый"


@pytest.mark.parametrize("verified", [True, False])
async def test_delete_is_all_or_nothing_and_cleans_filters(catalog, verified):
    client, sessions, _ = catalog
    async with sessions() as db:
        db.add_all([
            school(1), school(2),
            User(id=10, university_id=1, email_verified=verified),
            User(id=11, university_id=1, profile=Profile(filter_university_id=2)),
            User(id=12, university_id=2, email_verified=True, profile=Profile(filter_university_id=1)),
        ])
        await db.commit()
    path = "/1/delete"
    html = (await client.get(URL)).text
    assert (await client.post(URL + path)).status_code == 403
    data = {"csrf_token": csrf(html, path)}
    redirected(await client.post(URL + "/999/delete", data=data), "error")
    response = await client.post(URL + path, data=data)
    redirected(response, "error" if verified else "success")
    async with sessions() as db:
        assert ((await db.get(University, 1)) is not None) is verified
        assert (await db.get(User, 10)).email_verified is verified
        expected = 1 if verified else None
        assert (await db.get(User, 10)).university_id == expected
        assert (await db.get(User, 11)).university_id == expected
        assert (await db.get(User, 12)).university_id == 2
        filters = await db.scalars(select(Profile.filter_university_id).order_by(Profile.user_id))
        assert filters.all() == [2, expected]
        actions = (await db.scalars(select(AdminAuditLog.action))).all()
        assert actions == ([] if verified else ["delete_university"])
