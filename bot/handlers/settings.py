"""
Настройки: смена режима, видимость анкеты, покупка суперлайков.
"""
import html
from typing import Optional, List, Dict, Any, Set
from aiogram import Router, F
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, StateFilter
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, update, delete
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.keyboards.swipe import (
    settings_keyboard, my_profile_keyboard, mode_keyboard,
    buy_superlike_keyboard, main_menu_keyboard, interests_keyboard, gender_keyboard,
    edit_profile_choice_keyboard,
    search_filters_keyboard, filter_age_keyboard, filter_year_keyboard, filter_major_keyboard,
    privacy_settings_keyboard, photo_privacy_keyboard,
)
from bot.services.signup import campus_name, navigate_universities, prompt_university
from bot.states.fsm import ProfileState, FilterState
from database import visibility
from database.crud import (
    set_user_mode, get_or_create_user_privacy, update_user_privacy,
    toggle_photo_privacy, is_user_online_visible_to, get_user_online_status_text_for,
)
from database.campuses import age_bounds, clean_major, encode_years, selected_years, validate_university
from database.models import User, ModeEnum, Profile, InterestTag, Swipe, UserPrivacy, University
from bot.utils.dynamic_settings import get_dynamic_pricing

def format_age(age: Optional[int]) -> str:
    if not age:
        return ""
    if 11 <= (age % 100) <= 19:
        suffix = "лет"
    elif age % 10 == 1:
        suffix = "год"
    elif age % 10 in (2, 3, 4):
        suffix = "года"
    else:
        suffix = "лет"
    return f", {age} {suffix}"

from services.profile_editor import snapshot

router = Router()


@router.message(StateFilter("*"), F.text.in_({"⚙️ Настройки", "Настройки", "/settings"}))
async def show_settings(message: Message, user: User, state: FSMContext = None):
    if state:
        await state.clear()
    is_vis = user.profile.is_visible if user.profile else True
    await message.answer(
        "⚙️ <b>Настройки</b>",
        parse_mode="HTML",
        reply_markup=settings_keyboard(user.mode.value, is_visible=is_vis, email_verified=user.email_verified),
    )


@router.callback_query(F.data == "auth:start_verification")
async def start_verification_callback(callback: CallbackQuery, state: FSMContext, user: User):
    """Запуск процесса верификации студента из настроек или профиля."""
    await callback.answer()
    if not getattr(settings, "EMAIL_VERIFICATION_ENABLED", False):
        await callback.message.answer(
            "ℹ️ <b>Верификация по корпоративной почте временно отключена.</b>\n\n"
            "Все функции поиска, свайпов и общения полностью доступны без подтверждения email! Приятного пользования 🎉",
            parse_mode="HTML",
        )
        return

    if user.email_verified:
        await callback.message.answer("✅ <b>Твой студенческий статус уже верифицирован!</b>", parse_mode="HTML")
        return

    from bot.states.fsm import AuthState
    await state.set_state(AuthState.waiting_email)
    await callback.message.answer(
        "🎓 <b>Верификация студента</b>\n\n"
        "Введи свой корпоративный email университета.\n"
        "Например: <code>student@university.example</code>\n\n"
        "✨ <b>После подтверждения ты получишь:</b>\n"
        "• Бейдж <b>[ 🎓 Верифицирован ]</b> в анкете\n"
        "• <b>+100 баллов</b> к рейтингу в Зале славы ⭐\n"
        "• <b>+3 ⭐️ Суперлайка</b> на баланс\n"
        "• Приоритет при показе анкеты в ленте свайпов 🚀",
        parse_mode="HTML",
    )


@router.callback_query(F.data == "settings:change_mode")
async def change_mode_prompt(callback: CallbackQuery):
    await callback.answer()
    await callback.message.answer(
        "Выбери режим:",
        reply_markup=mode_keyboard(),
    )


@router.callback_query(F.data == "settings:edit_interests")
async def edit_interests_prompt(callback: CallbackQuery, user: User, state: FSMContext, db: AsyncSession):
    if not user.profile:
        await callback.answer("Сначала заполни анкету!", show_alert=True)
        return
    await callback.answer()

    selected = list(user.profile.interest_ids or [])
    custom_interests = user.profile.custom_interests
    await state.update_data(
        selected_interests=selected,
        custom_interests=custom_interests,
        editing_from_settings=True,
        original_fields=snapshot(user.profile, "interest_ids custom_interests"),
    )
    await state.set_state(ProfileState.waiting_interests)

    result = await db.execute(select(InterestTag).order_by(InterestTag.id))
    tags = list(result.scalars().all())
    custom_note = (
        f"\n\n✍️ <i>Текущий свой интерес: {html.escape(user.profile.custom_interests)}</i>"
        if user.profile.custom_interests
        else ""
    )
    await callback.message.answer(
        f"Выбери интересующие теги или нажми <b>✍️ Написать свой</b>:{custom_note}",
        parse_mode="HTML",
        reply_markup=interests_keyboard(tags, selected),
    )


@router.callback_query(F.data == "settings:choose_edit_profile")
async def choose_edit_profile_callback(callback: CallbackQuery):
    await callback.answer()
    text = (
        "✏️ <b>Какую анкету ты хочешь отредактировать?</b>\n\n"
        "• <b>Знакомства</b> — анкета для общения, хобби, поиска друзей и отношений\n"
        "• <b>Карьера</b> — профессиональная анкета с навыками, стеком технологий и резюме"
    )
    try:
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=edit_profile_choice_keyboard())
    except Exception:
        await callback.message.answer(text, parse_mode="HTML", reply_markup=edit_profile_choice_keyboard())


@router.callback_query(F.data == "settings:back_to_settings")
async def back_to_settings_callback(callback: CallbackQuery, user: User, state: FSMContext):
    if await state.get_state() in FilterState.__all_states_names__:
        await state.clear()
    await callback.answer()
    is_vis = user.profile.is_visible if user.profile else True
    text = "⚙️ <b>Настройки</b>"
    try:
        await callback.message.edit_text(
            text,
            parse_mode="HTML",
            reply_markup=settings_keyboard(user.mode.value, is_visible=is_vis, email_verified=user.email_verified),
        )
    except Exception:
        await callback.message.answer(
            text,
            parse_mode="HTML",
            reply_markup=settings_keyboard(user.mode.value, is_visible=is_vis, email_verified=user.email_verified),
        )


@router.callback_query(F.data.startswith("visibility:"))
async def discovery_settings(callback: CallbackQuery, user: User, db: AsyncSession):
    from aiogram.utils.keyboard import InlineKeyboardBuilder
    actions = {f"visibility:{key}:{action}": visibility.Change(**{key: action == 'on'})
               for key in visibility.CHANNELS for action in ('on', 'off')}
    actions.update({f"visibility:pause:{p}": visibility.Change(pause=p) for p in visibility.PERIODS})
    state = await visibility.settings(db, user.id, actions.get(callback.data))
    await callback.answer()
    kb = InlineKeyboardBuilder()
    for key, label in visibility.CHANNELS.items():
        enabled = state[key]
        kb.button(text=f"{'✅' if enabled else '⚪'} {label}",
                  callback_data=f"visibility:{key}:{'off' if enabled else 'on'}")
    for period, label in visibility.PERIODS.items():
        if period != 'resume' or state['paused']:
            kb.button(text=label, callback_data=f"visibility:pause:{period}")
    kb.button(text="← Настройки", callback_data="settings:back_to_settings")
    kb.adjust(1, 1, 1, 1, 3, 1)
    status = 'Пауза выключена'
    if state['paused']:
        status = 'Пауза до ' + state['until'][:16].replace('T', ' ') + ' UTC' if state['until'] else 'Пауза без срока'
    text = (f"Видимость и пауза · {status}\n\n"
            "Пауза отключает все показы и новые приглашения, сохраняя выбор, мэтчи, чаты и команды. "
            "Общее скрытие анкеты и отдельные согласия на приглашения и доступ HR остаются в силе.")
    try:
        await callback.message.edit_text(text, reply_markup=kb.as_markup())
    except TelegramBadRequest as exc:
        if 'message is not modified' not in str(exc):
            await callback.message.answer(text, reply_markup=kb.as_markup())


@router.callback_query(F.data == "settings:privacy")
async def show_privacy_settings(callback: CallbackQuery, user: User, db: AsyncSession):
    await callback.answer()
    privacy = await get_or_create_user_privacy(db, user.id)
    text = (
        "🔒 <b>Настройки приватности профиля</b>\n\n"
        "Здесь ты можешь настроить видимость статуса онлайн, доступ к отправке сообщений, "
        "скрытие отдельных фото (будут заблюрены до взаимного мэтча) "
        "и показ личных данных (возраст, курс, email, доступ для HR)."
    )
    kb = privacy_settings_keyboard(privacy)
    try:
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    except Exception:
        await callback.message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "privacy:toggle_online")
async def toggle_online_privacy(callback: CallbackQuery, user: User, db: AsyncSession):
    privacy = await get_or_create_user_privacy(db, user.id)
    order = ["all", "matches", "nobody"]
    current = privacy.online_visibility or "all"
    next_mode = order[(order.index(current) + 1) % len(order)]
    privacy = await update_user_privacy(db, user.id, online_visibility=next_mode)
    labels = {"all": "Все пользователи 👁", "matches": "Только взаимные мэтчи ❤️", "nobody": "Никто (скрыт) 🔒"}
    await callback.answer(f"Статус онлайн: {labels.get(next_mode, next_mode)}")
    try:
        await callback.message.edit_reply_markup(reply_markup=privacy_settings_keyboard(privacy))
    except Exception:
        pass


@router.callback_query(F.data == "privacy:toggle_messages")
async def toggle_messages_privacy(callback: CallbackQuery, user: User, db: AsyncSession):
    privacy = await get_or_create_user_privacy(db, user.id)
    order = ["matches", "verified_only", "nobody"]
    current = privacy.message_permission or "matches"
    next_mode = order[(order.index(current) + 1) % len(order)]
    privacy = await update_user_privacy(db, user.id, message_permission=next_mode)
    labels = {"matches": "Все взаимные мэтчи 💬", "verified_only": "Только верифицированные 🎓", "nobody": "Запрещены 🔒"}
    await callback.answer(f"Сообщения: {labels.get(next_mode, next_mode)}")
    try:
        await callback.message.edit_reply_markup(reply_markup=privacy_settings_keyboard(privacy))
    except Exception:
        pass


@router.callback_query(F.data == "privacy:toggle_employer")
async def toggle_employer_privacy(callback: CallbackQuery, user: User, db: AsyncSession):
    privacy = await get_or_create_user_privacy(db, user.id)
    new_val = not bool(privacy.allow_employer_access)
    privacy = await update_user_privacy(db, user.id, allow_employer_access=new_val)
    status = "разрешён ✅" if new_val else "запрещён ❌"
    await callback.answer(f"Доступ работодателей: {status}")
    try:
        await callback.message.edit_reply_markup(reply_markup=privacy_settings_keyboard(privacy))
    except Exception:
        pass


@router.callback_query(F.data == "privacy:toggle_age")
async def toggle_age_privacy(callback: CallbackQuery, user: User, db: AsyncSession):
    privacy = await get_or_create_user_privacy(db, user.id)
    new_val = not bool(privacy.hide_age)
    privacy = await update_user_privacy(db, user.id, hide_age=new_val)
    status = "скрыт 🔒" if new_val else "виден 👁"
    await callback.answer(f"Возраст: {status}")
    try:
        await callback.message.edit_reply_markup(reply_markup=privacy_settings_keyboard(privacy))
    except Exception:
        pass


@router.callback_query(F.data == "privacy:toggle_course")
async def toggle_course_privacy(callback: CallbackQuery, user: User, db: AsyncSession):
    privacy = await get_or_create_user_privacy(db, user.id)
    new_val = not bool(privacy.hide_course)
    privacy = await update_user_privacy(db, user.id, hide_course=new_val)
    status = "скрыт 🔒" if new_val else "виден 👁"
    await callback.answer(f"Курс: {status}")
    try:
        await callback.message.edit_reply_markup(reply_markup=privacy_settings_keyboard(privacy))
    except Exception:
        pass


@router.callback_query(F.data == "privacy:toggle_email")
async def toggle_email_privacy(callback: CallbackQuery, user: User, db: AsyncSession):
    privacy = await get_or_create_user_privacy(db, user.id)
    new_val = not bool(privacy.hide_email)
    privacy = await update_user_privacy(db, user.id, hide_email=new_val)
    status = "скрыт 🔒" if new_val else "виден 👁"
    await callback.answer(f"Email: {status}")
    try:
        await callback.message.edit_reply_markup(reply_markup=privacy_settings_keyboard(privacy))
    except Exception:
        pass


@router.callback_query(F.data == "privacy:photo_main_info")
async def photo_main_info_callback(callback: CallbackQuery):
    await callback.answer(
        "⭐ Главное фото всегда остаётся открытым для всех студентов при свайпах!",
        show_alert=True,
    )


@router.callback_query(F.data == "privacy:photos")
async def manage_photo_privacy(callback: CallbackQuery, user: User, db: AsyncSession):
    await callback.answer()
    p = user.profile
    photos = list(p.photos) if (p and p.photos) else ([p.avatar_file_id] if (p and p.avatar_file_id) else [])
    photos = [x for x in photos if x]
    if not photos:
        await callback.message.answer(
            "⚠️ У тебя пока нет загруженных фотографий в анкете.\n"
            "Загрузи фото через <b>📸 Фото: Знакомства / Карьера</b>.",
            parse_mode="HTML",
        )
        return

    privacy = await get_or_create_user_privacy(db, user.id)
    priv_photos = privacy.private_photos or []
    text = (
        "📸 <b>Приватность фотографий</b>\n\n"
        "• <b>Главное фото</b> всегда открыто для всех студентов при свайпах.\n"
        "• Для <b>дополнительных фото</b> (2-е и 3-е) можно включить скрытие: "
        "до взаимного мэтча они будут заблюрены с плашкой 🔒, а после мэтча откроются автоматически!\n\n"
        "<i>Нажми на кнопку с номером фото, чтобы переключить режим:</i>"
    )
    kb = photo_privacy_keyboard(photos, priv_photos)
    try:
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=kb)
    except Exception:
        await callback.message.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data.startswith("privacy:toggle_photo:"))
async def toggle_photo_callback(callback: CallbackQuery, user: User, db: AsyncSession):
    from bot.keyboards.swipe import photo_callback
    p = user.profile
    photos = list(p.photos or [p.avatar_file_id]) if p else []
    try:
        _, _, pos, flag, _ = callback.data.split(":")
        idx = int(pos)
        private = flag == "1"
        if idx < 0 or callback.data != photo_callback(idx, photos[idx], private):
            raise ValueError
        privacy, is_now_private = await toggle_photo_privacy(
            db, user.id, photos[idx], expected_private=private, index=idx)
        photos = list(p.photos or [p.avatar_file_id])
    except (ValueError, IndexError):
        await callback.answer("Галерея изменилась. Открой её заново.", show_alert=True)
        return
    status_text = "🔒 Теперь доступно только взаимным мэтчам!" if is_now_private else "👁 Теперь открыто для всех!"
    await callback.answer(f"Фото {idx + 1}: {status_text}", show_alert=True)
    kb = photo_privacy_keyboard(photos, privacy.private_photos or [])
    try:
        await callback.message.edit_reply_markup(reply_markup=kb)
    except Exception:
        pass



@router.callback_query(F.data == "settings:edit_profile")
async def edit_profile_prompt(callback: CallbackQuery, state: FSMContext, user: User):
    await callback.answer()
    from bot.handlers.profile import start_profile_creation
    await start_profile_creation(callback.message, state, quick=False)
    await state.update_data(original_fields=snapshot(user.profile,
        "name age year major goal gender target_gender interest_ids custom_interests photos avatar_file_id video_file_id"))


@router.callback_query(F.data == "settings:edit_gender")
async def edit_gender_prompt(callback: CallbackQuery, state: FSMContext, user: User):
    await state.update_data(editing_gender_from_settings=True, original_fields=snapshot(user.profile, "gender target_gender"))
    await state.set_state(ProfileState.waiting_gender)
    await callback.answer()
    await callback.message.answer(
        "👫 <b>Выбери твой пол:</b>",
        parse_mode="HTML",
        reply_markup=gender_keyboard(),
    )


@router.callback_query(F.data.in_({"settings:choose_photo_mode", "settings:edit_media"}))
async def choose_photo_mode_callback(callback: CallbackQuery):
    await callback.answer()
    from bot.keyboards.swipe import choose_photo_mode_keyboard
    await callback.message.answer(
        "📸 <b>В каком разделе ты хочешь изменить фото?</b>\n\n"
        "• <b>❤️ Знакомства:</b> личные фото и видеовизитка (до 3 фото + 1 видео)\n"
        "• <b>💼 Карьера:</b> деловой портрет для HR, работодателей и поиска проектов\n\n"
        "<i>Фото в этих разделах настраиваются и хранятся полностью раздельно!</i>",
        parse_mode="HTML",
        reply_markup=choose_photo_mode_keyboard(),
    )


@router.callback_query(F.data == "settings:edit_dating_media")
async def edit_dating_media_prompt(callback: CallbackQuery, state: FSMContext, user: User):
    await callback.answer()
    from bot.keyboards.swipe import media_upload_keyboard
    await state.set_state(ProfileState.waiting_photo)
    await state.update_data(photos=[], video_file_id=None, editing_media_from_settings=True)
    await callback.message.answer(
        "📸 <b>Обновление фото и видео для «❤️ Знакомства»:</b>\n\n"
        "• Можно отправить <b>сразу альбомом</b> или по одному: <b>до 3 фото</b> и <b>1 видео</b> (до 10 МБ 🎥).\n"
        "• Первое отправленное фото станет твоей главной аватаркой в знакомствах.\n"
        "<i>Деловое фото для Карьеры при этом останется прежним.</i>\n\n"
        "<i>Выбери в галерее и отправь фото/видео, затем нажми <b>✔️ Завершить загрузку</b></i>",
        parse_mode="HTML",
        reply_markup=media_upload_keyboard(0, False),
    )


@router.callback_query(F.data == "settings:edit_career_photo")
async def edit_career_photo_prompt(callback: CallbackQuery, state: FSMContext, user: User):
    await callback.answer()
    from bot.states.fsm import CareerProfileState
    from bot.keyboards.swipe import career_photo_upload_keyboard
    await state.set_state(CareerProfileState.waiting_career_photo)
    await state.update_data(editing_career_photo_only=True, original_fields=snapshot(user.profile, "career_avatar_file_id"))

    has_dating_photo = bool(user.profile and user.profile.avatar_file_id)
    await callback.message.answer(
        "💼 <b>Обновление делового фото для «🎯 Карьера»:</b>\n\n"
        "Загрузи портретное/деловое фото для профессиональной анкеты.\n"
        "Оно будет отображаться работодателям (HR) и студентам в карьерном поиске.\n"
        "<i>Фото в разделе «Знакомства» при этом останется прежним.</i>",
        parse_mode="HTML",
        reply_markup=career_photo_upload_keyboard(has_dating_photo=has_dating_photo),
    )


@router.callback_query(F.data == "settings:edit_career_profile")
async def edit_career_profile_prompt(callback: CallbackQuery, user: User, state: FSMContext, db: AsyncSession):
    await callback.answer()
    from bot.handlers.profile import start_career_profile_creation
    await start_career_profile_creation(callback, state, user, db)


@router.callback_query(F.data == "profile:view_dating")
async def view_dating_profile_callback(callback: CallbackQuery, user: User, db: AsyncSession):
    await callback.answer()
    await show_my_profile(callback.message, user, db, view_mode="dating")


@router.callback_query(F.data == "profile:view_career")
async def view_career_profile_callback(callback: CallbackQuery, user: User, db: AsyncSession):
    await callback.answer()
    await show_my_profile(callback.message, user, db, view_mode="career")


@router.callback_query(F.data == "profile:view_projects")
async def view_projects_profile_callback(callback: CallbackQuery, user: User, db: AsyncSession):
    await callback.answer()
    await show_my_profile(callback.message, user, db, view_mode="projects")


@router.callback_query(F.data.startswith("mode:"))
async def set_mode(callback: CallbackQuery, user: User, db: AsyncSession, state: FSMContext = None):
    mode_str = callback.data.split(":")[1]
    if mode_str == "career":
        mode = ModeEnum.career
        label = "🎯 Карьера"
    elif mode_str == "projects":
        mode = ModeEnum.projects
        label = "💡 Проекты"
    else:
        mode = ModeEnum.dating
        label = "❤️ Знакомства"

    await set_user_mode(db, user.id, mode)
    await callback.answer(f"Режим изменён: {label}")
    await callback.message.edit_reply_markup(reply_markup=None)

    if (mode == ModeEnum.career and (not user.profile or not user.profile.career_is_complete)) or (
        mode == ModeEnum.projects and (not user.profile or not user.profile.project_is_complete)
    ):
        from bot.handlers.browse import show_mode_preview
        await show_mode_preview(callback.message, user, db, mode)
        return

    extra_text = ""
    if mode == ModeEnum.career:
        extra_text = "\n\n💼 <i>Компании видят топ-50. Чем выше ты в этом списке, тем чаще они пишут тебе первыми.</i>"
    elif mode == ModeEnum.projects:
        extra_text = "\n\n💡 <i>Здесь студенты объединяются в стартапы, хакатон-команды и находят кофаундеров!</i>"

    await callback.message.answer(
        f"✅ Режим изменён на <b>{label}</b>{extra_text}",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )


@router.callback_query(F.data == "settings:toggle_visibility")
async def toggle_visibility(callback: CallbackQuery, user: User, db: AsyncSession):
    if not user.profile:
        await callback.answer("Сначала заполни анкету!")
        return

    new_state = not user.profile.is_visible
    try:
        await visibility.settings(db, user.id, visibility.Change(visible=new_state))
    except visibility.NotReady as exc:
        await callback.answer(str(exc), show_alert=True)
        return

    label = "включена в поиске" if new_state else "скрыта из поиска"
    await callback.answer(f"Твоя анкета {label}!")
    try:
        await callback.message.edit_reply_markup(
            reply_markup=settings_keyboard(user.mode.value, is_visible=new_state, email_verified=user.email_verified)
        )
    except Exception:
        pass

    msg = (
        "Общая видимость включена. Пауза и ограничения по направлениям сохраняются."
        if new_state
        else "🔒 <b>Твоя анкета скрыта из поиска.</b>"
    )
    await callback.message.answer(msg, parse_mode="HTML")


@router.callback_query(F.data == "settings:reset_swipes")
@router.message(F.text == "/reset_swipes")
async def reset_user_swipes(event, user: User, db: AsyncSession):
    admin_ids = settings.admin_ids
    is_admin = user.id in admin_ids or getattr(user, "is_fake", False)

    if not is_admin:
        if isinstance(event, CallbackQuery):
            await event.answer("Команда доступна только администраторам и тестировщикам.", show_alert=True)
        else:
            await event.answer("⚠️ Команда доступна только администраторам и тестировщикам.")
        return

    from sqlalchemy import delete, select, or_, and_, case
    from database.models import Swipe, Match, Project, SwipeAction

    matched_partners_subq = select(
        case(
            (Match.user1_id == user.id, Match.user2_id),
            else_=Match.user1_id,
        )
    ).where(
        or_(Match.user1_id == user.id, Match.user2_id == user.id)
    )

    await db.execute(
        delete(Swipe).where(
            and_(
                Swipe.from_user_id == user.id,
                ~Swipe.to_user_id.in_(matched_partners_subq),
                or_(Swipe.to_project_id.is_(None), and_(Swipe.action == SwipeAction.skip,
                    ~Swipe.to_project_id.in_(select(Project.id).where(Project.user_id == user.id)))),
            )
        )
    )
    # Match и ChatMessage НЕ удаляем, чтобы не уничтожать пары и чаты
    await db.commit()

    msg_text = (
        "🔄 <b>История свайпов сброшена!</b>\n\n"
        "Анкеты снова доступны для просмотра (твои мэтчи и чаты сохранены).\n"
        "Нажми <b>🔍 Смотреть анкеты</b> в меню, чтобы начать свайпы заново."
    )

    if isinstance(event, CallbackQuery):
        await event.answer("Свайпы сброшены! Пары сохранены.")
        await event.message.answer(msg_text, parse_mode="HTML")
    else:
        await event.answer(msg_text, parse_mode="HTML")



# ─── Фильтры поиска анкет ─────────────────────────────────────
async def _filter_screen(message: Message, text, markup, *, edit: bool = True):
    if edit:
        try:
            await message.edit_text(text, parse_mode="HTML", reply_markup=markup)
            return
        except TelegramBadRequest:
            pass  # Например, сообщение с фото нельзя заменить текстом.
    await message.answer(text, parse_mode="HTML", reply_markup=markup)


async def _render_search_filters(message: Message, user: User, db: AsyncSession, *, edit: bool = True):
    p = user.profile
    if not p:
        await message.answer("Сначала заполни анкету через /start.")
        return
    low, high = age_bounds(p)
    age = f"{low}–{high} лет"
    years = ", ".join(map(str, selected_years(p))) or "Любые"
    major = p.filter_major if p.filter_major and p.filter_major != "all" else "Любое"
    university = "Любой"
    if p.filter_university_id is not None:
        school = await db.get(University, p.filter_university_id)
        university = (school.short_name or school.name) if school else "Вуз недоступен"
    text = (
        "🎯 <b>Фильтры поиска людей</b>\n\n"
        f"🎂 Возраст: {age}\n"
        f"🏛 Вуз: {html.escape(university)}\n"
        f"🎓 Курсы: {years}\n"
        f"📚 Факультет или направление: {html.escape(major)}\n\n"
        "Нажми на фильтр, чтобы изменить его."
    )
    markup = search_filters_keyboard(age=age, university=university, years=years, major=major)
    await _filter_screen(message, text, markup, edit=edit)


async def _save_filters(message: Message, user: User, state: FSMContext, db: AsyncSession, *, edit=True, **values):
    if user.profile:
        await db.execute(update(Profile).where(Profile.user_id == user.id).values(**values))
        await db.commit()
    await state.clear()
    await _render_search_filters(message, user, db, edit=edit)


@router.callback_query(F.data == "settings:filters", StateFilter(None, FilterState))
async def show_search_filters(callback: CallbackQuery, user: User, state: FSMContext, db: AsyncSession):
    await callback.answer()
    await state.clear()
    await _render_search_filters(callback.message, user, db)


@router.message(StateFilter(FilterState), F.text.in_({"❌ Отмена", "Отмена", "/cancel"}))
async def cancel_filter_input(message: Message, user: User, state: FSMContext, db: AsyncSession):
    await state.clear()
    await _render_search_filters(message, user, db, edit=False)


@router.callback_query(F.data == "filter:edit_age", StateFilter(None))
async def filter_edit_age_prompt(callback: CallbackQuery):
    await callback.answer()
    text = "🎂 <b>Фильтр по возрасту</b>\n\nВыбери диапазон или введи свой."
    await _filter_screen(callback.message, text, filter_age_keyboard())


@router.callback_query(F.data.startswith("filter_set_age:"), StateFilter(None, FilterState.waiting_custom_age_range))
async def filter_set_age_callback(callback: CallbackQuery, user: User, state: FSMContext, db: AsyncSession):
    val = callback.data.split(":", 1)[1]
    if val == "custom":
        await callback.answer()
        await state.set_state(FilterState.waiting_custom_age_range)
        await callback.message.answer(
            "✍️ Напиши желаемый диапазон возраста через дефис (например: <code>18-23</code> или <code>19-27</code>):",
            parse_mode="HTML",
        )
        return

    parts = val.split(":")
    if len(parts) != 2 or not all(n.isdecimal() for n in parts) or not 18 <= int(parts[0]) <= int(parts[1]) <= 60:
        await callback.answer("Выбери диапазон от 18 до 60 лет.", show_alert=True)
        return
    await callback.answer()
    await _save_filters(callback.message, user, state, db, filter_min_age=int(parts[0]), filter_max_age=int(parts[1]))


@router.message(FilterState.waiting_custom_age_range)
async def process_custom_age_range(message: Message, state: FSMContext, user: User, db: AsyncSession):
    if not message.text:
        await message.answer("⚠️ Пожалуйста, укажи диапазон в формате <code>18-24</code>:", parse_mode="HTML")
        return
    text_val = message.text.strip().replace(" ", "")
    import re
    match = re.match(r"^(\d{2})[-–—](\d{2})$", text_val)
    if not match:
        await message.answer("⚠️ Пожалуйста, укажи диапазон в формате <code>18-24</code>:", parse_mode="HTML")
        return

    min_a, max_a = int(match.group(1)), int(match.group(2))
    if not 18 <= min_a <= max_a <= 60:
        await message.answer("⚠️ Укажи возраст от 18 до 60 лет, сначала меньший, затем больший:")
        return

    await _save_filters(message, user, state, db, edit=False, filter_min_age=min_a, filter_max_age=max_a)


@router.callback_query(F.data == "filter:edit_university", StateFilter(None))
async def filter_edit_university_prompt(callback: CallbackQuery, state: FSMContext, db: AsyncSession):
    await callback.answer()
    await state.set_state(FilterState.waiting_university)
    await prompt_university(callback.message, state, db, query="")


@router.message(FilterState.waiting_university)
async def filter_search_university(message: Message, state: FSMContext, db: AsyncSession):
    await prompt_university(message, state, db, query=message.text or "")


@router.callback_query(F.data.startswith("filter_campus:"), FilterState.waiting_university)
async def filter_set_university(callback: CallbackQuery, user: User, state: FSMContext, db: AsyncSession):
    if await navigate_universities(callback, state, db):
        return
    choice = callback.data.split(":", 1)[1]
    if choice != "all" and not choice.isdecimal():
        await callback.answer("Выбери вуз из списка.", show_alert=True)
        return
    try:
        school = await validate_university(db, None if choice == "all" else int(choice))
    except ValueError as exc:
        await callback.answer(str(exc), show_alert=True)
        return
    await callback.answer()
    await _save_filters(callback.message, user, state, db, filter_university_id=school.id if school else None)


async def _show_years(message: Message, state: FSMContext, years: list[int]):
    await state.update_data(selected_years=years)
    text = ("🎓 <b>Курсы</b>\n\nОтметь один или несколько курсов, например 2 и 4. "
            "Повторное нажатие снимает отметку. Если ничего не выбрать, подойдёт любой курс.")
    await _filter_screen(message, text, filter_year_keyboard(years))


@router.callback_query(F.data == "filter:edit_year", StateFilter(None))
async def filter_edit_year_prompt(callback: CallbackQuery, user: User, state: FSMContext):
    await callback.answer()
    await state.set_state(FilterState.waiting_years)
    await _show_years(callback.message, state, selected_years(user.profile))


@router.callback_query(F.data.startswith("filter_year:"), FilterState.waiting_years)
async def filter_set_year_callback(callback: CallbackQuery, user: User, state: FSMContext, db: AsyncSession):
    value = callback.data.split(":", 1)[1]
    years = (await state.get_data()).get("selected_years", [])
    if value in {"1", "2", "3", "4", "5", "6"}:
        await callback.answer()
        await _show_years(callback.message, state, sorted(set(years) ^ {int(value)}))
        return
    if value not in {"all", "apply"}:
        await callback.answer("Выбери курс от 1 до 6.", show_alert=True)
        return
    await callback.answer()
    await _save_filters(callback.message, user, state, db, filter_min_year=1, filter_max_year=6,
                        filter_years=encode_years(years) if value == "apply" else None)


@router.callback_query(F.data == "filter:edit_major", StateFilter(None))
async def filter_edit_major_prompt(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.set_state(FilterState.waiting_custom_major)
    text = ("📚 <b>Факультет или направление</b>\n\n"
            "Напиши, кого ищешь, например «Стоматология» или «Экономика». Можно ввести сокращение.")
    await _filter_screen(callback.message, text, filter_major_keyboard())


@router.message(FilterState.waiting_custom_major)
async def process_custom_major(message: Message, state: FSMContext, user: User, db: AsyncSession):
    major = clean_major(message.text or "")
    if not 2 <= len(major) <= 100 or major.startswith("/") or major == "all":
        await message.answer("Напиши название от 2 до 100 символов.", reply_markup=filter_major_keyboard())
        return
    await _save_filters(message, user, state, db, edit=False, filter_major=major)


@router.callback_query(F.data == "filter_set_major:all", FilterState.waiting_custom_major)
async def filter_clear_major(callback: CallbackQuery, user: User, state: FSMContext, db: AsyncSession):
    await callback.answer()
    await _save_filters(callback.message, user, state, db, filter_major=None)


@router.callback_query(F.data == "filter:reset", StateFilter(None, FilterState))
async def filter_reset_callback(callback: CallbackQuery, user: User, state: FSMContext, db: AsyncSession):
    await callback.answer("Фильтры сброшены")
    await _save_filters(callback.message, user, state, db, filter_min_age=18, filter_max_age=60,
                        filter_min_year=1, filter_max_year=6, filter_years=None,
                        filter_university_id=None, filter_major=None, target_gender="all")


async def send_buy_menu(target: Message | CallbackQuery, user: User):
    """Отправляет витрину тарифов, суперлайков и бустов."""
    balance = user.superlike_balance
    from bot.utils.dynamic_settings import get_payment_products_catalog
    catalog = await get_payment_products_catalog()
    active_products = [p for p in catalog if p.get("is_active", True)]

    lines = ["💎 <b>Тарифы, суперлайки и услуги СтудМэч</b>\n"]
    for p in active_products:
        emoji = html.escape(str(p.get("emoji", "💎")))
        name = html.escape(str(p.get("name", "Услуга")))
        price = p.get("price", 0)
        desc = html.escape(str(p.get("description", "")))
        desc_str = f"\n<i>{desc}</i>" if desc else ""
        lines.append(f"{emoji} <b>{name}</b> — <b>{price} ₽</b>{desc_str}")

    lines.append(f"\nБаланс суперлайков: <b>{balance}</b> ⭐️")
    lines.append("👉 <i>Выбери тариф для оплаты ниже:</i>")

    text = "\n\n".join(lines)
    kb = buy_superlike_keyboard(catalog=active_products)

    if isinstance(target, CallbackQuery):
        await target.answer()
        await target.message.answer(text, parse_mode="HTML", reply_markup=kb)
    else:
        await target.answer(text, parse_mode="HTML", reply_markup=kb)


@router.callback_query(F.data == "settings:buy")
async def show_buy(callback: CallbackQuery, user: User):
    await send_buy_menu(callback, user)


@router.message(
    StateFilter("*"),
    F.text.in_({
        "🪢 Пригласить друга (+50 🎓)",
        "🪢 Пригласить друзей (+3 ⭐️)",
        "Пригласить друга",
        "Пригласить друзей",
    }),
)
@router.message(StateFilter("*"), Command("ref"))
@router.callback_query(F.data == "settings:ref_link")
async def show_referral_link(event, user: User, db: AsyncSession, state: FSMContext = None):
    if state:
        await state.clear()
    bot_info = await event.bot.get_me()
    from services.invites import issue
    code = await issue(db, user.id)
    if not code:
        return await event.answer('Сначала завершите регистрацию')
    await db.commit()
    ref_url = f"https://t.me/{bot_info.username}?start={code}"

    from urllib.parse import quote
    from aiogram.utils.keyboard import InlineKeyboardBuilder

    share_text = "Привет! StudMatch — комьюнити твоего университета: проекты, стажировки, друзья и любовь в одном боте. Присоединяйся!"
    share_url = f"https://t.me/share/url?url={quote(ref_url)}&text={quote(share_text)}"

    builder = InlineKeyboardBuilder()
    builder.button(text="🚀 Поделиться с другом", url=share_url)

    text = (
        f"🔗 <b>Приглашай друзей в StudMatch!</b>\n\n"
        f"Нажми на ссылку ниже или кнопку <b>«🚀 Поделиться с другом»</b>:\n"
        f"👉 <a href=\"{ref_url}\">{ref_url}</a>\n\n"
        f"🎁 За каждого зарегистрировавшегося друга ты получаешь <b>+3 ⭐️ Суперлайка</b>!"
    )

    if isinstance(event, CallbackQuery):
        await event.answer()
        await event.message.answer(text, parse_mode="HTML", reply_markup=builder.as_markup(), disable_web_page_preview=True)
    else:
        await event.answer(text, parse_mode="HTML", reply_markup=builder.as_markup(), disable_web_page_preview=True)


@router.message(StateFilter("*"), F.text.in_({"🐾 Мой профиль", "👤 Мой профиль", "Мой профиль", "/profile"}))
async def show_my_profile(
    message: Message,
    user: User,
    db: AsyncSession,
    state: FSMContext = None,
    view_mode: str = "current",
):
    if state:
        await state.clear()
    profile = user.profile
    if not profile or not profile.name:
        await message.answer("У тебя ещё нет анкеты. Напиши /start чтобы создать.")
        return

    score_val = profile.rating_score or 0.0
    year_str = f"{profile.year} курс" if profile.year else "Студент"
    name = html.escape(profile.name or "Студент")
    major = html.escape(profile.major or "")
    email_str = html.escape(user.email or "не указан")

    univ_str = html.escape(campus_name(user))

    age_val = getattr(profile, "age", None)
    if not age_val:
        year_num = getattr(profile, "year", None)
        if year_num and isinstance(year_num, int) and 1 <= year_num <= 6:
            age_val = 17 + year_num
        else:
            age_val = 19
    age_formatted = format_age(age_val).lstrip(", ")

    # Бейдж верификации
    ver_badge = " 🎓" if user.email_verified else ""

    identity_parts = [f"<b>{name}</b>{ver_badge}"]
    if age_formatted:
        identity_parts.append(age_formatted)
    if univ_str:
        identity_parts.append(univ_str)
    if year_str:
        identity_parts.append(year_str)
    identity_line = ", ".join(identity_parts)

    is_career_view = (view_mode == "career") or (view_mode == "current" and user.mode == ModeEnum.career)
    is_projects_view = (view_mode == "projects") or (view_mode == "current" and user.mode == ModeEnum.projects)

    # Верхняя строка премиума
    top_line = "Premium 💎\n" if user.is_premium else ""

    # Блок статуса аккаунта
    account_info = []
    if user.is_premium and user.premium_until:
        prem_date = user.premium_until.strftime("%d.%m.%Y")
        account_info.append(f"• Премиум: <b>активен до {prem_date}</b> ✅")
    else:
        account_info.append("• Премиум: <b>не активен</b>")

    account_info.append(f"• Суперлайки: <b>{user.superlike_balance} ⭐️</b>")
    if user.email_verified:
        univ_note = f" ({univ_str})" if univ_str else ""
        account_info.append(f"• Верификация: <b>подтверждена</b>{univ_note} 🎓")
    elif getattr(settings, "EMAIL_VERIFICATION_ENABLED", False):
        account_info.append("• Верификация: <b>не подтверждена</b> (нажми кнопку ниже)")

    if user.email:
        account_info.append(f"• Почта: <code>{email_str}</code>")

    status_block = "\n".join(account_info)

    if is_projects_view:
        # Проектная анкета
        photo_file_id = profile.avatar_file_id
        role_text = html.escape(profile.project_role or "Не указана")
        skills_text = html.escape(profile.project_skills or "Не указаны")
        bio_text = html.escape(profile.project_bio or "Не указано")
        status_line = "✅ Заполнен" if profile.project_is_complete else "⚠️ Не заполнен"

        from database.crud import get_user_projects
        user_projects = await get_user_projects(db, user.id)
        proj_count = len(user_projects)

        parts = []
        if top_line:
            parts.append(top_line.strip())
        parts.append(identity_line)
        parts.append(f"💡 <b>Проекты и стартапы</b> ({status_line})")
        if major:
            parts.append(f"🏛 {major}")
        parts.append(f"⭐ Рейтинг: <b>{score_val:.0f} б.</b>")
        parts.append(f"\n🎯 <b>Роль в проектах:</b>\n{role_text}")
        parts.append(f"\n💻 <b>Стек и навыки:</b>\n{skills_text}")
        parts.append(f"\n💬 <b>О себе:</b>\n{bio_text}")
        parts.append(f"\n📂 <b>Активных проектов:</b> {proj_count} шт.")
        parts.append(f"\n📊 <b>Твой аккаунт:</b>\n{status_block}")

        text = "\n".join(parts)
        current_view_param = "projects"
    elif is_career_view:
        # Карьерная анкета
        photo_file_id = profile.career_avatar_file_id or profile.avatar_file_id
        skills_text = html.escape(profile.career_custom_skills or "Не указаны")
        goal_text = html.escape(profile.career_goal or "Не указана")
        work_fmt = html.escape(profile.career_work_format or "Не указан")
        status_line = "✅ Заполнена" if profile.career_is_complete else "⚠️ Не заполнена"

        parts = []
        if top_line:
            parts.append(top_line.strip())
        parts.append(identity_line)
        parts.append(f"🎯 <b>Карьера</b> ({status_line})")
        if major:
            parts.append(f"🏛 {major}")
        parts.append(f"💼 Формат: {work_fmt}")
        parts.append(f"⭐ Рейтинг: <b>{score_val:.0f} б.</b>")
        parts.append(f"\n💻 <b>Навыки и стек:</b>\n{skills_text}")
        parts.append(f"\n🎯 <b>Цель / Опыт:</b>\n{goal_text}")
        if profile.career_portfolio_url:
            parts.append(f"\n🔗 <b>Портфолио / Резюме:</b>\n{html.escape(profile.career_portfolio_url)}")
        parts.append(f"\n📊 <b>Твой аккаунт:</b>\n{status_block}")

        text = "\n".join(parts)
        current_view_param = "career"
    else:
        # Анкета Знакомств
        photo_file_id = profile.avatar_file_id
        g_str = "Парень" if profile.gender == "male" else ("Девушка" if profile.gender == "female" else None)
        tg_str = "Девушек" if profile.target_gender == "female" else ("Парней" if profile.target_gender == "male" else ("Всех" if profile.target_gender == "all" else None))
        gender_line = f"Пол: {g_str} · Ищу: {tg_str}" if (g_str and tg_str) else (f"Пол: {g_str}" if g_str else "")

        goal_text = html.escape(getattr(profile, "goal", "") or "Не заполнено")
        status_line = "✅ Заполнена" if profile.is_complete else "⚠️ Не заполнена"

        tags_text = ""
        if profile.interest_ids:
            res = await db.execute(select(InterestTag).where(InterestTag.id.in_(profile.interest_ids)))
            tags = res.scalars().all()
            tags_text = " ".join(f"#{html.escape(t.name)}" for t in tags)
        interests_parts = []
        if tags_text:
            interests_parts.append(tags_text)
        if profile.custom_interests:
            interests_parts.append(f"Свои: {html.escape(profile.custom_interests)}")
        interests_block = "\n".join(interests_parts) if interests_parts else ""

        parts = []
        if top_line:
            parts.append(top_line.strip())
        parts.append(identity_line)
        parts.append(f"❤️ <b>Знакомства</b> ({status_line})")
        if major:
            parts.append(f"🏛 {major}")
        if gender_line:
            parts.append(f"👫 {gender_line}")
        parts.append(f"⭐ Рейтинг: <b>{score_val:.0f} б.</b>")
        parts.append(f"\n💬 <b>О себе:</b>\n{goal_text}")
        if interests_block:
            parts.append(f"\n🏷 <b>Интересы:</b>\n{interests_block}")
        parts.append(f"\n📊 <b>Твой аккаунт:</b>\n{status_block}")

        text = "\n".join(parts)
        current_view_param = "dating"

    reply_kb = my_profile_keyboard(user, current_view=current_view_param)

    from bot.handlers.browse import _get_photo_input, _safe_media_caption, DEFAULT_FALLBACK_AVATAR_PATH
    from aiogram.types import InputMediaPhoto, InputMediaVideo

    media_caption = _safe_media_caption(text, 1024)
    text_safe = _safe_media_caption(text, 4096)

    if is_career_view:
        # Для карьеры отправляем деловое фото
        photo_input = _get_photo_input(photo_file_id) or _get_photo_input(DEFAULT_FALLBACK_AVATAR_PATH)
        if photo_input:
            try:
                await message.answer_photo(
                    photo=photo_input,
                    caption=media_caption,
                    parse_mode="HTML",
                    reply_markup=reply_kb,
                )
                return
            except Exception:
                pass
    else:
        # Для знакомств проверяем всю галерею (до 3 фото + 1 видео)
        photos = list(profile.photos) if profile.photos else ([profile.avatar_file_id] if profile.avatar_file_id else [])
        photos = photos[:3]
        video_id = profile.video_file_id
        if not photos and not video_id:
            photos = [DEFAULT_FALLBACK_AVATAR_PATH]
        total_media_count = len(photos) + (1 if video_id else 0)

        if total_media_count > 1:
            media_group = []
            is_first = True
            for p_id in photos:
                p_input = _get_photo_input(p_id)
                if p_input:
                    if is_first:
                        media_group.append(InputMediaPhoto(media=p_input, caption=media_caption, parse_mode="HTML"))
                        is_first = False
                    else:
                        media_group.append(InputMediaPhoto(media=p_input))

            if video_id:
                v_input = _get_photo_input(video_id)
                if v_input:
                    if is_first:
                        media_group.append(InputMediaVideo(media=v_input, caption=media_caption, parse_mode="HTML"))
                        is_first = False
                    else:
                        media_group.append(InputMediaVideo(media=v_input))

            if media_group:
                try:
                    await message.answer_media_group(media=media_group)
                    await message.answer("👇 <b>Управление профилем:</b>", parse_mode="HTML", reply_markup=reply_kb)
                    return
                except Exception:
                    pass

        if photos:
            p_input = _get_photo_input(photos[0])
            if p_input:
                try:
                    await message.answer_photo(
                        photo=p_input,
                        caption=media_caption,
                        parse_mode="HTML",
                        reply_markup=reply_kb,
                    )
                    return
                except Exception:
                    pass

        if video_id:
            v_input = _get_photo_input(video_id)
            if v_input:
                try:
                    await message.answer_video(
                        video=v_input,
                        caption=media_caption,
                        parse_mode="HTML",
                        reply_markup=reply_kb,
                    )
                    return
                except Exception:
                    pass

    await message.answer(text_safe, parse_mode="HTML", reply_markup=reply_kb)