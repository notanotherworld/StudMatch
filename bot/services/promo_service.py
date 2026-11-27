"""
Сервис активации промокодов с защитой от повторного использования и атомарным начислением.
"""
import html
from typing import Tuple
from datetime import datetime, timezone, timedelta
import logging
from sqlalchemy import select, update, and_, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import PromoCode, PromoActivation, User, Profile

logger = logging.getLogger(__name__)


async def activate_promo_code(
    db: AsyncSession,
    user_id: int,
    code_text: str,
) -> Tuple[bool, str]:
    """
    Активация промокода для пользователя под FOR UPDATE (исключает гонки лимитов и потерянные обновления).
    Возвращает (успех: bool, сообщение: str).
    """
    try:
        normalized_code = code_text.strip().upper()
        if not normalized_code:
            return False, "⚠️ Укажи промокод."

        # Блокируем строку промокода на время транзакции
        result = await db.execute(
            select(PromoCode).where(PromoCode.code == normalized_code).with_for_update()
        )
        promo = result.scalar_one_or_none()
        if not promo or not promo.is_active:
            return False, "❌ Промокод не найден или отключён."

        # Проверяем срок действия
        now = datetime.now(timezone.utc)
        if promo.expires_at:
            exp = promo.expires_at
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp < now:
                return False, "⌛ Срок действия этого промокода истёк."

        # Проверяем лимит активаций под блокировкой
        if promo.max_activations > 0 and promo.activations_count >= promo.max_activations:
            return False, "🚫 Лимит активаций этого промокода исчерпан."

        # Проверяем, не активировал ли уже этот пользователь
        act_res = await db.execute(
            select(PromoActivation).where(
                and_(PromoActivation.user_id == user_id, PromoActivation.promo_id == promo.id)
            )
        )
        if act_res.scalar_one_or_none():
            return False, "ℹ️ Ты уже активировал этот промокод ранее."

        # Загружаем и блокируем пользователя
        user_res = await db.execute(select(User).where(User.id == user_id).with_for_update())
        user = user_res.scalar_one_or_none()
        if not user:
            return False, "Пользователь не найден."

        # Для награды "rating" проверяем наличие профиля ДО фиксации активации (чтобы не сжечь промокод)
        profile = None
        if promo.reward_type == "rating":
            prof_res = await db.execute(select(Profile).where(Profile.user_id == user_id).with_for_update())
            profile = prof_res.scalar_one_or_none()
            if not profile:
                return False, "⚠️ Сначала заполни анкету, чтобы начислить баллы рейтинга по этому промокоду!"

        # Фиксируем активацию (uq_user_promo защищает от дублей)
        activation = PromoActivation(promo_id=promo.id, user_id=user_id)
        db.add(activation)
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            return False, "ℹ️ Ты уже активировал этот промокод ранее."

        reward_msg = ""
        if promo.reward_type == "superlikes":
            new_balance = (user.superlike_balance or 0) + promo.reward_value
            await db.execute(
                update(User)
                .where(User.id == user_id)
                .values(superlike_balance=func.coalesce(User.superlike_balance, 0) + promo.reward_value)
            )
            reward_msg = f"⭐️ +{promo.reward_value} Суперлайков (Баланс: {new_balance})"

        elif promo.reward_type == "boost":
            hours = 24 * promo.reward_value
            cur_boost = user.boost_until
            if cur_boost and cur_boost.tzinfo is None:
                cur_boost = cur_boost.replace(tzinfo=timezone.utc)
            base_time = cur_boost if (cur_boost and cur_boost > now) else now
            new_boost = base_time + timedelta(hours=hours)
            await db.execute(
                update(User).where(User.id == user_id).values(boost_until=new_boost)
            )
            reward_msg = f"⚡️ Буст анкеты на {hours}ч активирован!"

        elif promo.reward_type == "rating" and profile is not None:
            new_score = (profile.rating_score or 0.0) + float(promo.reward_value)
            await db.execute(
                update(Profile)
                .where(Profile.user_id == user_id)
                .values(rating_score=func.coalesce(Profile.rating_score, 0.0) + float(promo.reward_value))
            )
            reward_msg = f"🏆 +{promo.reward_value} баллов рейтинга (Текущий: {new_score:.0f})"
        else:
            reward_msg = "🎁 Бонус получен!"

        # SQL-атомарный инкремент счётчика активаций
        await db.execute(
            update(PromoCode)
            .where(PromoCode.id == promo.id)
            .values(activations_count=func.coalesce(PromoCode.activations_count, 0) + 1)
        )
        await db.commit()

        safe_code = html.escape(str(promo.code))
        return True, f"🎉 <b>Промокод «{safe_code}» успешно активирован!</b>\n\nТебе начислено: <b>{reward_msg}</b>"

    except Exception as e:
        logger.error(f"Error activating promo code '{code_text}' for user {user_id}: {e}", exc_info=True)
        await db.rollback()
        return False, "⚠️ Произошла ошибка при активации промокода. Попробуй позже."
