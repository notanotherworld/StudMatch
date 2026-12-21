"""
Хэндлер /start:
1. Показ соглашения о персональных данных
2. Первая анкета или меню разделов
"""
import html
from aiogram import Router, F
from aiogram.filters import CommandStart, CommandObject, Command
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from typing import Optional
from bot.states.fsm import ConsentState, ProfileState
from bot.services import signup
from bot.keyboards.swipe import consent_keyboard, main_menu_keyboard, hr_invite_linked_keyboard, feature_keyboard
from database.crud import set_user_consent, get_user, add_superlikes
from database.models import User
from web.utils.legal import get_legal_urls

from bot.handlers import academy

router = Router()
router.include_router(academy.router)

_LEGAL_URLS = get_legal_urls()


def _extract_hr_token(args: Optional[str]) -> Optional[str]:
    """Извлекает регистрозависимый инвайт-токен из аргумента `/start hr_<token>`."""
    raw = (args or "").strip()
    if raw.lower().startswith("hr_"):
        token = raw[3:].strip()
        return token or None
    return None


async def _is_user_hr(db: Optional[AsyncSession], user_id: int) -> bool:
    if db is None:
        return False
    try:
        from services.vacancy_matching import get_hr_profiles_for_user
        return bool(await get_hr_profiles_for_user(db, user_id))
    except Exception:
        return False


async def _process_hr_invite_link(
    message: Message,
    user: User,
    db: AsyncSession,
    token: str,
) -> bool:
    """Привязывает пользователя как HR-рекрутера по инвайт-токену и отправляет приветствие."""
    from services.vacancy_matching import (
        link_recruiter_by_invite,
        InviteInvalidError,
        VacancyDomainError,
    )

    try:
        recruiter, employer, newly_linked = await link_recruiter_by_invite(db, user.id, token)
    except (InviteInvalidError, VacancyDomainError) as exc:
        await message.answer(
            f"⚠️ <b>Не удалось активировать приглашение HR</b>\n\n{html.escape(exc.message)}",
            parse_mode="HTML",
        )
        return False

    company_name = html.escape(employer.company_name or "компании")
    rec_name = html.escape(recruiter.display_name or "рекрутер")
    status_line = (
        f"Вы привязаны к компании <b>{company_name}</b> как рекрутер (<b>{rec_name}</b>)."
        if newly_linked
        else f"Вы уже привязаны к компании <b>{company_name}</b> как рекрутер (<b>{rec_name}</b>)."
    )

    try:
        from aiogram.types import MenuButtonWebApp, WebAppInfo
        from bot.config import settings
        await message.bot.set_chat_menu_button(
            chat_id=message.chat.id,
            menu_button=MenuButtonWebApp(
                text="🚀 StudMatch App",
                web_app=WebAppInfo(url=settings.webapp_url),
            ),
        )
    except Exception:
        pass

    await message.answer(
        f"👔 <b>HR-кабинет подключён!</b>\n\n"
        f"{status_line}\n\n"
        "Теперь вы можете просматривать отклики и свайпать кандидатов прямо в боте или в Mini App:",
        parse_mode="HTML",
        reply_markup=hr_invite_linked_keyboard(token),
    )
    await message.answer(
        "📋 Раздел <b>«👔 HR-подбор»</b> добавлен в главное меню:",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(is_hr=True),
    )
    return True

WELCOME_TEXT = """👋 <b>Добро пожаловать в StudMatch!</b>

Здесь можно познакомиться со студентами, найти команду для проекта или выбрать стажировку.

Для старта нужна одна анкета. Заполни её за 7 шагов: хватит одного фото, а интересы и рассказ о себе можно добавить позже. Показывать ли тебя в поиске, решаешь ты."""

CONSENT_TEXT = (
    "📋 <b>Согласие на обработку персональных данных (152-ФЗ РФ)</b>\n\n"
    "Сервис предназначен для совершеннолетних пользователей (<b>18+</b>). "
    "Для работы платформы мы обрабатываем добровольно указанные тобой сведения:\n"
    "— Telegram ID, username, имя, возраст, вуз, курс и направление\n"
    "— Фотографии, анкету для знакомств/карьеры/проектов и достижения\n"
    "— Корпоративный email университета (при прохождении верификации)\n\n"
    "🔒 Базы данных размещены на территории РФ в соответствии со ст. 18 152-ФЗ.\n\n"
    "Ознакомься с правовыми документами:\n"
    f"• <a href=\"{_LEGAL_URLS['consent_url']}\">Согласие на обработку ПДн</a> (отдельный документ, ст. 9 152-ФЗ)\n"
    f"• <a href=\"{_LEGAL_URLS['privacy_url']}\">Политика конфиденциальности</a>\n"
    f"• <a href=\"{_LEGAL_URLS['terms_url']}\">Условия использования</a>\n"
    f"• <a href=\"{_LEGAL_URLS['offer_url']}\">Публичная оферта</a> и <a href=\"{_LEGAL_URLS['refund_url']}\">Политика возвратов</a>\n\n"
    "Нажимая <b>«Принимаю»</b>, ты подтверждаешь возраст 18+, даёшь отдельное согласие "
    "на обработку персональных данных и принимаешь Условия использования."
)


from aiogram.filters import CommandObject, CommandStart

@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, state: FSMContext, user: User, db: AsyncSession):
    await academy.visit(db, user, 'launch')
    if command.args == "guide" and user.consent_given:
        return await academy.open_guide(message, user, db)
    if (not command.args or command.args == "signup") and await _resume_signup(message, state, user, db):
        return
    await state.clear()

    if command.args and command.args.startswith('px_'):
        from database.project_links import visit
        target = await visit(db, user.id, command.args)
        if user.consent_given:
            if target:
                from bot.handlers.applications import show_collection
                return await show_collection(message, db, user.id, target)
            return await message.answer('Ссылка недоступна или набор завершён. Открыть /collections')
        if target:
            await state.update_data(project_link=command.args)

    # Обработка реферальной ссылки (start=ref_123456)
    if command.args and command.args.startswith("ref_") and not user.referrer_id:
        try:
            ref_id = int(command.args.split("ref_")[1])
            if ref_id != user.id:
                # Проверяем существование реферера в БД (#9)
                referrer = await get_user(db, ref_id)
                if referrer:
                    user.referrer_id = ref_id
                    await db.commit()
        except Exception:
            pass

    hr_token = _extract_hr_token(command.args)

    # Обработка целевых deep-link команд из MiniApp
    if user.consent_given and command.args:
        if hr_token:
            await _process_hr_invite_link(message, user, db, hr_token)
            return

        raw_arg = command.args.strip().lower()
        if raw_arg == "achievements":
            if not user.profile or not user.profile.is_complete:
                await message.answer(
                    "⚠️ <b>Сначала заполни анкету!</b>\n\n"
                    "Чтобы отправлять дипломы и подтверждать достижения, необходимо завершить создание профиля.",
                    parse_mode="HTML",
                )
                from bot.handlers.profile import start_profile_creation
                await start_profile_creation(message, state)
                await academy.visit(db, user, 'signup_start')
                return

            from bot.handlers.rating import send_achievement_start
            await send_achievement_start(message, state)
            return

        if raw_arg == "premium":
            from bot.handlers.settings import send_buy_menu
            await send_buy_menu(message, user)
            return

    if user.consent_given:
        await _after_consent(message, state, user, db, sender=message.from_user)
        return

    await message.answer(WELCOME_TEXT, parse_mode="HTML")
    if hr_token:
        await state.update_data(pending_hr_token=hr_token)
    await state.set_state(ConsentState.waiting_consent)
    await message.answer(
        CONSENT_TEXT,
        parse_mode="HTML",
        reply_markup=consent_keyboard(),
        disable_web_page_preview=True,
    )


@router.callback_query(F.data == "consent:accept", ConsentState.waiting_consent)
async def consent_accepted(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    fsm_data = await state.get_data()
    pending_hr_token = fsm_data.get("pending_hr_token")

    await set_user_consent(db, user.id, auto_commit=False)
    user.consent_given = True

    # Атомарный захват флага referral_rewarded для исключения дублирования суперлайков при гонке
    if user.referrer_id and not user.referral_rewarded:
        claim_res = await db.execute(
            update(User)
            .where(User.id == user.id, User.referral_rewarded == False)
            .values(referral_rewarded=True)
            .returning(User.referrer_id)
        )
        claimed_referrer_id = claim_res.scalar_one_or_none()
        if claimed_referrer_id:
            await add_superlikes(db, claimed_referrer_id, 3, auto_commit=False)
            user.referral_rewarded = True
            from bot.services.economy_service import reward_referral
            await reward_referral(db, claimed_referrer_id, user.id, auto_commit=False)
    else:
        claimed_referrer_id = None
    await db.commit()
    await academy.visit(db, user, 'launch')
    if claimed_referrer_id:
        try:
            await callback.bot.send_message(
                claimed_referrer_id,
                "🎉 <b>Твой друг зарегистрировался в StudMatch!</b>\n\n"
                "Тебе начислено: <b>+50 🎓 Зачётов</b> и <b>+3 ⭐️ Суперлайка</b> за приглашение!",
                parse_mode="HTML",
            )
        except Exception:
            pass

    await state.clear()
    try:
        await callback.message.edit_reply_markup(reply_markup=None)
    except Exception:
        pass
    await callback.answer("✅ Соглашение принято!")

    if fsm_data.get('project_link'):
        from database.project_links import resolve
        from bot.handlers.applications import show_collection
        link = await resolve(db, fsm_data['project_link'])
        if link:
            await show_collection(callback.message, db, user.id, link.target)
        else:
            await callback.message.answer('Ссылка недоступна или набор завершён. Открыть /collections')

    if pending_hr_token:
        linked = await _process_hr_invite_link(callback.message, user, db, str(pending_hr_token))
        if linked:
            return

    await _after_consent(callback.message, state, user, db, sender=callback.from_user)


@router.callback_query(F.data == "consent:decline", ConsentState.waiting_consent)
async def consent_declined(callback: CallbackQuery, state: FSMContext):
    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.answer()
    await callback.message.answer(
        "😔 Без принятия соглашения использование StudMatch невозможно.\n"
        "Отправь /start, чтобы попробовать снова."
    )
    await state.clear()


@router.callback_query(F.data == "update:open")
async def update_announcement_open(callback: CallbackQuery, user: User, db: AsyncSession, state: FSMContext):
    """Обработка кнопки «🚀 Открыть СтудМэч» из рассылки об обновлении."""
    await callback.answer()
    if await _resume_signup(callback.message, state, user, db):
        return
    if state:
        await state.clear()
    if not user.consent_given:
        await state.set_state(ConsentState.waiting_consent)
        await callback.message.answer(
            CONSENT_TEXT,
            parse_mode="HTML",
            reply_markup=consent_keyboard(),
            disable_web_page_preview=True,
        )
        return
    await _after_consent(callback.message, state, user, db, sender=callback.from_user)


async def _resume_signup(message, state, user, db):
    if not state or not user.consent_given:
        return False
    if user.profile and user.profile.is_complete and (await state.get_data()).get("quick_signup"):
        return False  # Анкета уже заполнена на другом устройстве.
    if await state.get_state() == ProfileState.waiting_university.state:
        await signup.prompt_university(message, state, db, user=user)
        return True
    return await signup.prompt(message, state)


async def _after_consent(message: Message, state: FSMContext, user: User, db: AsyncSession, sender=None):
    """Логика после согласия: мгновенный переход к созданию анкеты или главное меню."""
    is_hr = await _is_user_hr(db, user.id)
    if not user.profile or not user.profile.is_complete:
        if is_hr:
            await message.answer(
                "👔 <b>Кабинет HR-рекрутера</b>\n\n"
                "Вы можете просматривать отклики и свайпать кандидатов:",
                parse_mode="HTML",
                reply_markup=hr_invite_linked_keyboard(),
            )
            await message.answer(
                "📋 Выбери действие в меню:",
                parse_mode="HTML",
                reply_markup=main_menu_keyboard(is_hr=True),
            )
            return
        from bot.handlers.profile import start_profile_creation
        await start_profile_creation(message, state, sender=sender)
        await academy.visit(db, user, 'signup_start')
    else:
        name = html.escape(user.profile.name or "Студент")
        await show_sections(message, f"👋 С возвращением, <b>{name}</b>!", is_hr=is_hr)


async def show_sections(message: Message, title: str, *, is_hr: bool = False):
    """Одинаковое меню сразу после сохранения и при возвращении."""
    from aiogram.types import MenuButtonWebApp, WebAppInfo
    from bot.config import settings

    try:
        await message.bot.set_chat_menu_button(
            chat_id=message.chat.id,
            menu_button=MenuButtonWebApp(text="🚀 StudMatch App", web_app=WebAppInfo(url=settings.webapp_url)),
        )
    except Exception:
        pass  # Встроенная кнопка приложения остаётся доступной в сообщении ниже.
    await message.answer(title, parse_mode="HTML", reply_markup=main_menu_keyboard(is_hr=is_hr))
    await message.answer(
        "<b>🧭 Все разделы</b>\n\n"
        "Выбери режим и нажми «Смотреть анкеты». Для карьеры и проектов можно дополнить профиль навыками.\n"
        "Вакансии открываются сразу. Мэтчи, магазин, рейтинг и настройки — на клавиатуре бота.\n\n"
        "В «Наградах» можно забрать зачёты за анкету. Вернуться сюда — /menu.",
        parse_mode="HTML", reply_markup=feature_keyboard(),
    )


from aiogram.filters import StateFilter

@router.message(StateFilter("*"), F.text == "🧭 Все разделы")
@router.message(StateFilter("*"), Command("menu"))
async def cmd_menu(message: Message, user: User, state: FSMContext = None, db: AsyncSession = None):
    if await _resume_signup(message, state, user, db):
        return
    if state and not user.consent_given:
        if await state.get_state() == ConsentState.waiting_consent.state:
            await message.answer(CONSENT_TEXT, parse_mode="HTML", reply_markup=consent_keyboard(),
                                 disable_web_page_preview=True)
        else:
            await cmd_start(message, CommandObject(prefix="/", command="start"), state, user, db)
        return
    if state:
        await state.clear()
    is_hr = await _is_user_hr(db, user.id)
    if user.profile and user.profile.is_complete:
        await show_sections(message, "📋 <b>Главное меню</b>", is_hr=is_hr)
    elif is_hr:
        await message.answer(
            "👔 <b>Кабинет HR-рекрутера</b>\n\n"
            "Откройте список вакансий для свайпов или перейдите в Mini App:",
            parse_mode="HTML",
            reply_markup=hr_invite_linked_keyboard(),
        )
        await message.answer(
            "📋 <b>Главное меню HR:</b>",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(is_hr=True),
        )
    elif state and user.consent_given:
        from bot.handlers.profile import start_profile_creation
        await start_profile_creation(message, state, sender=message.from_user)
        await academy.visit(db, user, 'signup_start')
    else:
        await message.answer("Чтобы создать анкету, нажми /start.")


@router.message(F.text.in_({"🚀 Открыть StudMatch App", "🚀 Открыть StudMatch", "📱 Открыть приложение", "/app", "/webapp"}))
@router.message(Command("app"))
@router.message(Command("webapp"))
async def cmd_open_webapp(message: Message, user: User):
    """Прямой запуск WebApp по команде или тексту кнопки."""
    from bot.keyboards.swipe import webapp_inline_keyboard
    await message.answer(
        "✨ <b>StudMatch WebApp</b>\n\n"
        "Нажми на кнопку ниже, чтобы открыть приложение со свайпами прямо в Telegram:",
        parse_mode="HTML",
        reply_markup=webapp_inline_keyboard(),
    )



@router.message(Command("health"))
@router.message(Command("status"))
async def cmd_health(message: Message, user: User, db: AsyncSession, state: FSMContext = None):
    """Диагностика и проверка всех систем бота (только для администраторов)."""
    from bot.config import settings
    if user.id not in settings.admin_ids and user.id != settings.SUPERADMIN_ID:
        return

    if state:
        await state.clear()

    wait_msg = await message.answer("⏳ <i>Запуск полной диагностики системы...</i>", parse_mode="HTML")

    from bot.services.health_checker import run_full_diagnostics
    diag = await run_full_diagnostics(message.bot, db=db)

    lines = []
    for s in diag["services"]:
        icon = {"OK": "✅", "WARN": "⚠️", "SKIP": "➖"}.get(s["status"], "❌")
        lat = f" <code>({s['latency_ms']} ms)</code>" if s["latency_ms"] is not None else ""
        safe_name = html.escape(str(s.get("name", "")))
        safe_details = html.escape(str(s.get("details", "")))
        lines.append(f"{icon} <b>{safe_name}</b>{lat}\n└ {safe_details}")

    overall = "✅ ВСЕ СЕРВИСЫ В ПОРЯДКЕ" if diag["overall_status"] == "OK" else ("⚠️ ЕСТЬ ЗАМЕЧАНИЯ" if diag["overall_status"] == "WARN" else "🚨 СБОЙ В РАБОТЕ")

    report_text = (
        f"🏥 <b>СТАТУС И ДИАГНОСТИКА СИСТЕМЫ</b>\n"
        f"Время: <code>{diag['timestamp']}</code>\n"
        f"Статус: <b>{overall}</b> (время проверки: {diag['total_time_ms']} ms)\n\n" +
        "\n\n".join(lines)
    )

    try:
        await wait_msg.delete()
    except Exception:
        pass

    await message.answer(report_text, parse_mode="HTML")
