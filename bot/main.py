"""
Точка входа Telegram-бота СтудМэч.
"""
import asyncio
import logging
import os

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.redis import RedisStorage

from bot.config import settings
from bot.middlewares.auth import AuthMiddleware
from bot.middlewares.throttling import ThrottlingMiddleware, CallbackThrottlingMiddleware
from bot.middlewares.maintenance import MaintenanceMiddleware
from bot.middlewares.media_group import MediaGroupMiddleware
from bot.middlewares.retry import create_resilient_bot_session
from bot.handlers import start, auth, profile, vacancies, browse, settings as settings_handler, rating, payments, reports as reports_handler, promo as promo_handler, shop as shop_handler, quests as quests_handler

from services.prod_logs import configure, update_log

logger = logging.getLogger(__name__)


_WEAK_SECRET_DEFAULTS = {
    "",
    "change_me",
    "change_me_in_production",
    "super-secret-change-in-production",
    "secret",
}


def _validate_production_secret_key() -> None:
    """Проверяет явную настройку SECRET_KEY в production при старте бота (ADM-H11)."""
    is_dev_or_test = (
        getattr(settings, "DEBUG", False)
        or os.getenv("DEBUG", "false").lower() == "true"
        or os.getenv("TESTING", "").lower() in ("1", "true")
        or str(getattr(settings, "DATABASE_URL", "")).startswith("sqlite")
    )
    if is_dev_or_test:
        return
    env_secret = os.getenv("SECRET_KEY", "").strip()
    if not env_secret or env_secret in _WEAK_SECRET_DEFAULTS or len(env_secret) < 16:
        logger.critical("FATAL: SECRET_KEY must be explicitly configured (>= 16 chars) in production!")
        raise RuntimeError("SECRET_KEY must be explicitly set to a strong persistent secret in production")


async def main() -> None:
    configure("bot")
    _validate_production_secret_key()
    # Синхронизируем схему базы данных (добавление новых колонок)
    from database.session import engine
    from database.migrations import ensure_database_schema
    await ensure_database_schema(engine)

    # FSM хранилище в Redis (с fallback на MemoryStorage при отсутствии Redis в dev-режиме)
    try:
        import redis.asyncio as aioredis
        r_test = aioredis.from_url(settings.REDIS_URL)
        await asyncio.wait_for(r_test.ping(), timeout=1.5)
        await r_test.aclose()
        storage = RedisStorage.from_url(settings.REDIS_URL)
        logger.info("📦 Подключено хранилище Redis FSM")
    except Exception as e:
        from aiogram.fsm.storage.memory import MemoryStorage
        storage = MemoryStorage()
        logger.warning(f"⚠️ Redis недоступен ({e}), переключено на MemoryStorage для FSM")

    tokens = settings.all_bot_tokens
    if not tokens:
        raise RuntimeError("Не задан ни один BOT_TOKEN для запуска бота")

    active_bots: list[Bot] = []
    from aiogram.types import MenuButtonWebApp, WebAppInfo

    for idx, tok in enumerate(tokens):
        session = create_resilient_bot_session(timeout=60.0, max_retries=3)
        candidate_bot = Bot(
            token=tok,
            session=session,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )
        try:
            me = await candidate_bot.get_me()
            await candidate_bot.delete_webhook(drop_pending_updates=True)
            try:
                await candidate_bot.set_chat_menu_button(
                    menu_button=MenuButtonWebApp(
                        text="🚀 StudMatch App",
                        web_app=WebAppInfo(url=settings.webapp_url),
                    )
                )
            except Exception as menu_err:
                logger.warning(f"Не удалось установить MenuButtonWebApp для @{me.username}: {menu_err}")
            role_label = "основной" if idx == 0 else f"зеркало #{idx}"
            logger.info(f"🤖 Бот подключён ({role_label}): @{me.username} (id={me.id})")
            active_bots.append(candidate_bot)
        except Exception as bot_err:
            logger.error(f"❌ Не удалось инициализировать бота #{idx + 1}: {bot_err}")
            try:
                await candidate_bot.session.close()
            except Exception:
                pass

    if not active_bots:
        raise RuntimeError("Ни один из настроенных Telegram-ботов не прошёл инициализацию")

    from bot.utils.multi_bot import register_running_bots, clear_running_bots
    register_running_bots(active_bots)
    from services.prod_health import poll_heartbeat
    for active_bot in active_bots:
        active_bot.session.middleware(poll_heartbeat)
    primary_bot = active_bots[0]

    dp = Dispatcher(storage=storage)
    dp.update.outer_middleware(update_log)

    # Middleware (порядок важен: антифлуд ПЕРЕД maintenance, чтобы щит не вызывал само-DoS)
    from bot.services.performance import Timing, Monitor
    dp.message.middleware(Timing())
    dp.callback_query.middleware(Timing())
    dp.message.middleware(MediaGroupMiddleware())
    dp.message.middleware(ThrottlingMiddleware(rate_limit=1.0))
    dp.message.middleware(MaintenanceMiddleware())
    dp.message.middleware(AuthMiddleware())
    dp.callback_query.middleware(CallbackThrottlingMiddleware(rate_limit=0.5))  # Защита кнопок от спама (#19)
    dp.callback_query.middleware(MaintenanceMiddleware())
    dp.callback_query.middleware(AuthMiddleware())

    # Роутеры
    dp.include_router(start.router)
    dp.include_router(auth.router)
    from bot.handlers import applications
    dp.include_router(applications.router)
    dp.include_router(profile.router)
    dp.include_router(vacancies.router)
    dp.include_router(browse.router)
    dp.include_router(shop_handler.router)
    dp.include_router(quests_handler.router)
    dp.include_router(settings_handler.router)
    dp.include_router(promo_handler.router)
    dp.include_router(rating.router)
    dp.include_router(payments.router)
    dp.include_router(reports_handler.router)
    dp.include_router(browse.obsolete_router)  # Keep last: unmatched callbacks only.

    from aiogram.types import ErrorEvent
    from aiogram.exceptions import TelegramNetworkError, TelegramForbiddenError, TelegramBadRequest

    # Глобальный обработчик ошибок
    @dp.error()
    async def global_error_handler(event: ErrorEvent):
        # 1. Сетевые таймауты и сбои соединения с Telegram API не требуют паники и трейсбеков
        if isinstance(event.exception, TelegramNetworkError):
            logger.warning("Telegram Network Notice (timeout/conn issue): %s", event.exception)
            return True

        # 2. Пользователь заблокировал бота или чат удален
        if isinstance(event.exception, TelegramForbiddenError):
            logger.info("Telegram Delivery Notice (bot blocked or chat unreachable): %s", event.exception)
            return True

        # 3. Сообщение не изменилось или уже удалено
        if isinstance(event.exception, TelegramBadRequest):
            err_str = str(event.exception).lower()
            if "message is not modified" in err_str or "message to delete not found" in err_str:
                return True

        logger.error(f"Global error handler caught: {event.exception}", exc_info=event.exception)
        try:
            if event.update and event.update.message:
                await event.update.message.answer(
                    "⚠️ Произошла временная ошибка. Отправь /start чтобы сбросить меню."
                )
            elif event.update and event.update.callback_query:
                await event.update.callback_query.answer("⚠️ Ошибка обработки. Попробуй ещё раз.", show_alert=True)
        except Exception:
            pass
        return True

    logger.info("🚀 СтудМэч запущен!")

    # Храним сильные ссылки на фоновые задачи (защита от GC в Python 3.12+)
    background_tasks: set[asyncio.Task] = set()

    def _spawn(coro):
        t = asyncio.create_task(coro)
        background_tasks.add(t)
        t.add_done_callback(background_tasks.discard)
        return t

    # Запускаем фоновую стартовую рассылку об обновлении платформы
    from bot.services.update_broadcast import run_startup_update_broadcast
    _spawn(run_startup_update_broadcast(primary_bot))

    # Запускаем фоновый планировщик отложенных рассылок (каждые 30 сек)
    from bot.services.scheduler import broadcast_scheduler_loop, streak_reminders_loop, project_alert_loop
    _spawn(broadcast_scheduler_loop(primary_bot))
    _spawn(streak_reminders_loop(primary_bot))
    _spawn(project_alert_loop())
    from services.league_pay import league_loop
    _spawn(league_loop())

    # Запускаем фоновый мониторинг здоровья системы (раз в час)
    from bot.services.health_checker import hourly_health_monitor
    _spawn(hourly_health_monitor(primary_bot))
    performance_task = _spawn(Monitor().run(primary_bot))

    try:
        await dp.start_polling(
            *active_bots,
            polling_timeout=20,
            close_bot_session=False,
            allowed_updates=["message", "callback_query"],
        )

    finally:
        from bot.services.interactive import drain
        performance_task.cancel()
        await asyncio.gather(performance_task, return_exceptions=True)
        await drain()
        clear_running_bots()
        for active_bot in active_bots:
            try:
                await active_bot.session.close()
            except Exception:
                pass
        logger.info("Бот остановлен.")


if __name__ == "__main__":
    asyncio.run(main())
