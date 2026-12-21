from aiogram.utils.keyboard import InlineKeyboardBuilder


def recovery_keyboard(refresh: str, *links: tuple[str, str]):
    builder = InlineKeyboardBuilder()
    for label, action in links:
        builder.button(text=label, callback_data=action)
    builder.button(text="🔄 Обновить", callback_data=refresh)
    builder.button(text="🏠 Главное меню", callback_data="settings:main_menu")
    return builder.adjust(1).as_markup()
