"""
Первая анкета, полное редактирование и профили отдельных режимов.
"""
import asyncio
import html
import uuid
from typing import Optional, List, Dict, Any, Set
from aiogram import Router, F
from aiogram.filters import StateFilter, CommandObject
from aiogram.types import Message, CallbackQuery, WebAppInfo
from aiogram.fsm.context import FSMContext
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from bot.config import settings
from bot.services import signup
from bot.states.fsm import ProfileState, CareerProfileState, ProjectProfileState, ProjectCreateState
from bot.keyboards.swipe import (
    age_keyboard, year_keyboard, interests_keyboard, main_menu_keyboard,
    cancel_reply_keyboard,
    gender_keyboard, target_gender_keyboard,
    career_skills_keyboard, career_work_format_keyboard, CAREER_SKILLS_LIST,
    project_stage_keyboard, project_conditions_keyboard, founder_candidate_keyboard,
    _is_valid_http_url,
)
from database.campuses import clean_major, validate_university
from database.crud import (
    update_profile,
    create_project, get_user_projects, get_project, update_project, delete_project,
    get_project_candidates, founder_swipe_candidate,
)
from database.models import User, InterestTag, ModeEnum, Project, SwipeAction
from aiogram.utils.keyboard import InlineKeyboardBuilder

from services.profile_editor import ProfileConflict, nonempty, snapshot, valid_age

router = Router()


def _notify_reward(message):
    async def notify(claimed_referrer_id):
        try:
            await message.bot.send_message(
                claimed_referrer_id,
                "🎉 <b>Твой друг зарегистрировался в StudMatch!</b>\n\n"
                "Тебе начислено: <b>+50 🎓 Зачётов</b> и <b>+3 ⭐️ Суперлайка</b> за приглашение!",
                parse_mode="HTML",
            )
        except Exception:
            pass

    return notify


async def _save_edit(message, state, db, user_id, **values):
    data = await state.get_data()
    try:
        await update_profile(db, user_id, expected=data.get("original_fields"), on_reward=_notify_reward(message), **values)
    except ProfileConflict:
        await db.rollback()
        await state.clear()
        await message.answer("Анкета изменилась. Открой настройки заново и повтори правку.")
        return False
    return True


async def start_profile_creation(message: Message, state: FSMContext, *, sender=None, quick=True) -> None:
    """Новичку — короткая форма, для редактирования остаётся полная."""
    await state.clear()
    if quick:
        await signup.advance(message, state, ProfileState.waiting_name, quick_signup=True,
                             suggestion=signup.suggested_name(sender or message.from_user))
        return
    await state.set_state(ProfileState.waiting_name)
    await message.answer(
        "📋 <b>Создание анкеты «❤️ Знакомства»</b>\n\n"
        "<b>Шаг 1 из 9 — Как тебя зовут?</b>\n"
        "Напиши своё имя (от 2 до 50 символов):",
        parse_mode="HTML",
        reply_markup=cancel_reply_keyboard(),
    )


async def start_career_profile_creation(event, state: FSMContext, user: User, db: AsyncSession) -> None:
    """Начать заполнение профессиональной анкеты «🎯 Карьера»."""
    message = event if isinstance(event, Message) else event.message
    
    # Если базовые данные (имя/вуз/курс) еще не заполнены
    if not user.profile or not user.profile.name:
        await state.update_data(career_after=True)
        await start_profile_creation(message, state)
        from bot.handlers.academy import visit
        await visit(db, user, 'signup_start')
        return

    await state.set_state(CareerProfileState.waiting_career_skills)
    await state.update_data(selected_career_skills=[], custom_skills="", user_id=user.id,
                            editing_career_photo_only=False,
                            original_fields=snapshot(user.profile, "career_goal career_custom_skills "
                                                     "career_work_format career_portfolio_url career_avatar_file_id"))
    
    await message.answer(
        "🎯 <b>Анкета «Карьера»: Шаг 1 из 5 — Навыки и стек</b>\n\n"
        "Выбери ключевые навыки из списка (можно несколько) или напиши свои.\n"
        "Когда закончишь — нажми <b>✔️ Готово</b>:",
        parse_mode="HTML",
        reply_markup=career_skills_keyboard([]),
    )


@router.callback_query(F.data == "profile:cancel")
async def cancel_profile_callback(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    """Отмена заполнения анкеты по инлайн-кнопке."""
    await state.clear()
    await callback.answer("Редактирование отменено")
    try:
        await callback.message.delete()
    except Exception:
        pass

    if user.profile and user.profile.is_complete:
        await callback.message.answer(
            "❌ <b>Редактирование анкеты отменено.</b>\nТвоя анкета сохранена без изменений.",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
        from bot.handlers.settings import show_my_profile
        await show_my_profile(callback.message, user, db)
    else:
        await callback.message.answer(
            "⚠️ <b>Заполнение анкеты отменено.</b>\n"
            "Без заполненной анкеты функции поиска ограничены. Напиши /start в любое время, чтобы продолжить.",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )


@router.message(
    StateFilter(
        ProfileState.waiting_signup_preferences,
        ProfileState.waiting_name,
        ProfileState.waiting_age,
        ProfileState.waiting_year,
        ProfileState.waiting_university,
        ProfileState.waiting_major,
        ProfileState.waiting_interests,
        ProfileState.waiting_custom_interest,
        ProfileState.waiting_goal,
        ProfileState.waiting_gender,
        ProfileState.waiting_target_gender,
        ProfileState.waiting_photo,
        CareerProfileState.waiting_career_skills,
        CareerProfileState.waiting_career_custom_skills,
        CareerProfileState.waiting_career_goal,
        CareerProfileState.waiting_career_portfolio,
        CareerProfileState.waiting_career_work_format,
        CareerProfileState.waiting_career_photo,
        ProjectProfileState.waiting_project_role,
        ProjectProfileState.waiting_project_skills,
        ProjectProfileState.waiting_project_bio,
        ProjectCreateState.waiting_title,
        ProjectCreateState.waiting_pitch,
        ProjectCreateState.waiting_description,
        ProjectCreateState.waiting_stage,
        ProjectCreateState.waiting_roles,
        ProjectCreateState.waiting_conditions,
        ProjectCreateState.waiting_demo_url,
        ProjectCreateState.waiting_deck,
    ),
    F.text.func(
        lambda t: bool(
            t and t.strip() in {
                "❌ Отмена", "Отмена", "/cancel",
                "🔍 Смотреть анкеты", "Смотреть анкеты",
                "🏅 Зал славы", "Зал славы", "/halloffame", "/top",
                "🫂 Мои мэтчи", "Мои мэтчи", "/matches",
                "🐾 Мой профиль", "👤 Мой профиль", "Мой профиль", "/profile",
                "⚙️ Настройки", "Настройки", "/settings",
                "🪢 Пригласить друга (+50 🎓)", "🪢 Пригласить друзей (+3 ⭐️)", "Пригласить друга", "/ref",
                "/menu", "/start",
            }
        )
    ),
)

async def cancel_or_route_menu_during_profile(message: Message, state: FSMContext, user: User, db: AsyncSession):
    """Перехват кнопок меню и команды Отмена во время заполнения анкеты."""
    text_val = message.text.strip()
    await state.clear()

    if text_val in {"❌ Отмена", "Отмена", "/cancel"}:
        if user.profile and user.profile.is_complete:
            await message.answer(
                "❌ <b>Редактирование анкеты отменено.</b>\nТвоя анкета сохранена без изменений.",
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(),
            )
            from bot.handlers.settings import show_my_profile
            await show_my_profile(message, user, db)
        else:
            await message.answer(
                "⚠️ <b>Заполнение анкеты отменено.</b>\n"
                "Без заполненной анкеты функции поиска ограничены. Напиши /start в любое время, чтобы продолжить.",
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(),
            )
        return

    # Нажата конкретная кнопка главного меню
    if text_val in {"🔍 Смотреть анкеты", "Смотреть анкеты"}:
        from bot.handlers.browse import start_swiping
        await start_swiping(message, user, db, state)
    elif text_val in {"🏅 Зал славы", "Зал славы", "/halloffame", "/top"}:
        from bot.handlers.rating import cmd_hall_of_fame
        await cmd_hall_of_fame(message, user, db, state)
    elif text_val in {"🫂 Мои мэтчи", "Мои мэтчи", "/matches"}:
        from bot.handlers.browse import show_my_matches
        await show_my_matches(message, user, db, state)
    elif text_val in {"🐾 Мой профиль", "👤 Мой профиль", "Мой профиль", "/profile"}:
        from bot.handlers.settings import show_my_profile
        await show_my_profile(message, user, db, state)
    elif text_val in {"⚙️ Настройки", "Настройки", "/settings"}:
        from bot.handlers.settings import show_settings
        await show_settings(message, user, state)
    elif text_val in {"🪢 Пригласить друга (+50 🎓)", "🪢 Пригласить друзей (+3 ⭐️)", "Пригласить друга", "/ref"}:
        from bot.handlers.settings import show_referral_link
        await show_referral_link(message, user, db, state)
    elif text_val == "/menu":
        await message.answer("📋 <b>Главное меню:</b>", parse_mode="HTML", reply_markup=main_menu_keyboard())
    elif text_val == "/start":
        from bot.handlers.start import cmd_start
        await cmd_start(message, CommandObject(prefix="/", command="start", args=None), state, user, db)


@router.callback_query(F.data == "signup:name", ProfileState.waiting_name)
async def use_telegram_name(callback: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    name = signup.suggested_name(callback.from_user)
    if not name or not data.get("quick_signup") or data.get("suggestion") != name:
        await callback.answer("Напиши имя текстом.", show_alert=True)
        return
    await callback.answer()
    await callback.message.edit_reply_markup(reply_markup=None)
    await signup.advance(callback.message, state, ProfileState.waiting_age, name=name)


@router.callback_query(F.data.in_(set(signup.PREFERENCES)), ProfileState.waiting_signup_preferences)
async def signup_preferences(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await callback.message.edit_reply_markup(reply_markup=None)
    await signup.advance(callback.message, state, ProfileState.waiting_photo, choice=callback.data)


@router.callback_query(F.data == "signup:back", ProfileState.waiting_photo)
async def back_to_preferences(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    if (await state.get_data()).get("quick_signup"):
        await callback.message.edit_reply_markup(reply_markup=None)
        await signup.advance(callback.message, state, ProfileState.waiting_signup_preferences)


# ─── Вопрос 1: Имя ────────────────────────────────────────────
@router.message(ProfileState.waiting_name)
async def process_name(message: Message, state: FSMContext, user: User, db: AsyncSession):
    if not message.text:
        await message.answer("⚠️ Пожалуйста, отправь своё имя текстом (от 2 до 50 символов).")
        return

    raw_name = message.text.strip()
    if len(raw_name) < 2 or len(raw_name) > 50:
        await message.answer("Имя должно быть от 2 до 50 символов. Попробуй ещё раз.")
        return

    await state.update_data(name=raw_name)
    await state.set_state(ProfileState.waiting_age)
    if await signup.prompt(message, state):
        return
    await message.answer(
        f"👋 Отлично, <b>{html.escape(raw_name)}</b>!\n\n"
        "<b>Шаг 2 из 9 — Твой возраст</b>\n"
        "Сколько тебе лет? Напиши число (18–60) или выбери кнопку ниже:",
        parse_mode="HTML",
        reply_markup=age_keyboard(),
    )


# ─── Вопрос 2: Возраст ─────────────────────────────────────────
@router.callback_query(F.data.startswith("age:"), ProfileState.waiting_age)
async def process_age_callback(callback: CallbackQuery, state: FSMContext):
    val = callback.data.split(":")[1]
    if val == "custom":
        await callback.answer()
        await callback.message.answer("Напиши свой возраст числом (например: <code>19</code>):", parse_mode="HTML")
        return
    if not val.isdecimal() or len(val) != 2 or not valid_age(int(val)):
        await callback.answer("Укажи возраст от 18 до 60 лет.", show_alert=True)
        return
    age = int(val)

    await state.update_data(age=age)
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.answer()
    await state.set_state(ProfileState.waiting_year)
    if await signup.prompt(callback.message, state):
        return
    await callback.message.answer(
        f"✅ Возраст: <b>{age} лет</b> записан!\n\n"
        "<b>Шаг 3 из 9 — На каком ты курсе?</b>",
        parse_mode="HTML",
        reply_markup=year_keyboard(),
    )


@router.message(ProfileState.waiting_age)
async def process_age_message(message: Message, state: FSMContext):
    text_val = (message.text or "").strip()
    if not text_val.isdecimal() or len(text_val) != 2 or not valid_age(int(text_val)):
        await message.answer("Укажи возраст от 18 до 60 лет.")
        return
    age = int(text_val)
    await state.update_data(age=age)
    await state.set_state(ProfileState.waiting_year)
    if await signup.prompt(message, state):
        return
    await message.answer(
        f"✅ Возраст: <b>{age} лет</b> записан!\n\n"
        "<b>Шаг 3 из 9 — На каком ты курсе?</b>",
        parse_mode="HTML",
        reply_markup=year_keyboard(),
    )


# ─── Вопрос 3: Курс ───────────────────────────────────────────
@router.callback_query(F.data.startswith("year:"), ProfileState.waiting_year)
async def process_year(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    val = callback.data.split(":")[1]
    if val not in {"1", "2", "3", "4", "5", "6"}:
        await callback.answer("Выбери курс от 1 до 6.", show_alert=True)
        return
    year = int(val)
    await state.update_data(year=year)
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.answer()
    await state.set_state(ProfileState.waiting_university)
    await signup.prompt_university(callback.message, state, db, user=user, query="")


@router.message(ProfileState.waiting_university)
async def search_university(message: Message, state: FSMContext, user: User, db: AsyncSession):
    await signup.prompt_university(message, state, db, user=user, query=message.text or "")


@router.callback_query(F.data.startswith("campus:"), ProfileState.waiting_university)
async def select_university(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    if await signup.navigate_universities(callback, state, db, user=user):
        return
    choice = callback.data.split(":", 1)[1]
    school = None
    if choice != "skip":
        if not choice.isdecimal():
            await callback.answer("Выбери вуз из списка.", show_alert=True)
            return
        try:
            school = await validate_university(db, int(choice), user=user)
        except ValueError as exc:
            await callback.answer(str(exc), show_alert=True)
            return
    await callback.answer()
    await callback.message.edit_reply_markup(reply_markup=None)
    await signup.advance(
        callback.message, state, ProfileState.waiting_major,
        chosen_university_id=school.id if school else None,
        campus_label=(school.short_name or school.name) if school else signup.campus_name(user),
    )


@router.message(ProfileState.waiting_major)
async def process_major(message: Message, state: FSMContext, db: AsyncSession):
    if not message.text:
        await message.answer("⚠️ Пожалуйста, напиши своё направление обучения текстом.")
        return
    raw_major = clean_major(message.text)
    if len(raw_major) < 2 or len(raw_major) > 100:
        await message.answer("Направление должно быть от 2 до 100 символов.")
        return

    if (await state.get_data()).get("quick_signup"):
        await signup.advance(message, state, ProfileState.waiting_signup_preferences, major=raw_major)
        return
    await state.update_data(major=raw_major, selected_interests=[])

    # Загружаем теги
    result = await db.execute(select(InterestTag).order_by(InterestTag.id))
    tags = list(result.scalars().all())

    await state.set_state(ProfileState.waiting_interests)
    await message.answer(
        f"✅ Направление: <b>{html.escape(raw_major)}</b>\n\n"
        "<b>Шаг 6 из 9 — Твои интересы</b>\n"
        "Выбери свои интересы (можно несколько).\n"
        "Нажми <b>«✔️ Готово»</b> когда выберешь всё:",
        parse_mode="HTML",
        reply_markup=interests_keyboard(tags, selected=[]),
    )


# ─── Вопрос 6: Интересы (множественный выбор) ─────────────────
@router.callback_query(F.data.startswith("interest:"), ProfileState.waiting_interests)
async def process_interest(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    value = callback.data.split(":")[1]

    if value == "custom":
        await callback.answer()
        await state.set_state(ProfileState.waiting_custom_interest)
        await callback.message.answer(
            "✍️ <b>Напиши свой интерес или хобби текстом:</b>\n"
            "<i>(Например: 3D Геймдев, Астрофизика, Спортивное ориентирование)</i>",
            parse_mode="HTML",
        )
        return

    if value == "done":
        data = await state.get_data()
        selected = data.get("selected_interests", [])
        custom_interests = data.get("custom_interests")
        if not selected and not custom_interests:
            await callback.answer("Выбери хотя бы один интерес!", show_alert=True)
            return

        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.answer()

        if data.get("editing_from_settings"):
            if not await _save_edit(callback.message, state, db, user.id, interest_ids=selected, custom_interests=custom_interests):
                return
            await state.clear()
            await callback.message.answer(
                "✅ <b>Список интересов обновлён!</b>",
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(),
            )
            return

        await state.set_state(ProfileState.waiting_goal)
        await callback.message.answer(
            "<b>Шаг 7 из 9 — О себе и цель</b>\n"
            "Расскажи о себе и кого ты хочешь найти:\n"
            "<i>(Например: ищу команду на кейс-чемпионат, новых друзей или любовь ❤️)</i>",
            parse_mode="HTML",
        )
        return

    tag_id = int(value)
    data = await state.get_data()
    selected = data.get("selected_interests", [])

    if tag_id in selected:
        selected.remove(tag_id)
    else:
        if len(selected) >= 10:
            await callback.answer("Максимум 10 интересов!", show_alert=True)
            return
        selected.append(tag_id)

    await state.update_data(selected_interests=selected)

    await callback.answer()
    # Обновляем клавиатуру
    result = await db.execute(select(InterestTag).order_by(InterestTag.id))
    tags = list(result.scalars().all())
    try:
        await callback.message.edit_reply_markup(reply_markup=interests_keyboard(tags, selected))
    except Exception:
        pass


@router.message(ProfileState.waiting_custom_interest)
async def process_custom_interest(message: Message, state: FSMContext, user: User, db: AsyncSession):
    if not message.text:
        await message.answer("Пожалуйста, напиши свой интерес текстом.")
        return

    raw_custom = message.text.strip()[:100]
    data = await state.get_data()
    selected = data.get("selected_interests", [])

    await state.update_data(custom_interests=raw_custom)

    await message.answer(f"✅ Добавлен свой интерес: <b>{html.escape(raw_custom)}</b>", parse_mode="HTML")

    if data.get("editing_from_settings"):
        if not await _save_edit(message, state, db, user.id, interest_ids=selected, custom_interests=raw_custom):
            return
        await state.clear()
        await message.answer("✅ <b>Интересы обновлены!</b>", parse_mode="HTML", reply_markup=main_menu_keyboard())
    else:
        await state.set_state(ProfileState.waiting_interests)
        result = await db.execute(select(InterestTag).order_by(InterestTag.id))
        tags = list(result.scalars().all())
        await message.answer(
            "Выбери ещё готовые теги или нажми <b>✔️ Готово</b>:",
            parse_mode="HTML",
            reply_markup=interests_keyboard(tags, selected),
        )


# ─── Вопрос 7: Цель / О себе ──────────────────────────────────
@router.message(ProfileState.waiting_goal)
async def process_goal(message: Message, state: FSMContext):
    if not message.text:
        await message.answer("⚠️ Пожалуйста, напиши пару слов о себе и цели текстом (от 10 до 300 символов).")
        return
    raw_goal = message.text.strip()
    if len(raw_goal) < 10 or len(raw_goal) > 300:
        await message.answer("Текст о себе должен быть от 10 до 300 символов. Попробуй ещё раз.")
        return

    await state.update_data(goal=raw_goal)
    await state.set_state(ProfileState.waiting_gender)
    from bot.keyboards.swipe import gender_keyboard
    await message.answer(
        "👫 <b>Шаг 8 из 9 — Твой пол</b>\n"
        "Укажи свой пол:",
        parse_mode="HTML",
        reply_markup=gender_keyboard(),
    )


@router.callback_query(F.data.startswith("gender:"), ProfileState.waiting_gender)
async def process_gender(callback: CallbackQuery, state: FSMContext):
    g_val = callback.data.split(":")[1]
    await state.update_data(gender=g_val)
    await state.set_state(ProfileState.waiting_target_gender)
    await callback.answer()
    await callback.message.edit_reply_markup(reply_markup=None)
    from bot.keyboards.swipe import target_gender_keyboard
    await callback.message.answer(
        "❤️ <b>Шаг 8 из 9 — Кого ты ищешь для знакомств?</b>\n"
        "Выбери, чьи анкеты показывать при поиске:",
        parse_mode="HTML",
        reply_markup=target_gender_keyboard(),
    )


@router.callback_query(F.data.startswith("target_gender:"), ProfileState.waiting_target_gender)
async def process_target_gender(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    tg_val = callback.data.split(":")[1]
    await state.update_data(target_gender=tg_val)
    data = await state.get_data()
    await callback.answer()
    await callback.message.edit_reply_markup(reply_markup=None)

    # Если пол и предпочтения редактируются отдельно из настроек (кнопка «👫 Пол и предпочтения»)
    if data.get("editing_gender_from_settings"):
        gender_val = data.get("gender")
        if not await _save_edit(callback.message, state, db, user.id, gender=gender_val, target_gender=tg_val):
            return
        await state.clear()

        g_name = "👨 Парень" if gender_val == "male" else ("👩 Девушка" if gender_val == "female" else "Не указан")
        tg_name = "👩 Девушек" if tg_val == "female" else ("👨 Парней" if tg_val == "male" else "✨ Всех")

        await callback.message.answer(
            f"✅ <b>Пол и предпочтения успешно сохранены!</b>\n\n"
            f"• Твой пол: <b>{g_name}</b>\n"
            f"• Кого ищешь: <b>{tg_name}</b>",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
        from bot.handlers.settings import show_my_profile
        await show_my_profile(callback.message, user, db, view_mode="dating")
        return

    # Переходим к шагу медиа (загрузка фото/видео или сохранение текущих)
    await state.set_state(ProfileState.waiting_photo)
    await state.update_data(photos=[], video_file_id=None)
    from bot.keyboards.swipe import media_upload_keyboard

    can_keep = bool(user.profile and user.profile.avatar_file_id)
    keep_hint = "\n<i>Или нажми <b>«📸 Оставить текущие фото/видео»</b>, если не хочешь их менять.</i>" if can_keep else ""

    await callback.message.answer(
        "📸 <b>Шаг 9 из 9 — Фото и видео профиля:</b>\n\n"
        "• Можно отправить <b>сразу альбомом</b> или по одному: <b>до 3 фото</b> и <b>1 видео</b> (до 10 МБ 🎥)\n"
        "• Первое фото станет твоей главной аватаркой.\n\n"
        f"<i>Выбери в галерее и отправь сразу 3 фото + видео, затем нажми <b>✔️ Завершить загрузку</b></i>{keep_hint}",
        parse_mode="HTML",
        reply_markup=media_upload_keyboard(0, False, can_keep_existing=can_keep),
    )


# ─── Фото и Видео ─────────────────────────────────────────────
async def _save_media_and_complete(
    photos: list[str],
    video_file_id: Optional[str],
    message: Message,
    state: FSMContext,
    user: User,
    db: AsyncSession,
):
    data = await state.get_data()
    prof = user.profile
    if data.get("quick_signup") and (not user.consent_given or not photos or (prof and prof.is_complete)):
        await message.answer("Не удалось подтвердить анкету. Вернись через /start.")
        return

    from database.models import UserPrivacy
    hidden = set(await db.scalar(select(UserPrivacy.private_photos).where(UserPrivacy.user_id == user.id)) or [])
    photos = list(photos or (prof.photos if prof and prof.photos else []))
    if not photos and prof and prof.avatar_file_id:
        photos = [prof.avatar_file_id]
    primary = next((pid for pid in photos if pid and pid not in hidden), None)
    if not primary:
        await message.answer("Добавь открытое фото. Скрытые фото останутся закрытыми.")
        return
    photos.insert(0, photos.pop(photos.index(primary)))

    # Только явный выбор, и только вместе с сохранением анкеты в update_profile.
    # За время заполнения вуз могли отключить, а почту — подтвердить.
    chosen_id = data.get("chosen_university_id")
    if chosen_id is not None and not data.get("editing_media_from_settings"):
        await db.refresh(user, ["email_verified", "university_id"], with_for_update=True)
        try:
            user.university = await validate_university(db, chosen_id, user=user)
        except ValueError as exc:
            await message.answer(str(exc))
            await state.update_data(chosen_university_id=None, campus_label=None)
            await state.set_state(ProfileState.waiting_university)
            await signup.prompt_university(message, state, db, user=user, query="")
            return

    if data.get("quick_signup"):
        _, gender, target = signup.PREFERENCES[data["choice"]]
        visible = data["choice"] != "signup:private"
        await update_profile(
            db, user.id, on_reward=_notify_reward(message),
            name=data["name"], age=data["age"], year=data["year"], major=data["major"],
            gender=gender, target_gender=target, photos=photos, avatar_file_id=photos[0],
            video_file_id=video_file_id, is_visible=visible, is_complete=True,
        )
        await state.clear()
        notice = "Анкета видна в поиске." if visible else "Анкета скрыта из поиска. Включить показ можно в настройках."
        await _show_new_profile_menu(message, user, db, notice)
        return
    if data.get("editing_media_from_settings"):
        main_avatar = photos[0] if photos else (prof.avatar_file_id if prof else None)
        await update_profile(
            db,
            user.id,
            avatar_file_id=main_avatar,
            photos=photos,
            video_file_id=video_file_id,
        )
        await state.clear()
        await message.answer(
            "✅ <b>Фото и видео для «❤️ Знакомства» успешно обновлены!</b>\n\n"
            "Деловое фото для Карьеры осталось прежним.",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
        from bot.handlers.settings import show_my_profile
        await show_my_profile(message, user, db, view_mode="dating")
        return

    was_complete = bool(prof and prof.is_complete)
    values = {key: data[key] for key in ("name", "age", "year", "major", "goal", "gender",
                                        "target_gender", "custom_interests") if key in data}
    if "selected_interests" in data:
        values["interest_ids"] = data["selected_interests"]
    if photos:
        values.update(photos=photos, avatar_file_id=photos[0], video_file_id=video_file_id)
    if not was_complete:
        values.update(is_visible=True, is_complete=True)
    if not await _save_edit(message, state, db, user.id, **values):
        return

    await state.clear()

    if was_complete:
        await message.answer(
            "🎉 <b>Твоя анкета «❤️ Знакомства» успешно обновлена!</b>",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
        from bot.handlers.settings import show_my_profile
        await show_my_profile(message, user, db, view_mode="dating")
        return

    await _show_new_profile_menu(message, user, db, "Анкета видна в поиске.")


async def _show_new_profile_menu(message, user, db, notice):
    from bot.handlers.start import show_sections, _is_user_hr
    from bot.handlers.academy import visit
    await visit(db, user, 'signup_complete')
    verify_tip = ""
    from bot.config import settings
    if not user.email_verified and getattr(settings, "EMAIL_VERIFICATION_ENABLED", False):
        verify_tip = (
            "\n\n💡 <i>Совет: подтверди свой студенческий статус в Настройках, "
            "чтобы получить бейдж <b>[ 🎓 Верифицирован ]</b>, <b>+100 баллов</b> к рейтингу и <b>+3 ⭐️ Суперлайка</b>!</i>"
        )

    await show_sections(
        message, f"🎉 <b>Анкета сохранена!</b> {notice}{verify_tip}", is_hr=await _is_user_hr(db, user.id),
    )


@router.callback_query(F.data == "media:keep_existing", ProfileState.waiting_photo)
async def process_media_keep_existing_callback(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    """Использовать уже сохраненные медиа (фото/видео) без повторной загрузки."""
    if (await state.get_data()).get("quick_signup"):
        await callback.answer("Пришли хотя бы одно фото.", show_alert=True)
        return
    await callback.answer()
    await callback.message.edit_reply_markup(reply_markup=None)
    prof = user.profile
    existing_photos = (prof.photos if prof and prof.photos else ([prof.avatar_file_id] if prof and prof.avatar_file_id else []))
    existing_video = prof.video_file_id if prof else None
    await _save_media_and_complete(existing_photos, existing_video, callback.message, state, user, db)


@router.callback_query(F.data.startswith("signup:save:"), ProfileState.waiting_photo)
@router.callback_query(F.data == "media:done", ProfileState.waiting_photo)
async def process_media_done_callback(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    data = await state.get_data()
    expected = signup.confirmation(data["choice"]) if data.get("quick_signup") else "media:done"
    if callback.data != expected:
        await callback.answer("Выбор изменился. Нажми «Сохранить» в последнем сообщении.", show_alert=True)
        return
    photos = list(data.get("photos", []))
    video_id = data.get("video_file_id")

    if not photos and (data.get("quick_signup") or not (user.profile and user.profile.avatar_file_id)):
        await callback.answer("Пожалуйста, загрузи хотя бы 1 фото для анкеты!", show_alert=True)
        return

    await callback.answer()
    await callback.message.edit_reply_markup(reply_markup=None)
    await _save_media_and_complete(photos, video_id, callback.message, state, user, db)


@router.callback_query(F.data == "media:cancel", ProfileState.waiting_photo)
async def process_media_cancel_callback(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    await callback.answer()
    await state.clear()
    await callback.message.answer(
        "❌ <b>Загрузка медиа отменена.</b>",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )
    from bot.handlers.settings import show_my_profile
    await show_my_profile(callback.message, user, db)


_MEDIA_UPLOAD_LOCKS: Dict[int, asyncio.Lock] = {}


@router.message(ProfileState.waiting_photo, F.photo | F.video | F.video_note | F.document)
async def process_media_upload(
    message: Message,
    state: FSMContext,
    user: User,
    db: AsyncSession,
    album: Optional[List[Message]] = None,
):
    # Сериализуем обработку по пользователю: параллельные хендлеры (фото, отправленные
    # по одному) иначе перезаписывают друг другу список photos в FSM.
    lock = _MEDIA_UPLOAD_LOCKS.setdefault(user.id, asyncio.Lock())
    async with lock:
        await _process_media_upload_locked(message, state, user, db, album)


async def _process_media_upload_locked(
    message: Message,
    state: FSMContext,
    user: User,
    db: AsyncSession,
    album: Optional[List[Message]] = None,
):
    data = await state.get_data()
    photos = list(data.get("photos", []))
    video_id = data.get("video_file_id")
    max_video_bytes = 10 * 1024 * 1024  # 10 MB

    messages_to_process = album if album else [message]
    new_photos = []
    new_video = None
    skipped_large_video = False
    excess_photos_count = 0

    for msg in messages_to_process:
        # Фотография
        if msg.photo:
            new_photos.append(msg.photo[-1].file_id)
        # Документ-картинка
        elif msg.document and msg.document.mime_type and msg.document.mime_type.startswith("image/"):
            new_photos.append(msg.document.file_id)
        # Видео или видеозаметка (кружочек)
        elif msg.video or msg.video_note:
            v_obj = msg.video or msg.video_note
            if v_obj.file_size and v_obj.file_size > max_video_bytes:
                skipped_large_video = True
            else:
                new_video = v_obj.file_id

    # Добавляем новые фото с учетом лимита 3
    if new_photos:
        available_slots = 3 - len(photos)
        if available_slots > 0:
            to_add = new_photos[:available_slots]
            photos.extend(to_add)
            if len(new_photos) > available_slots:
                excess_photos_count = len(new_photos) - available_slots
        else:
            excess_photos_count = len(new_photos)

    if new_video:
        video_id = new_video

    await state.update_data(photos=photos, video_file_id=video_id)

    from bot.keyboards.swipe import media_upload_keyboard

    # Формируем статус
    video_status = "📹 1 видео добавлено" if video_id else "нет видео"
    notes = []
    if excess_photos_count > 0:
        notes.append(f"ℹ️ <i>Сохранены первые {len(photos)} фото (лимит — 3 фото).</i>")
    if skipped_large_video:
        notes.append("⚠️ <i>Видео превышает лимит 10 МБ и не было добавлено.</i>")

    notes_text = ("\n" + "\n".join(notes)) if notes else ""
    if data.get("quick_signup"):
        if notes:
            await message.answer(notes_text, parse_mode="HTML")
        await signup.prompt(message, state)
        return

    await message.answer(
        f"✅ <b>Медиа получено!</b>\n\n"
        f"• Фото: <b>{len(photos)}/3</b>\n"
        f"• Видео: <b>{video_status}</b>{notes_text}\n\n"
        f"<i>Нажми <b>✔️ Завершить загрузку</b> или отправь ещё фото/видео:</i>",
        parse_mode="HTML",
        reply_markup=media_upload_keyboard(len(photos), bool(video_id)),
    )


@router.message(ProfileState.waiting_photo)
async def process_photo_wrong(message: Message):
    await message.answer("Пожалуйста, отправь фото как изображение или видео (до 10 МБ).")


# ─────────────────────────────────────────────────────────────
# FSM: Анкета «🎯 Карьера»
# ─────────────────────────────────────────────────────────────

@router.callback_query(F.data.startswith("cskill:"), CareerProfileState.waiting_career_skills)
async def process_career_skill_callback(callback: CallbackQuery, state: FSMContext):
    action = callback.data.split(":")[1]
    data = await state.get_data()
    selected: list = list(data.get("selected_career_skills", []))

    if action == "custom":
        await state.set_state(CareerProfileState.waiting_career_custom_skills)
        await callback.answer()
        await callback.message.answer(
            "✍️ <b>Напиши свои навыки или технологии через запятую:</b>\n"
            "<i>(Например: FastApi, Docker, PostgreSQL, Flutter, Английский C1)</i>",
            parse_mode="HTML",
            reply_markup=cancel_reply_keyboard(),
        )
        return

    if action == "done":
        if not selected and not nonempty(data.get("custom_skills")):
            await callback.answer("Выбери или напиши хотя бы один навык.", show_alert=True)
            return
        await callback.answer()
        await state.set_state(CareerProfileState.waiting_career_goal)
        await callback.message.answer(
            "🎯 <b>Анкета «Карьера»: Шаг 2 из 5 — Карьерная цель и опыт</b>\n\n"
            "Расскажи о своих целях и что ищешь:\n"
            "<i>(Например: Ищу стажировку Python-разработчиком, готовлюсь к хакатонам, ищу команду в стартап или ментора)</i>",
            parse_mode="HTML",
            reply_markup=cancel_reply_keyboard(),
        )
        return

    # Выбор конкретного скилла
    try:
        idx = int(action)
        skill_name = CAREER_SKILLS_LIST[idx]
        if skill_name in selected:
            selected.remove(skill_name)
        else:
            selected.append(skill_name)
        await state.update_data(selected_career_skills=selected)
        await callback.message.edit_reply_markup(
            reply_markup=career_skills_keyboard(selected)
        )
        await callback.answer()
    except Exception:
        await callback.answer()


@router.message(CareerProfileState.waiting_career_custom_skills)
async def process_career_custom_skills(message: Message, state: FSMContext):
    if not message.text:
        await message.answer("⚠️ Пожалуйста, отправь навыки текстом через запятую.")
        return
    custom_skills = message.text.strip()[:250]
    if not custom_skills:
        await message.answer("⚠️ Пожалуйста, отправь навыки текстом через запятую.")
        return
    data = await state.get_data()
    prev_custom = data.get("custom_skills", "")
    full_custom = f"{prev_custom}, {custom_skills}".strip(", ") if prev_custom else custom_skills
    await state.update_data(custom_skills=full_custom)

    await message.answer(f"✅ Добавлены навыки: <b>{html.escape(custom_skills)}</b>", parse_mode="HTML")
    
    await state.set_state(CareerProfileState.waiting_career_skills)
    selected = list(data.get("selected_career_skills", []))
    await message.answer(
        "Выбери ещё навыки из списка или нажми <b>✔️ Готово</b>:",
        parse_mode="HTML",
        reply_markup=career_skills_keyboard(selected),
    )


@router.message(CareerProfileState.waiting_career_goal)
async def process_career_goal(message: Message, state: FSMContext):
    if not message.text:
        await message.answer("⚠️ Пожалуйста, опиши карьерную цель текстом (от 5 до 400 символов).")
        return
    raw_goal = message.text.strip()
    if len(raw_goal) < 5 or len(raw_goal) > 400:
        await message.answer("Карьерная цель должна быть от 5 до 400 символов. Попробуй ещё раз.")
        return

    await state.update_data(career_goal=raw_goal)
    await state.set_state(CareerProfileState.waiting_career_portfolio)

    builder = InlineKeyboardBuilder()
    builder.button(text="Пропустить ⏭", callback_data="portfolio:skip")
    builder.button(text="❌ Отмена", callback_data="profile:cancel")
    builder.adjust(1)

    await message.answer(
        "🔗 <b>Анкета «Карьера»: Шаг 3 из 5 — Портфолио / Резюме / GitHub</b>\n\n"
        "Отправь ссылку на свой GitHub, Behance, Notion, резюме на HeadHunter или LinkedIn:\n"
        "<i>(Если ссылки пока нет, нажми «Пропустить ⏭»)</i>",
        parse_mode="HTML",
        reply_markup=builder.as_markup(),
    )


@router.callback_query(F.data == "portfolio:skip", CareerProfileState.waiting_career_portfolio)
async def process_portfolio_skip(callback: CallbackQuery, state: FSMContext):
    await state.update_data(career_portfolio_url=None)
    await state.set_state(CareerProfileState.waiting_career_work_format)
    await callback.answer()
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.message.answer(
        "💼 <b>Анкета «Карьера»: Шаг 4 из 5 — Формат работы</b>\n\n"
        "Какой формат работы тебе наиболее интересен?",
        parse_mode="HTML",
        reply_markup=career_work_format_keyboard(),
    )


@router.message(CareerProfileState.waiting_career_portfolio)
async def process_portfolio_url(message: Message, state: FSMContext):
    if not message.text:
        await message.answer("⚠️ Пожалуйста, отправь ссылку текстом или нажми «Пропустить ⏭».")
        return
    url_text = message.text.strip()
    lower = url_text.lower()
    # Защита от небезопасных протоколов и невалидных URL (BOT-H4, BOT-H6)
    if lower.startswith(("javascript:", "data:", "vbscript:", "file:", "blob:")):
        await message.answer(
            "⚠️ <b>Некорректная ссылка!</b>\n\n"
            "Пожалуйста, отправь ссылку на твоё портфолио или резюме (например, GitHub, Behance, hh.ru). "
            "Небезопасные протоколы запрещены.",
            parse_mode="HTML",
        )
        return

    if not (lower.startswith("http://") or lower.startswith("https://")):
        url_text = f"https://{url_text}"

    if not _is_valid_http_url(url_text):
        await message.answer(
            "⚠️ <b>Некорректная ссылка!</b>\n\n"
            "Отправь валидную ссылку без пробелов (например: <code>https://github.com/username</code>) "
            "или нажми «Пропустить ⏭».",
            parse_mode="HTML",
        )
        return

    await state.update_data(career_portfolio_url=url_text[:300])
    await state.set_state(CareerProfileState.waiting_career_work_format)

    await message.answer(
        "💼 <b>Анкета «Карьера»: Шаг 4 из 5 — Формат работы</b>\n\n"
        "Какой формат работы тебе наиболее интересен?",
        parse_mode="HTML",
        reply_markup=career_work_format_keyboard(),
    )


@router.callback_query(F.data.startswith("wformat:"), CareerProfileState.waiting_career_work_format)
async def process_career_work_format(callback: CallbackQuery, state: FSMContext, user: User):
    fmt_val = callback.data.split(":")[1]
    format_map = {
        "remote": "🌐 Удалённо",
        "office": "🏢 Офис",
        "hybrid": "⚖️ Гибрид",
        "part_time": "⏱ Гибкий график / Part-time",
        "skip": None,
    }
    work_format = format_map.get(fmt_val)
    if not work_format:
        await callback.answer("Выбери формат работы.", show_alert=True)
        return
    await state.update_data(career_work_format=work_format)
    await state.set_state(CareerProfileState.waiting_career_photo)
    await callback.answer()
    await callback.message.edit_reply_markup(reply_markup=None)

    builder = InlineKeyboardBuilder()
    if user.profile and user.profile.avatar_file_id:
        builder.button(text="📸 Использовать фото из Знакомств", callback_data="career_photo:use_dating")
    builder.button(text="❌ Отмена", callback_data="profile:cancel")
    builder.adjust(1)

    await callback.message.answer(
        "📸 <b>Анкета «Карьера»: Шаг 5 из 5 — Деловое фото</b>\n\n"
        "Загрузи портретное/деловое фото для профессиональной анкеты.\n"
        "<i>Оно будет отображаться работодателям (HR) и студентам в карьерном поиске.</i>",
        parse_mode="HTML",
        reply_markup=builder.as_markup(),
    )


async def _save_career_profile_and_complete(
    file_id: Optional[str], message: Message, state: FSMContext, user: User, db: AsyncSession
):
    data = await state.get_data()
    is_photo_only = data.get("editing_career_photo_only", False)

    if is_photo_only:
        photo_id = file_id or (
            user.profile.career_avatar_file_id
            if (user.profile and user.profile.career_avatar_file_id)
            else (user.profile.avatar_file_id if user.profile else None)
        )
        if not await _save_edit(message, state, db, user.id, career_avatar_file_id=photo_id):
            return
        await state.clear()
        await message.answer(
            "✅ <b>Деловое фото для «🎯 Карьера» успешно обновлено!</b>\n\n"
            "Фото для Знакомств осталось прежним.",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
        from bot.handlers.settings import show_my_profile
        await show_my_profile(message, user, db, view_mode="career")
        return

    selected_skills = data.get("selected_career_skills", [])
    custom_skills = data.get("custom_skills", "")
    
    # Объединяем навыки
    skills_text_parts = list(selected_skills)
    if custom_skills:
        skills_text_parts.append(custom_skills)
    skills_combined = ", ".join(skills_text_parts) if skills_text_parts else None

    career_goal = data.get("career_goal")
    career_portfolio_url = data.get("career_portfolio_url")
    career_work_format = data.get("career_work_format")

    photo_id = file_id or (
        user.profile.career_avatar_file_id
        if (user.profile and user.profile.career_avatar_file_id)
        else (user.profile.avatar_file_id if user.profile else None)
    )

    if not all(map(nonempty, (career_goal, skills_combined, career_work_format))):
        await message.answer("Заполни цель, навыки и формат работы в настройках карьеры.")
        return
    if not await _save_edit(message, state, db, user.id, career_goal=career_goal,
                            career_custom_skills=skills_combined, career_portfolio_url=career_portfolio_url,
                            career_work_format=career_work_format, career_avatar_file_id=photo_id):
        return

    await state.clear()

    await message.answer(
        "🎉 <b>Профессиональная анкета «🎯 Карьера» успешно сохранена!</b>\n\n"
        "Теперь работодатели (HR) и студенты могут видеть твои навыки и проекты при поиске.\n"
        "Ты можешь переключаться между Знакомствами и Карьерой в любой момент в настройках!",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )
    from bot.handlers.settings import show_my_profile
    await show_my_profile(message, user, db, view_mode="career")


@router.callback_query(F.data == "career_photo:use_dating", CareerProfileState.waiting_career_photo)
async def process_career_photo_use_dating(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    await callback.answer()
    dating_photo = user.profile.avatar_file_id if user.profile else None
    await _save_career_profile_and_complete(dating_photo, callback.message, state, user, db)


@router.message(CareerProfileState.waiting_career_photo, F.photo)
async def process_career_photo(message: Message, state: FSMContext, user: User, db: AsyncSession):
    photo = message.photo[-1]
    await _save_career_profile_and_complete(photo.file_id, message, state, user, db)


@router.message(CareerProfileState.waiting_career_photo, F.document)
async def process_career_photo_document(message: Message, state: FSMContext, user: User, db: AsyncSession):
    if message.document and message.document.mime_type and message.document.mime_type.startswith("image/"):
        await _save_career_profile_and_complete(message.document.file_id, message, state, user, db)
    else:
        await message.answer("Пожалуйста, отправь фото как изображение (JPG/PNG).")


@router.message(CareerProfileState.waiting_career_photo)
async def process_career_photo_fallback(message: Message):
    await message.answer(
        "📷 Пожалуйста, отправь деловое фото (изображением) или нажми <b>❌ Отмена</b>.",
        parse_mode="HTML",
    )


# ─────────────────────────────────────────────────────────────
# Проектный профиль студента (FSM)
# ─────────────────────────────────────────────────────────────
@router.callback_query(F.data == "settings:edit_project_profile")
async def start_project_profile_creation(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    await callback.answer()
    if not user.profile or not user.profile.name:
        await state.update_data(project_after=True)
        await start_profile_creation(callback.message, state)
        from bot.handlers.academy import visit
        await visit(db, user, 'signup_start')
        return

    await state.set_state(ProjectProfileState.waiting_project_role)
    await state.update_data(user_id=user.id, original_fields=snapshot(
        user.profile, "project_role project_skills project_bio"))

    builder = InlineKeyboardBuilder()
    roles_examples = [
        "💻 Frontend-разработчик", "⚙️ Backend-разработчик", "📱 Mobile (iOS/Android)",
        "🎨 UI/UX дизайнер", "🚀 Product Manager", "📈 Маркетинг / Growth",
        "📊 Data Scientist / AI", "💼 Кофаундер / Бизнес",
    ]
    for r in roles_examples:
        clean_r = r.split(" ", 1)[1] if " " in r else r
        builder.button(text=r, callback_data=f"prole:{clean_r}")
    builder.button(text="❌ Отмена", callback_data="profile:cancel")
    builder.adjust(2, 2, 2, 2, 1)

    await callback.message.answer(
        "💡 <b>Проектный профиль: Шаг 1 из 3 — Твоя роль в проектах</b>\n\n"
        "Кем ты хочешь быть в студенческих стартапах и хакатон-командах?\n"
        "Выбери подходящую роль из списка или напиши свою текстом:\n\n"
        "<i>Например: Frontend-разработчик, UI/UX дизайнер, Product Manager</i>",
        parse_mode="HTML",
        reply_markup=builder.as_markup(),
    )


@router.callback_query(F.data.startswith("prole:"), ProjectProfileState.waiting_project_role)
async def process_project_role_callback(callback: CallbackQuery, state: FSMContext):
    role = callback.data.split("prole:")[1]
    await state.update_data(project_role=role)
    await callback.answer(f"Роль: {role}")
    await state.set_state(ProjectProfileState.waiting_project_skills)
    await callback.message.answer(
        f"✅ Твоя роль: <b>{html.escape(role)}</b>\n\n"
        "💡 <b>Шаг 2 из 3 — Стек технологий и навыки</b>\n\n"
        "Перечисли ключевые технологии, языки, инструменты или навыки через запятую:\n"
        "<i>Например: React, TypeScript, Tailwind CSS, REST API, Figma, Git</i>",
        parse_mode="HTML",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(ProjectProfileState.waiting_project_role)
async def process_project_role_text(message: Message, state: FSMContext):
    text_val = (message.text or "").strip()
    if len(text_val) < 2 or len(text_val) > 100:
        await message.answer("Пожалуйста, укажи роль от 2 до 100 символов (например: Python Backend Developer):")
        return
    await state.update_data(project_role=text_val)
    await state.set_state(ProjectProfileState.waiting_project_skills)
    await message.answer(
        f"✅ Твоя роль: <b>{html.escape(text_val)}</b>\n\n"
        "💡 <b>Шаг 2 из 3 — Стек технологий и навыки</b>\n\n"
        "Перечисли ключевые технологии, языки, инструменты или навыки через запятую:\n"
        "<i>Например: Python, FastAPI, PostgreSQL, Docker, Redis, Git</i>",
        parse_mode="HTML",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(ProjectProfileState.waiting_project_skills)
async def process_project_skills_text(message: Message, state: FSMContext):
    text_val = (message.text or "").strip()
    if len(text_val) < 2 or len(text_val) > 300:
        await message.answer("Пожалуйста, опиши навыки от 2 до 300 символов:")
        return
    await state.update_data(project_skills=text_val)
    await state.set_state(ProjectProfileState.waiting_project_bio)
    await message.answer(
        "💡 <b>Шаг 3 из 3 — Опыт и цели в проектах</b>\n\n"
        "Расскажи немного о себе: в каких проектах или кейс-чемпионатах участвовал(а), "
        "какие идеи интересны и сколько времени готов(а) уделять команде:\n"
        "<i>(до 500 символов)</i>",
        parse_mode="HTML",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(ProjectProfileState.waiting_project_bio)
async def process_project_bio_text(message: Message, state: FSMContext, user: User, db: AsyncSession):
    text_val = (message.text or "").strip()
    data = await state.get_data()
    role = data.get("project_role")
    skills = data.get("project_skills")
    if not nonempty(role) or not (nonempty(skills) or nonempty(text_val)):
        await message.answer("Укажи роль и навыки или описание проекта.")
        return
    if not await _save_edit(message, state, db, user.id, project_role=role,
                            project_skills=skills, project_bio=text_val[:500] or None):
        return
    await state.clear()

    await message.answer(
        "🎉 <b>Твой проектный профиль успешно заполнен!</b>\n\n"
        "Теперь другие студенты и фаундеры смогут звать тебя в команды, "
        "а ты сможешь откликаться на стартапы в ленте «💡 Проекты».",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )
    from bot.handlers.settings import show_my_profile
    await show_my_profile(message, user, db, view_mode="projects")


# ─────────────────────────────────────────────────────────────
# Пошаговое создание проекта / стартапа (FSM)
# ─────────────────────────────────────────────────────────────
@router.callback_query(F.data == "projects:create")
@router.message(F.text.in_({"/create_project", "➕ Создать проект"}))
async def start_project_creation(event: Message | CallbackQuery, state: FSMContext, user: User):
    if isinstance(event, CallbackQuery):
        await event.answer()
        message = event.message
    else:
        message = event

    await state.clear()
    await state.set_state(ProjectCreateState.waiting_title)

    await message.answer(
        "🚀 <b>Создание проекта: Шаг 1 из 7 — Название проекта</b>\n\n"
        "Введи яркое и понятное название твоего проекта, стартапа или команды (до 100 символов):\n"
        "<i>Например: EcoCampus, UniRent, AI Study Mate</i>",
        parse_mode="HTML",
        reply_markup=cancel_reply_keyboard(),
    )


@router.callback_query(F.data == "projects:cancel")
async def cancel_project_creation(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.answer("Создание проекта отменено")
    try:
        await callback.message.delete()
    except Exception:
        pass
    await callback.message.answer(
        "❌ <b>Создание проекта отменено.</b>",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


@router.message(ProjectCreateState.waiting_title)
async def process_project_title(message: Message, state: FSMContext):
    text_val = (message.text or "").strip()
    if len(text_val) < 2 or len(text_val) > 100:
        await message.answer("Название проекта должно быть от 2 до 100 символов. Попробуй ещё раз:")
        return
    await state.update_data(project_title=text_val)
    await state.set_state(ProjectCreateState.waiting_pitch)
    await message.answer(
        f"✅ Название: <b>{html.escape(text_val)}</b>\n\n"
        "🎯 <b>Шаг 2 из 7 — Питч в одну строку</b>\n\n"
        "Опиши суть проекта одним предложением (до 150 символов):\n"
        "<i>Например: Платформа для совместной аренды квартир студентами без посредников</i>",
        parse_mode="HTML",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(ProjectCreateState.waiting_pitch)
async def process_project_pitch(message: Message, state: FSMContext):
    text_val = (message.text or "").strip()
    if len(text_val) < 5 or len(text_val) > 150:
        await message.answer("Питч должен быть от 5 до 150 символов. Попробуй ещё раз:")
        return
    await state.update_data(project_pitch=text_val)
    await state.set_state(ProjectCreateState.waiting_description)
    await message.answer(
        "📝 <b>Шаг 3 из 7 — Подробное описание</b>\n\n"
        "Какую проблему решает проект? Кто целевая аудитория? Что уже сделано? (до 1000 символов):",
        parse_mode="HTML",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(ProjectCreateState.waiting_description)
async def process_project_description(message: Message, state: FSMContext):
    text_val = (message.text or "").strip()
    if len(text_val) < 10 or len(text_val) > 1000:
        await message.answer("Описание должно быть от 10 до 1000 символов. Попробуй ещё раз:")
        return
    await state.update_data(project_description=text_val)
    await state.set_state(ProjectCreateState.waiting_stage)
    await message.answer(
        "📊 <b>Шаг 4 из 7 — Стадия проекта</b>\n\n"
        "На каком этапе находится проект сейчас? Выбери вариант:",
        parse_mode="HTML",
        reply_markup=project_stage_keyboard(),
    )


@router.callback_query(F.data.startswith("pstage:"), ProjectCreateState.waiting_stage)
async def process_project_stage(callback: CallbackQuery, state: FSMContext):
    stage_val = callback.data.split("pstage:")[1]
    await state.update_data(project_stage=stage_val)
    await callback.answer()
    await state.set_state(ProjectCreateState.waiting_roles)
    await callback.message.answer(
        "👥 <b>Шаг 5 из 7 — Кого ты ищешь в команду?</b>\n\n"
        "Укажи нужные роли и специализации через запятую:\n"
        "<i>Например: Frontend React, UI/UX дизайнер, Маркетолог</i>",
        parse_mode="HTML",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(ProjectCreateState.waiting_roles)
async def process_project_roles(message: Message, state: FSMContext):
    text_val = (message.text or "").strip()
    roles = [r.strip() for r in text_val.split(",") if r.strip()]
    if not roles:
        roles = ["Участник команды"]
    await state.update_data(project_roles=roles)
    await state.set_state(ProjectCreateState.waiting_conditions)
    await message.answer(
        "🤝 <b>Шаг 6 из 7 — Условия участия</b>\n\n"
        "Какие условия предлагаются участникам команды?",
        parse_mode="HTML",
        reply_markup=project_conditions_keyboard(),
    )


@router.callback_query(F.data.startswith("pcond:"), ProjectCreateState.waiting_conditions)
async def process_project_conditions(callback: CallbackQuery, state: FSMContext):
    cond_val = callback.data.split("pcond:")[1]
    await state.update_data(project_conditions=cond_val)
    await callback.answer()
    await state.set_state(ProjectCreateState.waiting_demo_url)
    await callback.message.answer(
        "🔗 <b>Шаг 7 из 7 — Ссылка на проект / демо / сайт</b>\n\n"
        "Отправь ссылку на сайт, репозиторий или прототип Figma.\n"
        "Если ссылки пока нет — отправь <b>-</b> (пропустить):",
        parse_mode="HTML",
        reply_markup=cancel_reply_keyboard(),
    )


@router.message(ProjectCreateState.waiting_demo_url)
async def process_project_demo_url(message: Message, state: FSMContext, user: User, db: AsyncSession):
    text_val = (message.text or "").strip()
    demo_url = None
    if text_val and text_val.lower() not in {"-", "нет", "пропустить", "none"}:
        candidate_url = text_val
        lower = candidate_url.lower()
        if lower.startswith(("javascript:", "data:", "vbscript:", "file:", "blob:")):
            await message.answer(
                "⚠️ <b>Некорректная ссылка!</b> Разрешены только http:// и https:// ссылки (или отправь <b>-</b>, чтобы пропустить).",
                parse_mode="HTML",
            )
            return
        if not (lower.startswith("http://") or lower.startswith("https://")):
            candidate_url = f"https://{candidate_url}"
        if not _is_valid_http_url(candidate_url):
            await message.answer(
                "⚠️ <b>Некорректная ссылка!</b> Укажи валидный URL без пробелов (например: <code>https://example.com</code>) или отправь <b>-</b>, чтобы пропустить.",
                parse_mode="HTML",
            )
            return
        demo_url = candidate_url[:300]

    token = uuid.uuid4().hex[:12]
    await state.update_data(project_demo=demo_url, publication_token=token)
    await state.set_state(ProjectCreateState.waiting_deck)
    buttons = InlineKeyboardBuilder()
    buttons.button(text="Отправить на проверку", callback_data=f"publish:review:{token}")
    buttons.button(text="Сохранить как черновик", callback_data=f"publish:draft:{token}")
    buttons.button(text="Отмена", callback_data="projects:cancel")
    buttons.adjust(1)
    await message.answer("Проект появится в ленте только после проверки.", reply_markup=buttons.as_markup())


@router.callback_query(F.data.startswith("publish:"), ProjectCreateState.waiting_deck)
async def publish_project(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    data = await state.get_data()
    _, mode, token = callback.data.split(":", 2)
    if mode not in {"draft", "review"} or token != data.get("publication_token"):
        return await callback.answer("Эта кнопка устарела", show_alert=True)
    draft = mode == "draft"
    try:
        new_project = await create_project(
            db, user_id=user.id, title=data["project_title"], pitch=data["project_pitch"],
            description=data["project_description"], stage=data["project_stage"],
            required_roles=data["project_roles"], conditions=data["project_conditions"],
            demo_url=data.get("project_demo"), publication='draft' if draft else 'review',
        )
    except ValueError as exc:
        return await callback.answer(str(exc)[:180] or "Не удалось сохранить проект", show_alert=True)
    await state.clear()
    await callback.answer()
    message = callback.message
    status = "сохранён как черновик" if draft else "отправлен на проверку"

    builder = InlineKeyboardBuilder()
    builder.button(text="📂 Мои проекты", callback_data="projects:my")
    builder.button(text="🔍 Смотреть ленту проектов", callback_data="top:swipe_next")
    builder.button(text="🚀 Открыть приложение", web_app=WebAppInfo(url=settings.webapp_url))
    builder.adjust(1)

    await message.answer(
        f"Проект «{html.escape(new_project.title)}» {status}.",
        parse_mode="HTML",
        reply_markup=builder.as_markup(),
    )


# ─────────────────────────────────────────────────────────────
# Список "Мои проекты" и кандидаты
# ─────────────────────────────────────────────────────────────
PROJECT_STATUS = dict(draft="Черновик", review="На проверке", open="Набор открыт",
                      paused="Набор приостановлен", filled="Команда собрана",
                      completed="Проект завершён", archived="В архиве", blocked="Заблокирован")
PROJECT_ACTIONS = dict(confirm="Подтвердить актуальность", review="На проверку", paused="Приостановить",
                       open="Возобновить набор", filled="Команда собрана", completed="Завершить", archived="В архив")
PROJECT_OPTIONS = dict(draft=("review", "archived"), review=("archived",),
                       open=("confirm", "paused", "filled", "completed", "archived"),
                       paused=("confirm", "open", "filled", "completed", "archived"),
                       filled=("open", "paused", "completed", "archived"), completed=("review", "archived"), archived=("review",))


@router.callback_query(F.data.startswith("plife:"))
async def manage_project(callback: CallbackQuery, user: User, db: AsyncSession):
    from database.project_lifecycle import act, state
    try:
        _, action, key = callback.data.split(":")
        pid = uuid.UUID(key)
        project = await get_project(db, pid)
        if not project or project.user_id != user.id:
            raise ValueError
        if action == "menu":
            current = state(project)
            builder = InlineKeyboardBuilder()
            for option in PROJECT_OPTIONS.get(current, ()):
                builder.button(text=PROJECT_ACTIONS[option], callback_data=f"plife:{option}:{key}")
            builder.button(text="Мои проекты", callback_data="projects:my")
            builder.adjust(1)
            await callback.answer()
            return await callback.message.answer(
                f"{html.escape(project.title)} — {PROJECT_STATUS[current]}", reply_markup=builder.as_markup())
        if action not in PROJECT_ACTIONS:
            raise ValueError
        result = await act(db, user.id, pid, action)
    except ValueError:
        return await callback.answer("Действие недоступно. Обновите список проектов.", show_alert=True)
    await callback.answer("Актуальность подтверждена" if action == "confirm" else PROJECT_STATUS[result])
    await callback.message.edit_reply_markup(reply_markup=None)
    await _render_my_projects(callback.message, user, db)


async def _render_my_projects(message: Message, user: User, db: AsyncSession):
    """Отрисовка списка проектов без вызова callback.answer()."""
    from database.project_lifecycle import state
    projects = await get_user_projects(db, user.id)
    if not projects:
        b = InlineKeyboardBuilder()
        b.button(text="➕ Создать проект", callback_data="projects:create")
        b.button(text="Организации", callback_data="org:home")
        b.button(text="Репутация и достижения", callback_data="pr:home")
        b.button(text="Мои команды", callback_data="tm:list")
        b.button(text="🏠 Главное меню", callback_data="settings:main_menu")
        b.adjust(1)
        await message.answer(
            "📂 <b>У тебя пока нет созданных проектов</b>\n\n"
            "Создай свой первый стартап или проект, чтобы собрать команду единомышленников и начать поиск соратников!",
            parse_mode="HTML",
            reply_markup=b.as_markup(),
        )
        return

    lines = []
    builder = InlineKeyboardBuilder()

    for idx, p in enumerate(projects, start=1):
        candidates = await get_project_candidates(db, p.id)
        cand_count = len(candidates)
        cand_badge = f"🔥 <b>{cand_count} новых откликов!</b>" if cand_count > 0 else "0 откликов"
        lines.append(f"{idx}. <b>{html.escape(p.title)}</b> ({html.escape(str(p.stage or ''))}) — {PROJECT_STATUS[state(p)]} · {cand_badge}")

        builder.button(text=f"Управление «{p.title[:24]}»", callback_data=f"plife:menu:{p.id.hex}")
        p_hex = p.id.hex
        builder.button(text=f"Найти участников · {p.title[:20]}", callback_data=f"sc:find:{p_hex}")
        builder.button(text=f"Статистика «{p.title[:20]}»", callback_data=f"pstats:14:{p_hex}")
        builder.button(text=f"Поделиться «{p.title[:24]}»", callback_data=f"plink:{p_hex}")
        builder.button(text=f"Продвижение «{p.title[:24]}»", callback_data=f"pb:{p_hex}")
        builder.button(text=f"Команда «{p.title[:24]}»", callback_data=f"tm:view:{p_hex}")
        builder.button(text=f"👥 Отклики «{p.title[:12]}» ({cand_count})", callback_data=f"fcand:list:{p_hex}")
        builder.button(text=f"🗑 Удалить «{p.title[:12]}»", callback_data=f"projects:delete:{p_hex}")

    builder.button(text="Мои отклики", callback_data="pi:mine:0:0")
    builder.button(text="Организации", callback_data="org:home")
    builder.button(text="Репутация и достижения", callback_data="pr:home")
    builder.button(text="Подборки проектов", callback_data="plist:menu")
    builder.button(text="Уведомления проектов", callback_data="palert:home")
    builder.button(text="Поиск участников · Видимость и предложения", callback_data="sc:home")
    builder.button(text="Мои команды", callback_data="tm:list")
    builder.button(text="➕ Создать ещё проект", callback_data="projects:create")
    builder.button(text="💡 Смотреть ленту проектов", callback_data="top:swipe_next")
    builder.adjust(1)

    text = (
        f"📂 <b>Твои проекты ({len(projects)}):</b>\n\n" +
        "\n".join(lines) +
        "\n\n<i>Нажми кнопку ниже для просмотра входящих откликов или управления:</i>"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=builder.as_markup())


@router.callback_query(F.data == "projects:my")
@router.message(F.text.in_({"/my_projects", "📂 Мои проекты"}))
async def show_my_projects(event: Message | CallbackQuery, user: User, db: AsyncSession):
    if isinstance(event, CallbackQuery):
        await event.answer()
        message = event.message
    else:
        message = event
    await _render_my_projects(message, user, db)


@router.callback_query(F.data.startswith("fcand:list:"))
async def view_project_candidates(callback: CallbackQuery, user: User, db: AsyncSession):
    proj_id_str = callback.data.split("fcand:list:")[1]
    try:
        proj_id = uuid.UUID(proj_id_str)
    except ValueError:
        await callback.answer("Ошибка проекта.", show_alert=True)
        return

    project = await get_project(db, proj_id)
    if not project or project.user_id != user.id:
        await callback.answer("Проект не найден.", show_alert=True)
        return

    candidates = await get_project_candidates(db, proj_id)
    if not candidates:
        await callback.answer("Новых откликов пока нет.", show_alert=True)
        return

    await callback.answer()
    await callback.message.answer(
        f"👥 <b>Отклики на проект «{html.escape(project.title)}» ({len(candidates)}):</b>",
        parse_mode="HTML",
    )

    for cand_user, swipe in candidates[:5]:
        p = cand_user.profile
        cand_name = p.name if (p and p.name) else "Студент"
        cand_role = p.project_role if (p and p.project_role) else "Участник"
        cand_skills = p.project_skills if (p and p.project_skills) else "Не указаны"
        cand_bio = p.project_bio if (p and p.project_bio) else ""

        action_badge = "⭐️ <b>Супер-отклик!</b>" if swipe.action == SwipeAction.superlike else "❤️ Отклик"
        cand_text = (
            f"{action_badge}\n"
            f"👤 <b>{html.escape(cand_name)}</b>{signup.education_suffix(cand_user)}\n"
            f"🎯 <b>Роль:</b> {html.escape(cand_role)}\n"
            f"💻 <b>Стек:</b> {html.escape(cand_skills)}\n"
        )
        if cand_bio:
            cand_text += f"💬 <b>О себе:</b> {html.escape(cand_bio)}\n"

        kb = founder_candidate_keyboard(project.id, cand_user.id)
        await callback.message.answer(cand_text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("projects:delete:"))
async def process_project_delete(callback: CallbackQuery, user: User, db: AsyncSession):
    proj_id_str = callback.data.split("projects:delete:")[1]
    try:
        proj_id = uuid.UUID(proj_id_str)
    except ValueError:
        await callback.answer("Ошибка проекта.", show_alert=True)
        return

    ok = await delete_project(db, proj_id, user.id)
    if ok:
        await callback.answer("Проект успешно удалён!", show_alert=True)
    else:
        await callback.answer("Не удалось удалить проект.", show_alert=True)

    await _render_my_projects(callback.message, user, db)