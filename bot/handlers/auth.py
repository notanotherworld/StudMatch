"""
Email-верификация: ввод корп. email → отправка кода → подтверждение.
Защиты: rate limiting (60s cooldown), защита от перебора брутфорсом (макс. 5 попыток),
исключение сквоттинга чужих email и повторного фарма через MASTER_VERIFY_CODE.
"""
import hmac
import html
import logging
import re
import time
import redis.asyncio as aioredis
from aiogram import Router, F
from aiogram.types import Message
from aiogram.fsm.context import FSMContext
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.states.fsm import AuthState
from bot.utils.dynamic_settings import is_email_verification_enabled
from bot.utils.email import send_verification_code
from database.crud import (
    find_university_by_email, create_email_token,
    verify_email_token, get_or_create_profile,
)
from database.models import User
from database.models import User as UserModel

logger = logging.getLogger(__name__)
router = Router()

_redis: aioredis.Redis | None = None
_mem_cooldown: dict[int, float] = {}
_mem_attempts: dict[int, tuple[int, float]] = {}

EMAIL_REGEX = re.compile(r"^[^@\s<>\"']+@[^@\s<>\"']+\.[^@\s<>\"']+$")


def _get_redis() -> aioredis.Redis:
    global _redis
    if _redis is None:
        _redis = aioredis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=2.0,
            socket_timeout=2.0,
        )
    return _redis


async def _get_cooldown_ttl(user_id: int) -> int:
    try:
        r = _get_redis()
        if await r.exists(f"email_cooldown:{user_id}"):
            return max(1, int(await r.ttl(f"email_cooldown:{user_id}") or 60))
        return 0
    except Exception:
        exp = _mem_cooldown.get(user_id, 0.0)
        rem = int(exp - time.monotonic())
        return rem if rem > 0 else 0


async def _set_cooldown(user_id: int, seconds: int = 60) -> None:
    try:
        r = _get_redis()
        await r.set(f"email_cooldown:{user_id}", "1", ex=seconds)
        await r.delete(f"email_attempts:{user_id}")
    except Exception:
        _mem_cooldown[user_id] = time.monotonic() + seconds
        _mem_attempts.pop(user_id, None)


async def _incr_attempts_atomic(user_id: int, ttl_sec: int = 900) -> int:
    try:
        r = _get_redis()
        key = f"email_attempts:{user_id}"
        val = int(await r.incr(key))
        await r.expire(key, ttl_sec)
        return val
    except Exception:
        now = time.monotonic()
        cnt, exp = _mem_attempts.get(user_id, (0, 0.0))
        if now > exp:
            cnt = 0
        cnt += 1
        _mem_attempts[user_id] = (cnt, now + ttl_sec)
        return cnt


async def _clear_attempts_and_cooldown(user_id: int) -> None:
    try:
        r = _get_redis()
        await r.delete(f"email_attempts:{user_id}")
        await r.delete(f"email_cooldown:{user_id}")
    except Exception:
        pass
    _mem_attempts.pop(user_id, None)
    _mem_cooldown.pop(user_id, None)


@router.message(AuthState.waiting_email)
async def process_email(message: Message, state: FSMContext, user: User, db: AsyncSession):
    if not await is_email_verification_enabled():
        await state.clear()
        await message.answer(
            "ℹ️ <b>Верификация по корпоративной почте временно отключена.</b>\n\n"
            "Все функции бота доступны без подтверждения email! Напиши /start или /menu для продолжения.",
            parse_mode="HTML",
        )
        return

    if user.email_verified:
        await state.clear()
        await message.answer("✅ Твой студенческий статус уже подтверждён!")
        return

    if not message.text:
        await message.answer("⚠️ Пожалуйста, отправь свой email текстом (например: <code>student@university.example</code>).", parse_mode="HTML")
        return
    email = message.text.strip().lower()

    # Строгая проверка формата email
    if len(email) > 254 or not EMAIL_REGEX.match(email):
        await message.answer(
            "❌ Неверный формат email. Попробуй ещё раз.\n"
            "Пример: <code>student@university.example</code>",
            parse_mode="HTML",
        )
        return

    # Защита от спама отправкой (60 сек кулдаун)
    ttl = await _get_cooldown_ttl(user.id)
    if ttl > 0:
        await message.answer(
            f"⏳ Код уже был отправлен на почту.\n"
            f"Повторная отправка возможна через {ttl} сек.",
        )
        return

    # Ищем вуз по домену
    university = await find_university_by_email(db, email)
    if not university:
        await message.answer(
            "Этот домен пока не поддерживается для подтверждения студенческой почты.\n"
            "Проверь адрес или напиши /menu, чтобы продолжить без верификации."
        )
        return

    # Проверяем, не привязан ли email к другому пользователю (исключает сквоттинг)
    existing_owner = await db.execute(
        select(UserModel.id).where(
            UserModel.email == email,
            UserModel.id != user.id,
        )
    )
    if existing_owner.scalar_one_or_none():
        await message.answer(
            "❌ Этот корпоративный email уже привязан к другому аккаунту.\n"
            "Если это твоя почта — обратись в службу поддержки."
        )
        return

    # Создаём и отправляем код; email НЕ записывается в users до подтверждения OTP!
    code = await create_email_token(db, user.id)

    try:
        await send_verification_code(email, code)
    except Exception:
        await message.answer(
            "⚠️ Не удалось отправить письмо. Проверь email и попробуй снова."
        )
        return

    await _set_cooldown(user.id, 60)

    await state.set_state(AuthState.waiting_code)
    await state.update_data(
        email=email,
        university_id=university.id,
        university_name=university.name,
    )

    await message.answer(
        f"📨 Код отправлен на <code>{html.escape(email)}</code>\n\n"
        f"Введи 6-значный код из письма. Код действителен <b>15 минут</b>.",
        parse_mode="HTML",
    )


@router.message(AuthState.waiting_code)
async def process_code(message: Message, state: FSMContext, user: User, db: AsyncSession):
    if not await is_email_verification_enabled():
        await state.clear()
        await message.answer(
            "ℹ️ <b>Верификация по корпоративной почте временно отключена.</b>\n\n"
            "Все функции бота доступны без подтверждения email! Напиши /start или /menu для продолжения.",
            parse_mode="HTML",
        )
        return

    if not message.text:
        await message.answer("⚠️ Пожалуйста, введи 6-значный код из письма.")
        return
    code = message.text.strip()

    if not code.isdigit() or len(code) != 6:
        await message.answer("❌ Код должен состоять из 6 цифр. Попробуй ещё раз.")
        return

    # Атомарный инкремент попыток ДО проверки (макс. 5 попыток)
    attempt_num = await _incr_attempts_atomic(user.id, ttl_sec=900)
    if attempt_num > 5:
        await message.answer(
            "❌ Превышен лимит попыток ввода (максимум 5).\n"
            "Код заблокирован. Отправь /start, чтобы запросить новый код."
        )
        return

    master_code = (settings.MASTER_VERIFY_CODE or "").strip()
    is_master = bool(master_code and hmac.compare_digest(code, master_code))
    is_valid = is_master or await verify_email_token(db, user.id, code)

    if not is_valid:
        remaining = 5 - attempt_num
        if remaining > 0:
            await message.answer(
                f"❌ Неверный или истёкший код.\n"
                f"Осталось попыток: <b>{remaining}</b>",
                parse_mode="HTML",
            )
        else:
            await message.answer(
                "❌ Лимит попыток исчерпан. Отправь /start, чтобы заново получить код."
            )
        return

    # Блокируем строку пользователя и защищаем от повторного начисления (в т.ч. через MASTER_VERIFY_CODE)
    u_res = await db.execute(select(UserModel).where(UserModel.id == user.id).with_for_update())
    locked_user = u_res.scalar_one_or_none()
    if not locked_user:
        await state.clear()
        return

    if locked_user.email_verified and is_master:
        await state.clear()
        await _clear_attempts_and_cooldown(user.id)
        await message.answer("✅ Твой студенческий статус уже подтверждён ранее!")
        return

    data = await state.get_data()
    pending_email = data.get("email")
    pending_uni_id = data.get("university_id")
    university_name = data.get("university_name", "университете")

    was_already_verified = bool(locked_user.email_verified)
    locked_user.email_verified = True
    from services.growth import recheck
    await recheck(db, locked_user.id)
    if pending_email:
        locked_user.email = pending_email
    if pending_uni_id:
        locked_user.university_id = pending_uni_id

    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        await state.clear()
        await message.answer("❌ Этот корпоративный email уже подтверждён другим аккаунтом.")
        return

    from database.crud import add_superlikes, get_profile
    from bot.services.economy_service import has_received_reward, reward_email_verification

    already_rewarded = was_already_verified or await has_received_reward(db, user.id, "onboarding_email_verified")
    prof = await get_profile(db, user.id)
    if not already_rewarded:
        await add_superlikes(db, user.id, 3, auto_commit=False)
        if prof:
            prof.rating_score = (prof.rating_score or 0.0) + 100.0

    await db.commit()
    if not already_rewarded:
        await reward_email_verification(db, user.id)

    await _clear_attempts_and_cooldown(user.id)
    await state.clear()

    safe_uni = html.escape(str(university_name))
    if prof and prof.is_complete:
        from bot.keyboards.swipe import main_menu_keyboard
        await message.answer(
            f"🎉 <b>Студенческий статус успешно подтверждён!</b>\n\n"
            f"🏛 ВУЗ: <b>{safe_uni}</b>\n"
            f"В твоей анкете появился бейдж <b>[ 🎓 Верифицирован ]</b>\n\n"
            f"🎁 <b>Твоя награда:</b>\n"
            f"• <b>+100 баллов</b> к рейтингу в Зале славы ⭐\n"
            f"• <b>+3 ⭐️ Суперлайка</b> на баланс\n\n"
            f"Твоя анкета теперь получает приоритет при поиске и показывается выше! 🚀",
            parse_mode="HTML",
            reply_markup=main_menu_keyboard(),
        )
    else:
        await message.answer(
            f"✅ <b>Верификация пройдена!</b>\n\n"
            f"Ты подтверждён как студент <b>{safe_uni}</b>.\n"
            f"Тебе начислено <b>+3 ⭐️ Суперлайка</b> и <b>+100 баллов</b> рейтинга!\n\n"
            f"Теперь давай заполним твой профиль 📋",
            parse_mode="HTML",
        )
        from bot.handlers.profile import start_profile_creation
        await start_profile_creation(message, state)
        from bot.handlers.academy import visit
        await visit(db, user, 'signup_start')
