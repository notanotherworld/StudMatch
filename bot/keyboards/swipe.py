"""Inline и Reply клавиатуры для свайп-интерфейса."""
import uuid
from urllib.parse import urlparse
from aiogram.types import (
    InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove,
    WebAppInfo,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder, ReplyKeyboardBuilder
from typing import List, Optional, Dict, Any, Set
from database.models import InterestTag, User, ModeEnum
from bot.config import settings


def _is_valid_http_url(url: Optional[str]) -> bool:
    """Проверяет, что URL безопасен и валиден для Telegram InlineKeyboardButton(url=...)."""
    if not url or not isinstance(url, str):
        return False
    cleaned = url.strip()
    if not cleaned or len(cleaned) > 300 or any(ch.isspace() for ch in cleaned):
        return False
    parsed = urlparse(cleaned)
    return parsed.scheme in ("http", "https") and bool(parsed.netloc) and "." in parsed.netloc


def consent_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Принимаю", callback_data="consent:accept")
    builder.button(text="❌ Отказаться", callback_data="consent:decline")
    builder.adjust(1)
    return builder.as_markup()


def mode_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="❤️ Знакомства", callback_data="mode:dating")
    builder.button(text="🎯 Карьера", callback_data="mode:career")
    builder.button(text="💡 Проекты", callback_data="mode:projects")
    builder.adjust(3)
    return builder.as_markup()


def age_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура быстрого выбора возраста студента."""
    builder = InlineKeyboardBuilder()
    for a in range(18, 27):
        builder.button(text=str(a), callback_data=f"age:{a}")
    builder.button(text="✍️ Другой возраст", callback_data="age:custom")
    builder.button(text="❌ Отмена", callback_data="profile:cancel")
    builder.adjust(3, 3, 3, 1, 1)
    return builder.as_markup()


def year_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for y in range(1, 7):
        builder.button(text=f"{y} курс", callback_data=f"year:{y}")
    builder.button(text="❌ Отмена", callback_data="profile:cancel")
    builder.adjust(3, 3, 1)
    return builder.as_markup()


RUDN_INSTITUTES = [
    "Аграрно-технологический институт",
    "Институт фармации и биотехнологии",
    "Институт внешнеэкономической безопасности и таможенного дела",
    "Институт русского языка",
    "Институт иностранных языков",
    "Институт мировой экономики и бизнеса",
    "Институт экологии",
    "Медицинский институт",
    "НОИ современных языков и коммуникаций",
    "УНИ гравитации и космологии",
    "УНИ сравнительной образовательной политики",
    "Юридический институт",
    "УНИ клинической медицины",
    "Инженерная академия",
    "Высшая школа управления",
]


def rudn_institutes_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for idx, inst in enumerate(RUDN_INSTITUTES):
        builder.button(text=inst, callback_data=f"major_idx:{idx}")
    builder.button(text="❌ Отмена", callback_data="profile:cancel")
    builder.adjust(1)
    return builder.as_markup()


def interests_keyboard(tags: List[InterestTag], selected: List[int] = None) -> InlineKeyboardMarkup:
    """Клавиатура выбора интересов с чекбоксами и кастомным вводом (без эмодзи)."""
    selected = selected or []
    builder = InlineKeyboardBuilder()
    for tag in tags:
        checked = "✅ " if tag.id in selected else ""
        builder.button(
            text=f"{checked}{tag.name}",
            callback_data=f"interest:{tag.id}",
        )
    builder.button(text="✍️ Написать свой", callback_data="interest:custom")
    builder.button(text="✔️ Готово", callback_data="interest:done")
    builder.adjust(2)
    return builder.as_markup()


def gender_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора пола пользователя."""
    builder = InlineKeyboardBuilder()
    builder.button(text="👨 Парень", callback_data="gender:male")
    builder.button(text="👩 Девушка", callback_data="gender:female")
    builder.button(text="❌ Отмена", callback_data="profile:cancel")
    builder.adjust(2, 1)
    return builder.as_markup()


def target_gender_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора предпочтения по полу для знакомств."""
    builder = InlineKeyboardBuilder()
    builder.button(text="👩 Девушек", callback_data="target_gender:female")
    builder.button(text="👨 Парней", callback_data="target_gender:male")
    builder.button(text="✨ Всех", callback_data="target_gender:all")
    builder.button(text="❌ Отмена", callback_data="profile:cancel")
    builder.adjust(3, 1)
    return builder.as_markup()


def swipe_card_keyboard(profile_user_id: int, superlikes_count: int = 0) -> InlineKeyboardMarkup:
    """Кнопки действий под карточкой студента (свайп по одной анкеты)."""
    builder = InlineKeyboardBuilder()
    builder.button(text="❤️ Лайк", callback_data=f"swipe:like:{profile_user_id}")
    builder.button(text="⏭ Скип", callback_data=f"swipe:skip:{profile_user_id}")

    sl_label = f"⭐ Суперлайк ({superlikes_count})" if superlikes_count > 0 else "⭐ Суперлайк"
    builder.button(text=sl_label, callback_data=f"swipe:superlike:{profile_user_id}")
    builder.button(text="💌 Письмо", callback_data=f"swipe:message:{profile_user_id}")
    builder.button(text="🔄 Шпора", callback_data="swipe:rewind")
    builder.button(text="🚨 Пожаловаться", callback_data=f"report:{profile_user_id}")
    builder.adjust(2, 2, 2)
    return builder.as_markup()


def incoming_like_keyboard(
    from_user_id: int,
    portfolio_url: Optional[str] = None,
    mode: Optional[str] = None,
) -> InlineKeyboardMarkup:
    """Кнопки действий под карточкой входящего лайка или суперлайка."""
    builder = InlineKeyboardBuilder()
    suffix = f":{mode}" if mode else ""
    builder.button(text="❤️ Ответить взаимностью", callback_data=f"incoming:like:{from_user_id}{suffix}")
    builder.button(text="⏭ Пропустить", callback_data=f"incoming:skip:{from_user_id}{suffix}")
    has_valid_url = _is_valid_http_url(portfolio_url)
    if has_valid_url:
        builder.button(text="🔗 Портфолио", url=portfolio_url.strip())
    builder.button(text="🚨 Пожаловаться", callback_data=f"report:{from_user_id}")
    if has_valid_url:
        builder.adjust(2, 1, 1)
    else:
        builder.adjust(2, 1)
    return builder.as_markup()


def match_keyboard(tg_username: str = "", match_id: Optional[Any] = None) -> InlineKeyboardMarkup:
    """
    Кнопка перехода в диалог при мэтче:
    - Если передан tg_username (контакты обоюдно открыты), показываем прямую ссылку в Telegram.
    - Иначе показываем кнопку открытия встроенного чата в приложении.
    """
    builder = InlineKeyboardBuilder()
    if tg_username and tg_username != "(нет username)":
        clean_user = tg_username.lstrip("@")
        builder.button(text="💬 Написать в Telegram", url=f"https://t.me/{clean_user}")
    else:
        app_url = f"{settings.webapp_url}?startapp=chat_{match_id}" if match_id else settings.webapp_url
        builder.button(text="💬 Открыть чат в приложении", web_app=WebAppInfo(url=app_url))

    builder.button(text="🔥 Искать дальше", callback_data="top:swipe_next")
    builder.adjust(1)
    return builder.as_markup()


def letter_received_keyboard(from_user_id: int) -> InlineKeyboardMarkup:
    """Кнопки действий для получателя письма."""
    builder = InlineKeyboardBuilder()
    builder.button(text="❤️ Ответить взаимностью", callback_data=f"incoming:like:{from_user_id}")
    builder.button(text="⏭ Пропустить", callback_data=f"incoming:skip:{from_user_id}")
    builder.button(text="🚨 Пожаловаться", callback_data=f"report:{from_user_id}")
    builder.adjust(2, 1)
    return builder.as_markup()


def top_navigation_keyboard(page: int, total_pages: int = 2) -> InlineKeyboardMarkup:
    """Навигация по страницам топа + кнопка Как попасть в топ."""
    builder = InlineKeyboardBuilder()
    if page > 1:
        builder.button(text="◀️ Назад", callback_data=f"top:page:{page - 1}")
    builder.button(text=f"Стр. {page}/{total_pages}", callback_data="top:noop")
    if page < total_pages:
        builder.button(text="Вперёд ▶️", callback_data=f"top:page:{page + 1}")
    builder.button(text="❓ Как попасть в топ", callback_data="top:how_to")
    builder.adjust(3, 1)
    return builder.as_markup()


def profile_open_keyboard(profile_user_id: int) -> InlineKeyboardMarkup:
    """Кнопка открыть полный профиль из топа."""
    builder = InlineKeyboardBuilder()
    builder.button(text="👀 Открыть профиль", callback_data=f"profile:open:{profile_user_id}")
    builder.button(text="🚨 Пожаловаться", callback_data=f"report:{profile_user_id}")
    builder.adjust(1, 1)
    return builder.as_markup()


def achievement_type_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    types = [
        ("💼 Участие в хакатоне / кейс-чемпионате (+25 б.)", "case_participant"),
        ("🥉 Призовое 3-е место (+50 б.)", "place_3"),
        ("🥈 Призовое 2-е место (+75 б.)", "place_2"),
        ("🥇 Победа / 1-е место (+100 б.)", "place_1"),
        ("🤝 Участие в волонтёрском проекте (+20 б.)", "volunteer"),
        ("👔 Прохождение стажировки (+60 б.)", "internship"),
        ("🏛 Посещение форума / конференции (+15 б.)", "forum_attender"),
        ("🎤 Выступление на форуме / конференции (+40 б.)", "forum_speaker"),
    ]
    for label, ach_type in types:
        builder.button(text=label, callback_data=f"ach_type:{ach_type}")
    builder.adjust(1)
    return builder.as_markup()


def buy_superlike_keyboard(catalog: Optional[List[dict]] = None, pricing: Optional[dict] = None) -> InlineKeyboardMarkup:
    """Клавиатура покупки тарифов и услуг (динамически из каталога админки)."""
    builder = InlineKeyboardBuilder()

    if catalog:
        for item in catalog:
            if not item.get("is_active", True):
                continue
            emoji = item.get("emoji", "💎")
            name = item.get("name", "Услуга")
            price = item.get("price", 0)
            pid = item.get("id")
            builder.button(text=f"{emoji} {name} — {price} ₽", callback_data=f"buy:{pid}")
    else:
        pricing = pricing or {}
        p_vip = pricing.get("price_premium_1m", 199)
        p_boost = pricing.get("price_boost_24h", 99)
        p_sl3 = pricing.get("price_superlike_3", 49)
        p_sl10 = pricing.get("price_superlike_10", 199)
        builder.button(text=f"💎 Премиум-подписка — {p_vip} ₽/мес", callback_data="buy:premium_1m")
        builder.button(text=f"🛸 Буст — {p_boost} ₽/сутки", callback_data="buy:boost_24h")
        builder.button(text=f"⭐️ 3 суперлайка — {p_sl3} ₽", callback_data="buy:superlike_3")
        builder.button(text=f"⭐️ 10 суперлайков — {p_sl10} ₽", callback_data="buy:superlike_10")

    builder.button(text="🎁 Ввести промокод", callback_data="settings:enter_promo")
    builder.adjust(1)
    return builder.as_markup()


CAREER_SKILLS_LIST = [
    "🐍 Python / AI",
    "📊 Data Analytics / SQL",
    "💻 Frontend (React/Vue)",
    "⚙️ Backend (Go/Java/Node)",
    "🎨 UI/UX / Figma",
    "🚀 Product Management",
    "📈 Маркетинг / SMM",
    "📱 Mobile (iOS/Android)",
    "🧪 QA / Тестирование",
    "💼 Project Management",
    "💰 Sales / Продажи",
    "✍️ Копирайтинг / PR",
    "👥 HR / Рекрутинг",
    "🏛 FinTech / Финансы",
]


def career_skills_keyboard(selected: List[str] = None) -> InlineKeyboardMarkup:
    """Клавиатура выбора профессиональных навыков/стека с чекбоксами."""
    selected = selected or []
    builder = InlineKeyboardBuilder()
    for idx, skill in enumerate(CAREER_SKILLS_LIST):
        checked = "✅ " if skill in selected else ""
        builder.button(
            text=f"{checked}{skill}",
            callback_data=f"cskill:{idx}",
        )
    builder.button(text="✍️ Написать свой навык", callback_data="cskill:custom")
    builder.button(text="✔️ Готово", callback_data="cskill:done")
    builder.adjust(2)
    return builder.as_markup()


def career_work_format_keyboard() -> InlineKeyboardMarkup:
    """Выбор предпочтительного формата работы."""
    builder = InlineKeyboardBuilder()
    builder.button(text="🌐 Удалённо (Remote)", callback_data="wformat:remote")
    builder.button(text="🏢 Офис (Office)", callback_data="wformat:office")
    builder.button(text="⚖️ Гибрид (Hybrid)", callback_data="wformat:hybrid")
    builder.button(text="⏱ Гибкий график / Part-time", callback_data="wformat:part_time")
    builder.button(text="❌ Пропустить", callback_data="wformat:skip")
    builder.adjust(2, 2, 1)
    return builder.as_markup()


def career_swipe_card_keyboard(
    profile_user_id: int, portfolio_url: Optional[str] = None, superlikes_count: int = 0
) -> InlineKeyboardMarkup:
    """Кнопки действий под карьерной анкетой студента."""
    builder = InlineKeyboardBuilder()
    has_valid_url = _is_valid_http_url(portfolio_url)
    if has_valid_url:
        builder.button(text="🔗 Портфолио / Резюме", url=portfolio_url.strip())

    builder.button(text="🤝 Коннект", callback_data=f"swipe:like:{profile_user_id}")
    builder.button(text="⏭ Скип", callback_data=f"swipe:skip:{profile_user_id}")

    sl_label = f"⭐ Суперлайк ({superlikes_count})" if superlikes_count > 0 else "⭐ Суперлайк"
    builder.button(text=sl_label, callback_data=f"swipe:superlike:{profile_user_id}")
    builder.button(text="💌 Письмо", callback_data=f"swipe:message:{profile_user_id}")
    builder.button(text="🔄 Шпора", callback_data="swipe:rewind")
    builder.button(text="🚨 Пожаловаться", callback_data=f"report:{profile_user_id}")

    if has_valid_url:
        builder.adjust(1, 2, 2, 2)
    else:
        builder.adjust(2, 2, 2)
    return builder.as_markup()


def my_profile_keyboard(user: User, current_view: str = "current") -> InlineKeyboardMarkup:
    """
    Клавиатура управления профилем:
    - Знакомства / Карьера (переключение вкладок)
    - Кнопки смены фото и редактирования для активной вкладки
    - Кто меня лайкнул
    - Подтвердить статус студента (если не верифицирован)
    - Режим: [Знакомства / Карьера]
    - Мои достижения
    - Премиум и суперлайки
    - Пригласить друзей
    """
    p = user.profile
    dating_ok = "✅" if (p and p.is_complete) else "⚠️"
    career_ok = "✅" if (p and p.career_is_complete) else "⚠️"
    projects_ok = "✅" if (p and p.project_is_complete) else "⚠️"

    is_career = (current_view == "career") or (current_view == "current" and user.mode == ModeEnum.career)
    is_projects = (current_view == "projects") or (current_view == "current" and user.mode == ModeEnum.projects)

    if user.mode == ModeEnum.career:
        mode_label = "🎯 Карьера"
    elif user.mode == ModeEnum.projects:
        mode_label = "💡 Проекты"
    else:
        mode_label = "❤️ Знакомства"

    builder = InlineKeyboardBuilder()

    # 1. Знакомства / Карьера / Проекты (в 3 колонки)
    builder.button(text=f"❤️ Знакомства {dating_ok}", callback_data="profile:view_dating")
    builder.button(text=f"🎯 Карьера {career_ok}", callback_data="profile:view_career")
    builder.button(text=f"💡 Проекты {projects_ok}", callback_data="profile:view_projects")

    # 2. Кнопки в зависимости от открытой вкладки
    if is_projects:
        builder.button(text="📂 Мои проекты", callback_data="projects:my")
        builder.button(text="➕ Создать проект", callback_data="projects:create")
        builder.button(text="✏️ Профиль в проектах", callback_data="settings:edit_project_profile")
    elif is_career:
        builder.button(text="💼 Изменить фото для Карьеры", callback_data="settings:edit_career_photo")
        builder.button(text="✏️ Редактировать Карьеру", callback_data="settings:edit_career_profile")
    else:
        builder.button(text="📸 Изменить фото для Знакомств", callback_data="settings:edit_dating_media")
        builder.button(text="✏️ Редактировать анкету", callback_data="settings:edit_profile")

    # 3. Кто меня лайкнул
    builder.button(text="💌 Кто меня лайкнул", callback_data="profile:incoming_likes")

    # 4. Подтвердить статус студента (если еще не подтвержден и верификация включена)
    show_verify = (not user.email_verified) and getattr(settings, "EMAIL_VERIFICATION_ENABLED", False)
    if show_verify:
        builder.button(text="🎓 Подтвердить статус (+100⭐)", callback_data="auth:start_verification")

    # 5. Режим
    builder.button(text=f"Режим: {mode_label} 🔄", callback_data="settings:change_mode")
    # 6. Мои достижения
    builder.button(text="🏆 Мои достижения", callback_data="settings:achievements")
    # 7. Премиум и суперлайки
    is_prem = getattr(user, "is_premium", False)
    prem_label = "💎 Премиум активен (Продлить)" if is_prem else "💎 Получить Премиум"
    builder.button(text=prem_label, callback_data="settings:buy")
    # 8. Настройки приватности
    builder.button(text="🔒 Настройки приватности", callback_data="settings:privacy")
    # 9. Пригласить друзей
    builder.button(text="🪢 Пригласить друзей (+3 ⭐️)", callback_data="settings:ref_link")

    adj = [3]
    if is_projects:
        adj.append(3)
    else:
        adj.append(2)
    adj.append(1)
    if show_verify:
        adj.append(1)
    adj.extend([1, 1, 1, 1, 1])

    builder.adjust(*adj)
    return builder.as_markup()


def settings_keyboard(current_mode: str, is_visible: bool = True, email_verified: bool = True) -> InlineKeyboardMarkup:
    """
    Клавиатура Настроек:
    - Подтвердить статус студента (если не верифицирован)
    - Скрыть из поиска / Показать в поиске
    - Фильтры поиска (Возраст, Курс, Факультет)
    - Сбросить историю свайпов
    - Изменить интересы
    - Изменить фото (Знакомства / Карьера)
    - Пол и предпочтения
    - Промокод
    - Редактировать анкету
    """
    builder = InlineKeyboardBuilder()

    show_verify = (not email_verified) and getattr(settings, "EMAIL_VERIFICATION_ENABLED", False)
    if show_verify:
        builder.button(text="🎓 Подтвердить статус студента (+100⭐)", callback_data="auth:start_verification")

    vis_label = "🔒 Скрыть из поиска" if is_visible else "👁 Показать в поиске"
    builder.button(text=vis_label, callback_data="settings:toggle_visibility")
    builder.button(text="🔒 Настройки приватности", callback_data="settings:privacy")
    builder.button(text="🎯 Фильтры поиска", callback_data="settings:filters")
    builder.button(text="🏷 Изменить интересы", callback_data="settings:edit_interests")
    builder.button(text="📸 Фото: Знакомства / Карьера", callback_data="settings:choose_photo_mode")
    builder.button(text="👫 Пол и предпочтения", callback_data="settings:edit_gender")
    builder.button(text="🎁 Промокод", callback_data="settings:enter_promo")
    builder.button(text="✏️ Редактировать анкету", callback_data="settings:choose_edit_profile")

    builder.adjust(1)
    return builder.as_markup()


def privacy_settings_keyboard(privacy: Any = None) -> InlineKeyboardMarkup:
    """
    Клавиатура меню Приватности:
    - Онлайн: [Все / Только мэтчи / Никто]
    - Сообщения: [Все мэтчи / Верифицированные / Никто]
    - Приватность доп. фото (Блюр до мэтча)
    - Доступ работодателей (HR): [Разрешён / Запрещён]
    - Скрывать возраст: [Да / Нет]
    - Скрывать курс: [Да / Нет]
    - Скрывать email: [Да / Нет]
    - Назад в настройки
    """
    builder = InlineKeyboardBuilder()

    online_mode = getattr(privacy, "online_visibility", "all")
    if online_mode == "all":
        online_text = "👁 Онлайн: Все"
    elif online_mode == "matches":
        online_text = "👁 Онлайн: Только мэтчи"
    else:
        online_text = "👁 Онлайн: Никто (скрыт)"
    builder.button(text=online_text, callback_data="privacy:toggle_online")

    msg_mode = getattr(privacy, "message_permission", "matches")
    if msg_mode == "matches":
        msg_text = "💬 Сообщения: Все мэтчи"
    elif msg_mode == "verified_only":
        msg_text = "💬 Сообщения: Верифицированные 🎓"
    else:
        msg_text = "💬 Сообщения: Запрещены 🔒"
    builder.button(text=msg_text, callback_data="privacy:toggle_messages")

    builder.button(text="📸 Приватность фото (Блюр до мэтча)", callback_data="privacy:photos")

    hr_access = getattr(privacy, "allow_employer_access", True)
    hr_text = "💼 Доступ HR: Разрешён ✅" if hr_access else "💼 Доступ HR: Запрещён ❌"
    builder.button(text=hr_text, callback_data="privacy:toggle_employer")

    hide_age = getattr(privacy, "hide_age", False)
    age_text = "🎂 Скрывать возраст: Да 🔒" if hide_age else "🎂 Скрывать возраст: Нет 👁"
    builder.button(text=age_text, callback_data="privacy:toggle_age")

    hide_course = getattr(privacy, "hide_course", False)
    course_text = "🎓 Скрывать курс: Да 🔒" if hide_course else "🎓 Скрывать курс: Нет 👁"
    builder.button(text=course_text, callback_data="privacy:toggle_course")

    hide_email = getattr(privacy, "hide_email", False)
    email_text = "✉️ Скрывать email: Да 🔒" if hide_email else "✉️ Скрывать email: Нет 👁"
    builder.button(text=email_text, callback_data="privacy:toggle_email")

    builder.button(text="🔙 Назад в настройки", callback_data="settings:back_to_settings")
    builder.adjust(1)
    return builder.as_markup()


def photo_privacy_keyboard(photos: List[str], private_photos: List[str]) -> InlineKeyboardMarkup:
    """
    Клавиатура управления приватностью фотографий.
    Главное фото (индекс 0) всегда открыто.
    Для дополнительных фото (индексы 1+) переключатель: «Видно всем» / «🔒 Только мэтчам».
    """
    builder = InlineKeyboardBuilder()

    builder.button(text="⭐ Фото 1 (Главное): 👁 Всегда видно", callback_data="privacy:photo_main_info")

    for i in range(1, len(photos)):
        photo_id = photos[i]
        is_priv = photo_id in (private_photos or [])
        status = "🔒 Только мэтчам" if is_priv else "👁 Всем"
        builder.button(text=f"Фото {i + 1}: {status}", callback_data=f"privacy:toggle_photo:{i}")

    builder.button(text="🔙 Назад в приватность", callback_data="settings:privacy")
    builder.adjust(1)
    return builder.as_markup()


def choose_photo_mode_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора анкеты для смены фото (Знакомства / Карьера)."""
    builder = InlineKeyboardBuilder()
    builder.button(text="❤️ Фото для Знакомств (до 3 фото + видео)", callback_data="settings:edit_dating_media")
    builder.button(text="💼 Деловое фото для Карьеры", callback_data="settings:edit_career_photo")
    builder.button(text="🔒 Приватность доп. фото", callback_data="privacy:photos")
    builder.button(text="🔙 Назад в настройки", callback_data="settings:back_to_settings")
    builder.adjust(1)
    return builder.as_markup()


def career_photo_upload_keyboard(has_dating_photo: bool = False) -> InlineKeyboardMarkup:
    """Клавиатура при загрузке делового фото для Карьеры."""
    builder = InlineKeyboardBuilder()
    if has_dating_photo:
        builder.button(text="📸 Использовать фото из Знакомств", callback_data="career_photo:use_dating")
    builder.button(text="❌ Отмена", callback_data="profile:cancel")
    builder.adjust(1)
    return builder.as_markup()


def search_filters_keyboard(profile: Any = None) -> InlineKeyboardMarkup:
    """Клавиатура настройки фильтров выдачи анкет."""
    min_a = getattr(profile, "filter_min_age", None) or 17
    max_a = getattr(profile, "filter_max_age", None) or 30
    min_y = getattr(profile, "filter_min_year", None) or 1
    max_y = getattr(profile, "filter_max_year", None) or 6
    major = getattr(profile, "filter_major", None)
    major_label = major if major and major != "all" else "✨ Любой"

    builder = InlineKeyboardBuilder()
    builder.button(text=f"🎂 Возраст: {min_a}–{max_a} лет ✏️", callback_data="filter:edit_age")
    builder.button(text=f"🎓 Курс: {min_y}–{max_y} курс ✏️", callback_data="filter:edit_year")
    builder.button(text=f"🏛 Факультет: {major_label} ✏️", callback_data="filter:edit_major")
    builder.button(text="🔄 Сбросить все фильтры", callback_data="filter:reset")
    builder.button(text="🔙 Назад в настройки", callback_data="settings:back_to_settings")
    builder.adjust(1, 1, 1, 1, 1)
    return builder.as_markup()


def filter_age_keyboard() -> InlineKeyboardMarkup:
    """Выбор диапазона возраста для фильтра поиска."""
    builder = InlineKeyboardBuilder()
    builder.button(text="👶 17–20 лет (Младшие курсы)", callback_data="filter_set_age:17:20")
    builder.button(text="🧑‍🎓 18–24 лет (Бакалавриат)", callback_data="filter_set_age:18:24")
    builder.button(text="🎓 20–28 лет (Старшие и Магистры)", callback_data="filter_set_age:20:28")
    builder.button(text="✨ Любой возраст (16–35)", callback_data="filter_set_age:16:35")
    builder.button(text="✍️ Ввести свой диапазон", callback_data="filter_set_age:custom")
    builder.button(text="🔙 Назад к фильтрам", callback_data="settings:filters")
    builder.adjust(1)
    return builder.as_markup()


def filter_year_keyboard() -> InlineKeyboardMarkup:
    """Выбор курса для фильтра поиска."""
    builder = InlineKeyboardBuilder()
    builder.button(text="🌱 1–2 курс (Младшие)", callback_data="filter_set_year:1:2")
    builder.button(text="🌿 3–4 курс (Старшие)", callback_data="filter_set_year:3:4")
    builder.button(text="🌳 5–6 курс / Магистратура", callback_data="filter_set_year:5:6")
    builder.button(text="✨ Любой курс (1–6)", callback_data="filter_set_year:1:6")
    builder.button(text="🔙 Назад к фильтрам", callback_data="settings:filters")
    builder.adjust(1)
    return builder.as_markup()


def filter_major_keyboard() -> InlineKeyboardMarkup:
    """Выбор института/факультета для фильтра поиска."""
    builder = InlineKeyboardBuilder()
    builder.button(text="✨ Любой факультет / институт", callback_data="filter_set_major:all")
    for idx, inst in enumerate(RUDN_INSTITUTES):
        builder.button(text=f"🏛 {inst}", callback_data=f"filter_set_major:{idx}")
    builder.button(text="🔙 Назад к фильтрам", callback_data="settings:filters")
    builder.adjust(1)
    return builder.as_markup()


def edit_profile_choice_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора анкеты для редактирования (Знакомства / Карьера)."""
    builder = InlineKeyboardBuilder()
    builder.button(text="❤️ Знакомства", callback_data="settings:edit_profile")
    builder.button(text="🎯 Карьера", callback_data="settings:edit_career_profile")
    builder.button(text="🔙 Назад в настройки", callback_data="settings:back_to_settings")
    builder.adjust(2, 1)
    return builder.as_markup()


def media_upload_keyboard(uploaded_photos_count: int = 0, has_video: bool = False, can_keep_existing: bool = False) -> InlineKeyboardMarkup:
    """Клавиатура управления загрузкой медиа (до 3 фото и 1 видео)."""
    builder = InlineKeyboardBuilder()
    if uploaded_photos_count > 0:
        builder.button(text="✔️ Завершить загрузку", callback_data="media:done")
    elif can_keep_existing:
        builder.button(text="📸 Оставить текущие фото/видео", callback_data="media:keep_existing")
    builder.button(text="❌ Отмена", callback_data="profile:cancel")
    builder.adjust(1)
    return builder.as_markup()


def webapp_inline_keyboard() -> InlineKeyboardMarkup:
    """Инлайн-кнопка для гарантированного открытия WebApp на всех клиентах Telegram."""
    builder = InlineKeyboardBuilder()
    from bot.config import settings
    from aiogram.types import WebAppInfo
    builder.button(text="🚀 Открыть StudMatch App", web_app=WebAppInfo(url=settings.webapp_url))
    return builder.as_markup()


def feature_keyboard() -> InlineKeyboardMarkup:
    """Точки входа в существующие разделы, без выдачи ролей или подписок."""
    builder = InlineKeyboardBuilder()
    builder.button(text="🚀 Открыть StudMatch App", web_app=WebAppInfo(url=settings.webapp_url))
    builder.button(text="❤️ Знакомства", callback_data="mode:dating")
    builder.button(text="💼 Вакансии", callback_data="vswipe:next")
    builder.button(text="🎯 Карьера", callback_data="mode:career")
    builder.button(text="💡 Проекты", callback_data="mode:projects")
    builder.button(text="🏅 Достижения", callback_data="settings:achievements")
    builder.button(text="🎁 Награды", callback_data="quests:onboarding")
    builder.button(text="🏷 Интересы", callback_data="settings:edit_interests")
    builder.button(text="🔐 Приватность", callback_data="settings:privacy")
    builder.adjust(1, 2)
    return builder.as_markup()


def main_menu_keyboard(is_hr: bool = False) -> ReplyKeyboardMarkup:
    builder = ReplyKeyboardBuilder()
    from bot.config import settings
    from aiogram.types import WebAppInfo
    builder.button(text="🚀 Открыть StudMatch App", web_app=WebAppInfo(url=settings.webapp_url))
    builder.button(text="🔍 Смотреть анкеты")
    builder.button(text="💼 Вакансии")
    if is_hr:
        builder.button(text="👔 HR-подбор")
    builder.button(text="🏪 Магазин и Зачётка")
    builder.button(text="🏅 Зал славы")
    builder.button(text="🫂 Мои мэтчи")
    builder.button(text="🐾 Мой профиль")
    builder.button(text="⚙️ Настройки")
    builder.button(text="🪢 Пригласить друга (+50 🎓)")
    builder.button(text="🧭 Все разделы")
    if is_hr:
        builder.adjust(1, 2, 1, 2, 2, 2)
    else:
        builder.adjust(1, 2, 2, 2, 2)
    return builder.as_markup(resize_keyboard=True, input_field_placeholder="Выбери раздел...")




def cancel_reply_keyboard() -> ReplyKeyboardMarkup:
    """Клавиатура с кнопкой '❌ Отмена' во время заполнения/редактирования анкеты."""
    builder = ReplyKeyboardBuilder()
    builder.button(text="❌ Отмена")
    return builder.as_markup(resize_keyboard=True, input_field_placeholder="Введи ответ или нажми Отмена...")


def remove_keyboard() -> ReplyKeyboardRemove:
    return ReplyKeyboardRemove()


def project_swipe_card_keyboard(project_id) -> InlineKeyboardMarkup:
    """Клавиатура свайпа проекта в боте."""
    p_id_str = project_id.hex if hasattr(project_id, "hex") else str(project_id).replace("-", "")
    builder = InlineKeyboardBuilder()
    builder.button(text="🚀 Хочу в команду!", callback_data=f"pswipe:like:{p_id_str}")
    builder.button(text="⏭ Скип", callback_data=f"pswipe:skip:{p_id_str}")
    builder.button(text="⭐ Супер-отклик", callback_data=f"pswipe:superlike:{p_id_str}")
    builder.button(text="📄 Подробнее", callback_data=f"pswipe:details:{p_id_str}")
    builder.adjust(2, 2)
    return builder.as_markup()


def project_stage_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора стадии проекта при создании."""
    builder = InlineKeyboardBuilder()
    builder.button(text="💡 Идея", callback_data="pstage:idea")
    builder.button(text="🛠 MVP / Прототип", callback_data="pstage:mvp")
    builder.button(text="🚀 Запущен", callback_data="pstage:launched")
    builder.button(text="🏆 Хакатон", callback_data="pstage:hackathon")
    builder.button(text="❌ Отмена", callback_data="projects:cancel")
    builder.adjust(2, 2, 1)
    return builder.as_markup()


def project_conditions_keyboard() -> InlineKeyboardMarkup:
    """Клавиатура выбора условий участия в проекте."""
    builder = InlineKeyboardBuilder()
    builder.button(text="🌱 За опыт / pet-проект", callback_data="pcond:exp")
    builder.button(text="📈 За долю (Equity)", callback_data="pcond:equity")
    builder.button(text="🏆 Грант / Хакатон", callback_data="pcond:grant")
    builder.button(text="💰 Оплачиваемый проект", callback_data="pcond:paid")
    builder.button(text="❌ Отмена", callback_data="projects:cancel")
    builder.adjust(2, 2, 1)
    return builder.as_markup()


def founder_candidate_keyboard(project_id, candidate_user_id: int) -> InlineKeyboardMarkup:
    """Клавиатура решения фаундера по кандидату."""
    p_id_str = project_id.hex if hasattr(project_id, "hex") else str(project_id).replace("-", "")
    builder = InlineKeyboardBuilder()
    builder.button(text="🤝 В команду! (Принять)", callback_data=f"fcand:accept:{p_id_str}:{candidate_user_id}")
    builder.button(text="⏭ Пропустить", callback_data=f"fcand:skip:{p_id_str}:{candidate_user_id}")
    builder.adjust(1, 1)
    return builder.as_markup()


def _vacancy_uuid_parts(vacancy_id: Any) -> tuple[str, str]:
    """Возвращает (32-символьный hex без дефисов, каноничный str UUID)."""
    if isinstance(vacancy_id, uuid.UUID):
        return vacancy_id.hex, str(vacancy_id)
    raw = str(vacancy_id).strip()
    try:
        parsed = uuid.UUID(raw)
        return parsed.hex, str(parsed)
    except Exception:
        return raw.replace("-", "")[:32], raw


def hr_invite_linked_keyboard(token_or_emp: Optional[Any] = None) -> InlineKeyboardMarkup:
    """Клавиатура после успешной привязки HR-рекрутера по инвайт-ссылке."""
    if isinstance(token_or_emp, str) and token_or_emp.strip():
        startapp = f"hr_invite_{token_or_emp.strip()}"
    else:
        startapp = "hr_vac_"
    builder = InlineKeyboardBuilder()
    builder.button(
        text="🚀 Открыть HR-кабинет в Mini App",
        web_app=WebAppInfo(url=f"{settings.webapp_url}?startapp={startapp}"),
    )
    builder.button(text="👔 Свайпать кандидатов в боте", callback_data="hrvac:list")
    builder.adjust(1)
    return builder.as_markup()


def vacancy_swipe_keyboard(vacancy_id: Any) -> InlineKeyboardMarkup:
    """Inline-клавиатура карточки вакансии для соискателя."""
    v_hex, v_str = _vacancy_uuid_parts(vacancy_id)
    builder = InlineKeyboardBuilder()
    builder.button(text="❤️ Откликнуться", callback_data=f"vswipe:like:{v_hex}")
    builder.button(text="👎 Пропуск", callback_data=f"vswipe:skip:{v_hex}")
    builder.button(text="💌 С сообщением", callback_data=f"vswipe:letter:{v_hex}")
    builder.button(text="🔍 Фильтры", callback_data="vfilter:menu")
    builder.button(text="🚨 Пожаловаться", callback_data=f"vreport:{v_hex}")
    builder.button(
        text="📱 В Mini App",
        web_app=WebAppInfo(url=f"{settings.webapp_url}?startapp=vacancy_{v_str}"),
    )
    builder.adjust(2, 2, 2)
    return builder.as_markup()


def vacancy_filters_keyboard(filters: Optional[Dict[str, Any]] = None) -> InlineKeyboardMarkup:
    """Inline-клавиатура настройки фильтров вакансий для соискателя."""
    flt = filters or {}
    cur_dir = flt.get("direction")
    cur_wf = flt.get("work_format")
    cur_emp = flt.get("employment_type")
    only_paid = bool(flt.get("only_paid"))
    cur_q = (flt.get("q") or "").strip()

    builder = InlineKeyboardBuilder()
    directions = [
        ("it", "💻 IT"),
        ("data", "📊 Data / Аналитика"),
        ("design", "🎨 Дизайн"),
        ("marketing", "📈 Маркетинг"),
        ("management", "🚀 Менеджмент"),
        ("finance", "🏛 Финансы"),
        ("law", "⚖️ Право"),
        ("other", "✨ Другое"),
    ]
    for code, label in directions:
        prefix = "✅ " if cur_dir == code else ""
        builder.button(text=f"{prefix}{label}", callback_data=f"vfilter:dir:{code}")

    formats = [
        ("remote", "🌐 Удалённо"),
        ("office", "🏢 Офис"),
        ("hybrid", "⚖️ Гибрид"),
    ]
    for code, label in formats:
        prefix = "✅ " if cur_wf == code else ""
        builder.button(text=f"{prefix}{label}", callback_data=f"vfilter:wf:{code}")

    emp_types = [
        ("internship", "🎓 Стажировка"),
        ("part_time", "⏱ Part-time"),
        ("full_time", "💼 Full-time"),
        ("project", "🚀 Проект"),
    ]
    for code, label in emp_types:
        prefix = "✅ " if cur_emp == code else ""
        builder.button(text=f"{prefix}{label}", callback_data=f"vfilter:emp:{code}")

    paid_label = "✅ 💰 Только оплачиваемые" if only_paid else "💰 Только оплачиваемые"
    builder.button(text=paid_label, callback_data="vfilter:paid")
    q_label = f"🔎 Поиск: {cur_q[:16]}" if cur_q else "🔎 Поиск по слову"
    builder.button(text=q_label, callback_data="vfilter:query")
    builder.button(text="🔄 Сбросить", callback_data="vfilter:reset")
    builder.button(text="✔️ Применить", callback_data="vfilter:apply")
    builder.adjust(2, 2, 2, 2, 3, 2, 2, 1, 1, 2)
    return builder.as_markup()


def vacancy_report_keyboard(vacancy_id: Any) -> InlineKeyboardMarkup:
    """Клавиатура выбора причины жалобы на вакансию."""
    v_hex, _ = _vacancy_uuid_parts(vacancy_id)
    builder = InlineKeyboardBuilder()
    reasons = [
        ("scam", "⚠️ Мошенничество / фишинг"),
        ("spam", "📢 Спам / реклама"),
        ("offensive", "🚫 Оскорбления / 18+"),
        ("irrelevant", "📉 Недостоверные условия"),
    ]
    for code, label in reasons:
        builder.button(text=label, callback_data=f"vreport:reason:{code}:{v_hex}")
    builder.button(text="◀️ Отмена", callback_data="vswipe:next")
    builder.adjust(1)
    return builder.as_markup()


def hr_vacancies_list_keyboard(vacancies: List[Dict[str, Any]]) -> InlineKeyboardMarkup:
    """Список активных вакансий HR-рекрутера для выбора колоды кандидатов."""
    builder = InlineKeyboardBuilder()
    for vac in vacancies:
        v_hex, _ = _vacancy_uuid_parts(vac["id"])
        title = str(vac.get("title") or "Вакансия")
        company = str(vac.get("company_name") or "").strip()
        resp = int(vac.get("responses_count") or 0)
        label = f"{company}: {title}" if company else title
        if resp > 0:
            label = f"{label[:34]} ({resp} откл.)"
        else:
            label = label[:46]
        builder.button(text=f"📋 {label}", callback_data=f"hrvac:{v_hex}")

    builder.button(
        text="📱 Открыть HR-кабинет в Mini App",
        web_app=WebAppInfo(url=f"{settings.webapp_url}?startapp=hr_vac_"),
    )
    builder.adjust(1)
    return builder.as_markup()


hr_vacancies_select_keyboard = hr_vacancies_list_keyboard


def hr_candidate_swipe_keyboard(
    vacancy_id: Any,
    candidate_user_id: int,
    has_resume: bool = False,
) -> InlineKeyboardMarkup:
    """
    Inline-клавиатура карточки кандидата для HR.
    Все кнопки с callback_data строго начинаются с 'hrswipe:' или 'hrvac:' и <= 64 байт.
    """
    v_hex, v_str = _vacancy_uuid_parts(vacancy_id)
    builder = InlineKeyboardBuilder()
    builder.button(text="❤️ Пригласить", callback_data=f"hrswipe:like:{v_hex}:{candidate_user_id}")
    builder.button(text="👎 Пропуск", callback_data=f"hrswipe:skip:{v_hex}:{candidate_user_id}")
    builder.button(text="💌 С приглашением", callback_data=f"hrswipe:letter:{v_hex}:{candidate_user_id}")
    if has_resume:
        builder.button(text="📄 Резюме PDF", callback_data=f"hrswipe:resume:{v_hex}:{candidate_user_id}")
    builder.button(text="🔍 Фильтры", callback_data=f"hrvac:flt:{v_hex}")
    builder.button(text="🔄 Сменить вакансию", callback_data="hrvac:list")
    builder.button(
        text="📱 В Mini App",
        web_app=WebAppInfo(url=f"{settings.webapp_url}?startapp=hr_vac_{v_str}"),
    )
    if has_resume:
        builder.adjust(2, 2, 2, 1)
    else:
        builder.adjust(2, 2, 2)
    return builder.as_markup()


def hr_candidate_filters_keyboard(
    vacancy_id: Any, filters: Optional[Dict[str, Any]] = None
) -> InlineKeyboardMarkup:
    """Inline-клавиатура фильтров кандидатов для HR (все callback_data на 'hrvac:')."""
    v_hex, _ = _vacancy_uuid_parts(vacancy_id)
    flt = filters or {}
    only_verified = bool(flt.get("only_verified"))
    cur_wf = flt.get("work_format")
    skills_q = (flt.get("skills_q") or "").strip()

    builder = InlineKeyboardBuilder()
    ver_label = "✅ 🎓 Только верифицированные" if only_verified else "🎓 Только верифицированные"
    builder.button(text=ver_label, callback_data=f"hrvac:fver:{v_hex}")
    for code, label in [("remote", "🌐 Удалённо"), ("office", "🏢 Офис"), ("hybrid", "⚖️ Гибрид")]:
        prefix = "✅ " if cur_wf == code else ""
        builder.button(text=f"{prefix}{label}", callback_data=f"hrvac:fwf:{code}:{v_hex}")
    sk_label = f"🛠 Навыки: {skills_q[:16]}" if skills_q else "🛠 Фильтр по навыкам"
    builder.button(text=sk_label, callback_data=f"hrvac:fskills:{v_hex}")
    builder.button(text="🔄 Сбросить фильтры", callback_data=f"hrvac:freset:{v_hex}")
    builder.button(text="✔️ К кандидатам", callback_data=f"hrvac:{v_hex}")
    builder.adjust(1, 3, 1, 2)
    return builder.as_markup()


def vacancy_match_keyboard(
    match_id: Any, is_hr: bool = False, next_vac_hex: Optional[str] = None
) -> InlineKeyboardMarkup:
    """Клавиатура при взаимном мэтче по вакансии."""
    builder = InlineKeyboardBuilder()
    builder.button(
        text="💬 Открыть чат в Mini App",
        web_app=WebAppInfo(url=f"{settings.webapp_url}?startapp=vchat_{match_id}"),
    )
    if is_hr:
        next_cb = f"hrvac:{next_vac_hex}" if next_vac_hex else "hrvac:list"
    else:
        next_cb = "vswipe:next"
    builder.button(text="➡️ Смотреть дальше", callback_data=next_cb)
    builder.adjust(1)
    return builder.as_markup()



