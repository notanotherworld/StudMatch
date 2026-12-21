"""
Еженедельные чередующиеся рассылки:
Неделя A: 🔥 Яндекс Топ-12 (персональный расчёт отставания)
Неделя B: 📢 Карьерный челлендж недели (+60 бонусных баллов)
"""
import asyncio
from bot.services.interactive import yield_to_users
import html
import math
import logging
from aiogram import Bot
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from database.session import AsyncSessionLocal
from database.alert_center import claim_job, reminder_allowed
from database.project_notices import recipient
from database.models import User, Profile
from bot.config import settings

logger = logging.getLogger(__name__)


def get_notification_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Загрузить достижение", callback_data="achievement:add")
    builder.button(text="🏆 Зал славы", callback_data="top:page:1")
    builder.adjust(1)
    return builder.as_markup()


def get_challenge_keyboard():
    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Загрузить сертификат", callback_data="achievement:add")
    builder.button(text="🔗 Пригласить друга (+5 б.)", callback_data="settings:ref_link")
    builder.button(text="🏆 Зал славы", callback_data="top:page:1")
    builder.adjust(1)
    return builder.as_markup()


async def run_weekly_rank_notifications(bot: Bot) -> dict:
    """Неделя A: Рассылка Топ-12 (Яндекс)."""
    from database.visibility import permitted
    if not await claim_job(AsyncSessionLocal, 'weekly_rank'):
        return {"sent": 0, "failed": 0}
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(Profile).join(Profile.user).where(recipient())
            .options(selectinload(Profile.user))
            .where(Profile.is_complete == True, Profile.is_visible == True, permitted('dating', Profile.user_id))
            .order_by(Profile.rating_score.desc())
        )
        profiles = list(result.scalars().all())

    if not profiles:
        return {"sent": 0, "failed": 0}

    # Порог баллов для попадания в Зал славы Топ-12
    top12_index = min(11, len(profiles) - 1)
    top12_benchmark_score = (profiles[top12_index].rating_score or 50.0) if profiles else 50.0

    sent = 0
    failed = 0

    from bot.utils.multi_bot import send_message_to_user

    for rank, profile in enumerate(profiles, start=1):
        if not profile.user or not profile.user.is_active:
            continue

        await yield_to_users()
        user_id = profile.user_id
        if not await reminder_allowed(AsyncSessionLocal, user_id):
            continue
        src_bot_id = getattr(profile.user, "source_bot_id", None)
        score = profile.rating_score or 0.0

        if rank <= 12:
            text = (
                "🔥 <b>Важно! Компания «Яндекс» смотрит топ-12</b>\n\n"
                "Мы отправили им контакты студентов из Зала славы.\n"
                "Они ищут стажёров-разработчиков прямо сейчас 💼\n\n"
                f"Поздравляем! Ты находишься на <b>{rank}-м месте</b> в Зале славы! 🏆\n\n"
                "<i>Компании видят топ-50. Чем выше ты в этом списке, тем чаще они пишут тебе первыми. Все получится 🤲🏻</i>"
            )
        else:
            gap = max(5, math.ceil(top12_benchmark_score - score) + 1)
            text = (
                "🔥 <b>Важно! Компания «Яндекс» смотрит топ-12</b>\n\n"
                "Мы отправили им контакты студентов из Зала славы.\n"
                "Они ищут стажёров-разработчиков прямо сейчас.\n\n"
                f"Ты пока на <b>{rank}-м месте</b>.\n"
                f"Чтобы попасть в топ-12, тебе не хватает <b>{gap} баллов</b>.\n\n"
                "Загрузи достижение прямо сейчас и стань видимым для HR!\n\n"
                "<i>Компании видят топ-50. Чем выше ты в этом списке, тем чаще они пишут тебе первыми. Все получится 🤲🏻</i>"
            )

        try:
            ok_res = await send_message_to_user(
                user_id,
                text,
                source_bot_id=src_bot_id,
                default_bot=bot,
                reply_markup=get_notification_keyboard(),
            )
            if ok_res is not None:
                sent += 1
            else:
                failed += 1
        except Exception as e:
            logger.warning(f"Не удалось отправить рассылку user_id={user_id}: {e}")
            failed += 1

        await asyncio.sleep(0.05)

    logger.info(f"✅ Рассылка (Яндекс Топ-12) завершена: отправлено {sent}, ошибок {failed}")
    return {"sent": sent, "failed": failed}


async def run_weekly_challenge_notifications(bot: Bot) -> dict:
    """Неделя B: 📢 Карьерный челлендж недели."""
    if not await claim_job(AsyncSessionLocal, 'weekly_challenge'):
        return {"sent": 0, "failed": 0}
    async with AsyncSessionLocal() as db:
        conditions = [recipient()]
        if getattr(settings, "EMAIL_VERIFICATION_ENABLED", False):
            conditions.append(User.email_verified == True)
        result = await db.execute(select(User.id, User.source_bot_id).where(*conditions))
        recipients = [(row[0], row[1]) for row in result.all()]

    text = (
        "📢 <b>Карьерный челлендж недели</b>\n\n"
        "1. Загрузи сертификат о прохождении курса = <b>+40 баллов</b>\n"
        "2. Расскажи о своём проекте в боте = <b>+20 баллов</b>\n"
        "3. Пригласи друга, у которого есть достижения = <b>+5 баллов</b>\n\n"
        "Выполни все три и получи <b>+60 бонусных баллов</b>.\n"
        "Ты поднимешься на 3-5 мест в Зале славы 🎯\n\n"
        "🤲🏻 <i>Компании видят топ-50. Чем выше ты в этом списке, тем чаще они пишут тебе первыми. Все получится!</i>"
    )

    sent = 0
    failed = 0
    from bot.utils.multi_bot import send_message_to_user

    for uid, src_bot_id in recipients:
        await yield_to_users()
        if not await reminder_allowed(AsyncSessionLocal, uid):
            continue
        try:
            ok_res = await send_message_to_user(
                uid,
                text,
                source_bot_id=src_bot_id,
                default_bot=bot,
                reply_markup=get_challenge_keyboard(),
            )
            if ok_res is not None:
                sent += 1
            else:
                failed += 1
        except Exception as e:
            logger.warning(f"Не удалось отправить челлендж user_id={uid}: {e}")
            failed += 1

        await asyncio.sleep(0.05)

    logger.info(f"✅ Челлендж-рассылка завершена: отправлено {sent}, ошибок {failed}")
    return {"sent": sent, "failed": failed}