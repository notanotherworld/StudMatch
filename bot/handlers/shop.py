"""
Обработчик внутреннего магазина и баланса «Зачётов» 🎓.
"""
import html
import logging
import uuid
from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder
from sqlalchemy.ext.asyncio import AsyncSession

from bot.keyboards.shop import (
    shop_main_keyboard,
    shop_category_keyboard,
    shop_item_detail_keyboard,
    shop_inventory_keyboard,
    deposit_credits_keyboard,
    _category_name,
)
from bot.keyboards.swipe import main_menu_keyboard
from bot.services.economy_service import format_credits, get_frame_title
from database.crud import (
    get_user,
    get_shop_catalog,
    get_shop_item,
    buy_shop_item_with_credits,
    get_user_inventory,
    equip_profile_frame,
)
from database.models import User

logger = logging.getLogger(__name__)
router = Router()


@router.message(Command("shop"))
@router.message(Command("store"))
@router.message(F.text == "🏪 Магазин и Зачётка")
async def cmd_shop_main(message: Message, user: User, db: AsyncSession):
    """Точка входа в магазин из главного меню или по команде /shop."""
    text, keyboard = await _render_shop_main(user, db)
    await message.answer(text, parse_mode="HTML", reply_markup=keyboard)


@router.callback_query(F.data == "shop:main")
async def cb_shop_main(callback: CallbackQuery, user: User, db: AsyncSession):
    """Возврат в главное меню магазина из подкатегорий."""
    text, keyboard = await _render_shop_main(user, db)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=keyboard)
    await callback.answer()


async def _render_shop_main(user: User, db: AsyncSession):
    # Обновляем данные пользователя из БД
    u = await get_user(db, user.id) or user
    bal = u.credits_balance or 0
    streak = u.streak_days or 0
    superlikes = u.superlike_balance or 0
    freezes = u.streak_freeze_count or 0
    frame_text = get_frame_title(u.equipped_frame) or "нет"

    text = (
        f"🏪 <b>Магазин привилегий StudMatch</b>\n\n"
        f"Твой баланс: <b>{format_credits(bal)}</b>\n"
        f"🔥 Серия входа (стрик): <b>{streak} дн.</b>\n"
        f"⭐️ Суперлайков в запасе: <b>{superlikes} шт.</b>\n"
        f"🩺 Справок от врача: <b>{freezes} шт.</b>\n"
        f"🖼 Активная рамка: <b>{frame_text}</b>\n\n"
        f"Выбери нужный раздел каталога ниже:"
    )
    keyboard = shop_main_keyboard(bal, streak)
    return text, keyboard


@router.callback_query(F.data.startswith("shop:cat:"))
async def cb_shop_category(callback: CallbackQuery, user: User, db: AsyncSession):
    """Просмотр товаров конкретной категории."""
    category = callback.data.split(":")[2]
    items = await get_shop_catalog(db, category=category, only_active=True)

    cat_title = _category_name(category)
    if not items:
        await callback.answer("В этой категории пока нет товаров.", show_alert=True)
        return

    text = (
        f"🛍 <b>Каталог: {cat_title}</b>\n\n"
        f"Твой текущий баланс: <b>{format_credits(user.credits_balance or 0)}</b>\n\n"
        f"Выбери интересующий товар для подробностей:"
    )
    keyboard = shop_category_keyboard(items, category)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("shop:item:"))
async def cb_shop_item_detail(callback: CallbackQuery, user: User, db: AsyncSession):
    """Детальная карточка товара."""
    return await _show_item(callback, user, db, callback.data.split(":")[2])


async def _show_item(callback, user, db, item_code, refresh=False):
    item = await get_shop_item(db, item_code)
    if not item or not item.is_active:
        await callback.answer("Товар не найден или отключён.", show_alert=True)
        return

    u = await get_user(db, user.id) or user
    bal = u.credits_balance or 0

    desc = html.escape(item.description or "Отличный выбор для твоего студенческого профиля!")
    text = (
        f"{item.icon} <b>{html.escape(item.title or '')}</b>\n\n"
        f"📝 <b>Описание:</b> {desc}\n"
        f"💰 <b>Стоимость:</b> <b>{item.price_credits} 🎓</b>"
    )
    if item.price_rub:
        text += f" (или <b>{item.price_rub} ₽</b> напрямую)"
    if item.duration_days:
        text += f"\n⏳ <b>Срок действия:</b> {item.duration_days} дней"

    text += f"\n\nТвой баланс: <b>{format_credits(bal)}</b>"

    keyboard = shop_item_detail_keyboard(item, bal)
    if refresh:
        await callback.answer('Проверьте актуальную цену перед покупкой.')
        return await callback.message.answer(text, parse_mode="HTML", reply_markup=keyboard)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("shop:buy:"))
async def cb_shop_buy_credits(callback: CallbackQuery, user: User, db: AsyncSession):
    """Покупка за внутренние «Зачёты» 🎓."""
    parts = callback.data.split(':')
    if len(parts) == 3 and parts[2]:
        return await _show_item(callback, user, db, parts[2], refresh=True)
    if len(parts) != 4 or not parts[3].isdecimal():
        return await callback.answer('Обновите карточку товара для подтверждения цены.', show_alert=True)
    item_code = parts[2]
    success, msg = await buy_shop_item_with_credits(db, user.id, item_code,
        expected_price=int(parts[3]), request_id=_shop_request(callback))

    if not success:
        item = await get_shop_item(db, item_code)
        if item and item.is_active and item.price_credits != int(parts[3]):
            return await _show_item(callback, user, db, item_code, refresh=True)
        await callback.answer(msg, show_alert=True)
        return

    # Обновляем пользователя и возвращаемся в главное меню магазина с поздравлением
    u = await get_user(db, user.id) or user
    _, keyboard = await _render_shop_main(u, db)
    await callback.message.edit_text(
        f"{msg}\n\n🏪 <b>Магазин StudMatch</b>",
        parse_mode="HTML",
        reply_markup=keyboard,
    )
    await callback.answer("Успешно куплено! ✅")


@router.callback_query(F.data == "shop:inventory")
async def cb_shop_inventory(callback: CallbackQuery, user: User, db: AsyncSession):
    """Просмотр инвентаря пользователя."""
    u = await get_user(db, user.id) or user
    inv = await get_user_inventory(db, user.id)

    text = (
        f"🎒 <b>Твой инвентарь и артефакты</b>\n\n"
        f"🎓 Баланс: <b>{format_credits(u.credits_balance or 0)}</b>\n"
        f"⭐️ Суперлайки: <b>{u.superlike_balance or 0} шт.</b>\n"
        f"🩺 Справки от врача (заморозки стрика): <b>{u.streak_freeze_count or 0} шт.</b>\n"
    )

    rewind_item = next((it for it in inv if it.item_code == "rewind"), None)
    rewind_qty = rewind_item.quantity if rewind_item else 0
    text += f"🔄 «Шпоры» (откаты свайпа): <b>{rewind_qty} шт.</b>\n"

    frame_text = get_frame_title(u.equipped_frame) or "нет"
    text += f"🖼 Надетый статус: <b>{frame_text}</b>\n\n"

    # Список доступных рамок
    frames = [it for it in inv if it.item_code.startswith("frame_")]
    if frames:
        text += "Ты можешь надеть или сменить оформление:"
    else:
        text += "💡 У тебя пока нет статусных рамок. Их можно приобрести в разделе «🎨 Рамки и статусы» магазина."

    keyboard = shop_inventory_keyboard(inv, u.equipped_frame)
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=keyboard)
    await callback.answer()


@router.callback_query(F.data.startswith("shop:frame:"))
async def cb_shop_frame_action(callback: CallbackQuery, user: User, db: AsyncSession):
    """Надеть/снять рамку."""
    parts = callback.data.split(":")
    action = parts[2]
    frame_code = parts[3] if len(parts) > 3 else None

    if action == "unequip":
        await equip_profile_frame(db, user.id, None)
        await callback.answer("Рамка снята.")
    else:
        success = await equip_profile_frame(db, user.id, frame_code)
        if success:
            await callback.answer("Рамка успешно надета! 🥇")
        else:
            await callback.answer("Не удалось применить рамку.", show_alert=True)

    # Обновляем экран инвентаря
    u = await get_user(db, user.id) or user
    inv = await get_user_inventory(db, user.id)
    keyboard = shop_inventory_keyboard(inv, u.equipped_frame)
    frame_text = get_frame_title(u.equipped_frame) or "нет"
    text = (
        f"🎒 <b>Твой инвентарь и артефакты</b>\n\n"
        f"🎓 Баланс: <b>{format_credits(u.credits_balance or 0)}</b>\n"
        f"🖼 Надетый статус: <b>{frame_text}</b>\n"
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=keyboard)


def _shop_request(callback):
    # Repeated taps on one rendered offer belong to the same order.
    msg = callback.message
    stamp = msg.edit_date or msg.date
    return uuid.uuid5(uuid.NAMESPACE_URL, f'shop:{callback.bot.id}:{msg.chat.id}:{msg.message_id}:{stamp}:{callback.data}')


@router.callback_query(F.data == 'shop:deposit')
async def cb_shop_deposit(callback: CallbackQuery, user: User, db: AsyncSession):
    from services.shop_catalog import packages
    from services.shop_checkout import pending
    from database.crud import check_user_can_buy_starter_pack
    keyboard = deposit_credits_keyboard(has_bought_starter_pack=not await check_user_can_buy_starter_pack(db, user.id),
                                        packages=await packages(db))
    builder = InlineKeyboardBuilder()
    for order in (await pending(db, user.id))[:10]:
        builder.button(text=f"Проверить счёт · {order['amount_rub']} ₽ · {order['payment_id'][:6]}",
                       callback_data='shop:status:' + str(order['payment_id']))
    builder.adjust(1)
    builder.attach(InlineKeyboardBuilder.from_markup(keyboard))
    await callback.message.edit_text('Пополнение зачётов\nВыберите пакет или проверьте ранее созданный счёт.',
                                     reply_markup=builder.as_markup())
    await callback.answer()


@router.callback_query(F.data == 'shop:starter_already_bought')
async def cb_shop_starter_already_bought(callback: CallbackQuery):
    await callback.answer('Стартовый набор уже приобретён.', show_alert=True)


async def _show_order(callback, order):
    builder = InlineKeyboardBuilder()
    status = order.get('payment_status')
    label = {'succeeded':'Оплата подтверждена. Покупка начислена.', 'refunded':'Платёж возвращён.',
             'canceled':'Оплата отменена.', 'pending':'Ожидаем подтверждение оплаты. Не оплачивайте счёт повторно.'}
    text = label.get(status, order.get('message') or 'Не удалось получить счёт. Обновите магазин.')
    if status == 'pending' and order.get('payment_id'):
        if order.get('payment_url'):
            builder.button(text=f"Перейти к оплате · {order['amount_rub']} ₽", url=order['payment_url'])
        builder.button(text='Проверить оплату', callback_data='shop:status:' + str(order['payment_id']))
        text += '\nСчёт ' + str(order['payment_id'])[:8]
    builder.button(text='Мои счета и пакеты', callback_data='shop:deposit')
    builder.button(text='В магазин', callback_data='shop:main')
    from aiogram.exceptions import TelegramBadRequest
    try:
        await callback.message.edit_text(text, parse_mode=None, reply_markup=builder.adjust(1).as_markup())
    except TelegramBadRequest as exc:
        if 'message is not modified' not in str(exc):
            raise


@router.callback_query(F.data.startswith('shop:status:'))
async def cb_shop_status(callback: CallbackQuery, user: User, db: AsyncSession):
    from services.shop_checkout import check
    await callback.answer('Проверяем оплату…')
    await _show_order(callback, await check(db, user.id, callback.data.split(':')[-1]))


@router.callback_query(F.data.startswith('shop:deposit_pack:'))
@router.callback_query(F.data.startswith('shop:buy_rub:'))
async def cb_shop_deposit_pack(callback: CallbackQuery, user: User, db: AsyncSession):
    from services.shop_checkout import create
    parts = callback.data.split(':')
    item = parts[1] == 'buy_rub'
    bundle = parts.pop() if not item and len(parts)==6 else ''
    if len(parts) != (4 if item else 5) or not all(v.isdigit() for v in parts[3:]):
        return await callback.answer('Обновите магазин для подтверждения цены.', show_alert=True)
    await callback.answer('Проверяем счёт…')
    result = await create(db, user.id, parts[2], int(parts[3]), _shop_request(callback),
                          None if item else int(parts[4]), item=item, expected_bundle=bundle)
    await _show_order(callback, result)


@router.callback_query(F.data == "shop:back_to_main")
async def cb_shop_back_to_main(callback: CallbackQuery):
    """Выход в главное меню Telegram бота."""
    await callback.answer()
    try:
        await callback.message.delete()
    except Exception:
        pass
    await callback.message.answer(
        "📋 <b>Главное меню:</b>",
        parse_mode="HTML",
        reply_markup=main_menu_keyboard(),
    )
    await callback.answer()
