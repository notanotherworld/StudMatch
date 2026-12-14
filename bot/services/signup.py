"""Короткая первая анкета. Ответы до подтверждения хранятся только в FSM."""
from html import escape

from aiogram.fsm.context import FSMContext
from aiogram.types import Message, CallbackQuery
from aiogram.utils.keyboard import InlineKeyboardBuilder

from sqlalchemy.ext.asyncio import AsyncSession

from bot.keyboards.swipe import age_keyboard, year_keyboard
from bot.states.fsm import ProfileState
from database.campuses import search_universities, university_locked
from database.models import User


PREFERENCES = {
    "signup:private": ("Пока без знакомств · скрыть из поиска", None, None),
    "signup:female:male": ("Я девушка · ищу парней", "female", "male"),
    "signup:female:female": ("Я девушка · ищу девушек", "female", "female"),
    "signup:female:all": ("Я девушка · показывать всех", "female", "all"),
    "signup:male:female": ("Я парень · ищу девушек", "male", "female"),
    "signup:male:male": ("Я парень · ищу парней", "male", "male"),
    "signup:male:all": ("Я парень · показывать всех", "male", "all"),
}


def campus_name(user) -> str:
    # В карточках не запускаем ленивую загрузку из AsyncSession.
    campus = getattr(user, "__dict__", {}).get("university")
    return getattr(campus, "short_name", None) or getattr(campus, "name", None) or ""


def education_suffix(user) -> str:
    year = getattr(getattr(user, "profile", None), "year", None)
    parts = [escape(campus_name(user)), f"{year} курс" if year else ""]
    label = ", ".join(filter(None, parts))
    return f" ({label})" if label else ""


async def prompt_university(message: Message, state: FSMContext, db: AsyncSession, *,
                            user: User | None = None, query: str | None = None, page: int | None = None):
    """Один справочник для анкеты и фильтра. В фильтре нет ограничений по почте."""
    data = await state.get_data()
    if query is None:
        query = data.get("campus_query", "")
    else:
        query = query.strip()[:150]
        page = 0
    if page is None:
        page = data.get("campus_page", 0)
    await state.update_data(campus_query=query, campus_page=page)

    builder = InlineKeyboardBuilder()
    if user is None:
        prefix = "filter_campus"
        lines = ["<b>🏛 Вуз для поиска людей</b>"]
    else:
        prefix = "campus"
        step = "4 из 7" if data.get("quick_signup") else "4 из 9"
        lines = [f"<b>{step} · В каком вузе ты учишься?</b>"]
        if campus_name(user):
            lines.append(f"Сейчас в анкете: <b>{escape(campus_name(user))}</b>.")

    if user is not None and university_locked(user):
        lines.append("Вуз подтверждён почтой. Для смены вуза обратись в поддержку.")
    else:
        lines.append("Выбери вуз или напиши его название, сокращение или город.")
        size = 6
        schools = await search_universities(db, query, limit=size + 1, offset=page * size)
        if query:
            lines.append(f"Поиск: <b>{escape(query)}</b>")
        if not schools:
            lines.append("Вуз не найден. Попробуй другое название.")
        for school in schools[:size]:
            label = f"{school.short_name or school.name} · {school.city}" if school.city else school.short_name or school.name
            builder.button(text=label[:64], callback_data=f"{prefix}:{school.id}")
        if page:
            builder.button(text="← Предыдущие", callback_data=f"{prefix}:page:{page - 1}")
        if len(schools) > size:
            builder.button(text="Следующие →", callback_data=f"{prefix}:page:{page + 1}")
        if query:
            builder.button(text="Весь список", callback_data=f"{prefix}:list")

    if user is None:
        builder.button(text="Любой вуз", callback_data="filter_campus:all")
        builder.button(text="🔙 Назад к фильтрам", callback_data="settings:filters")
    else:
        label = "Оставить текущий вуз" if user.university_id is not None else "Не нашёл свой вуз · пропустить"
        builder.button(text=label, callback_data="campus:skip")
        builder.button(text="Отменить заполнение", callback_data="profile:cancel")
    builder.adjust(1)
    await message.answer("\n".join(lines), reply_markup=builder.as_markup(), parse_mode="HTML")


async def navigate_universities(callback: CallbackQuery, state: FSMContext, db: AsyncSession, *,
                                user: User | None = None) -> bool:
    action = callback.data.split(":", 1)[1]
    if action == "list":
        query, page = "", 0
    elif action.startswith("page:") and action[5:].isdecimal() and len(action[5:]) <= 6:
        query, page = None, int(action[5:])
    else:
        return False
    await callback.answer()
    await callback.message.edit_reply_markup(reply_markup=None)
    await prompt_university(callback.message, state, db, user=user, query=query, page=page)
    return True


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
    if not data.get("quick_signup") and step != ProfileState.waiting_major.state:
        return False
    builder = InlineKeyboardBuilder()
    markup = None
    if step == ProfileState.waiting_name.state:
        text = ("<b>1 из 7 · Как тебя зовут?</b>\nНапиши имя для анкеты. "
                "Биографию и интересы можно добавить позже.\n\n"
                "Если отвлечёшься, /start вернёт тебя к текущему шагу.")
        if data.get("suggestion"):
            builder.button(text=f"Использовать имя: {data['suggestion']}", callback_data="signup:name")
    elif step == ProfileState.waiting_age.state:
        text = "<b>2 из 7 · Сколько тебе лет?</b>\nВыбери возраст или напиши число от 18 до 60."
        markup = age_keyboard()
    elif step == ProfileState.waiting_year.state:
        text = "<b>3 из 7 · На каком ты курсе?</b>"
        markup = year_keyboard()
    elif step == ProfileState.waiting_major.state:
        number = "5 из 7" if data.get("quick_signup") else "5 из 9"
        text = f"<b>{number} · Факультет или направление</b>\n"
        if data.get("campus_label"):
            text += f"Вуз: <b>{escape(data['campus_label'])}</b>\n"
        text += "Напиши название текстом, например «Стоматология» или «Прикладная математика»."
    elif step == ProfileState.waiting_signup_preferences.state:
        text = ("<b>6 из 7 · Знакомства</b>\nВыбери, кого хочешь видеть в ленте. "
                "Если пришёл за вакансиями или проектами, можно не показывать анкету в поиске.")
        for code, (label, _, _) in PREFERENCES.items():
            builder.button(text=label, callback_data=code)
    elif step == ProfileState.waiting_photo.state:
        photos = data.get("photos") or []
        text = "<b>7 из 7 · Фото анкеты</b>\n"
        if photos:
            education = " · ".join(filter(None, (data.get("campus_label"), data["major"])))
            text += (f"{escape(data['name'])}, {data['age']} · {data['year']} курс\n"
                     f"{escape(education)}\n{PREFERENCES[data['choice']][0]}\n\n"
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
