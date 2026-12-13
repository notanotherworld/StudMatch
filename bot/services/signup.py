"""Короткая первая анкета. Ответы до подтверждения хранятся только в FSM."""
from html import escape

from aiogram.fsm.context import FSMContext
from aiogram.types import Message
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.keyboards.swipe import age_keyboard, year_keyboard, rudn_institutes_keyboard
from bot.states.fsm import ProfileState


PREFERENCES = {
    "signup:private": ("Пока без знакомств · скрыть из поиска", None, None),
    "signup:female:male": ("Я девушка · ищу парней", "female", "male"),
    "signup:female:female": ("Я девушка · ищу девушек", "female", "female"),
    "signup:female:all": ("Я девушка · показывать всех", "female", "all"),
    "signup:male:female": ("Я парень · ищу девушек", "male", "female"),
    "signup:male:male": ("Я парень · ищу парней", "male", "male"),
    "signup:male:all": ("Я парень · показывать всех", "male", "all"),
}


def suggested_name(sender):
    first_name = getattr(sender, "first_name", None)
    if not isinstance(first_name, str) or getattr(sender, "is_bot", False):
        return None
    name = first_name.strip()
    return name if 2 <= len(name) <= 50 else None


def confirmation(choice: str) -> str:
    # Повторный /start может оставить в чате несколько разных кнопок сохранения.
    return "signup:save:" + choice.removeprefix("signup:")


async def prompt(message: Message, state: FSMContext) -> bool:
    """Показать текущий шаг, в том числе при возвращении через /start или /menu."""
    step = await state.get_state()
    data = await state.get_data()
    if not data.get("quick_signup"):
        return False
    builder = InlineKeyboardBuilder()
    markup = None
    if step == ProfileState.waiting_name.state:
        text = ("<b>1 из 6 · Как тебя зовут?</b>\nНапиши имя для анкеты. "
                "Биографию и интересы можно добавить позже.\n\n"
                "Если отвлечёшься, /start вернёт тебя к текущему шагу.")
        if data.get("suggestion"):
            builder.button(text=f"Использовать имя: {data['suggestion']}", callback_data="signup:name")
    elif step == ProfileState.waiting_age.state:
        text = "<b>2 из 6 · Сколько тебе лет?</b>\nВыбери возраст или напиши число от 18 до 60."
        markup = age_keyboard()
    elif step == ProfileState.waiting_year.state:
        text = "<b>3 из 6 · На каком ты курсе?</b>"
        markup = year_keyboard()
    elif step == ProfileState.waiting_major.state:
        text = "<b>4 из 6 · Где ты учишься?</b>\nНапиши факультет или направление либо выбери институт РУДН."
        markup = rudn_institutes_keyboard()
    elif step == ProfileState.waiting_signup_preferences.state:
        text = ("<b>5 из 6 · Знакомства</b>\nВыбери, кого хочешь видеть в ленте. "
                "Если пришёл за вакансиями или проектами, можно не показывать анкету в поиске.")
        for code, (label, _, _) in PREFERENCES.items():
            builder.button(text=label, callback_data=code)
    elif step == ProfileState.waiting_photo.state:
        photos = data.get("photos") or []
        text = "<b>6 из 6 · Фото анкеты</b>\n"
        if photos:
            text += (f"{escape(data['name'])}, {data['age']} · {data['year']} курс\n"
                     f"{escape(data['major'])}\n{PREFERENCES[data['choice']][0]}\n\n"
                     f"Фото: {len(photos)} из 3. Первое станет главным. "
                     "Можно сохранить сейчас или добавить ещё фото.")
            label = "Сохранить без показа в поиске" if data["choice"] == "signup:private" else "Сохранить и показать в поиске"
            builder.button(text=label, callback_data=confirmation(data["choice"]))
        else:
            text += "Пришли одно фото. Этого достаточно. Перед сохранением сможешь проверить анкету."
        builder.button(text="Изменить выбор знакомств", callback_data="signup:back")
    else:
        return False
    if markup is None:
        builder.button(text="Отменить заполнение", callback_data="profile:cancel")
        builder.adjust(1)
        markup = builder.as_markup()
    await message.answer(text, reply_markup=markup, parse_mode="HTML")
    return True


async def advance(message: Message, state: FSMContext, step, **answers):
    await state.update_data(**answers)
    await state.set_state(step)
    await prompt(message, state)
