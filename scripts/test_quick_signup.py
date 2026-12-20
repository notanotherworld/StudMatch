"""Регистрация в Telegram: настоящий FSM, временная БД, без обращений в сеть."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from aiogram.filters import CommandObject
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import StorageKey
from aiogram.fsm.storage.memory import MemoryStorage
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bot.handlers import profile, start
from bot.states.fsm import ConsentState, ProfileState
from database.models import Base, User, Profile, University


@pytest_asyncio.fixture
async def signup(tmp_path):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'signup.db').as_posix()}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        user = User(id=202, consent_given=True, profile=None)
        db.add(user)
        db.add(University(id=52, name="Университет наук", short_name="У&Н", city="Омск", email_domains=""))
        await db.commit()
        state = FSMContext(storage=MemoryStorage(), key=StorageKey(bot_id=10, chat_id=202, user_id=202))
        sender = SimpleNamespace(first_name="Анна", is_bot=False, id=202)
        msg = AsyncMock(from_user=sender, text="/start", photo=None, video=None, video_note=None, document=None)
        cb = AsyncMock(message=msg, from_user=sender)
        yield msg, cb, state, user, db
    await engine.dispose()


def buttons(msg):
    return [b for row in msg.answer.await_args.kwargs["reply_markup"].inline_keyboard for b in row]


def command():
    return CommandObject(prefix="/", command="start", args=None)


@pytest.mark.asyncio
@pytest.mark.parametrize("choice, visible", [("signup:female:all", True), ("signup:private", False)])
async def test_quick_signup_and_features(signup, choice, visible):
    msg, cb, state, user, db = signup
    await start.cmd_start(msg, command(), state, user, db)
    assert "1 из 7" in msg.answer.await_args.args[0]
    assert any(b.callback_data == "signup:name" and "Анна" in b.text for b in buttons(msg))
    await profile.use_telegram_name(cb, state)
    assert (await state.get_data())["name"] == "Анна"
    assert not any(b.callback_data == "age:17" for b in buttons(msg))
    cb.data = "age:20"
    await profile.process_age_callback(cb, state)
    cb.data = "year:2"
    await profile.process_year(cb, state, user, db)
    await start.cmd_start(msg, command(), state, user, db)
    await start.cmd_start(msg, CommandObject(prefix="/", command="start", args="signup"), state, user, db)
    assert "4 из 7" in msg.answer.await_args.args[0] and (await state.get_data())["year"] == 2
    assert "campus:52" in {b.callback_data for b in buttons(msg)}
    cb.data = "campus:52"
    await profile.select_university(cb, state, user, db)
    assert "5 из 7" in msg.answer.await_args.args[0] and "У&amp;Н" in msg.answer.await_args.args[0]
    assert user.university_id is None
    msg.text = "Физика"
    await profile.process_major(msg, state, db)
    assert choice in [b.callback_data for b in buttons(msg)]
    cb.data = choice
    await profile.signup_preferences(cb, state)
    assert await state.get_state() == ProfileState.waiting_photo.state
    cb.data = choice.replace("signup:", "signup:save:")
    await profile.process_media_done_callback(cb, state, user, db)
    assert await db.scalar(select(Profile)) is None
    msg.photo = [SimpleNamespace(file_id="photo-1")]
    await profile.process_media_upload(msg, state, user, db)
    await start.cmd_menu(msg, user, state, db)
    assert buttons(msg)[0].callback_data == cb.data
    assert await db.scalar(select(Profile)) is None
    msg.answer.reset_mock()
    await profile.process_media_done_callback(cb, state, user, db)
    assert await state.get_state() is None
    saved = (await db.scalars(select(Profile))).one()
    await db.refresh(user, ["university_id"])
    assert user.university_id == 52
    assert saved.is_complete and saved.is_visible is visible
    assert (saved.name, saved.age, saved.year, saved.major) == ("Анна", 20, 2, "Физика")
    assert saved.photos == ["photo-1"] and saved.avatar_file_id == "photo-1"
    assert (saved.gender, saved.target_gender) == (("female", "all") if visible else (None, None))
    assert not saved.career_is_complete and not saved.project_is_complete
    assert not saved.goal and not saved.interest_ids
    assert any(getattr(call.kwargs.get("reply_markup"), "keyboard", None) for call in msg.answer.await_args_list)
    assert any(b.web_app for b in buttons(msg))
    shortcuts = {b.callback_data for b in buttons(msg)}
    assert {"mode:dating", "mode:career", "mode:projects", "vswipe:next", "quests:onboarding",
            "settings:edit_interests", "settings:achievements", "settings:privacy"} <= shortcuts
    user.profile = saved
    await start.cmd_menu(msg, user, state, db)
    assert {b.callback_data for b in buttons(msg)} == shortcuts


@pytest.mark.asyncio
async def test_consent_manual_name_age_and_cancel(signup):
    msg, cb, state, user, db = signup
    user.consent_given = False
    await start.cmd_start(msg, command(), state, user, db)
    assert await state.get_state() == ConsentState.waiting_consent.state
    msg.from_user = SimpleNamespace(first_name="StudMatch Bot", is_bot=True)
    await start.consent_accepted(cb, state, user, db)
    assert user.consent_given and any("Анна" in b.text for b in buttons(msg))
    msg.text = "Мария"
    await profile.process_name(msg, state, user, db)
    for age in ["17", "тест"]:
        msg.text = age
        await profile.process_age_message(msg, state)
        cb.data = f"age:{age}"
        await profile.process_age_callback(cb, state)
        assert await state.get_state() == ProfileState.waiting_age.state
    msg.text = "21"
    await profile.process_age_message(msg, state)
    cb.data = "year:1"
    await profile.process_year(cb, state, user, db)
    msg.text = "Вуза нет в каталоге"
    await profile.search_university(msg, state, user, db)
    assert "campus:skip" in {b.callback_data for b in buttons(msg)}
    cb.data = "campus:skip"
    await profile.select_university(cb, state, user, db)
    msg.text = "Социология"
    await profile.process_major(msg, state, db)
    assert "6 из 7" in msg.answer.await_args.args[0]
    await profile.cancel_profile_callback(cb, state, user, db)
    assert not await state.get_data() and await db.scalar(select(Profile)) is None
    await start.cmd_menu(msg, user, state, db)
    assert await state.get_state() == ProfileState.waiting_name.state


@pytest.mark.asyncio
async def test_editing_profile_keeps_full_form(signup):
    from bot.handlers.settings import edit_profile_prompt
    msg, cb, state, user, db = signup
    await edit_profile_prompt(cb, state, user)
    assert not (await state.get_data()).get("quick_signup")
    msg.text = "Физика"
    await profile.process_major(msg, state, db)
    assert await state.get_state() == ProfileState.waiting_interests.state


@pytest.mark.asyncio
async def test_new_user_completion_metric(signup):
    from web.routers.admin.dashboard import signup_stats
    msg, cb, state, user, db = signup
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=7)
    assert (await signup_stats(db, now + timedelta(days=1)))["pct"] is None
    db.add_all([
        User(id=301, consent_given=True, profile=Profile(is_complete=True, is_visible=False)),
        User(id=302, consent_given=False),
        User(id=303, consent_given=True, profile=Profile(is_complete=False)),
        User(id=304, consent_given=True, is_fake=True, profile=Profile(is_complete=True)),
        User(id=305, consent_given=True, created_at=since - timedelta(seconds=1), profile=Profile(is_complete=True)),
    ])
    await db.commit()
    assert await signup_stats(db, since) == {"total": 4, "consented": 3, "complete": 1, "pct": 25.0}


@pytest.mark.asyncio
async def test_modes_have_a_preview_without_a_second_form(signup, monkeypatch):
    from bot.handlers import browse, settings
    from database.models import ModeEnum
    msg, cb, state, user, db = signup
    user.profile = Profile(is_complete=True, is_visible=False)
    await db.commit()
    projects = [SimpleNamespace(title=f"Проект {i} <хакатон>", pitch="Ищем дизайнера") for i in range(4)]
    feed = AsyncMock(return_value=projects)
    monkeypatch.setattr(browse, "get_projects_feed", feed)
    cb.data = "mode:projects"
    await settings.set_mode(cb, user, db, state)
    assert "Проект 0 &lt;хакатон&gt;" in msg.answer.await_args.args[0]
    assert "Проект 3" not in msg.answer.await_args.args[0]
    assert "preview:projects:3" in {b.callback_data for b in buttons(msg)}
    feed.return_value = projects[3:]
    cb.data = "preview:projects:3"
    await browse.preview_projects(cb, user, db)
    assert "Проект 3" in msg.answer.await_args.args[0]
    assert "settings:edit_project_profile" in {b.callback_data for b in buttons(msg)}
    cb.data = "mode:career"
    await settings.set_mode(cb, user, db, state)
    assert {"vswipe:next", "settings:edit_career_profile"} <= {b.callback_data for b in buttons(msg)}
    assert user.mode == ModeEnum.career and not user.profile.is_visible
    assert not user.profile.career_is_complete and not user.profile.project_is_complete
    feed.reset_mock()
    user.profile.is_complete = False
    cb.data = "preview:projects:3"
    await browse.preview_projects(cb, user, db)
    feed.assert_not_awaited()


@pytest.mark.asyncio
async def test_back_before_saving_and_edit_preserve_visibility(signup):
    msg, cb, state, user, db = signup
    await start.cmd_start(msg, command(), state, user, db)
    await state.update_data(name="Анна", age=21, major="Химия", year=3, photos=["one"])
    cb.data = "signup:female:all"
    await profile.signup_preferences(cb, state)
    await profile.back_to_preferences(cb, state)
    assert "6 из 7" in msg.answer.await_args.args[0]
    cb.data = "signup:private"
    await profile.signup_preferences(cb, state)
    cb.data = buttons(msg)[0].callback_data
    assert cb.data == "signup:save:private"
    await profile.process_media_done_callback(cb, state, user, db)
    stored = (await db.scalars(select(Profile))).one()
    assert not stored.is_visible and stored.photos == ["one"]

@pytest.mark.asyncio
async def test_miniapp_signup_status_matches_on_login_and_return(signup, monkeypatch):
    from fastapi import Response
    from bot.utils import dynamic_settings, multi_bot
    from web.routers import webapp
    from database.crud import get_user

    _, _, _, user, db = signup
    monkeypatch.setattr(multi_bot, "verify_telegram_init_data_multi", lambda *_: ({"id": user.id}, None))
    monkeypatch.setattr(dynamic_settings, "get_system_setting", AsyncMock(return_value="false"))
    for complete in (None, False, True):
        if complete is False:
            user.profile = Profile(name="Анна", is_complete=False)
        elif complete:
            user.profile.is_complete = True
        await db.commit()
        login = await webapp.webapp_auth(webapp.WebAppAuthRequest(init_data="offline"), Response(), db)
        loaded = await get_user(db, user.id)
        assert loaded is not None
        profile_data = await webapp.webapp_profile(loaded, db)
        for response in (login, profile_data):
            assert response["user"]["is_complete"] is bool(complete)

@pytest.mark.asyncio
async def test_old_hidden_confirmation_cannot_publish_after_changing_preferences(signup):
    msg, cb, state, user, db = signup
    await start.cmd_start(msg, command(), state, user, db)
    await state.update_data(name="Анна", age=21, major="Химия", year=3, photos=["one"])
    cb.data = "signup:private"
    await profile.signup_preferences(cb, state)
    old_confirmation = buttons(msg)[0].callback_data
    await start.cmd_menu(msg, user, state, db)
    await profile.back_to_preferences(cb, state)
    cb.data = "signup:female:all"
    await profile.signup_preferences(cb, state)
    current_confirmation = buttons(msg)[0].callback_data
    cb.data = old_confirmation
    await profile.process_media_done_callback(cb, state, user, db)
    assert await db.scalar(select(Profile)) is None
    assert await state.get_state() == ProfileState.waiting_photo.state
    cb.data = current_confirmation
    await profile.process_media_done_callback(cb, state, user, db)
    assert (await db.scalars(select(Profile))).one().is_visible

@pytest.mark.asyncio
@pytest.mark.parametrize("custom", [False, True])
async def test_add_interests_after_signup_and_reopen(signup, custom):
    from bot.handlers import settings
    from database.models import InterestTag

    msg, cb, state, user, db = signup
    user.profile = Profile(name="Анна", is_complete=True, is_visible=False, avatar_file_id="photo-1")
    db.add(InterestTag(id=123, name="Кино"))
    await db.commit()
    await settings.edit_interests_prompt(cb, user, state, db)
    if custom:
        cb.data = "interest:custom"
        await profile.process_interest(cb, state, user, db)
        msg.text = "Бег"
        await profile.process_custom_interest(msg, state, user, db)
    else:
        cb.data = "interest:123"
        await profile.process_interest(cb, state, user, db)
        cb.data = "interest:done"
        await profile.process_interest(cb, state, user, db)
    assert await state.get_state() is None
    await db.refresh(user.profile)
    await settings.edit_interests_prompt(cb, user, state, db)
    data = await state.get_data()
    assert data["selected_interests"] == ([] if custom else [123])
    assert data["custom_interests"] == ("Бег" if custom else None)
    assert user.profile.is_complete and not user.profile.is_visible
