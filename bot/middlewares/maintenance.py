"""
Middleware режима технических работ и экстренной защиты (Emergency & Anti-Attack Shield).
Позволяет моментально блокировать запросы при атаках, замораживать регистрации и включать техработы.
"""
import logging
from typing import Callable, Dict, Any, Awaitable
from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery, TelegramObject

from bot.utils.dynamic_settings import get_system_setting
from bot.config import settings

logger = logging.getLogger(__name__)


class MaintenanceMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, Dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: Dict[str, Any],
    ) -> Any:
        from_user = getattr(event, "from_user", None)
        user_id = from_user.id if from_user else None

        # Супер-администраторы и модераторы обходят экстренную блокировку (H8)
        is_admin = False
        if user_id:
            try:
                allowed_admin_ids = getattr(settings, "admin_ids", [])
                if user_id in allowed_admin_ids or user_id == getattr(settings, "SUPERADMIN_ID", None):
                    is_admin = True
            except Exception:
                pass

        if is_admin:
            return await handler(event, data)

        # 1. 🔴 Экстренная остановка (Emergency Kill Switch)
        is_emergency = await get_system_setting("emergency_mode", "false")
        if is_emergency.lower() in ("true", "1", "yes", "on"):
            msg_text = await get_system_setting(
                "emergency_message",
                "🚨 <b>Сервер временно недоступен</b>\n\nВключён экстренный режим защиты от перегрузки. Доступ будет восстановлен в ближайшее время!",
            )
            try:
                if isinstance(event, Message):
                    await event.answer(msg_text, parse_mode="HTML")
                elif isinstance(event, CallbackQuery):
                    await event.answer("🚨 Экстренный режим защиты платформы активен.", show_alert=True)
            except Exception as e:
                logger.warning(f"Failed to send emergency notice to user {user_id}: {e}")
            return

        # 2. 🛠 Технические работы (Maintenance Mode)
        is_maintenance = await get_system_setting("maintenance_mode", "false")
        if is_maintenance.lower() in ("true", "1", "yes", "on"):
            msg_text = await get_system_setting(
                "maintenance_message",
                "🛠 <b>Бот на техническом обслуживании</b>\n\nМы проводим плановое обновление. Некоторые функции могут быть временно недоступны на время обновления. Спасибо за понимание! ❤️",
            )
            try:
                if isinstance(event, Message):
                    await event.answer(msg_text, parse_mode="HTML")
                elif isinstance(event, CallbackQuery):
                    await event.answer("🛠 Технические работы. Пожалуйста, подождите.", show_alert=True)
            except Exception as e:
                logger.warning(f"Failed to send maintenance notice to user {user_id}: {e}")
            return

        # 3. 🛑 Заморозка новых регистраций (Freeze Registrations)
        freeze_regs = await get_system_setting("freeze_registrations", "false")
        if freeze_regs.lower() in ("true", "1", "yes", "on"):
            state = data.get("raw_state") or ""
            is_new_reg_flow = False
            if "ConsentState:" in state or "AuthState:" in state:
                is_new_reg_flow = True
            elif isinstance(event, Message) and event.text and event.text.strip().startswith("/start"):
                is_new_reg_flow = True
            elif isinstance(event, CallbackQuery) and event.data and event.data.startswith("consent:"):
                is_new_reg_flow = True

            if is_new_reg_flow and user_id:
                # Разрешаем уже зарегистрированным пользователям (consent_given=True) пользоваться /start и профилем
                try:
                    from database.session import AsyncSessionLocal
                    from database.models import User as UserModel
                    from sqlalchemy import select
                    async with AsyncSessionLocal() as db:
                        res = await db.execute(select(UserModel.consent_given).where(UserModel.id == user_id))
                        already_consented = bool(res.scalar_one_or_none())
                except Exception:
                    already_consented = False

                if not already_consented:
                    try:
                        if isinstance(event, Message):
                            await event.answer(
                                "🛑 <b>Регистрация новых пользователей временно приостановлена администрацией.</b>\n\n"
                                "Пожалуйста, повторите попытку позже.",
                                parse_mode="HTML",
                            )
                        elif isinstance(event, CallbackQuery):
                            await event.answer("🛑 Регистрация временно приостановлена.", show_alert=True)
                    except Exception as e:
                        logger.warning(f"Failed to send registration freeze notice to user {user_id}: {e}")
                    return

        return await handler(event, data)
