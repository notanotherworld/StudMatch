"""
Централизованная поддержка нескольких Telegram-ботов (зеркал) с единой базой и Mini App.

Возможности:
- Извлечение numeric bot_id из токена и упорядоченный подбор токенов для пользователя.
- Реестр активных Bot-инстансов в процессе бота (без пересоздания сессий на каждое сообщение).
- Мульти-проверка Telegram WebApp initData по всем настроенным токенам (BOT_TOKEN + EXTRA_BOT_TOKENS).
- Умная доставка сообщений/фото/документов пользователю: сначала через бота-источника (users.source_bot_id),
  при блокировке/отсутствии чата — автоматический fallback на остальные боты и обновление source_bot_id.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

from aiogram import Bot
from bot.middlewares.retry import STOP_FALLBACK, create_resilient_bot_session
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from database.models import User
from database.session import AsyncSessionLocal

logger = logging.getLogger(__name__)

_RUNNING_BOTS: List[Bot] = []


def extract_bot_id(token: Optional[str]) -> Optional[int]:
    """Извлекает числовой bot_id из токена вида '<bot_id>:<secret>'."""
    if not token:
        return None
    prefix = str(token).strip().split(":", 1)[0].strip()
    if prefix.isdigit():
        return int(prefix)
    return None


def get_ordered_tokens_for_user(source_bot_id: Optional[int] = None) -> List[str]:
    """
    Возвращает список токенов ботов без дубликатов:
    сначала токен бота source_bot_id (если задан и присутствует в конфиге), затем все остальные.
    """
    all_tokens = list(settings.all_bot_tokens)
    if not all_tokens:
        return []

    if source_bot_id is None:
        return all_tokens

    by_id = settings.bot_tokens_by_id
    preferred = by_id.get(int(source_bot_id))
    if not preferred:
        return all_tokens

    return [preferred] + [tok for tok in all_tokens if tok != preferred]


def register_running_bots(bots: List[Bot]) -> None:
    """Регистрирует запущенные в polling Bot-инстансы для переиспользования сессий."""
    _RUNNING_BOTS.clear()
    _RUNNING_BOTS.extend(bots)


def clear_running_bots() -> None:
    """Очищает реестр активных ботов при остановке процесса."""
    _RUNNING_BOTS.clear()


def get_running_bots() -> List[Bot]:
    """Возвращает копию списка активных Bot-инстансов."""
    return list(_RUNNING_BOTS)


def get_ordered_running_bots(
    source_bot_id: Optional[int] = None,
    default_bot: Optional[Bot] = None,
) -> List[Bot]:
    """
    Упорядочивает активные Bot-инстансы для доставки конкретному пользователю:
    1. Бот с id == source_bot_id (если задан)
    2. default_bot (если передан)
    3. Остальные активные боты
    """
    pool: List[Bot] = list(_RUNNING_BOTS)
    if not pool:
        return [default_bot] if default_bot is not None else []

    ordered: List[Bot] = []
    seen_ids: set[int] = set()

    def _add(b: Optional[Bot]) -> None:
        if b is None:
            return
        bid = getattr(b, "id", None) or extract_bot_id(getattr(b, "token", None))
        key = bid if bid is not None else id(b)
        if key not in seen_ids:
            seen_ids.add(key)
            ordered.append(b)

    if source_bot_id is not None:
        for b in pool:
            bid = getattr(b, "id", None) or extract_bot_id(getattr(b, "token", None))
            if bid == source_bot_id:
                _add(b)
                break

    if default_bot is not None:
        _add(default_bot)

    for b in pool:
        _add(b)

    return ordered


def verify_telegram_init_data_multi(
    init_data: str,
    verify_fn: Callable[[str, str], Optional[Dict[str, Any]]],
) -> Tuple[Optional[Dict[str, Any]], Optional[int]]:
    """
    Проверяет Telegram WebApp initData по всем настроенным токенам (основной + зеркала).
    Возвращает (tg_user, matched_bot_id) или (None, None).
    """
    for token in settings.all_bot_tokens:
        tg_user = verify_fn(init_data, token)
        if tg_user is not None:
            return tg_user, extract_bot_id(token)
    return None, None


async def resolve_user_source_bot_id(
    user_id: int,
    db: Optional[AsyncSession] = None,
) -> Optional[int]:
    """Возвращает сохранённый users.source_bot_id (или None)."""
    try:
        if db is not None:
            res = await db.execute(select(User.source_bot_id).where(User.id == user_id))
            return res.scalar_one_or_none()
        async with AsyncSessionLocal() as session:
            res = await session.execute(select(User.source_bot_id).where(User.id == user_id))
            return res.scalar_one_or_none()
    except Exception as exc:
        logger.debug("Could not resolve source_bot_id for user %s: %s", user_id, exc)
        return None


async def _persist_user_source_bot_id(
    user_id: int,
    bot_id: int,
    db: Optional[AsyncSession] = None,
) -> None:
    """Обновляет users.source_bot_id при успешном переключении на fallback-бота."""
    try:
        if db is not None:
            await db.execute(
                update(User)
                .where(User.id == user_id)
                .values(source_bot_id=bot_id)
            )
            await db.commit()
        else:
            async with AsyncSessionLocal() as session:
                await session.execute(
                    update(User)
                    .where(User.id == user_id)
                    .values(source_bot_id=bot_id)
                )
                await session.commit()
    except Exception as exc:
        logger.debug("Could not persist fallback source_bot_id=%s for user %s: %s", bot_id, user_id, exc)


async def _deliver_to_user(
    method_name: str,
    user_id: int,
    *,
    source_bot_id: Optional[int] = None,
    db: Optional[AsyncSession] = None,
    default_bot: Optional[Bot] = None,
    **call_kwargs: Any,
) -> Any:
    """
    Единый транспорт доставки пользователю через приоритетный бот и fallback по всем зеркалам.
    Возвращает результат вызова Telegram API при успехе или None, если ни один бот не смог доставить.
    """
    initial_bot_id = source_bot_id
    if initial_bot_id is None:
        initial_bot_id = await resolve_user_source_bot_id(user_id, db=db)

    running = get_running_bots()
    candidates: List[Tuple[Any, bool]] = []  # (Bot | token_str, is_token)

    if running:
        for b in get_ordered_running_bots(source_bot_id=initial_bot_id, default_bot=default_bot):
            candidates.append((b, False))
    else:
        tokens = get_ordered_tokens_for_user(initial_bot_id)
        default_tok = getattr(default_bot, "token", None) if default_bot is not None else None
        used_default = False
        for tok in tokens:
            if default_bot is not None and default_tok == tok:
                candidates.append((default_bot, False))
                used_default = True
            else:
                candidates.append((tok, True))
        if default_bot is not None and not used_default:
            insert_idx = 0 if initial_bot_id is None else min(1, len(candidates))
            candidates.insert(insert_idx, (default_bot, False))

    if not candidates:
        return None

    for candidate, is_token in candidates:
        bot_obj: Optional[Bot] = None
        owns_session = False
        try:
            if is_token:
                bot_obj = Bot(token=candidate, session=create_resilient_bot_session())
                owns_session = True
            else:
                bot_obj = candidate

            method = getattr(bot_obj, method_name)
            result = await method(chat_id=user_id, **call_kwargs)

            succeeded_bot_id = getattr(bot_obj, "id", None) or extract_bot_id(getattr(bot_obj, "token", None))
            if succeeded_bot_id is not None and succeeded_bot_id != initial_bot_id:
                await _persist_user_source_bot_id(user_id, succeeded_bot_id, db=db)

            return result
        except STOP_FALLBACK:
            if method_name == "send_photo":
                raise  # caller must not resend as text
            return None
        except (TelegramForbiddenError, TelegramBadRequest) as exc:
            logger.debug(
                "Multi-bot %s to user %s failed via bot %s: %s",
                method_name,
                user_id,
                getattr(bot_obj, "id", "unknown"),
                exc,
            )
        except Exception as exc:
            logger.warning(
                "Multi-bot %s error for user %s via bot %s: %s",
                method_name,
                user_id,
                getattr(bot_obj, "id", "unknown"),
                exc,
            )
        finally:
            if owns_session and bot_obj is not None:
                try:
                    await bot_obj.session.close()
                except Exception:
                    pass

    return None


async def send_message_to_user(
    user_id: int,
    text: str,
    *,
    source_bot_id: Optional[int] = None,
    db: Optional[AsyncSession] = None,
    default_bot: Optional[Bot] = None,
    parse_mode: Optional[str] = "HTML",
    reply_markup: Any = None,
    **kwargs: Any,
) -> Any:
    """Отправляет текстовое сообщение пользователю через его бота (с fallback по зеркалам)."""
    payload: Dict[str, Any] = {"text": text, **kwargs}
    if parse_mode is not None:
        payload["parse_mode"] = parse_mode
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    return await _deliver_to_user(
        "send_message",
        user_id,
        source_bot_id=source_bot_id,
        db=db,
        default_bot=default_bot,
        **payload,
    )


async def send_photo_to_user(
    user_id: int,
    photo: Any,
    *,
    caption: Optional[str] = None,
    source_bot_id: Optional[int] = None,
    db: Optional[AsyncSession] = None,
    default_bot: Optional[Bot] = None,
    parse_mode: Optional[str] = "HTML",
    reply_markup: Any = None,
    **kwargs: Any,
) -> Any:
    """Отправляет фото пользователю через его бота (с fallback по зеркалам)."""
    payload: Dict[str, Any] = {"photo": photo, **kwargs}
    if caption is not None:
        payload["caption"] = caption
    if parse_mode is not None:
        payload["parse_mode"] = parse_mode
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    return await _deliver_to_user(
        "send_photo",
        user_id,
        source_bot_id=source_bot_id,
        db=db,
        default_bot=default_bot,
        **payload,
    )


async def send_document_to_user(
    user_id: int,
    document: Any,
    *,
    caption: Optional[str] = None,
    source_bot_id: Optional[int] = None,
    db: Optional[AsyncSession] = None,
    default_bot: Optional[Bot] = None,
    parse_mode: Optional[str] = "HTML",
    reply_markup: Any = None,
    **kwargs: Any,
) -> Any:
    """Отправляет документ пользователю через его бота (с fallback по зеркалам)."""
    payload: Dict[str, Any] = {"document": document, **kwargs}
    if caption is not None:
        payload["caption"] = caption
    if parse_mode is not None:
        payload["parse_mode"] = parse_mode
    if reply_markup is not None:
        payload["reply_markup"] = reply_markup
    return await _deliver_to_user(
        "send_document",
        user_id,
        source_bot_id=source_bot_id,
        db=db,
        default_bot=default_bot,
        **payload,
    )
