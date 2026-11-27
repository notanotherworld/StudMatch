"""
Хэндлер /start:
1. Показ соглашения о персональных данных
2. После согласия — переход к email-верификации
"""
import html
from aiogram import Router, F
from aiogram.filters import CommandStart, CommandObject, Command
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from bot.states.fsm import ConsentState, AuthState
from bot.keyboards.swipe import consent_keyboard, main_menu_keyboard
from database.crud import set_user_consent, get_user, add_superlikes
from database.models import User

router = Router()

WELCOME_TEXT = """👋 <b>Добро пожаловать в StudMatch!</b>

Здесь ты найдёшь:
🎯 <b>Соратников</b> для кейс-чемпионатов и хакатонов
🤝 <b>Друзей</b> по интересам и учёбе
❤️ <b>Любовь</b> (да, здесь такое тоже случается)

Набирай баллы в Зале славы, поднимайся в топ и становись заметным для лучших компаний. Или просто покажи миру свою индивидуальность!

Всё начинается с одной анкеты. Заполни её — это займёт буквально пару минут! ✨"""

CONSENT_TEXT = """📋 <b>Соглашение об обработке персональных данных</b>

Для верификации студенческого статуса и работы сервиса мы обрабатываем:
— Имя, курс, направление и анкетные данные
— Корпоративный email университета (@rudn.ru)
— Фотографии и карьерные интересы

🔒 Данные надёжно защищены в соответствии с ФЗ-152 и не передаются третьим лицам.
Ознакомиться: <a href="https://stud-match.ru/privacy">Политика конфиденциальности 152-ФЗ</a>

Нажимая <b>«Принимаю»</b>, ты соглашаешься с обработкой персональных данных и <a href="https://stud-match.ru/terms">условиями оферты</a>."""


from aiogram.filters import CommandObject, CommandStart

@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, state: FSMContext, user: User, db: AsyncSession):
    await state.clear()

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

    # Обработка целевых deep-link команд из MiniApp
    if user.consent_given and command.args:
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
                return

            from bot.handlers.rating import send_achievement_start
            await send_achievement_start(message, state)
            return

        if raw_arg == "premium":
            from bot.handlers.settings import send_buy_menu
            await send_buy_menu(message, user)
            return

    # Сообщение #1 — Приветственное вступление
    await message.answer(WELCOME_TEXT, parse_mode="HTML")

    # Уже дал согласие?
    if user.consent_given:
        await _after_consent(message, state, user, db)
        return

    # Сообщение #2 — Соглашение с кнопкой "Принимаю"
    await state.set_state(ConsentState.waiting_consent)
    await message.answer(CONSENT_TEXT, parse_mode="HTML", reply_markup=consent_keyboard())


@router.callback_query(F.data == "consent:accept", ConsentState.waiting_consent)
async def consent_accepted(callback: CallbackQuery, state: FSMContext, user: User, db: AsyncSession):
    await set_user_consent(db, user.id)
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
            await db.commit()
            user.referral_rewarded = True
            from bot.services.economy_service import reward_referral
            await reward_referral(db, claimed_referrer_id, user.id)
            try:
                await callback.bot.send_message(
                    claimed_referrer_id,
                    "🎉 <b>Твой друг зарегистрировался в StudMatch!</b>\n\n"
                    "Тебе начислено: <b>+50 🎓 Зачётов</b> и <b>+3 ⭐️ Суперлайка</b> за приглашение!",
                    parse_mode="HTML",
                )
            except Exception:
                pass

    await callback.message.edit_reply_markup(reply_markup=None)
    await callback.answer("✅ Соглашение принято!")
    await _after_consent(callback.message, state, user, db)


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
    if state:
        await state.clear()
    if not user.consent_given:
        await state.set_state(ConsentState.waiting_consent)
        await callback.message.answer(CONSENT_TEXT, parse_mode="HTML", reply_markup=consent_keyboard())
        return
    await _after_consent(callback.message, state, user, db)


async def _after_consent(message: Message, state: FSMContext, user: User, db: AsyncSession):
    """Логика после согласия: мгновенный переход к созданию анкеты или главное меню."""
    if not user.profile or not user.profile.is_complete:
        from bot.handlers.profile import start_profile_creation
        await start_profile_creation(message, state)
    else:
        # Обновляем кнопку меню для этого пользователя
        try:
            from aiogram.types import MenuButtonWebApp, WebAppInfo
            from bot.config import settings
            await message.bot.set_chat_menu_button(
                chat_id=message.chat.id,
                menu_button=MenuButtonWebApp(
                    text="🚀 StudMatch App",
                    web_app=WebAppInfo(url=settings.webapp_url),
                )
            )
        except Exception:
            pass

        from bot.keyboards.swipe import webapp_inline_keyboard
        safe_name = html.escape(user.profile.name or "Студент")
        await message.answer(
            f"👋 С возвращением, <b>{safe_name}</b>!\n\n"
            "📱 Доступно мобильное приложение StudMatch со свайпами и мэтчами!\n"
            "Нажми на кнопку ниже или в меню, чтобы открыть:",
            parse_mode="HTML",
            reply_markup=webapp_inline_keyboard(),
        )
        await message.answer(
            "📋 Или выбери действие в меню:",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )


from aiogram.filters import StateFilter

@router.message(StateFilter("*"), Command("menu"))
async def cmd_menu(message: Message, user: User, state: FSMContext = None):
    if state:
        await state.clear()
    if user.profile and user.profile.is_complete:
        try:
            from aiogram.types import MenuButtonWebApp, WebAppInfo
            from bot.config import settings
            await message.bot.set_chat_menu_button(
                chat_id=message.chat.id,
                menu_button=MenuButtonWebApp(
                    text="🚀 StudMatch App",
                    web_app=WebAppInfo(url=settings.webapp_url),
                )
            )
        except Exception:
            pass

        from bot.keyboards.swipe import webapp_inline_keyboard
        await message.answer(
            "📱 <b>StudMatch WebApp:</b>\n"
            "Нажми на кнопку, чтобы открыть приложение:",
            parse_mode="HTML",
            reply_markup=webapp_inline_keyboard(),
        )
        await message.answer(
            "📋 <b>Главное меню:</b>",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
    else:
        await message.answer("❌ Сначала заполни анкету. Отправь /start")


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
        icon = "✅" if s["status"] == "OK" else ("⚠️" if s["status"] == "WARN" else "❌")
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
