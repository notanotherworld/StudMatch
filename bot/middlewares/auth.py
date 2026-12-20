"""
Middleware: проверка регистрации и авторизации пользователя.
"""
from typing import Callable, Awaitable, Any
from aiogram import BaseMiddleware
from aiogram.types import Message, CallbackQuery, TelegramObject
from sqlalchemy.ext.asyncio import AsyncSession

from database.crud import get_or_create_user, update_user_last_active
from database.session import AsyncSessionLocal


class AuthMiddleware(BaseMiddleware):
    """
    1. Создаёт/получает пользователя из БД.
    2. Прокидывает db-сессию и user в данные хэндлера.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict], Awaitable[Any]],
        event: TelegramObject,
        data: dict,
    ) -> Any:
        # Получаем from_user из Message или CallbackQuery
        if isinstance(event, (Message, CallbackQuery)):
            tg_user = event.from_user
        else:
            return await handler(event, data)

        async with AsyncSessionLocal() as db:
            bot_obj = data.get("bot") or getattr(event, "bot", None)
            source_bot_id = getattr(bot_obj, "id", None)
            user = await get_or_create_user(
                db,
                user_id=tg_user.id,
                tg_username=tg_user.username,
                source_bot_id=source_bot_id,
            )

            # Проверка административной блокировки (бана)
            if not user.is_active:
                if isinstance(event, Message):
                    try:
                        await event.answer(
                            "⛔️ <b>Ваш аккаунт заблокирован администрацией платформы за нарушение правил сервиса.</b>",
                            parse_mode="HTML",
                        )
                    except Exception:
                        pass
                elif isinstance(event, CallbackQuery):
                    try:
                        await event.answer("⛔️ Ваш аккаунт заблокирован администрацией.", show_alert=True)
                    except Exception:
                        pass
                return

            if user.deactivated:
                text = 'Аккаунт деактивирован. Откройте Mini App, чтобы восстановить его.'
                if isinstance(event, (Message, CallbackQuery)):
                    await event.answer(text)
                return
            await update_user_last_active(db, user.id)
            data["db"] = db
            data["user"] = user
            return await handler(event, data)
