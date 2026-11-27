"""
Платежи через ЮКассу: создание, ссылка на оплату.
Webhook обрабатывается в web/routers/admin/payments.py
"""
import asyncio
import functools
import html
import logging
import os
import uuid
from aiogram import Router, F
from aiogram.types import CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from yookassa import Configuration, Payment as YKPayment

from bot.config import settings
from database.models import User, PaymentProduct, Payment
from database.crud import create_payment, confirm_payment
from bot.utils.dynamic_settings import get_dynamic_pricing, get_payment_products_catalog

logger = logging.getLogger(__name__)
router = Router()


@router.callback_query(F.data.startswith("buy:"))
async def initiate_payment(callback: CallbackQuery, user: User, db: AsyncSession):
    product_key = callback.data.split(":")[1]
    catalog = await get_payment_products_catalog()
    catalog_map = {p["id"]: p for p in catalog}

    product_item = catalog_map.get(product_key)
    if not product_item or not product_item.get("is_active", True):
        await callback.answer("Этот тариф временно недоступен.", show_alert=True)
        return

    # Определяем enum PaymentProduct без опасной подмены кастомных тарифов на premium_1m;
    # реальный код товара фиксируется в Payment.product_code.
    btype_to_enum = {
        "superlikes": PaymentProduct.superlike_1,
        "boost": PaymentProduct.boost_24h,
        "premium": PaymentProduct.premium_1m,
        "credits": PaymentProduct.credits_100,
    }
    enum_prod = getattr(PaymentProduct, product_key, None) or btype_to_enum.get(product_item.get("bonus_type"))
    if enum_prod is None:
        await callback.answer("Некорректная конфигурация тарифа. Обратитесь в поддержку.", show_alert=True)
        return

    price_val = float(product_item.get("price", 199))
    label_val = f"{product_item.get('emoji', '💎')} {product_item.get('name', 'Тариф')}"

    product_info = {
        "label": label_val,
        "amount": price_val,
        "product": enum_prod,
    }

    # Создаём запись платежа в БД с сохранением точного product_code
    payment = await create_payment(
        db,
        user_id=user.id,
        product=product_info["product"],
        amount_rub=product_info["amount"],
        product_code=product_key,
    )

    has_yk = bool(
        getattr(settings, "YOOKASSA_SHOP_ID", None)
        and getattr(settings, "YOOKASSA_SECRET_KEY", None)
        and str(settings.YOOKASSA_SHOP_ID).strip() != ""
        and str(settings.YOOKASSA_SECRET_KEY).strip() != ""
    )

    is_dev_or_test = (
        getattr(settings, "DEBUG", False)
        or os.getenv("DEBUG", "false").lower() == "true"
        or os.getenv("TESTING") == "true"
        or str(settings.DATABASE_URL).startswith("sqlite")
    )

    if has_yk:
        Configuration.account_id = settings.YOOKASSA_SHOP_ID
        Configuration.secret_key = settings.YOOKASSA_SECRET_KEY

        # Создаём платёж в ЮКассе через executor (синхронный SDK не блокирует event loop)
        payment_data = {
            "amount": {"value": f"{product_info['amount']:.2f}", "currency": "RUB"},
            "confirmation": {
                "type": "redirect",
                "return_url": settings.YOOKASSA_RETURN_URL,
            },
            "capture": True,
            "description": f"СтудМэч: {product_info['label']} (user_id={user.id})",
            "metadata": {
                "payment_id": str(payment.id),
                "user_id": str(user.id),
                "product": product_key,
            },
        }
        idempotency_key = str(payment.id)

        try:
            loop = asyncio.get_event_loop()
            yk_payment = await loop.run_in_executor(
                None,
                functools.partial(YKPayment.create, payment_data, idempotency_key=idempotency_key)
            )
        except Exception as e:
            logger.error(f"Error creating YooKassa payment ({product_key}) for user {user.id}: {e}", exc_info=True)
            await callback.answer("⚠️ Ошибка создания платежа в платёжном сервисе. Попробуй позже.", show_alert=True)
            return

        # Сохраняем YooKassa payment_id в ТОЙ ЖЕ сессии
        await db.execute(
            update(Payment)
            .where(Payment.id == payment.id)
            .values(yookassa_payment_id=yk_payment.id)
        )
        await db.commit()

        confirmation_url = yk_payment.confirmation.confirmation_url

        builder = InlineKeyboardBuilder()
        builder.button(text="💳 Оплатить", url=confirmation_url)
        builder.adjust(1)

        safe_label = html.escape(product_info["label"])
        from web.utils.legal import get_legal_urls
        legal_urls = get_legal_urls()
        await callback.answer()
        await callback.message.answer(
            f"💳 <b>Оплата: {safe_label}</b>\n\n"
            f"Сумма: <b>{product_info['amount']} ₽</b>\n\n"
            f"Нажми кнопку ниже для перехода к безопасной оплате через ЮKassa.\n"
            f"После оплаты товар будет начислен автоматически! ✅\n\n"
            f"<i>Оплачивая, ты принимаешь <a href=\"{legal_urls['offer_url']}\">Оферту</a> и "
            f"<a href=\"{legal_urls['refund_url']}\">Политику возвратов</a>.</i>",
            parse_mode="HTML",
            reply_markup=builder.as_markup(),
            disable_web_page_preview=True,
        )
        return

    if is_dev_or_test:
        # Dev / Simulation mode: симулируем успешную оплату и активируем услугу сразу
        test_yk_id = f"demo_yk_{payment.id}"
        await db.execute(
            update(Payment)
            .where(Payment.id == payment.id)
            .values(yookassa_payment_id=test_yk_id)
        )
        await db.commit()

        # Подтверждаем платёж и начисляем премиум/услугу
        confirmed_payment = await confirm_payment(db, test_yk_id)

        safe_label = html.escape(product_info["label"])
        await callback.answer("🛠 [Dev Mode] Оплата симулирована!", show_alert=False)
        await callback.message.answer(
            f"🎉 <b>[Тестовый режим] Оплата успешно симулирована!</b>\n\n"
            f"Тариф: <b>{safe_label}</b> ({product_info['amount']} ₽)\n"
            f"Статус: <b>Успешно активирован</b> на твоём аккаунте! ✅\n\n"
            f"<i>(При указании YOOKASSA_SHOP_ID и YOOKASSA_SECRET_KEY в .env здесь будет сформирована реальная кнопка оплаты картой / СБП)</i>",
            parse_mode="HTML",
        )
        return

    # В продакшене без настроенных ключей
    logger.error(f"[SECURITY] YooKassa is not configured in production, rejecting payment {product_key} for user {user.id}")
    await callback.answer("⚠️ Платежный шлюз временно недоступен. Ведутся технические работы.", show_alert=True)
