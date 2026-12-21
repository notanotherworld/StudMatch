"""
Фоновый планировщик отложенных и точечных рассылок.
- Проверяет запланированные рассылки (status == 'pending' и scheduled_at <= now()).
- Строит точечные SQL-выборки по полу, режиму, курсу, вузу, навыкам, рейтингу.
- Отправляет сообщения с баннерами и кнопками.
"""
import os
import json
import asyncio
from bot.services.interactive import yield_to_users
import logging
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Dict, Any

from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, FSInputFile, URLInputFile, WebAppInfo
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy import select, and_, or_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from database.session import AsyncSessionLocal
from database.alert_center import claim_job, reminder_allowed
from database.project_notices import recipient
from database.models import User, Profile, BroadcastLog, ModeEnum
from database.crud import MSK_TZ, process_daily_streak_expiration
from bot.config import settings

logger = logging.getLogger(__name__)


def build_recipients_query(filters: dict):
    """
    Строит SQLAlchemy-запрос для выборки ID пользователей по критериям таргетинга.
    """
    query = select(User.id).join(User.profile, isouter=True).where(
        recipient(),
    )

    # 1. Верификация
    is_ver_enabled = getattr(settings, "EMAIL_VERIFICATION_ENABLED", False)
    if is_ver_enabled and filters.get("verified_only", False):
        query = query.where(User.email_verified == True)

    # 2. Режим
    mode = filters.get("mode")
    if mode == "career":
        query = query.where(User.mode == ModeEnum.career)
    elif mode == "dating":
        query = query.where(User.mode == ModeEnum.dating)

    # 3. Пол
    gender = filters.get("gender")
    if gender in ("male", "female"):
        query = query.where(Profile.gender == gender)

    # 4. Курс
    year = filters.get("year")
    if year and str(year).isdigit() and int(year) in range(1, 7):
        query = query.where(Profile.year == int(year))

    # 5. ВУЗ
    uni_id = filters.get("university_id")
    if uni_id and str(uni_id).isdigit() and int(uni_id) > 0:
        query = query.where(User.university_id == int(uni_id))

    # 6. Диапазон рейтинга
    min_rating = filters.get("min_rating")
    if min_rating is not None and str(min_rating).strip() != "":
        try:
            query = query.where(Profile.rating_score >= float(min_rating))
        except ValueError:
            pass

    max_rating = filters.get("max_rating")
    if max_rating is not None and str(max_rating).strip() != "":
        try:
            query = query.where(Profile.rating_score <= float(max_rating))
        except ValueError:
            pass

    # 7. Навыки и ключевые слова
    skills_query = filters.get("skills_query", "").strip()
    if skills_query:
        search_pattern = f"%{skills_query}%"
        query = query.where(
            or_(
                Profile.career_custom_skills.ilike(search_pattern),
                Profile.career_goal.ilike(search_pattern),
                Profile.goal.ilike(search_pattern),
                Profile.custom_interests.ilike(search_pattern),
                Profile.major.ilike(search_pattern),
            )
        )

    return query


def build_broadcast_keyboard(button_text: Optional[str], button_url: Optional[str]) -> Optional[InlineKeyboardMarkup]:
    """Создает инлайн-кнопку для рассылки."""
    if not button_text or not button_text.strip():
        return None

    btn_text = button_text.strip()
    btn_url = button_url.strip() if button_url else ""

    builder = InlineKeyboardBuilder()

    if btn_url.startswith("http://") or btn_url.startswith("https://") or btn_url.startswith("tg://"):
        builder.button(text=btn_text, url=btn_url)
    elif btn_url == "profile" or "профиль" in btn_url.lower():
        builder.button(text=btn_text, callback_data="profile:view_dating")
    elif btn_url == "career" or "карьер" in btn_url.lower():
        builder.button(text=btn_text, callback_data="profile:view_career")
    elif btn_url == "top" or "зал" in btn_url.lower():
        builder.button(text=btn_text, callback_data="top:page:1")
    else:
        # По умолчанию открывает меню
        builder.button(text=btn_text, callback_data="update:open")

    builder.adjust(1)
    return builder.as_markup()


def get_media_input(photo_url: Optional[str]):
    """Возвращает InputFile для баннера рассылки."""
    if not photo_url:
        return None
    if photo_url.startswith("http://") or photo_url.startswith("https://"):
        return URLInputFile(photo_url)
    clean_path = photo_url.lstrip("/")
    if not clean_path.startswith("web/"):
        clean_path = os.path.join("web", clean_path)
    if os.path.exists(clean_path):
        return FSInputFile(clean_path)
    return None


async def execute_broadcast_delivery(bot: Bot, broadcast_id: uuid.UUID) -> dict:
    """Выполняет непосредственную рассылку по сохраненной записи BroadcastLog без удержания DB-сессии во время отправки."""
    # 1. Загружаем параметры и список получателей, затем ЗАКРЫВАЕМ DB-сессию перед циклом отправки
    async with AsyncSessionLocal() as db:
        res = await db.execute(select(BroadcastLog).where(BroadcastLog.id == broadcast_id))
        blog = res.scalar_one_or_none()
        if not blog:
            return {"sent": 0, "failed": 0}

        blog.status = "processing"
        await db.commit()

        filters = {}
        if blog.target_filters:
            try:
                filters = json.loads(blog.target_filters)
            except Exception:
                filters = {}

        query = build_recipients_query(filters).with_only_columns(User.id, User.source_bot_id)
        user_res = await db.execute(query)
        recipients = [(row[0], row[1]) for row in user_res.all()]

        kb = build_broadcast_keyboard(blog.button_text, blog.button_url)
        photo_input = get_media_input(blog.photo_url)
        text_content = blog.text

    sent = 0
    failed = 0
    final_status = "completed"

    logger.info(f"📢 Отправка рассылки #{broadcast_id} для {len(recipients)} пользователей...")

    from bot.utils.multi_bot import send_message_to_user, send_photo_to_user

    try:
        for uid, src_bot_id in recipients:
            await yield_to_users()
            if not await reminder_allowed(AsyncSessionLocal, uid):
                continue
            try:
                ok_res = None
                if photo_input:
                    if len(text_content) <= 1024:
                        ok_res = await send_photo_to_user(
                            uid,
                            photo_input,
                            caption=text_content,
                            source_bot_id=src_bot_id,
                            default_bot=bot,
                            reply_markup=kb,
                        )
                    else:
                        photo_res = await send_photo_to_user(
                            uid,
                            photo_input,
                            source_bot_id=src_bot_id,
                            default_bot=bot,
                        )
                        if photo_res is not None:
                            ok_res = await send_message_to_user(
                                uid,
                                text_content,
                                source_bot_id=src_bot_id,
                                default_bot=bot,
                                reply_markup=kb,
                            )
                else:
                    ok_res = await send_message_to_user(
                        uid,
                        text_content,
                        source_bot_id=src_bot_id,
                        default_bot=bot,
                        reply_markup=kb,
                    )
                if ok_res is not None:
                    sent += 1
                else:
                    failed += 1
            except Exception as e:
                logger.debug(f"Ошибка отправки рассылки user_id={uid}: {e}")
                failed += 1

            await asyncio.sleep(0.05)  # 20 msg/s throttle
    except Exception as fatal_err:
        logger.error(f"Критическая ошибка рассылки #{broadcast_id}: {fatal_err}", exc_info=True)
        final_status = "failed"
    finally:
        # 2. Обновляем статус и счётчики в новой короткой DB-сессии
        async with AsyncSessionLocal() as db:
            res = await db.execute(select(BroadcastLog).where(BroadcastLog.id == broadcast_id))
            blog_upd = res.scalar_one_or_none()
            if blog_upd:
                blog_upd.sent_count = sent
                blog_upd.failed_count = failed
                blog_upd.status = final_status
                await db.commit()

    logger.info(f"✅ Рассылка #{broadcast_id} завершена ({final_status}): отправлено {sent}, ошибок {failed}")
    return {"sent": sent, "failed": failed}


async def broadcast_scheduler_loop(bot: Bot) -> None:
    """Фоновый воркер: каждые 30 секунд атомарно забирает и запускает запланированные рассылки."""
    from sqlalchemy import update as sa_update
    while True:
        try:
            now_utc = datetime.now(timezone.utc)
            async with AsyncSessionLocal() as db:
                claim_res = await db.execute(
                    sa_update(BroadcastLog)
                    .where(
                        BroadcastLog.status == "pending",
                        BroadcastLog.scheduled_at <= now_utc,
                    )
                    .values(status="processing")
                    .returning(BroadcastLog.id)
                )
                pending_ids = [row[0] for row in claim_res.all()]
                await db.commit()

            for bid in pending_ids:
                logger.info(f"⏰ Запуск запланированной рассылки #{bid}...")
                await execute_broadcast_delivery(bot, bid)

        except Exception as e:
            logger.error(f"Ошибка в цикле планировщика рассылок: {e}", exc_info=True)

        await asyncio.sleep(30)


async def _has_daily_job_run(job_key: str, date_str: str) -> bool:
    """Проверяет, выполнялась ли суточная задача сегодня (персистентно в SystemSetting/Redis)."""
    from bot.utils.dynamic_settings import get_system_setting
    last_val = await get_system_setting(f"scheduler_last_run:{job_key}", "")
    return last_val == date_str


async def _mark_daily_job_run(job_key: str, date_str: str) -> None:
    """Фиксирует выполнение суточной задачи в БД/Redis, защищая от дублей после рестарта."""
    from bot.utils.dynamic_settings import set_system_setting
    await set_system_setting(f"scheduler_last_run:{job_key}", date_str, f"Last run date for {job_key}")


async def streak_reminders_loop(bot: Bot) -> None:
    """
    Фоновый планировщик напоминаний о сохранении стрика в стиле Duolingo:
    - 18:00 МСК: мягкое напоминание пользователям с серией >= 2 дн.
    - 22:30 МСК: срочное напоминание за 1.5 часа до полуночи.
    - 00:05 МСК: списание «Справок от врача» / переход в режим отработки долга на 48ч.
    """
    while True:
        try:
            now_utc = datetime.now(timezone.utc)
            now_msk = now_utc.astimezone(MSK_TZ)
            today_date = now_msk.date()
            today_str = today_date.isoformat()
            if now_msk.hour == 12 and not await _has_daily_job_run('project_freshness',today_str):
                from database.project_lifecycle import sweep
                async with AsyncSessionLocal() as db:
                    from database.founder_stats import prune
                    await prune(db)
                    await sweep(db)
                    from database.models import ProjectNotice
                    from sqlalchemy import delete
                    await db.execute(delete(ProjectNotice).where(ProjectNotice.created < now_utc - timedelta(days=35)))
                    await db.commit()
                    await _mark_daily_job_run('project_freshness',today_str)

            # 1. 18:00 МСК - Мягкое напоминание (сессия БД закрывается ДО отправки в Telegram)
            if now_msk.hour == 18 and await claim_job(AsyncSessionLocal, "streak_1800", today_str):
                logger.info("🔥 Запуск рассылки 18:00 МСК для сохранения стриков...")
                from bot.utils.multi_bot import send_message_to_user
                recipients_1800 = []
                async with AsyncSessionLocal() as db:
                    res = await db.execute(
                        select(User.id, User.source_bot_id, User.streak_days, User.last_streak_date, User.last_activity_date, User.today_swipes_count).where(
                            recipient(),
                            User.streak_days >= 2,
                        )
                    )
                    for uid, src_bot_id, s_days, last_s, last_a, today_sw in res.all():
                        last_streak_msk = (
                            last_s.astimezone(MSK_TZ).date()
                            if last_s and last_s.tzinfo
                            else (last_s.replace(tzinfo=timezone.utc).astimezone(MSK_TZ).date() if last_s else None)
                        )
                        if last_streak_msk == today_date:
                            continue
                        last_act_msk = (
                            last_a.astimezone(MSK_TZ).date()
                            if last_a and last_a.tzinfo
                            else (last_a.replace(tzinfo=timezone.utc).astimezone(MSK_TZ).date() if last_a else None)
                        )
                        swipes_today = today_sw if last_act_msk == today_date else 0
                        recipients_1800.append((uid, src_bot_id, s_days, max(1, 5 - swipes_today)))

                for uid, src_bot_id, s_days, needed in recipients_1800:
                    await yield_to_users()
                    if not await reminder_allowed(AsyncSessionLocal, uid):
                        continue
                    kb = InlineKeyboardMarkup(inline_keyboard=[[
                        InlineKeyboardButton(text="🔥 Зажечь огонёк (лента)", web_app=WebAppInfo(url=settings.webapp_url))
                    ]])
                    text = (
                        f"🔥 <b>Твой огонёк StudMatch ещё не зажжён!</b>\n\n"
                        f"Твоя серия <b>{s_days} дн.</b> под угрозой ⏳\n"
                        f"Сделай всего <b>{needed} свайпов</b> в приложении до полуночи, чтобы сохранить огонь и получить стипендию!"
                    )
                    try:
                        await send_message_to_user(
                            uid,
                            text,
                            source_bot_id=src_bot_id,
                            default_bot=bot,
                            reply_markup=kb,
                        )
                        await asyncio.sleep(0.05)
                    except Exception as e:
                        logger.debug(f"Не удалось отправить 18:00 напоминание стрика {uid}: {e}")

            # 2. 22:30 МСК - Срочное напоминание за 1.5 часа
            if now_msk.hour == 22 and now_msk.minute >= 30 and await claim_job(AsyncSessionLocal, "streak_2230", today_str):
                logger.info("⚡️ Запуск срочной рассылки 22:30 МСК для спасения стриков...")
                from bot.utils.multi_bot import send_message_to_user
                recipients_2230 = []
                async with AsyncSessionLocal() as db:
                    res = await db.execute(
                        select(User.id, User.source_bot_id, User.streak_days, User.last_streak_date, User.last_activity_date, User.today_swipes_count).where(
                            recipient(),
                            User.streak_days >= 2,
                        )
                    )
                    for uid, src_bot_id, s_days, last_s, last_a, today_sw in res.all():
                        last_streak_msk = (
                            last_s.astimezone(MSK_TZ).date()
                            if last_s and last_s.tzinfo
                            else (last_s.replace(tzinfo=timezone.utc).astimezone(MSK_TZ).date() if last_s else None)
                        )
                        if last_streak_msk == today_date:
                            continue
                        last_act_msk = (
                            last_a.astimezone(MSK_TZ).date()
                            if last_a and last_a.tzinfo
                            else (last_a.replace(tzinfo=timezone.utc).astimezone(MSK_TZ).date() if last_a else None)
                        )
                        swipes_today = today_sw if last_act_msk == today_date else 0
                        recipients_2230.append((uid, src_bot_id, s_days, max(1, 5 - swipes_today)))

                for uid, src_bot_id, s_days, needed in recipients_2230:
                    await yield_to_users()
                    if not await reminder_allowed(AsyncSessionLocal, uid):
                        continue
                    kb = InlineKeyboardMarkup(inline_keyboard=[[
                        InlineKeyboardButton(text="⚡️ Спасти стрик прямо сейчас", web_app=WebAppInfo(url=settings.webapp_url))
                    ]])
                    text = (
                        f"⚠️ <b>Срочно! Твой стрик {s_days} дн. сгорит в полночь!</b> 🔥\n\n"
                        f"До спасения серии осталось всего <b>{needed} свайпов</b>.\n"
                        f"Не дай огню угаснуть!"
                    )
                    try:
                        await send_message_to_user(
                            uid,
                            text,
                            source_bot_id=src_bot_id,
                            default_bot=bot,
                            reply_markup=kb,
                        )
                        await asyncio.sleep(0.05)
                    except Exception as e:
                        logger.debug(f"Не удалось отправить 22:30 напоминание стрика {uid}: {e}")

            # 3. 00:05 МСК - Автоматическая обработка сгорания и заморозок (защищена от повтора после рестарта!)
            if now_msk.hour == 0 and now_msk.minute >= 5 and await claim_job(AsyncSessionLocal, "streak_0005", today_str):
                logger.info("🌙 Обработка сгорания и заморозки стриков в 00:05 МСК...")
                from bot.utils.multi_bot import send_message_to_user
                async with AsyncSessionLocal() as db:
                    res_dict = await process_daily_streak_expiration(db)

                # Уведомляем тех, кого спасла заморозка
                for uid, streak in res_dict.get("frozen", []):
                    await yield_to_users()
                    if not await reminder_allowed(AsyncSessionLocal, uid):
                        continue
                    kb = InlineKeyboardMarkup(inline_keyboard=[[
                        InlineKeyboardButton(text="🔥 Открыть StudMatch", web_app=WebAppInfo(url=settings.webapp_url))
                    ]])
                    try:
                        await send_message_to_user(
                            uid,
                            f"🧊 <b>«Справка от врача» спасла твою серию!</b>\n\nТвой стрик <b>{streak} дн.</b> заморожен и сохранён. Зайди сегодня, чтобы продолжить огонь!",
                            default_bot=bot,
                            reply_markup=kb,
                        )
                        await asyncio.sleep(0.05)
                    except Exception as e:
                        logger.debug(f"Не удалось отправить уведомление о заморозке {uid}: {e}")

                # Уведомляем тех, у кого серия прервалась, но доступна отработка 48ч
                for uid, streak in res_dict.get("broken", []):
                    await yield_to_users()
                    if not await reminder_allowed(AsyncSessionLocal, uid):
                        continue
                    kb = InlineKeyboardMarkup(inline_keyboard=[[
                        InlineKeyboardButton(text="🩹 Отработать пропуск (25 🎓)", web_app=WebAppInfo(url=settings.webapp_url))
                    ]])
                    try:
                        await send_message_to_user(
                            uid,
                            (
                                f"💔 <b>Твоя серия {streak} дн. прервалась...</b>\n\n"
                                f"Но у тебя есть <b>48 часов</b> на «Отработку долга» за 25 🎓, чтобы полностью восстановить серию!\n"
                                f"Не теряй накопленные дни!"
                            ),
                            default_bot=bot,
                            reply_markup=kb,
                        )
                        await asyncio.sleep(0.05)
                    except Exception as e:
                        logger.debug(f"Не удалось отправить уведомление о сгорании {uid}: {e}")

        except Exception as e:
            logger.error(f"Ошибка в цикле streak_reminders_loop: {e}", exc_info=True)

        await asyncio.sleep(60)


async def project_alert_loop():
    from database import alert_center, project_notices as notices
    while True:
        try:
            for find, work in ((notices.pending, notices.flush), (notices.subscribers, notices.collect),
                               (alert_center.pending, alert_center.flush)):
                async with AsyncSessionLocal() as db:
                    users = await find(db)
                for uid in users:
                    try:
                        await yield_to_users()
                        async with AsyncSessionLocal() as db:
                            await work(db,uid)
                    except Exception as exc:
                        logger.warning('Project alert work failed: %s',type(exc).__name__)
                    await asyncio.sleep(.08)
        except Exception as exc:
            logger.warning('Project alert queue: %s',type(exc).__name__)
        await asyncio.sleep(60)