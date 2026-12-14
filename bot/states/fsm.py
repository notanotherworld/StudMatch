"""FSM состояния для всех шагов бота."""
from aiogram.fsm.state import State, StatesGroup


class ConsentState(StatesGroup):
    waiting_consent = State()


class AuthState(StatesGroup):
    waiting_email = State()
    waiting_code = State()


class ProfileState(StatesGroup):
    waiting_name = State()        # Вопрос 1: Имя
    waiting_signup_preferences = State()  # Быстрый старт: видимость и знакомства
    waiting_age = State()         # Вопрос 2: Возраст
    waiting_year = State()        # Вопрос 3: Курс
    waiting_university = State()  # Вопрос 4: Вуз
    waiting_major = State()       # Вопрос 5: Факультет
    waiting_interests = State()   # Вопрос 6: Интересы
    waiting_custom_interest = State() # Кастомный интерес
    waiting_goal = State()        # Вопрос 7: О себе / цель
    waiting_gender = State()         # Пол
    waiting_target_gender = State()  # Предпочтение по полу
    waiting_photo = State()          # Фото


class CareerProfileState(StatesGroup):
    waiting_career_skills = State()
    waiting_career_custom_skills = State()
    waiting_career_goal = State()
    waiting_career_portfolio = State()
    waiting_career_work_format = State()
    waiting_career_photo = State()


class ModeState(StatesGroup):
    choosing_mode = State()


class AchievementState(StatesGroup):
    choosing_type = State()
    waiting_title = State()
    waiting_document = State()


class AdminMessageState(StatesGroup):
    """Для отправки сообщения пользователю из Telegram (модератор)."""
    waiting_user_id = State()
    waiting_text = State()


class ReportState(StatesGroup):
    """Жалоба на пользователя."""
    choosing_reason = State()


class LetterState(StatesGroup):
    """Отправка сообщения/письма вместе со свайпом (как в Дайвинчике)."""
    waiting_text = State()


class FilterState(StatesGroup):
    """Настройка фильтров поиска."""
    waiting_custom_age_range = State()
    waiting_custom_major = State()
    waiting_university = State()
    waiting_years = State()


class PromoState(StatesGroup):
    """Ввод промокода."""
    waiting_promo_code = State()


class ProjectProfileState(StatesGroup):
    """Настройка проектного профиля студента."""
    waiting_project_role = State()
    waiting_project_skills = State()
    waiting_project_bio = State()


class ProjectCreateState(StatesGroup):
    """Пошаговое создание проекта/стартапа в боте."""
    waiting_title = State()
    waiting_pitch = State()
    waiting_description = State()
    waiting_stage = State()
    waiting_roles = State()
    waiting_conditions = State()
    waiting_demo_url = State()
    waiting_deck = State()


class VacancySwipeState(StatesGroup):
    """FSM состояния при свайпе вакансий соискателем."""
    waiting_cover_letter = State()


class VacancyFilterState(StatesGroup):
    """FSM состояния для текстового поиска в фильтрах вакансий."""
    waiting_query = State()


class HRSwipeState(StatesGroup):
    """FSM состояния для HR-подбора (приглашение с сообщением и фильтр по навыкам)."""
    waiting_invite_note = State()
    waiting_skills_filter = State()



