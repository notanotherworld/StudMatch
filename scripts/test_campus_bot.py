"""Вузы и фильтры в Telegram: локальная БД и перехват исходящих сообщений."""
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from aiogram import Bot, Dispatcher
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bot.handlers import auth, browse, profile, settings, start
from bot.middlewares import auth as auth_middleware
from database.crud import get_next_profile, get_user
from database.models import Base, InterestTag, Profile, Project, University, User

pytestmark = pytest.mark.asyncio


async def test_captions_never_invent_a_campus():
    user = User(id=202, university=None, profile=Profile(name="Анна", year=2))
    project = Project(user=user, title="Тест", stage="idea", conditions="exp", pitch="Текст",
                              description="Проект", required_roles=[], demo_url=None, pitchdeck_url=None)
    for campus, expected in [(None, ""), (University(short_name="А&Б"), "А&amp;Б")]:
        user.university = campus
        person = await browse._build_profile_caption(user.profile, {}, user=user)
        team = browse._build_project_caption(project)
        for caption in (person, team):
            assert "РУДН" not in caption and "(," not in caption
            assert expected in caption and "2 курс" in caption


async def test_unknown_email_does_not_advertise_a_fixed_domain(monkeypatch):
    monkeypatch.setattr(auth, "is_email_verification_enabled", AsyncMock(return_value=True))
    monkeypatch.setattr(auth, "_get_cooldown_ttl", AsyncMock(return_value=0))
    monkeypatch.setattr(auth, "find_university_by_email", AsyncMock(return_value=None))
    msg = AsyncMock(text="user@unknown.example")
    await auth.process_email(msg, AsyncMock(), User(id=202), AsyncMock())
    reply = msg.answer.await_args.args[0].lower()
    assert "домен" in reply and "рудн" not in reply and "rudn" not in reply and "/menu" in reply


@pytest_asyncio.fixture
async def chat(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'campus.db').as_posix()}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        for idx in range(10, 23):
            campus = University(id=idx, name=f"Университет {idx}", short_name=f"У&{idx}",
                                city="Москва", email_domains="", is_active=idx != 22)
            if idx in (21, 22):
                campus.aliases = "Медакадемия, медвуз"
            db.add(campus)
        db.add(InterestTag(id=73, name="Кино"))
        db.add(User(id=202, consent_given=True, university_id=10,
                    profile=Profile(name="Анна", major="Физика", is_complete=True, is_visible=False,
                                    photos=["avatar"], avatar_file_id="avatar")))
        await db.commit()

    monkeypatch.setattr(auth_middleware, "AsyncSessionLocal", sessions)
    dp = Dispatcher()
    # Не привязываем глобальные роутеры к конкретному тестовому Dispatcher.
    for observer in (dp.message, dp.callback_query):
        observer.middleware(auth_middleware.AuthMiddleware())
        for router in (start.router, auth.router, profile.router, browse.router, settings.router):
            observer.handlers.extend(router.observers[observer.event_name].handlers)
    bot = Bot(token="123456:offline")
    requests = AsyncMock(return_value=True)
    monkeypatch.setattr(bot.session, "make_request", requests)
    sender = {"id": 202, "first_name": "Анна", "is_bot": False}
    message = {"message_id": 1, "date": 1, "chat": {"id": 202, "type": "private"}, "from": sender}

    async def send(text=None, *, click=None):
        requests.reset_mock()
        if click:
            event = {"callback_query": {"id": "1", "chat_instance": "2", "from": sender,
                                        "data": click, "message": dict(message, text="Кнопки")}}
        else:
            event = {"message": dict(message, text=text)}
        await dp.feed_raw_update(bot, dict(event, update_id=1))
        replies = [call.args[1] for call in requests.await_args_list]
        assert replies, click or text
        labels = {button.callback_data: button.text for reply in replies
                  for row in getattr(getattr(reply, "reply_markup", None), "inline_keyboard", [])
                  for button in row}
        content = "\n".join(getattr(reply, "text", None) or getattr(reply, "caption", None) or ""
                            for reply in replies)
        return content, labels

    try:
        yield send, sessions
    finally:
        await bot.session.close()
        await engine.dispose()


async def university_step(send):
    await send(click="settings:edit_profile")
    await send("Мария")
    await send(click="age:24")
    text, buttons = await send(click="year:4")
    assert "вуз" in text.lower() and "campus:skip" in buttons
    return buttons


async def finish_edit(send):
    await send("  Физика   плазмы  ")
    await send(click="interest:73")
    await send(click="interest:done")
    await send("Люблю учиться и путешествовать.")
    await send(click="gender:female")
    await send(click="target_gender:all")
    return await send(click="media:keep_existing")


async def test_edit_by_alias_and_cancel_then_save_hidden(chat):
    send, sessions = chat
    buttons = await university_step(send)
    assert "campus:page:1" in buttons
    _, more = await send(click="campus:page:1")
    assert "campus:page:0" in more
    _, found = await send("Медвуз")
    assert "campus:21" in found and "campus:22" not in found and "campus:10" not in found
    text, _ = await send(click="campus:21")
    assert "У&amp;21" in text and "направление" in text.lower()
    await send(click="profile:cancel")
    async with sessions() as db:
        user = await get_user(db, 202)
        assert user.university_id == 10 and user.profile.name == "Анна"
    await university_step(send)
    await send("Медакадемия")
    await send(click="campus:21")
    caption, _ = await finish_edit(send)
    assert "У&amp;21" in caption and "У&amp;10" not in caption
    async with sessions() as db:
        user = await get_user(db, 202)
        assert user.university_id == 21 and not user.email_verified
        assert user.profile.major == "Физика плазмы" and not user.profile.is_visible


@pytest.mark.parametrize("verified", [True, False])
async def test_skip_preserves_existing_university_and_blocks_invalid_choice(chat, verified):
    send, sessions = chat
    async with sessions() as db:
        user = await get_user(db, 202)
        user.email_verified = verified
        await db.commit()
    buttons = await university_step(send)
    if verified:
        assert not any(key.startswith("campus:") and key != "campus:skip" for key in buttons)
    alert, _ = await send(click="campus:21" if verified else "campus:22")
    assert alert.strip()
    await send(click="campus:skip")
    await finish_edit(send)
    async with sessions() as db:
        user = await get_user(db, 202)
        assert user.university_id == 10 and user.profile.name == "Мария" and not user.profile.is_visible


async def test_save_rechecks_university_after_verification(chat):
    send, sessions = chat
    await university_step(send)
    await send(click="campus:21")
    async with sessions() as db:
        user = await get_user(db, 202)
        user.email_verified = True
        await db.commit()
    _, buttons = await finish_edit(send)
    assert "campus:skip" in buttons
    async with sessions() as db:
        user = await get_user(db, 202)
        assert user.university_id == 10 and user.profile.name == "Анна"



async def test_people_filters_are_exact_and_independent_of_verified_campus(chat):
    send, sessions = chat
    async with sessions() as db:
        viewer = await get_user(db, 202)
        viewer.email_verified = True
        viewer.profile.filter_min_year, viewer.profile.filter_max_year = 5, 6
        for uid, school, year, major in (
            (301, 21, 2, "Стоматология"), (302, 21, 4, "Стоматология"),
            (303, 21, 3, "Стоматология"), (304, 10, 4, "Стоматология"), (305, 21, 4, "Физика"),
        ):
            db.add(User(id=uid, university_id=school, profile=Profile(
                name=str(uid), major=major, year=year, age=21, avatar_file_id="pic", is_visible=True, is_complete=True,
            )))
        await db.commit()
    _, controls = await send(click="settings:filters")
    assert "filter:edit_university" in controls and "5, 6" in controls["filter:edit_year"]
    await send(click="filter:edit_university")
    _, results = await send("медвуз")
    assert "filter_campus:21" in results and "filter_campus:22" not in results
    await send(click="filter_campus:21")
    await send(click="filter:edit_major")
    await send("  стомат  ")
    _, years = await send(click="filter:edit_year")
    assert "✅" in years["filter_year:5"] and "✅" in years["filter_year:6"]
    for value in (5, 6, 4, 2):
        _, years = await send(click=f"filter_year:{value}")
    assert "✅" in years["filter_year:2"] and "✅" not in years["filter_year:3"]
    assert "✅" in years["filter_year:4"] and "filter_year:apply" in years
    await send(click="filter_year:apply")
    await send(click="filter:edit_age")
    await send(click="filter_set_age:custom")
    text, _ = await send("20-24")
    assert "2, 4" in text and "У&amp;21" in text and "Стоматология" in text
    async with sessions() as db:
        viewer = await get_user(db, 202)
        p = viewer.profile
        assert viewer.university_id == 10 and viewer.email_verified and not p.is_visible
        assert p.filter_university_id == 21 and p.filter_major == "Стоматология"
        assert (p.filter_years, p.filter_min_year, p.filter_max_year) == ("2,4", 1, 6)
        first = await get_next_profile(db, 202)
        second = await get_next_profile(db, 202, exclude_ids=[first.user_id])
        assert {first.user_id, second.user_id} == {301, 302}
        assert await get_next_profile(db, 202, exclude_ids=[301, 302]) is None


async def test_age_filter_rejects_bad_input(chat):
    send, sessions = chat
    await send(click="filter_set_age:18:24")
    await send(click="filter_set_age:17:20")
    await send(click="filter_set_age:custom")
    for value in ("26-20", "17-24", "18-61"):
        await send(text=value)
        async with sessions() as db:
            profile = (await get_user(db, 202)).profile
            assert (profile.filter_min_age, profile.filter_max_age) == (18, 24)
    await send(text="59–60")
    async with sessions() as db:
        profile = (await get_user(db, 202)).profile
        assert (profile.filter_min_age, profile.filter_max_age) == (59, 60)


async def test_reset_filters_clears_exact_and_legacy_values(chat):
    send, sessions = chat
    async with sessions() as db:
        p = (await get_user(db, 202)).profile
        p.filter_university_id, p.filter_major, p.filter_years = 21, "Физика", "2,4"
        p.filter_min_year, p.filter_max_year = 3, 5
        p.target_gender = "male"
        p.filter_min_age, p.filter_max_age = 20, 24
        await db.commit()
    await send(click="filter:reset")
    async with sessions() as db:
        p = (await get_user(db, 202)).profile
        assert p.filter_university_id is None and p.filter_major is None and p.filter_years is None
        assert (p.filter_min_year, p.filter_max_year, p.filter_min_age, p.filter_max_age) == (1, 6, 18, 60)
        assert p.target_gender == "all"


async def test_filter_back_abandons_drafts_and_any_clears_each_value(chat):
    send, sessions = chat
    async with sessions() as db:
        p = (await get_user(db, 202)).profile
        p.filter_university_id, p.filter_major, p.filter_years = 21, "Физика", "2,4"
        await db.commit()
    await send(click="filter:edit_year")
    await send(click="filter_year:3")
    text, _ = await send(click="settings:filters")
    assert "2, 4" in text and "2, 3, 4" not in text
    await send(click="filter:edit_university")
    alert, _ = await send(click="filter_campus:22")
    assert alert.strip()
    text, _ = await send(click="settings:filters")
    assert "У&amp;21" in text
    await send(click="filter:edit_major")
    await send(click="settings:filters")
    await send(click="filter:edit_year")
    await send(click="filter_year:all")
    await send(click="filter:edit_major")
    await send(click="filter_set_major:all")
    await send(click="filter:edit_university")
    await send(click="filter_campus:all")
    async with sessions() as db:
        p = (await get_user(db, 202)).profile
        assert p.filter_university_id is None and p.filter_major is None and p.filter_years is None
        assert (p.filter_min_year, p.filter_max_year) == (1, 6)
