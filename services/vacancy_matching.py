"""
Единый доменный слой системы двустороннего мэтчинга «Вакансии (HR) ↔ Соискатели».
Используется REST/WS API (/api/*), веб-кабинетом HR (/employer/*),
Telegram Mini App (/app), Telegram-ботом (bot/) и админ-панелью (/admin/*).
"""
import asyncio
import contextlib
import html
import logging
import time
import uuid
import weakref
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import bcrypt
from sqlalchemy import and_, func, inspect as sa_inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.utils import dynamic_settings
from database import visibility
from database.crud import (
    _to_utc_aware,
    get_or_create_profile,
    get_user,
    record_user_daily_activity,
    track_daily_quest_event,
)
from database.models import (
    Employer,
    EmployerProfileAccess,
    EmployerRecruiter,
    InterestTag,
    Profile,
    User,
    UserPrivacy,
    Vacancy,
    VacancyChatMessage,
    VacancyMatch,
    VacancyReport,
    VacancySwipe,
)
from database.vacancy_crud import (
    approve_vacancy_match_telegram,
    as_str_list,
    candidate_skill_ids,
    candidate_skill_names,
    consume_invite_token_atomic,
    count_employer_active_slots,
    count_hr_daily_likes,
    count_student_daily_likes,
    create_vacancy_chat_message,
    create_vacancy_match_atomic,
    create_vacancy_profile_access_atomic,
    create_vacancy_report_atomic,
    create_vacancy_row,
    deactivate_recruiter_link,
    dedupe_skills as _dedupe_skills,
    delete_vacancy_row,
    get_active_recruiters_for_employer,
    get_active_recruiters_for_user,
    get_employer_access_by_match,
    get_employer_by_id,
    get_employer_by_login,
    get_invite_token,
    get_last_vacancy_chat_message,
    get_recruiter_by_id,
    get_recruiter_link,
    get_unread_vacancy_messages_count,
    get_vacancy_by_id,
    get_vacancy_chat_messages,
    get_vacancy_match_by_id,
    get_vacancy_stats_map,
    get_vacancy_swipe,
    insert_vacancy_swipe_atomic,
    list_active_vacancies_for_student_feed,
    list_candidates_for_vacancy_feed,
    list_employer_vacancies,
    list_vacancy_matches,
    mark_vacancy_messages_read,
    next_msk_reset_utc,
    unmatch_vacancy_match,
    update_vacancy_row,
    upsert_recruiter_link,
    vacancy_has_matches_or_access,
)
from database.crud import _today_start_msk_utc

logger = logging.getLogger(__name__)

MAX_INT32 = 2_147_483_647

_domain_locks_by_loop: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, Dict[str, asyncio.Lock]]" = (
    weakref.WeakKeyDictionary()
)


def _get_domain_lock(key: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    loop_locks = _domain_locks_by_loop.get(loop)
    if loop_locks is None:
        loop_locks = {}
        _domain_locks_by_loop[loop] = loop_locks
    lock = loop_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        loop_locks[key] = lock
    return lock


async def _lock_pg_row(db: AsyncSession, model: Any, row_id: Any) -> None:
    """На PostgreSQL берёт SELECT ... FOR UPDATE на строку квотодержателя."""
    try:
        bind = db.get_bind()
        dialect_name = getattr(getattr(bind, "dialect", None), "name", "")
        if dialect_name == "postgresql":
            await db.execute(select(model.id).where(model.id == row_id).with_for_update())
    except Exception:
        pass

DEFAULT_FALLBACK_AVATAR = "/static/webapp/assets/default_avatar.jpg"

VALID_DIRECTIONS = {
    "it", "design", "marketing", "management", "data", "finance", "law", "other"
}
VALID_EMPLOYMENT_TYPES = {"internship", "part_time", "full_time", "project"}
VALID_WORK_FORMATS = {"remote", "office", "hybrid"}

WORK_FORMAT_ALIASES: Dict[str, set] = {
    "remote": {"remote", "удалённо", "удаленно", "удаленка"},
    "office": {"office", "офис"},
    "hybrid": {"hybrid", "гибрид"},
}

STAGE_LABELS_RU: Dict[str, str] = {
    "new": "Новый отклик",
    "screening": "Скрининг",
    "interview": "Собеседование",
    "offer": "Оффер",
    "hired": "Нанят",
    "rejected": "Отказ",
    "archived": "В архиве",
}

VALID_KANBAN_STAGES = ("new", "screening", "interview", "offer", "hired", "rejected")

_CHAT_NOTIFY_THROTTLE_SEC = 120.0
_vacancy_chat_notify_timestamps: Dict[str, float] = {}


# ─────────────────────────────────────────────────────────────
# Доменные исключения
# ─────────────────────────────────────────────────────────────
class VacancyDomainError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: str = "DOMAIN_ERROR",
        status_code: int = 400,
        extra: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.extra = extra or {}

    def to_dict(self) -> Dict[str, Any]:
        return {"detail": self.message, "code": self.code, **self.extra}


class QuotaExceededError(VacancyDomainError):
    def __init__(
        self,
        message: str = "Лимит исчерпан",
        *,
        quota_type: str = "daily_likes",
        limit: int = 0,
        used: int = 0,
        reset_at: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ):
        payload: Dict[str, Any] = {
            "quota_type": quota_type,
            "limit": limit,
            "used": used,
            "remaining": 0,
            "reset_at": reset_at,
        }
        if extra:
            payload.update(extra)
        super().__init__(
            message,
            code="QUOTA_EXCEEDED",
            status_code=429,
            extra=payload,
        )
        self.quota_type = quota_type
        self.limit = limit
        self.used = used
        self.reset_at = reset_at


class AlreadySwipedError(VacancyDomainError):
    def __init__(self, message: str = "Карточка уже оценена"):
        super().__init__(message, code="ALREADY_SWIPED", status_code=409)


class NotFoundError(VacancyDomainError):
    def __init__(self, message: str = "Объект не найден"):
        super().__init__(message, code="NOT_FOUND", status_code=404)


class ForbiddenError(VacancyDomainError):
    def __init__(self, message: str = "Доступ запрещён"):
        super().__init__(message, code="FORBIDDEN", status_code=403)


class HRContextAmbiguousError(VacancyDomainError):
    def __init__(
        self,
        message: str = "Выберите компанию для работы в HR-режиме",
        *,
        extra: Optional[Dict[str, Any]] = None,
    ):
        super().__init__(message, code="HR_CONTEXT_AMBIGUOUS", status_code=400, extra=extra)


class InvalidCredentialsError(VacancyDomainError):
    def __init__(self, message: str = "Неверный логин или пароль"):
        super().__init__(message, code="INVALID_CREDENTIALS", status_code=401)


class InviteInvalidError(VacancyDomainError):
    def __init__(self, message: str = "Инвайт-код недействителен или истёк"):
        super().__init__(message, code="INVITE_INVALID", status_code=400)


class ValidationError(VacancyDomainError):
    def __init__(self, message: str = "Некорректные данные"):
        super().__init__(message, code="VALIDATION_ERROR", status_code=400)


class ConflictError(VacancyDomainError):
    def __init__(self, message: str = "Конфликт состояния", *, code: str = "CONFLICT"):
        super().__init__(message, code=code, status_code=409)


# ─────────────────────────────────────────────────────────────
# Вспомогательные функции
# ─────────────────────────────────────────────────────────────
def _resolve_photo_url(photo_id: Optional[str]) -> Optional[str]:
    if not photo_id or not str(photo_id).strip():
        return None
    p_str = str(photo_id).strip()
    if p_str.lower() in ("none", "null", "undefined", "false", ""):
        return None
    if p_str.startswith("http://") or p_str.startswith("https://"):
        return p_str
    if p_str.startswith("/static/") or p_str.startswith("/uploads/"):
        return p_str
    if p_str.startswith("static/") or p_str.startswith("uploads/"):
        return f"/{p_str}"
    return f"/api/webapp/photo/{p_str}"


def _verify_password_hash(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("utf-8"))
    except Exception:
        return False


async def _safe_int_setting(key: str, default_val: int) -> int:
    try:
        raw = await dynamic_settings.get_system_setting(key, default=str(default_val))
        return max(0, int(str(raw).strip()))
    except Exception:
        return default_val


def _normalize_work_format_token(val: Optional[str]) -> Optional[str]:
    if not val:
        return None
    low = str(val).strip().lower()
    for canon, aliases in WORK_FORMAT_ALIASES.items():
        if low in aliases:
            return canon
    return low


async def _send_tg_safe(
    user_id: int,
    text: str,
    *,
    db: Optional[AsyncSession] = None,
    startapp: Optional[str] = None,
    btn_text: Optional[str] = None,
) -> None:
    try:
        from bot.utils.multi_bot import send_message_to_user

        reply_markup = None
        if startapp and btn_text:
            try:
                from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, WebAppInfo

                url = f"{settings.webapp_url}?startapp={startapp}"
                reply_markup = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text=btn_text, web_app=WebAppInfo(url=url))]
                    ]
                )
            except Exception:
                reply_markup = None

        await send_message_to_user(
            user_id,
            text,
            db=db,
            parse_mode="HTML",
            reply_markup=reply_markup,
        )
    except Exception as exc:
        logger.debug(f"Telegram notification skipped for user {user_id}: {exc}")


# ─────────────────────────────────────────────────────────────
# Контекст HR и привязка рекрутеров
# ─────────────────────────────────────────────────────────────
@dataclass
class HRContext:
    employer: Employer
    recruiter: Optional[EmployerRecruiter]
    display_name: str
    tg_user_id: Optional[int]


async def get_hr_profiles_for_user(
    db: AsyncSession, tg_user_id: int
) -> List[Dict[str, Any]]:
    links = await get_active_recruiters_for_user(db, tg_user_id)
    return [
        {
            "employer_id": r.employer_id,
            "company_name": r.employer.company_name if r.employer else "",
            "logo_url": r.employer.logo_url if r.employer else None,
            "recruiter_id": str(r.id),
            "display_name": r.display_name,
            "role": r.role,
        }
        for r in links
    ]


async def resolve_hr_context(
    db: AsyncSession,
    *,
    employer_id: Optional[int] = None,
    user_id: Optional[int] = None,
    requested_employer_id: Optional[int] = None,
) -> HRContext:
    if employer_id is not None:
        employer = await get_employer_by_id(db, int(employer_id))
        if not employer or not employer.is_active:
            raise ForbiddenError("Аккаунт работодателя неактивен или не найден")
        return HRContext(
            employer=employer,
            recruiter=None,
            display_name=employer.contact_name or employer.company_name,
            tg_user_id=None,
        )

    if user_id is not None:
        links = await get_active_recruiters_for_user(db, int(user_id))
        if not links:
            raise ForbiddenError("Telegram-аккаунт не привязан к HR-кабинету компании")

        chosen: Optional[EmployerRecruiter] = None
        if requested_employer_id is not None:
            for link in links:
                if link.employer_id == int(requested_employer_id):
                    chosen = link
                    break
            if not chosen:
                raise ForbiddenError("Нет доступа к указанной компании")
        elif len(links) == 1:
            chosen = links[0]
        else:
            raise HRContextAmbiguousError(
                "Укажите компанию (X-Employer-Id или employer_id)",
                extra={
                    "employers": [
                        {
                            "employer_id": lnk.employer_id,
                            "company_name": lnk.employer.company_name if lnk.employer else "",
                        }
                        for lnk in links
                    ]
                },
            )

        return HRContext(
            employer=chosen.employer,
            recruiter=chosen,
            display_name=chosen.display_name,
            tg_user_id=int(user_id),
        )

    raise ForbiddenError("Требуется авторизация работодателя или привязанного рекрутера")


async def link_recruiter_by_invite(
    db: AsyncSession,
    tg_user_id: int,
    token: str,
    display_name: Optional[str] = None,
) -> Tuple[EmployerRecruiter, Employer, bool]:
    invite = await get_invite_token(db, token)
    if not invite:
        raise InviteInvalidError("Инвайт-токен не найден или уже отозван")
    if not invite.employer or not invite.employer.is_active:
        raise InviteInvalidError("Компания по этому инвайту неактивна")

    now_utc = datetime.now(timezone.utc)
    expires_at = _to_utc_aware(invite.expires_at)
    if expires_at is None or expires_at <= now_utc:
        raise InviteInvalidError("Срок действия инвайт-ссылки истёк")

    existing = await get_recruiter_link(db, invite.employer_id, tg_user_id)
    if existing and existing.is_active and (invite.is_active or invite.uses_count >= invite.max_uses):
        return existing, invite.employer, False

    if not invite.is_active:
        raise InviteInvalidError("Инвайт-токен не найден или уже отозван")
    if invite.uses_count >= invite.max_uses:
        raise InviteInvalidError("Лимит использований инвайт-ссылки исчерпан")

    consumed = await consume_invite_token_atomic(db, invite.id)
    if not consumed:
        raise InviteInvalidError("Лимит использований инвайт-ссылки исчерпан")

    user = await get_user(db, tg_user_id)
    resolved_name = (
        (display_name or "").strip()
        or (user.profile.name if (user and user.profile and user.profile.name) else "")
        or (f"@{user.tg_username}" if (user and user.tg_username) else "")
        or f"HR #{tg_user_id}"
    )
    recruiter = await upsert_recruiter_link(
        db,
        employer_id=invite.employer_id,
        tg_user_id=tg_user_id,
        display_name=resolved_name,
        linked_via="invite",
    )
    await db.commit()
    await db.refresh(recruiter)
    return recruiter, invite.employer, True


async def link_recruiter_by_credentials(
    db: AsyncSession,
    tg_user_id: int,
    login: str,
    password: str,
    display_name: Optional[str] = None,
) -> Tuple[EmployerRecruiter, Employer]:
    employer = await get_employer_by_login(db, login)
    if (
        not employer
        or not employer.is_active
        or not _verify_password_hash(password or "", employer.password_hash)
    ):
        raise InvalidCredentialsError("Неверный логин или пароль кабинета HR")

    user = await get_user(db, tg_user_id)
    resolved_name = (
        (display_name or "").strip()
        or (user.profile.name if (user and user.profile and user.profile.name) else "")
        or employer.contact_name
        or f"HR #{tg_user_id}"
    )
    recruiter = await upsert_recruiter_link(
        db,
        employer_id=employer.id,
        tg_user_id=tg_user_id,
        display_name=resolved_name,
        linked_via="password",
    )
    await db.commit()
    await db.refresh(recruiter)
    return recruiter, employer


async def unlink_recruiter(
    db: AsyncSession, tg_user_id: int, employer_id: int
) -> bool:
    return await deactivate_recruiter_link(db, employer_id, tg_user_id)


# ─────────────────────────────────────────────────────────────
# Квоты и тарифы
# ─────────────────────────────────────────────────────────────
def _msk_today_str(now_utc: Optional[datetime] = None) -> str:
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return (now + timedelta(hours=3)).strftime("%Y-%m-%d")


def _active_bonus_likes(employer: Employer) -> int:
    bonus = int(getattr(employer, "bonus_likes_today", 0) or 0)
    bdate = getattr(employer, "bonus_likes_date", None)
    if bonus <= 0 or not bdate:
        return 0
    if str(bdate).strip() != _msk_today_str():
        return 0
    return bonus


async def get_effective_employer_quotas(employer: Employer) -> Dict[str, Any]:
    default_vacancies = await _safe_int_setting("default_hr_max_active_vacancies", 3)
    default_likes = await _safe_int_setting("default_hr_daily_likes_limit", 30)

    tariff_until = _to_utc_aware(employer.tariff_until)
    now_utc = datetime.now(timezone.utc)
    is_expired = bool(tariff_until is not None and tariff_until < now_utc)

    if is_expired:
        max_vac = default_vacancies
        daily_likes = default_likes
        effective_tariff = "free"
    else:
        max_vac = (
            int(employer.max_active_vacancies)
            if employer.max_active_vacancies is not None
            else default_vacancies
        )
        daily_likes = (
            int(employer.daily_likes_limit)
            if employer.daily_likes_limit is not None
            else default_likes
        )
        effective_tariff = employer.tariff_name or "free"

    bonus_today = _active_bonus_likes(employer)

    return {
        "max_active_vacancies": max(0, max_vac),
        "daily_likes_limit": max(0, daily_likes),
        "bonus_likes_today": bonus_today,
        "effective_daily_likes_limit": max(0, daily_likes) + bonus_today,
        "tariff_name": effective_tariff,
        "raw_tariff_name": employer.tariff_name or "free",
        "tariff_until": tariff_until.isoformat() if tariff_until else None,
        "is_tariff_expired": is_expired,
    }


async def _ensure_user_loaded(db: AsyncSession, user: User) -> User:
    state = sa_inspect(user)
    if state.transient:
        return user
    unloaded = state.unloaded
    if any(
        attr in unloaded
        for attr in ("id", "premium_until", "email_verified", "last_active_at", "profile", "privacy", "university")
    ):
        uid = state.identity[0] if state.identity else user.id
        reloaded = await get_user(db, uid)
        if reloaded is not None:
            return reloaded
    return user


async def _ensure_employer_loaded(db: AsyncSession, employer: Employer) -> Employer:
    state = sa_inspect(employer)
    if state.transient:
        return employer
    unloaded = state.unloaded
    if any(
        attr in unloaded
        for attr in (
            "id",
            "tariff_until",
            "max_active_vacancies",
            "daily_likes_limit",
            "tariff_name",
            "bonus_likes_today",
            "bonus_likes_date",
        )
    ):
        eid = state.identity[0] if state.identity else employer.id
        reloaded = await get_employer_by_id(db, eid)
        if reloaded is not None:
            return reloaded
    return employer


async def get_employer_vacancy_quota_status(
    db: AsyncSession, employer: Employer
) -> Dict[str, Any]:
    employer = await _ensure_employer_loaded(db, employer)
    eff = await get_effective_employer_quotas(employer)
    used = await count_employer_active_slots(db, employer.id)
    limit = eff["max_active_vacancies"]
    return {
        "used": used,
        "limit": limit,
        "remaining": max(0, limit - used),
        "tariff_name": eff["tariff_name"],
        "tariff_until": eff["tariff_until"],
        "is_tariff_expired": eff["is_tariff_expired"],
    }


async def get_hr_daily_likes_status(
    db: AsyncSession, employer: Employer
) -> Dict[str, Any]:
    employer = await _ensure_employer_loaded(db, employer)
    eff = await get_effective_employer_quotas(employer)
    used = await count_hr_daily_likes(db, employer.id, _today_start_msk_utc())
    base_limit = eff["daily_likes_limit"]
    bonus_today = eff["bonus_likes_today"]
    limit = base_limit + bonus_today
    return {
        "used": used,
        "limit": limit,
        "base_limit": base_limit,
        "bonus_likes_today": bonus_today,
        "remaining": max(0, limit - used),
        "unlimited": False,
        "reset_at": next_msk_reset_utc().isoformat(),
    }


async def get_student_daily_likes_status(
    db: AsyncSession, student: User
) -> Dict[str, Any]:
    student = await _ensure_user_loaded(db, student)
    reset_iso = next_msk_reset_utc().isoformat()
    if student.is_premium:
        return {
            "used": 0,
            "limit": None,
            "remaining": None,
            "unlimited": True,
            "reset_at": reset_iso,
        }
    limit = await _safe_int_setting("student_daily_vacancy_likes_limit", 10)
    used = await count_student_daily_likes(db, student.id, _today_start_msk_utc())
    return {
        "used": used,
        "limit": limit,
        "remaining": max(0, limit - used),
        "unlimited": False,
        "reset_at": reset_iso,
    }


# ─────────────────────────────────────────────────────────────
# Управление вакансиями
# ─────────────────────────────────────────────────────────────
async def is_premoderation_enabled() -> bool:
    raw = await dynamic_settings.get_system_setting("vacancies_premoderation", default="false")
    return str(raw).strip().lower() in ("true", "1", "yes", "on")


def _validate_vacancy_payload(
    data: Dict[str, Any],
    *,
    partial: bool = False,
    existing: Optional[Vacancy] = None,
) -> Dict[str, Any]:
    cleaned: Dict[str, Any] = {}

    if "title" in data or not partial:
        title = str(data.get("title") or "").strip()
        if not title:
            raise ValidationError("Укажите название вакансии")
        if len(title) > 200:
            raise ValidationError("Название вакансии не должно превышать 200 символов")
        cleaned["title"] = title

    if "short_pitch" in data or not partial:
        pitch = str(data.get("short_pitch") or "").strip()
        if not pitch:
            raise ValidationError("Укажите краткое описание (питч) вакансии")
        if len(pitch) > 300:
            raise ValidationError("Краткий питч не должен превышать 300 символов")
        cleaned["short_pitch"] = pitch

    if "description" in data or not partial:
        desc = str(data.get("description") or "").strip()
        if not desc:
            raise ValidationError("Заполните подробное описание вакансии")
        cleaned["description"] = desc

    if "direction" in data or not partial:
        direction = str(data.get("direction") or "it").strip().lower()
        if direction not in VALID_DIRECTIONS:
            raise ValidationError(f"Недопустимое направление: {direction}")
        cleaned["direction"] = direction

    if "employment_type" in data or not partial:
        emp_type = str(data.get("employment_type") or "internship").strip().lower()
        if emp_type not in VALID_EMPLOYMENT_TYPES:
            raise ValidationError(f"Недопустимый тип занятости: {emp_type}")
        cleaned["employment_type"] = emp_type

    if "work_format" in data or not partial:
        raw_wf = str(data.get("work_format") or "remote").strip().lower()
        wf = _normalize_work_format_token(raw_wf) or raw_wf
        if wf not in VALID_WORK_FORMATS:
            raise ValidationError(f"Недопустимый формат работы: {raw_wf}")
        cleaned["work_format"] = wf

    if "city" in data:
        city = str(data.get("city") or "").strip()[:100]
        cleaned["city"] = city or None
    elif not partial:
        cleaned["city"] = None

    if "is_paid" in data:
        cleaned["is_paid"] = bool(data["is_paid"])
    elif not partial:
        cleaned["is_paid"] = True

    if "salary_min" in data:
        val = data["salary_min"]
        try:
            cleaned["salary_min"] = int(val) if val not in (None, "") else None
        except (TypeError, ValueError):
            raise ValidationError("Некорректное значение минимальной зарплаты")
    elif not partial:
        cleaned["salary_min"] = None

    if "salary_max" in data:
        val = data["salary_max"]
        try:
            cleaned["salary_max"] = int(val) if val not in (None, "") else None
        except (TypeError, ValueError):
            raise ValidationError("Некорректное значение максимальной зарплаты")
    elif not partial:
        cleaned["salary_max"] = None

    if cleaned.get("salary_min") is not None:
        if cleaned["salary_min"] < 0:
            raise ValidationError("Минимальная зарплата не может быть отрицательной")
        if cleaned["salary_min"] > MAX_INT32:
            raise ValidationError("Минимальная зарплата превышает допустимый предел")
    if cleaned.get("salary_max") is not None:
        if cleaned["salary_max"] < 0:
            raise ValidationError("Максимальная зарплата не может быть отрицательной")
        if cleaned["salary_max"] > MAX_INT32:
            raise ValidationError("Максимальная зарплата превышает допустимый предел")

    eff_salary_min = (
        cleaned["salary_min"]
        if "salary_min" in cleaned
        else (existing.salary_min if existing is not None else None)
    )
    eff_salary_max = (
        cleaned["salary_max"]
        if "salary_max" in cleaned
        else (existing.salary_max if existing is not None else None)
    )
    if (
        eff_salary_min is not None
        and eff_salary_max is not None
        and eff_salary_min > eff_salary_max
    ):
        raise ValidationError("Минимальная зарплата не может превышать максимальную")

    if "salary_comment" in data:
        sc = str(data.get("salary_comment") or "").strip()[:120]
        cleaned["salary_comment"] = sc or None
    elif not partial:
        cleaned["salary_comment"] = None

    if "required_skills" in data or not partial:
        cleaned["required_skills"] = _dedupe_skills(as_str_list(data.get("required_skills")))

    if "target_min_year" in data:
        v = data["target_min_year"]
        try:
            cleaned["target_min_year"] = int(v) if v not in (None, "") else None
        except (TypeError, ValueError):
            raise ValidationError("Некорректное значение минимального курса")
    elif not partial:
        cleaned["target_min_year"] = None

    if "target_max_year" in data:
        v = data["target_max_year"]
        try:
            cleaned["target_max_year"] = int(v) if v not in (None, "") else None
        except (TypeError, ValueError):
            raise ValidationError("Некорректное значение максимального курса")
    elif not partial:
        cleaned["target_max_year"] = None

    for yk in ("target_min_year", "target_max_year"):
        yv = cleaned.get(yk)
        if yv is not None and not (1 <= yv <= 6):
            raise ValidationError("Целевой курс должен быть от 1 до 6")

    eff_min_year = (
        cleaned["target_min_year"]
        if "target_min_year" in cleaned
        else (existing.target_min_year if existing is not None else None)
    )
    eff_max_year = (
        cleaned["target_max_year"]
        if "target_max_year" in cleaned
        else (existing.target_max_year if existing is not None else None)
    )
    if (
        eff_min_year is not None
        and eff_max_year is not None
        and eff_min_year > eff_max_year
    ):
        raise ValidationError("Минимальный курс не может превышать максимальный")

    return cleaned


async def create_vacancy(
    db: AsyncSession, ctx: HRContext, data: Dict[str, Any]
) -> Vacancy:
    cleaned = _validate_vacancy_payload(data, partial=False)
    req_status = str(data.get("status") or "").strip().lower()
    if req_status == "draft":
        target_status = "draft"
    elif await is_premoderation_enabled():
        target_status = "pending_review"
    else:
        target_status = "active"

    responsible_id: Optional[uuid.UUID] = ctx.recruiter.id if ctx.recruiter else None
    if data.get("responsible_recruiter_id"):
        try:
            rec_uuid = uuid.UUID(str(data["responsible_recruiter_id"]))
        except ValueError:
            raise ValidationError("Некорректный ID ответственного рекрутера")
        rec = await get_recruiter_by_id(db, rec_uuid)
        if not rec or rec.employer_id != ctx.employer.id or not rec.is_active:
            raise ValidationError("Указанный рекрутер не принадлежит компании или неактивен")
        responsible_id = rec.id

    published_at = datetime.now(timezone.utc) if target_status == "active" else None
    if target_status in ("active", "pending_review"):
        async with _get_domain_lock(f"emp_vac_quota:{ctx.employer.id}"):
            await _lock_pg_row(db, Employer, ctx.employer.id)
            quota = await get_employer_vacancy_quota_status(db, ctx.employer)
            if quota["remaining"] <= 0:
                raise QuotaExceededError(
                    f"Достигнут лимит активных вакансий ({quota['limit']}). Закройте или поставьте на паузу текущую вакансию.",
                    quota_type="active_vacancies",
                    limit=quota["limit"],
                    used=quota["used"],
                    reset_at=None,
                )
            return await create_vacancy_row(
                db,
                employer_id=ctx.employer.id,
                responsible_recruiter_id=responsible_id,
                published_at=published_at,
                status=target_status,
                **cleaned,
            )

    return await create_vacancy_row(
        db,
        employer_id=ctx.employer.id,
        responsible_recruiter_id=responsible_id,
        published_at=published_at,
        status=target_status,
        **cleaned,
    )


async def update_vacancy(
    db: AsyncSession, ctx: HRContext, vacancy_id: uuid.UUID, data: Dict[str, Any]
) -> Vacancy:
    vacancy = await get_vacancy_by_id(db, vacancy_id)
    if not vacancy:
        raise NotFoundError("Вакансия не найдена")
    if vacancy.employer_id != ctx.employer.id:
        raise ForbiddenError("Вы не можете редактировать чужую вакансию")

    cleaned = _validate_vacancy_payload(data, partial=True, existing=vacancy)

    if "responsible_recruiter_id" in data:
        raw_rec = data["responsible_recruiter_id"]
        if not raw_rec:
            cleaned["responsible_recruiter_id"] = None
        else:
            try:
                rec_uuid = uuid.UUID(str(raw_rec))
            except ValueError:
                raise ValidationError("Некорректный ID ответственного рекрутера")
            rec = await get_recruiter_by_id(db, rec_uuid)
            if not rec or rec.employer_id != ctx.employer.id or not rec.is_active:
                raise ValidationError("Указанный рекрутер не принадлежит компании или неактивен")
            cleaned["responsible_recruiter_id"] = rec.id

    # Проверка изменения текста при активной премодерации
    substantive_keys = ("title", "short_pitch", "description", "required_skills")
    substantive_changed = any(
        k in cleaned and cleaned[k] != getattr(vacancy, k) for k in substantive_keys
    )
    if vacancy.status == "rejected":
        cleaned["published_at"] = None
    elif substantive_changed and await is_premoderation_enabled():
        if vacancy.status == "active":
            cleaned["status"] = "pending_review"
            cleaned["published_at"] = None
        elif vacancy.status in ("paused", "closed", "draft", "pending_review"):
            cleaned["published_at"] = None

    return await update_vacancy_row(db, vacancy, **cleaned)


async def change_vacancy_status(
    db: AsyncSession, ctx: HRContext, vacancy_id: uuid.UUID, new_status: str
) -> Vacancy:
    target = str(new_status or "").strip().lower()
    if target not in {"active", "paused", "closed", "draft"}:
        raise ValidationError(f"Недопустимый статус вакансии: {target}")

    async with _get_domain_lock(f"emp_vac_quota:{ctx.employer.id}"):
        vacancy = await get_vacancy_by_id(db, vacancy_id)
        if not vacancy:
            raise NotFoundError("Вакансия не найдена")
        if vacancy.employer_id != ctx.employer.id:
            raise ForbiddenError("Нет доступа к этой вакансии")

        if vacancy.status == "rejected":
            if target == "closed":
                pass
            elif target == "active" and await is_premoderation_enabled():
                target = "pending_review"
            else:
                raise ForbiddenError(
                    "Вакансия отклонена модератором — отредактируйте или закройте её"
                )
        elif target == "active" and (
            bool((vacancy.moderation_note or "").strip())
            or (await is_premoderation_enabled() and vacancy.published_at is None)
        ):
            target = "pending_review"

        was_counting_slot = vacancy.status in ("active", "pending_review")
        will_count_slot = target in ("active", "pending_review")
        if not was_counting_slot and will_count_slot:
            await _lock_pg_row(db, Employer, ctx.employer.id)
            quota = await get_employer_vacancy_quota_status(db, ctx.employer)
            if quota["remaining"] <= 0:
                raise QuotaExceededError(
                    f"Достигнут лимит активных вакансий ({quota['limit']}).",
                    quota_type="active_vacancies",
                    limit=quota["limit"],
                    used=quota["used"],
                    reset_at=None,
                )

        fields: Dict[str, Any] = {"status": target}
        if target == "active" and vacancy.published_at is None:
            fields["published_at"] = datetime.now(timezone.utc)

        return await update_vacancy_row(db, vacancy, **fields)


async def delete_vacancy(
    db: AsyncSession, ctx: HRContext, vacancy_id: uuid.UUID
) -> None:
    vacancy = await get_vacancy_by_id(db, vacancy_id)
    if not vacancy:
        raise NotFoundError("Вакансия не найдена")
    if vacancy.employer_id != ctx.employer.id:
        raise ForbiddenError("Нет доступа к этой вакансии")
    if await vacancy_has_matches_or_access(db, vacancy.id):
        raise ConflictError(
            "Нельзя удалить вакансию с существующими мэтчами или записями в Канбане. "
            "Переведите её в статус «Закрыта» или «На паузе», чтобы освободить слот и сохранить переписку.",
            code="VACANCY_HAS_MATCHES",
        )
    await delete_vacancy_row(db, vacancy)


async def moderate_vacancy(
    db: AsyncSession,
    vacancy_id: uuid.UUID,
    new_status: str,
    moderation_note: Optional[str] = None,
) -> Vacancy:
    vacancy = await get_vacancy_by_id(db, vacancy_id)
    if not vacancy:
        raise NotFoundError("Вакансия не найдена")
    target = str(new_status or "").strip().lower()
    if target not in {"active", "rejected", "paused", "closed", "pending_review"}:
        raise ValidationError(f"Недопустимый статус модерации: {target}")

    fields: Dict[str, Any] = {"status": target}
    if target == "rejected":
        fields["published_at"] = None
        fields["moderation_note"] = (moderation_note or "").strip() or "Отклонено модератором"
    elif target == "active":
        fields["moderation_note"] = None
        if vacancy.published_at is None:
            fields["published_at"] = datetime.now(timezone.utc)
    elif moderation_note is not None:
        fields["moderation_note"] = moderation_note.strip() or None

    return await update_vacancy_row(db, vacancy, **fields)


# ─────────────────────────────────────────────────────────────
# Скоринг и сериализация фидов (со строгой приватностью)
# ─────────────────────────────────────────────────────────────
async def extract_candidate_skills(
    db: AsyncSession, profiles: List[Profile]
) -> Dict[int, List[str]]:
    profile_tags = {p.user_id: candidate_skill_ids(p.career_skills) for p in profiles}
    tag_ids = {tid for ids in profile_tags.values() for tid in ids}

    tag_map: Dict[int, str] = {}
    if tag_ids:
        res = await db.execute(select(InterestTag).where(InterestTag.id.in_(list(tag_ids))))
        for tag in res.scalars().all():
            tag_map[tag.id] = tag.name

    return {
        p.user_id: candidate_skill_names(profile_tags[p.user_id], p.career_custom_skills, tag_map)
        for p in profiles
    }


def compute_skill_and_profile_score(
    vacancy: Vacancy,
    profile: Profile,
    user: User,
    cand_skills: List[str],
    *,
    hide_course: bool = False,
) -> Tuple[int, float, List[str]]:
    vac_skills = as_str_list(vacancy.required_skills)
    vac_lower_map = {s.lower(): s for s in vac_skills}
    cand_lower = {s.lower() for s in cand_skills}

    matched = [orig for low, orig in vac_lower_map.items() if low in cand_lower]
    if vac_lower_map:
        skill_ratio = len(matched) / len(vac_lower_map)
    else:
        skill_ratio = 0.5

    vac_wf = _normalize_work_format_token(vacancy.work_format)
    cand_wf = _normalize_work_format_token(profile.career_work_format)
    wf_bonus = 1.0 if (vac_wf and cand_wf and vac_wf == cand_wf) else 0.0

    course_bonus = 0.0
    if not hide_course and profile.year is not None:
        min_y = vacancy.target_min_year or 1
        max_y = vacancy.target_max_year or 6
        if min_y <= profile.year <= max_y:
            course_bonus = 1.0

    verified_bonus = 1.0 if user.email_verified else 0.0
    rating_norm = min(max(float(profile.rating_score or 0.0), 0.0), 5.0) / 5.0

    fresh_bonus = 0.0
    last_active = _to_utc_aware(user.last_active_at)
    if last_active is not None:
        age_days = (datetime.now(timezone.utc) - last_active).total_seconds() / 86400.0
        if age_days <= 7.0:
            fresh_bonus = max(0.0, 1.0 - age_days / 7.0)

    sort_score = (
        skill_ratio * 55.0
        + wf_bonus * 15.0
        + course_bonus * 12.0
        + verified_bonus * 8.0
        + rating_norm * 6.0
        + fresh_bonus * 4.0
    )
    pct = min(99, max(10, int(round(sort_score))))
    return pct, sort_score, matched


def _build_masked_photos(
    profile: Optional[Profile],
    privacy: Optional[UserPrivacy],
    *,
    is_matched: bool = False,
) -> List[Dict[str, Any]]:
    if not profile:
        return [{"id": "fallback", "url": DEFAULT_FALLBACK_AVATAR, "is_private": False}]

    raw_ids: List[str] = []
    if profile.career_avatar_file_id:
        raw_ids.append(str(profile.career_avatar_file_id).strip())
    for pid in as_str_list(profile.photos):
        if pid not in raw_ids:
            raw_ids.append(pid)
    if not raw_ids and profile.avatar_file_id:
        raw_ids.append(str(profile.avatar_file_id).strip())

    priv_set = set(as_str_list(privacy.private_photos) if privacy else [])
    photos_meta: List[Dict[str, Any]] = []
    for idx, pid in enumerate(raw_ids):
        url = _resolve_photo_url(pid)
        if not url:
            continue
        is_priv = bool((not is_matched) and pid in priv_set)
        photos_meta.append(
            {
                "id": f"private_{idx}" if is_priv else pid,
                "url": DEFAULT_FALLBACK_AVATAR if is_priv else url,
                "is_private": is_priv,
            }
        )
    if not photos_meta:
        photos_meta = [{"id": "fallback", "url": DEFAULT_FALLBACK_AVATAR, "is_private": False}]
    return photos_meta


def serialize_candidate_card(
    user: User,
    profile: Profile,
    privacy: Optional[UserPrivacy],
    cand_skills: List[str],
    *,
    match_score: int = 0,
    matching_skills: Optional[List[str]] = None,
    incoming_swipe: Optional[VacancySwipe] = None,
    is_matched: bool = False,
) -> Dict[str, Any]:
    """Сериализует карточку кандидата для свайп-фида HR (НИКОГДА не отдаёт tg_username / email)."""
    hide_age = bool(privacy and privacy.hide_age)
    hide_course = bool(privacy and privacy.hide_course)
    photos_meta = _build_masked_photos(profile, privacy, is_matched=is_matched)

    has_resume = bool(getattr(profile, "career_resume_url", None))
    resume_filename = getattr(profile, "career_resume_filename", None) if has_resume else None

    return {
        "user_id": user.id,
        "profile_id": str(profile.id),
        "name": profile.name or "Студент",
        "age": None if hide_age else profile.age,
        "year": None if hide_course else profile.year,
        "university": user.university.short_name if user.university else "",
        "university_full": user.university.name if user.university else "",
        "major": profile.major or "",
        "career_goal": profile.career_goal or "",
        "career_work_format": profile.career_work_format or "",
        "career_portfolio_url": profile.career_portfolio_url or "",
        "has_resume": has_resume,
        "resume_filename": resume_filename,
        "resume_url": f"/api/vacancies/resume/{user.id}" if has_resume else None,
        "skills": cand_skills,
        "matching_skills": matching_skills or [],
        "match_score": match_score,
        "rating_score": round(float(profile.rating_score or 0.0), 2),
        "is_verified": bool(user.email_verified),
        "is_premium": bool(user.is_premium),
        "photos": [pm["url"] for pm in photos_meta],
        "photos_meta": photos_meta,
        "has_candidate_response": bool(incoming_swipe),
        "candidate_comment": incoming_swipe.comment if incoming_swipe else None,
        "incoming_at": (
            _to_utc_aware(incoming_swipe.created_at).isoformat()
            if (incoming_swipe and incoming_swipe.created_at)
            else None
        ),
    }


def serialize_vacancy_card(
    vacancy: Vacancy,
    *,
    incoming_swipe: Optional[VacancySwipe] = None,
    match_score: Optional[int] = None,
    matching_skills: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Сериализует вакансию для студенческого фида/каталога (без login, password_hash и tg_contact)."""
    emp = vacancy.employer
    rec = vacancy.responsible_recruiter
    pub_at = _to_utc_aware(vacancy.published_at) or _to_utc_aware(vacancy.created_at)
    return {
        "id": str(vacancy.id),
        "employer_id": vacancy.employer_id,
        "company_name": emp.company_name if emp else "",
        "company_logo_url": emp.logo_url if emp else None,
        "company_website": emp.website if emp else None,
        "company_description": emp.company_description if emp else None,
        "responsible_recruiter_name": rec.display_name if rec else None,
        "title": vacancy.title,
        "direction": vacancy.direction,
        "employment_type": vacancy.employment_type,
        "work_format": vacancy.work_format,
        "city": vacancy.city,
        "salary_min": vacancy.salary_min,
        "salary_max": vacancy.salary_max,
        "is_paid": bool(vacancy.is_paid),
        "salary_comment": vacancy.salary_comment,
        "required_skills": as_str_list(vacancy.required_skills),
        "target_min_year": vacancy.target_min_year,
        "target_max_year": vacancy.target_max_year,
        "short_pitch": vacancy.short_pitch,
        "description": vacancy.description,
        "status": vacancy.status,
        "published_at": pub_at.isoformat() if pub_at else None,
        "has_hr_invite": bool(incoming_swipe),
        "hr_invite_comment": incoming_swipe.comment if incoming_swipe else None,
        "incoming_at": (
            _to_utc_aware(incoming_swipe.created_at).isoformat()
            if (incoming_swipe and incoming_swipe.created_at)
            else None
        ),
        "match_score": match_score,
        "matching_skills": matching_skills or [],
    }


def serialize_hr_vacancy(
    vacancy: Vacancy, stats: Optional[Dict[str, int]] = None
) -> Dict[str, Any]:
    st = stats or {"responses_count": 0, "hr_likes_count": 0, "matches_count": 0}
    pub_at = _to_utc_aware(vacancy.published_at)
    created_at = _to_utc_aware(vacancy.created_at)
    return {
        "id": str(vacancy.id),
        "employer_id": vacancy.employer_id,
        "responsible_recruiter_id": (
            str(vacancy.responsible_recruiter_id) if vacancy.responsible_recruiter_id else None
        ),
        "responsible_recruiter_name": (
            vacancy.responsible_recruiter.display_name if vacancy.responsible_recruiter else None
        ),
        "title": vacancy.title,
        "direction": vacancy.direction,
        "employment_type": vacancy.employment_type,
        "work_format": vacancy.work_format,
        "city": vacancy.city,
        "salary_min": vacancy.salary_min,
        "salary_max": vacancy.salary_max,
        "is_paid": bool(vacancy.is_paid),
        "salary_comment": vacancy.salary_comment,
        "required_skills": as_str_list(vacancy.required_skills),
        "target_min_year": vacancy.target_min_year,
        "target_max_year": vacancy.target_max_year,
        "short_pitch": vacancy.short_pitch,
        "description": vacancy.description,
        "status": vacancy.status,
        "moderation_note": vacancy.moderation_note,
        "published_at": pub_at.isoformat() if pub_at else None,
        "created_at": created_at.isoformat() if created_at else None,
        "responses_count": st.get("responses_count", 0),
        "hr_likes_count": st.get("hr_likes_count", 0),
        "matches_count": st.get("matches_count", 0),
    }


async def get_vacancies_feed_for_student(
    db: AsyncSession,
    student: User,
    *,
    direction: Optional[str] = None,
    work_format: Optional[str] = None,
    employment_type: Optional[str] = None,
    only_paid: bool = False,
    q: Optional[str] = None,
    limit: int = 20,
) -> Dict[str, Any]:
    student = await _ensure_user_loaded(db, student)
    wf_norm = _normalize_work_format_token(work_format) if work_format else None
    vacancies, incoming_map = await list_active_vacancies_for_student_feed(
        db,
        candidate_user_id=student.id,
        direction=(direction or None),
        work_format=wf_norm,
        employment_type=(employment_type or None),
        only_paid=bool(only_paid),
    )

    cand_skills: List[str] = []
    if student.profile:
        smap = await extract_candidate_skills(db, [student.profile])
        cand_skills = smap.get(student.profile.user_id, [])

    q_clean = (q or "").strip().lower()
    ranked_tier1: List[Tuple[float, Dict[str, Any]]] = []
    ranked_tier2: List[Tuple[float, float, Dict[str, Any]]] = []

    hide_course = bool(student.privacy and student.privacy.hide_course)

    for vac in vacancies:
        if q_clean:
            haystack = " ".join(
                [
                    vac.title or "",
                    vac.short_pitch or "",
                    vac.description or "",
                    vac.employer.company_name if vac.employer else "",
                    " ".join(as_str_list(vac.required_skills)),
                ]
            ).lower()
            if q_clean not in haystack:
                continue

        if student.profile:
            pct, sort_score, matched = compute_skill_and_profile_score(
                vac, student.profile, student, cand_skills, hide_course=hide_course
            )
        else:
            pct, sort_score, matched = 50, 50.0, []

        inc = incoming_map.get(vac.id)
        dto = serialize_vacancy_card(
            vac, incoming_swipe=inc, match_score=pct, matching_skills=matched
        )
        if inc:
            inc_ts = (_to_utc_aware(inc.created_at) or datetime.min.replace(tzinfo=timezone.utc)).timestamp()
            ranked_tier1.append((inc_ts, dto))
        else:
            pub_dt = _to_utc_aware(vac.published_at) or _to_utc_aware(vac.created_at) or datetime.min.replace(tzinfo=timezone.utc)
            ranked_tier2.append((sort_score, pub_dt.timestamp(), dto))

    ranked_tier1.sort(key=lambda x: x[0], reverse=True)
    ranked_tier2.sort(key=lambda x: (x[0], x[1]), reverse=True)

    items = [item for _, item in ranked_tier1] + [item for _, _, item in ranked_tier2]
    items = items[: max(1, min(limit, 100))]

    quota = await get_student_daily_likes_status(db, student)
    career_complete = bool(student.profile and student.profile.career_is_complete)
    return {
        "items": items,
        "quota": quota,
        "career_is_complete": career_complete,
    }


async def get_candidates_feed_for_vacancy(
    db: AsyncSession,
    ctx: HRContext,
    vacancy_id: uuid.UUID,
    *,
    university_id: Optional[int] = None,
    min_year: Optional[int] = None,
    max_year: Optional[int] = None,
    work_format: Optional[str] = None,
    only_verified: bool = False,
    min_rating: Optional[float] = None,
    skills_q: Optional[str] = None,
    limit: int = 20,
) -> Dict[str, Any]:
    vacancy = await get_vacancy_by_id(db, vacancy_id)
    if not vacancy:
        raise NotFoundError("Вакансия не найдена")
    if vacancy.employer_id != ctx.employer.id:
        raise ForbiddenError("Нет доступа к этой вакансии")
    if vacancy.status != "active":
        raise ValidationError("Вакансия сейчас неактивна и недоступна для подбора кандидатов")

    wf_filter = _normalize_work_format_token(work_format) if work_format else None
    skills_tokens = [
        t.strip().lower() for t in (skills_q or "").replace(";", ",").split(",") if t.strip()
    ]
    users, incoming_map = await list_candidates_for_vacancy_feed(
        db,
        vacancy_id=vacancy_id,
        university_id=university_id,
        min_year=min_year,
        max_year=max_year,
        only_verified=only_verified,
        min_rating=min_rating,
        work_formats=WORK_FORMAT_ALIASES.get(wf_filter, {wf_filter}) if wf_filter else None,
        skills_tokens=skills_tokens,
    )
    profiles = [u.profile for u in users if u.profile is not None]
    skills_map = await extract_candidate_skills(db, profiles)

    ranked_tier1: List[Tuple[float, Dict[str, Any]]] = []
    ranked_tier2: List[Tuple[float, float, Dict[str, Any]]] = []

    for u in users:
        prof = u.profile
        if not prof:
            continue
        priv = u.privacy
        cand_skills = skills_map.get(u.id, [])
        hide_course = bool(priv and priv.hide_course)
        pct, sort_score, matched = compute_skill_and_profile_score(
            vacancy, prof, u, cand_skills, hide_course=hide_course
        )
        inc = incoming_map.get(u.id)
        card = serialize_candidate_card(
            u,
            prof,
            priv,
            cand_skills,
            match_score=pct,
            matching_skills=matched,
            incoming_swipe=inc,
            is_matched=False,
        )
        if inc:
            inc_ts = (_to_utc_aware(inc.created_at) or datetime.min.replace(tzinfo=timezone.utc)).timestamp()
            ranked_tier1.append((inc_ts, card))
        else:
            act_dt = _to_utc_aware(u.last_active_at) or _to_utc_aware(u.created_at) or datetime.min.replace(tzinfo=timezone.utc)
            ranked_tier2.append((sort_score, act_dt.timestamp(), card))

    ranked_tier1.sort(key=lambda x: x[0], reverse=True)
    ranked_tier2.sort(key=lambda x: (x[0], x[1]), reverse=True)

    items = [item for _, item in ranked_tier1] + [item for _, _, item in ranked_tier2]
    items = items[: max(1, min(limit, 100))]

    quota = await get_hr_daily_likes_status(db, ctx.employer)
    return {
        "items": items,
        "quota": quota,
        "vacancy": serialize_hr_vacancy(vacancy),
    }


# ─────────────────────────────────────────────────────────────
# Атомарный свайп и создание мэтча
# ─────────────────────────────────────────────────────────────
async def perform_vacancy_swipe(
    db: AsyncSession,
    *,
    vacancy_id: uuid.UUID,
    candidate_user_id: int,
    actor_side: str,
    action: str,
    comment: Optional[str] = None,
    actor_employer_id: Optional[int] = None,
    actor_recruiter_id: Optional[uuid.UUID] = None,
    send_notifications: bool = True,
) -> Dict[str, Any]:
    if actor_side not in ("hr", "candidate"):
        raise ValidationError("Некорректная сторона свайпа")
    if action not in ("like", "skip"):
        raise ValidationError("Некорректное действие свайпа (допустимо like или skip)")

    clean_comment = (comment or "").strip()[:300] or None

    vacancy = await get_vacancy_by_id(db, vacancy_id)
    if not vacancy:
        raise NotFoundError("Вакансия не найдена")
    if not vacancy.employer or not vacancy.employer.is_active:
        raise ForbiddenError("Компания неактивна")
    if vacancy.status != "active":
        raise ValidationError("Вакансия сейчас неактивна и недоступна для свайпов")

    if actor_side == "hr" and actor_employer_id != vacancy.employer_id:
        raise ForbiddenError("Вакансия принадлежит другой компании")

    candidate_user = await get_user(db, candidate_user_id)
    if not candidate_user or not candidate_user.is_active:
        raise NotFoundError("Соискатель не найден или неактивен")

    own_recruiter = await get_recruiter_link(db, vacancy.employer_id, candidate_user_id)
    if own_recruiter and own_recruiter.is_active:
        if actor_side == "hr":
            raise ForbiddenError("Нельзя свайпать активного рекрутера собственной компании")
        raise ForbiddenError("Нельзя откликаться на вакансию компании, в которой вы привязаны как HR-рекрутер")

    if actor_side == "hr":
        prof = candidate_user.profile
        priv = candidate_user.privacy
        if not prof or not prof.is_visible or not prof.career_is_complete:
            raise ForbiddenError("Карьерная анкета кандидата скрыта или не заполнена")
        if not await visibility.allowed(db, candidate_user_id, 'employers') or (priv and priv.allow_employer_access is False):
            raise ForbiddenError("Кандидат запретил доступ работодателям")

    opposite_side = "candidate" if actor_side == "hr" else "hr"

    async def _finalize_match_creation(opp_swipe: VacancySwipe) -> Tuple[VacancyMatch, bool]:
        m_obj, m_created = await create_vacancy_match_atomic(
            db, vacancy_id, vacancy.employer_id, candidate_user_id
        )
        if m_created:
            profile = await get_or_create_profile(db, candidate_user_id)
            await create_vacancy_profile_access_atomic(
                db, vacancy.employer_id, profile.id, vacancy_id, m_obj.id
            )
            await create_vacancy_chat_message(
                db,
                match_id=m_obj.id,
                sender_side="system",
                sender_name="StudMatch",
                text=f"🎉 Взаимный мэтч по вакансии «{vacancy.title}»! Можете обсудить детали здесь.",
                msg_type="system",
            )
            if opp_swipe.comment:
                inc_sender_name = (
                    (candidate_user.profile.name if candidate_user.profile else None) or "Соискатель"
                    if opposite_side == "candidate"
                    else vacancy.employer.company_name
                )
                await create_vacancy_chat_message(
                    db,
                    match_id=m_obj.id,
                    sender_side=opposite_side,
                    sender_user_id=candidate_user_id if opposite_side == "candidate" else None,
                    sender_recruiter_id=opp_swipe.actor_recruiter_id if opposite_side == "hr" else None,
                    sender_name=inc_sender_name,
                    text=opp_swipe.comment,
                    msg_type="cover_note",
                    is_read_by_candidate=(opposite_side == "candidate"),
                    is_read_by_hr=(opposite_side == "hr"),
                )
            if clean_comment:
                cur_sender_name = (
                    (candidate_user.profile.name if candidate_user.profile else None) or "Соискатель"
                    if actor_side == "candidate"
                    else vacancy.employer.company_name
                )
                await create_vacancy_chat_message(
                    db,
                    match_id=m_obj.id,
                    sender_side=actor_side,
                    sender_user_id=candidate_user_id if actor_side == "candidate" else None,
                    sender_recruiter_id=actor_recruiter_id if actor_side == "hr" else None,
                    sender_name=cur_sender_name,
                    text=clean_comment,
                    msg_type="cover_note",
                    is_read_by_candidate=(actor_side == "candidate"),
                    is_read_by_hr=(actor_side == "hr"),
                )
        return m_obj, m_created

    if action == "like":
        lock_key = (
            f"hr_likes_quota:{vacancy.employer_id}"
            if actor_side == "hr"
            else f"cand_likes_quota:{candidate_user_id}"
        )
        lock_ctx = _get_domain_lock(lock_key)
    else:
        lock_ctx = contextlib.nullcontext()

    match: Optional[VacancyMatch] = None
    match_created = False
    async with lock_ctx:
        if action == "like":
            if actor_side == "hr":
                await _lock_pg_row(db, Employer, vacancy.employer_id)
            else:
                await _lock_pg_row(db, User, candidate_user_id)

        # Перманентность skip / идемпотентность защиты от повторного свайпа
        existing_swipe = await get_vacancy_swipe(db, vacancy_id, candidate_user_id, actor_side)
        if existing_swipe is not None:
            raise AlreadySwipedError("Вы уже оценили эту карточку (пропуск необратим)")

        opposite_swipe = await get_vacancy_swipe(db, vacancy_id, candidate_user_id, opposite_side)
        incoming_like = opposite_swipe if (opposite_swipe and opposite_swipe.action == "like") else None

        # Проверка квоты ТОЛЬКО для action == "like"
        if action == "like":
            if actor_side == "hr":
                hr_quota = await get_hr_daily_likes_status(db, vacancy.employer)
                if hr_quota["remaining"] <= 0:
                    raise QuotaExceededError(
                        "Дневной лимит лайков HR исчерпан. Дождитесь сброса в 00:00 МСК или запросите расширение тарифа.",
                        quota_type="hr_daily_likes",
                        limit=hr_quota["limit"],
                        used=hr_quota["used"],
                        reset_at=hr_quota["reset_at"],
                    )
            else:
                if not candidate_user.is_premium and incoming_like is None:
                    cand_quota = await get_student_daily_likes_status(db, candidate_user)
                    if cand_quota["remaining"] <= 0:
                        raise QuotaExceededError(
                            "Дневной лимит откликов исчерпан. Оформите StudMatch Premium для безлимитных откликов!",
                            quota_type="student_daily_likes",
                            limit=cand_quota["limit"],
                            used=cand_quota["used"],
                            reset_at=cand_quota["reset_at"],
                        )

        is_response_to_incoming = bool(action == "like" and incoming_like is not None)
        _, inserted = await insert_vacancy_swipe_atomic(
            db,
            vacancy_id=vacancy_id,
            employer_id=vacancy.employer_id,
            candidate_user_id=candidate_user_id,
            actor_side=actor_side,
            action=action,
            comment=clean_comment,
            actor_recruiter_id=actor_recruiter_id,
            is_response_to_incoming=is_response_to_incoming,
        )
        if not inserted:
            raise AlreadySwipedError("Карточка уже оценена")

        if action == "like" and incoming_like is not None:
            match, match_created = await _finalize_match_creation(incoming_like)

        await db.commit()

    # Post-commit проверка гонки одновременных лайков (обе стороны вставили свайп до коммита соседа)
    if action == "like" and match is None:
        post_opp = await get_vacancy_swipe(db, vacancy_id, candidate_user_id, opposite_side)
        if post_opp is not None and post_opp.action == "like":
            match, match_created = await _finalize_match_creation(post_opp)
            await db.commit()

    # Post-commit трекинг квестов и активности (best-effort)
    if actor_side == "candidate":
        try:
            await track_daily_quest_event(db, candidate_user_id, "swipes_15", 1)
            if action == "like":
                await track_daily_quest_event(db, candidate_user_id, "likes_5", 1)
            await record_user_daily_activity(db, candidate_user_id, action_type="swipe")
        except Exception as exc:
            logger.debug(f"Daily quest/activity update failed for {candidate_user_id}: {exc}")

    # Обновлённая квота
    if actor_side == "hr":
        updated_quota = await get_hr_daily_likes_status(db, vacancy.employer)
    else:
        updated_quota = await get_student_daily_likes_status(db, candidate_user)

    # Уведомления через multi_bot (best-effort; при гонке пуш о мэтче шлёт победитель match_created)
    if send_notifications and action == "like" and (match is None or match_created):
        await _dispatch_swipe_notifications(
            db,
            vacancy=vacancy,
            candidate_user=candidate_user,
            actor_side=actor_side,
            comment=clean_comment,
            match=match,
        )

    serialized_match = None
    if match is not None:
        fresh_match = await get_vacancy_match_by_id(db, match.id) or match
        last_msg = await get_last_vacancy_chat_message(db, fresh_match.id)
        serialized_match = serialize_vacancy_match_for_actor(
            fresh_match, actor_side, unread_count=0, last_msg=last_msg
        )

    return {
        "status": "ok",
        "action": action,
        "is_match": match is not None,
        "match_id": str(match.id) if match else None,
        "match": serialized_match,
        "quota": updated_quota,
    }


async def _get_hr_notification_tg_ids(
    db: AsyncSession, vacancy: Vacancy
) -> List[int]:
    if vacancy.responsible_recruiter_id:
        rec = await get_recruiter_by_id(db, vacancy.responsible_recruiter_id)
        if rec and rec.is_active:
            return [rec.tg_user_id]
    recs = await get_active_recruiters_for_employer(db, vacancy.employer_id)
    return [r.tg_user_id for r in recs]


async def _dispatch_swipe_notifications(
    db: AsyncSession,
    *,
    vacancy: Vacancy,
    candidate_user: User,
    actor_side: str,
    comment: Optional[str],
    match: Optional[VacancyMatch],
) -> None:
    company_esc = html.escape(vacancy.employer.company_name if vacancy.employer else "Компания")
    title_esc = html.escape(vacancy.title)
    cand_name = (candidate_user.profile.name if candidate_user.profile else None) or "Студент"
    cand_esc = html.escape(cand_name)

    if match is not None:
        cand_text = (
            f"🎉 <b>Взаимный мэтч по вакансии!</b>\n"
            f"🏢 {company_esc} — <b>{title_esc}</b>\n\n"
            f"Откройте встроенный чат, чтобы обсудить детали и при желании обменяться Telegram."
        )
        await _send_tg_safe(
            candidate_user.id,
            cand_text,
            db=db,
            startapp=f"vchat_{match.id}",
            btn_text="💬 Открыть чат в Mini App",
        )
        hr_text = (
            f"🎉 <b>Взаимный мэтч!</b>\n"
            f"👤 Кандидат: <b>{cand_esc}</b>\n"
            f"💼 Вакансия: «{title_esc}»\n\n"
            f"Кандидат добавлен в ваш Канбан. Перейдите в чат для общения."
        )
        for tg_id in await _get_hr_notification_tg_ids(db, vacancy):
            await _send_tg_safe(
                tg_id,
                hr_text,
                db=db,
                startapp=f"vchat_{match.id}",
                btn_text="💬 Открыть чат с кандидатом",
            )
        return

    comment_block = f"\n💬 <i>«{html.escape(comment)}»</i>" if comment else ""
    if actor_side == "hr":
        text = (
            f"🏢 <b>{company_esc}</b> пригласила вас на вакансию «<b>{title_esc}</b>»!"
            f"{comment_block}\n\n"
            f"Отклик поднят в начало вашей колоды вакансий — ответ не тратит дневную квоту."
        )
        await _send_tg_safe(
            candidate_user.id,
            text,
            db=db,
            startapp=f"vacancy_{vacancy.id}",
            btn_text="💼 Открыть в Mini App",
        )
    else:
        prof = candidate_user.profile
        univ = candidate_user.university.short_name if candidate_user.university else ""
        hide_course = bool(candidate_user.privacy and candidate_user.privacy.hide_course)
        year_part = f", {prof.year} курс" if (prof and prof.year and not hide_course) else ""
        univ_part = f" ({html.escape(univ)}{year_part})" if (univ or year_part) else ""
        text = (
            f"🎯 <b>Новый отклик на вакансию «{title_esc}»</b>\n"
            f"👤 {cand_esc}{univ_part}"
            f"{comment_block}"
        )
        for tg_id in await _get_hr_notification_tg_ids(db, vacancy):
            await _send_tg_safe(
                tg_id,
                text,
                db=db,
                startapp=f"hr_vac_{vacancy.id}",
                btn_text="👀 Смотреть в Mini App",
            )


# ─────────────────────────────────────────────────────────────
# Мэтчи, чат и взаимное раскрытие Telegram
# ─────────────────────────────────────────────────────────────
def serialize_vacancy_match_for_actor(
    match: VacancyMatch,
    actor_side: str,
    unread_count: int = 0,
    last_msg: Optional[VacancyChatMessage] = None,
    kanban_status: Optional[str] = None,
) -> Dict[str, Any]:
    """Сериализует мэтч со строгим маскированием tg_username / email / tg_contact до обоюдного согласия."""
    unlocked = match.is_tg_unlocked
    vac = match.vacancy
    emp = match.employer
    cand = match.candidate_user
    prof = cand.profile if cand else None
    priv = cand.privacy if cand else None

    hide_age = bool(priv and priv.hide_age)
    hide_course = bool(priv and priv.hide_course)
    hide_email = bool(priv and priv.hide_email)

    photos_meta = _build_masked_photos(prof, priv, is_matched=True)
    avatar_url = photos_meta[0]["url"] if photos_meta else DEFAULT_FALLBACK_AVATAR

    candidate_tg_username = cand.tg_username if (unlocked and cand) else None
    candidate_email = (
        cand.email if (unlocked and cand and not hide_email) else None
    )
    employer_tg_contact = emp.tg_contact if (unlocked and emp) else None

    created_iso = (
        _to_utc_aware(match.created_at).isoformat() if match.created_at else None
    )
    unlocked_iso = (
        _to_utc_aware(match.tg_unlocked_at).isoformat() if match.tg_unlocked_at else None
    )

    last_msg_dto = None
    if last_msg is not None:
        last_msg_dto = serialize_chat_message(last_msg)

    return {
        "id": str(match.id),
        "vacancy_id": str(match.vacancy_id),
        "vacancy_title": vac.title if vac else "",
        "vacancy_status": vac.status if vac else "closed",
        "is_vacancy_closed": bool(vac and vac.status in ("closed", "paused", "rejected")),
        "employer_id": match.employer_id,
        "company_name": emp.company_name if emp else "",
        "company_logo_url": emp.logo_url if emp else None,
        "candidate_user_id": match.candidate_user_id,
        "candidate_profile_id": str(prof.id) if prof else None,
        "candidate_name": prof.name if (prof and prof.name) else "Студент",
        "candidate_avatar": avatar_url,
        "candidate_university": cand.university.short_name if (cand and cand.university) else "",
        "candidate_major": prof.major if prof else "",
        "candidate_year": None if (hide_course or not prof) else prof.year,
        "candidate_age": None if (hide_age or not prof) else prof.age,
        "candidate_tg_username": candidate_tg_username,
        "candidate_email": candidate_email,
        "employer_tg_contact": employer_tg_contact,
        "is_tg_unlocked": unlocked,
        "candidate_tg_approved": bool(match.candidate_tg_approved),
        "hr_tg_approved": bool(match.hr_tg_approved),
        "my_tg_approved": (
            bool(match.hr_tg_approved) if actor_side == "hr" else bool(match.candidate_tg_approved)
        ),
        "partner_tg_approved": (
            bool(match.candidate_tg_approved) if actor_side == "hr" else bool(match.hr_tg_approved)
        ),
        "tg_unlocked_at": unlocked_iso,
        "status": match.status,
        "kanban_status": kanban_status or "new",
        "created_at": created_iso,
        "unread_count": unread_count,
        "last_message": last_msg_dto,
    }


def serialize_chat_message(msg: VacancyChatMessage) -> Dict[str, Any]:
    created_iso = _to_utc_aware(msg.created_at).isoformat() if msg.created_at else None
    return {
        "id": str(msg.id),
        "match_id": str(msg.match_id),
        "sender_side": msg.sender_side,
        "sender_name": msg.sender_name,
        "text": msg.text,
        "msg_type": msg.msg_type,
        "is_read_by_candidate": bool(msg.is_read_by_candidate),
        "is_read_by_hr": bool(msg.is_read_by_hr),
        "created_at": created_iso,
    }


def _assert_match_participant(
    match: Optional[VacancyMatch],
    actor_side: str,
    *,
    actor_user_id: Optional[int] = None,
    actor_employer_id: Optional[int] = None,
) -> VacancyMatch:
    if not match:
        raise NotFoundError("Мэтч не найден")
    if actor_side == "candidate":
        if actor_user_id is None or match.candidate_user_id != actor_user_id:
            raise ForbiddenError("Нет доступа к этому чату")
    elif actor_side == "hr":
        if actor_employer_id is None or match.employer_id != actor_employer_id:
            raise ForbiddenError("Нет доступа к этому чату")
    else:
        raise ValidationError("Некорректная роль участника")
    return match


async def get_matches_for_actor(
    db: AsyncSession,
    actor_side: str,
    *,
    actor_user_id: Optional[int] = None,
    actor_employer_id: Optional[int] = None,
    vacancy_id: Optional[uuid.UUID] = None,
) -> List[Dict[str, Any]]:
    if actor_side == "candidate":
        matches = await list_vacancy_matches(
            db, candidate_user_id=actor_user_id, vacancy_id=vacancy_id
        )
    else:
        matches = await list_vacancy_matches(
            db, employer_id=actor_employer_id, vacancy_id=vacancy_id
        )

    kanban_status_map: Dict[uuid.UUID, str] = {}
    if matches:
        match_ids = [m.id for m in matches]
        acc_res = await db.execute(
            select(
                EmployerProfileAccess.vacancy_match_id,
                EmployerProfileAccess.status,
            ).where(EmployerProfileAccess.vacancy_match_id.in_(match_ids))
        )
        for mid, st in acc_res.all():
            if mid is not None:
                kanban_status_map[mid] = st or "new"

    out: List[Dict[str, Any]] = []
    for m in matches:
        unread = await get_unread_vacancy_messages_count(db, m.id, actor_side)
        last_msg = await get_last_vacancy_chat_message(db, m.id)
        out.append(
            serialize_vacancy_match_for_actor(
                m,
                actor_side,
                unread,
                last_msg,
                kanban_status=kanban_status_map.get(m.id, "new"),
            )
        )
    return out


async def get_vacancy_match_messages_for_actor(
    db: AsyncSession,
    match_id: uuid.UUID,
    actor_side: str,
    *,
    actor_user_id: Optional[int] = None,
    actor_employer_id: Optional[int] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    match = _assert_match_participant(
        await get_vacancy_match_by_id(db, match_id),
        actor_side,
        actor_user_id=actor_user_id,
        actor_employer_id=actor_employer_id,
    )
    await mark_vacancy_messages_read(db, match.id, actor_side)
    messages = await get_vacancy_chat_messages(db, match.id, limit=limit)
    acc = await get_employer_access_by_match(db, match.id)
    kanban_status = acc.status if (acc and acc.status) else "new"
    return {
        "match": serialize_vacancy_match_for_actor(
            match, actor_side, unread_count=0, kanban_status=kanban_status
        ),
        "messages": [serialize_chat_message(m) for m in messages],
    }


async def send_vacancy_chat_message(
    db: AsyncSession,
    match_id: uuid.UUID,
    actor_side: str,
    text: str,
    *,
    actor_user_id: Optional[int] = None,
    actor_employer_id: Optional[int] = None,
    actor_recruiter_id: Optional[uuid.UUID] = None,
    sender_name: Optional[str] = None,
    is_recipient_online_in_ws: bool = False,
) -> Dict[str, Any]:
    clean_text = (text or "").strip()
    if not clean_text:
        raise ValidationError("Сообщение не может быть пустым")
    if len(clean_text) > 2000:
        raise ValidationError("Сообщение не должно превышать 2000 символов")

    match = _assert_match_participant(
        await get_vacancy_match_by_id(db, match_id),
        actor_side,
        actor_user_id=actor_user_id,
        actor_employer_id=actor_employer_id,
    )
    if match.status != "active":
        raise ForbiddenError("Чат закрыт (мэтч разорван)")

    resolved_sender_name = sender_name
    if not resolved_sender_name:
        if actor_side == "candidate":
            resolved_sender_name = (
                match.candidate_user.profile.name
                if (match.candidate_user and match.candidate_user.profile and match.candidate_user.profile.name)
                else "Соискатель"
            )
        else:
            resolved_sender_name = match.employer.company_name if match.employer else "HR"

    msg = await create_vacancy_chat_message(
        db,
        match_id=match.id,
        sender_side=actor_side,
        sender_user_id=actor_user_id,
        sender_recruiter_id=actor_recruiter_id,
        sender_name=resolved_sender_name[:100] if resolved_sender_name else None,
        text=clean_text,
        msg_type="text",
        is_read_by_candidate=(actor_side == "candidate"),
        is_read_by_hr=(actor_side == "hr"),
    )
    await db.commit()
    await db.refresh(msg)

    if actor_side == "candidate" and actor_user_id is not None:
        try:
            await track_daily_quest_event(db, actor_user_id, "chat_1", 1)
        except Exception as exc:
            logger.debug(f"Daily quest chat_1 update failed: {exc}")

    if not is_recipient_online_in_ws:
        await _dispatch_chat_message_notification(db, match, actor_side, resolved_sender_name or "", clean_text)

    return serialize_chat_message(msg)


async def _dispatch_chat_message_notification(
    db: AsyncSession,
    match: VacancyMatch,
    sender_side: str,
    sender_name: str,
    text: str,
) -> None:
    now_ts = time.time()
    vac = match.vacancy
    title_esc = html.escape(vac.title if vac else "Вакансия")
    sender_esc = html.escape(sender_name or ("Соискатель" if sender_side == "candidate" else "HR"))
    preview = html.escape(text[:160] + ("..." if len(text) > 160 else ""))

    if sender_side == "hr":
        recipients = [match.candidate_user_id]
    else:
        recipients = await _get_hr_notification_tg_ids(db, vac) if vac else []

    for tg_id in recipients:
        throttle_key = f"{match.id}:{tg_id}"
        if now_ts - _vacancy_chat_notify_timestamps.get(throttle_key, 0.0) < _CHAT_NOTIFY_THROTTLE_SEC:
            continue
        _vacancy_chat_notify_timestamps[throttle_key] = now_ts
        await _send_tg_safe(
            tg_id,
            f"💬 <b>Новое сообщение</b> по вакансии «{title_esc}»\n"
            f"От <b>{sender_esc}</b>:\n{preview}",
            db=db,
            startapp=f"vchat_{match.id}",
            btn_text="💬 Ответить в чате",
        )


async def request_vacancy_match_telegram(
    db: AsyncSession,
    match_id: uuid.UUID,
    actor_side: str,
    *,
    actor_user_id: Optional[int] = None,
    actor_employer_id: Optional[int] = None,
    actor_recruiter_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    async with _get_domain_lock(f"vmatch_tg:{match_id}"):
        await _lock_pg_row(db, VacancyMatch, match_id)
        match = _assert_match_participant(
            await get_vacancy_match_by_id(db, match_id, populate_existing=True),
            actor_side,
            actor_user_id=actor_user_id,
            actor_employer_id=actor_employer_id,
        )
        if match.status != "active":
            raise ForbiddenError("Мэтч неактивен")

        was_my_approved = (
            bool(match.candidate_tg_approved)
            if actor_side == "candidate"
            else bool(match.hr_tg_approved)
        )
        was_already_unlocked = bool(match.is_tg_unlocked)

        match, newly_unlocked = await approve_vacancy_match_telegram(
            db, match_id, actor_side, match=match
        )
        assert match is not None

        sys_msg = None
        if newly_unlocked:
            sys_msg = await create_vacancy_chat_message(
                db,
                match_id=match.id,
                sender_side="system",
                sender_name="StudMatch",
                text="🔓 Обе стороны подтвердили обмен контактами Telegram! Контакты открыты.",
                msg_type="tg_approved",
            )
        elif not was_my_approved and not was_already_unlocked:
            who = "Кандидат" if actor_side == "candidate" else "HR"
            sys_msg = await create_vacancy_chat_message(
                db,
                match_id=match.id,
                sender_side="system",
                sender_user_id=actor_user_id,
                sender_recruiter_id=actor_recruiter_id,
                sender_name="StudMatch",
                text=f"📲 {who} предложил(а) обменяться контактами в Telegram.",
                msg_type="tg_request",
            )

        await db.commit()
        if sys_msg is not None:
            await db.refresh(sys_msg)

    vac = match.vacancy
    title_esc = html.escape(vac.title if vac else "Вакансия")
    if newly_unlocked:
        await _send_tg_safe(
            match.candidate_user_id,
            f"🔓 <b>Telegram-контакты открыты!</b>\nВакансия: «{title_esc}»",
            db=db,
            startapp=f"vchat_{match.id}",
            btn_text="💬 Перейти в чат",
        )
        if vac:
            for tg_id in await _get_hr_notification_tg_ids(db, vac):
                await _send_tg_safe(
                    tg_id,
                    f"🔓 <b>Telegram-контакты открыты!</b>\nВакансия: «{title_esc}»",
                    db=db,
                    startapp=f"vchat_{match.id}",
                    btn_text="💬 Перейти в чат",
                )
    elif not was_my_approved and not was_already_unlocked:
        if actor_side == "hr":
            await _send_tg_safe(
                match.candidate_user_id,
                f"📲 HR компании по вакансии «{title_esc}» предлагает обменяться Telegram.",
                db=db,
                startapp=f"vchat_{match.id}",
                btn_text="📲 Подтвердить в чате",
            )
        elif vac:
            for tg_id in await _get_hr_notification_tg_ids(db, vac):
                await _send_tg_safe(
                    tg_id,
                    f"📲 Кандидат по вакансии «{title_esc}» предлагает обменяться Telegram.",
                    db=db,
                    startapp=f"vchat_{match.id}",
                    btn_text="📲 Подтвердить в чате",
                )

    unlocked = match.is_tg_unlocked
    cand = match.candidate_user
    emp = match.employer
    priv = cand.privacy if cand else None
    hide_email = bool(priv and priv.hide_email)

    partner_tg_username = None
    if unlocked:
        partner_tg_username = (
            cand.tg_username if actor_side == "hr" else (emp.tg_contact if emp else None)
        )

    return {
        "is_tg_unlocked": unlocked,
        "newly_unlocked": newly_unlocked,
        "candidate_tg_approved": bool(match.candidate_tg_approved),
        "hr_tg_approved": bool(match.hr_tg_approved),
        "my_tg_approved": (
            bool(match.hr_tg_approved) if actor_side == "hr" else bool(match.candidate_tg_approved)
        ),
        "partner_tg_approved": (
            bool(match.candidate_tg_approved) if actor_side == "hr" else bool(match.hr_tg_approved)
        ),
        "partner_tg_username": partner_tg_username,
        "candidate_tg_username": cand.tg_username if (unlocked and cand) else None,
        "candidate_email": cand.email if (unlocked and cand and not hide_email) else None,
        "employer_tg_contact": emp.tg_contact if (unlocked and emp) else None,
        "system_message": serialize_chat_message(sys_msg) if sys_msg is not None else None,
    }


async def unmatch_vacancy_match_for_actor(
    db: AsyncSession,
    match_id: uuid.UUID,
    actor_side: str,
    *,
    actor_user_id: Optional[int] = None,
    actor_employer_id: Optional[int] = None,
) -> bool:
    _assert_match_participant(
        await get_vacancy_match_by_id(db, match_id),
        actor_side,
        actor_user_id=actor_user_id,
        actor_employer_id=actor_employer_id,
    )
    return await unmatch_vacancy_match(db, match_id)


async def notify_kanban_stage_change(
    db: AsyncSession,
    access: EmployerProfileAccess,
    new_status: str,
    *,
    notify_message: Optional[str] = None,
    send_telegram: bool = True,
) -> Optional[Dict[str, Any]]:
    if (
        not access
        or access.source != "vacancy_match"
        or not access.vacancy_match_id
        or new_status not in ("screening", "interview", "offer", "hired", "rejected")
    ):
        return None
    match = await get_vacancy_match_by_id(db, access.vacancy_match_id)
    if not match or match.status != "active":
        return None

    label = STAGE_LABELS_RU.get(new_status, new_status)
    clean_note = (notify_message or "").strip()[:300] or None
    chat_text = f"📌 Этап отклика изменён: {label}"
    if clean_note:
        chat_text += f"\n💬 {clean_note}"

    msg = await create_vacancy_chat_message(
        db,
        match_id=access.vacancy_match_id,
        sender_side="system",
        sender_name="StudMatch",
        text=chat_text,
        msg_type="system",
    )
    await db.commit()
    await db.refresh(msg)
    serialized = serialize_chat_message(msg)

    if send_telegram and match.candidate_user_id:
        company_name = match.employer.company_name if match.employer else "Компания"
        vac_title = match.vacancy.title if match.vacancy else "Вакансия"
        note_html = f"\n\n💬 <i>{html.escape(clean_note)}</i>" if clean_note else ""
        tg_text = (
            f"📌 <b>Обновление по вашему отклику!</b>\n\n"
            f"🏢 {html.escape(company_name)} — <b>{html.escape(vac_title)}</b>\n"
            f"Новый этап: <b>{html.escape(label)}</b>{note_html}"
        )
        await _send_tg_safe(
            match.candidate_user_id,
            tg_text,
            db=db,
            startapp=f"vchat_{match.id}",
            btn_text="💬 Открыть чат",
        )

    return serialized


async def update_vacancy_match_stage(
    db: AsyncSession,
    match_id: uuid.UUID,
    employer_id: int,
    stage: str,
    *,
    notify_student: bool = False,
    notify_message: Optional[str] = None,
) -> Dict[str, Any]:
    match = _assert_match_participant(
        await get_vacancy_match_by_id(db, match_id),
        "hr",
        actor_employer_id=employer_id,
    )
    if match.status != "active":
        raise ForbiddenError("Мэтч неактивен")

    clean_stage = str(stage or "").strip().lower()
    if clean_stage not in VALID_KANBAN_STAGES:
        raise ValidationError(f"Недопустимый этап воронки: {stage}")

    match_id_str = str(match.id)
    acc = await get_employer_access_by_match(db, match.id)
    access_id_str = str(acc.id) if acc else None
    sys_msg: Optional[Dict[str, Any]] = None

    if acc is not None:
        prev_status = acc.status
        acc.status = clean_stage
        if notify_student and prev_status != clean_stage:
            sys_msg = await notify_kanban_stage_change(
                db,
                acc,
                clean_stage,
                notify_message=notify_message,
                send_telegram=True,
            )
        if sys_msg is None:
            await db.commit()
        await db.refresh(acc)

    return {
        "match_id": match_id_str,
        "kanban_status": clean_stage,
        "access_id": access_id_str,
        "notified": bool(sys_msg is not None),
        "notified_student": bool(sys_msg is not None),
        "system_message": sys_msg,
    }


# ─────────────────────────────────────────────────────────────
# Аналитика воронки найма по вакансиям (HR и Admin)
# ─────────────────────────────────────────────────────────────
def _compute_median_hours(durations_sec: List[float]) -> Optional[float]:
    if not durations_sec:
        return None
    s = sorted(durations_sec)
    n = len(s)
    mid = n // 2
    med_sec = s[mid] if n % 2 == 1 else (s[mid - 1] + s[mid]) / 2.0
    return round(med_sec / 3600.0, 1)


def _normalize_kanban_stage_bucket(status: Optional[str]) -> str:
    st = str(status or "new").strip().lower()
    if st in ("active", ""):
        return "new"
    if st == "suitable":
        return "interview"
    if st in ("new", "screening", "interview", "offer", "hired", "rejected", "archived"):
        return st
    return "new"


@dataclass
class _FunnelEvents:
    swipes: List[VacancySwipe]
    matches: List[VacancyMatch]
    first_likes: Dict[Tuple[uuid.UUID, int], datetime]
    new_pairs: Counter[uuid.UUID]
    converted: Counter[uuid.UUID]

    def conversion(self, vacancy_id: Optional[uuid.UUID] = None) -> Dict[str, Any]:
        total = self.new_pairs[vacancy_id] if vacancy_id is not None else sum(self.new_pairs.values())
        hits = self.converted[vacancy_id] if vacancy_id is not None else sum(self.converted.values())
        return {
            "first_like_pairs": total,
            "converted_pairs": hits,
            "match_rate_pct": round(100.0 * hits / total, 1) if total else 0.0,
        }


async def _funnel_events(
    db: AsyncSession, days: int, now_utc: datetime, vacancy_ids: Optional[List[uuid.UUID]] = None,
) -> _FunnelEvents:
    """События за календарные дни МСК и конверсия пар с первым лайком за эти дни."""
    msk = timezone(timedelta(hours=3))
    today = now_utc.astimezone(msk).replace(hour=0, minute=0, second=0, microsecond=0)
    cutoff = (today - timedelta(days=days - 1)).astimezone(timezone.utc)
    swipe_query = select(VacancySwipe).where(VacancySwipe.created_at.between(cutoff, now_utc))
    match_query = select(VacancyMatch).where(VacancyMatch.created_at.between(cutoff, now_utc))
    if vacancy_ids is not None:
        swipe_query = swipe_query.where(VacancySwipe.vacancy_id.in_(vacancy_ids))
        match_query = match_query.where(VacancyMatch.vacancy_id.in_(vacancy_ids))
    swipes = list((await db.scalars(swipe_query)).all())
    matches = list((await db.scalars(match_query)).all())

    # Первый лайк ищем за всю историю, но только для пар с активностью в окне.
    # UNION устраняет дубли, включая два лайка и мэтч одной и той же пары.
    pairs = swipe_query.where(VacancySwipe.action == "like").with_only_columns(
        VacancySwipe.vacancy_id, VacancySwipe.candidate_user_id,
    ).union(match_query.with_only_columns(
        VacancyMatch.vacancy_id, VacancyMatch.candidate_user_id,
    )).subquery()
    first_rows = await db.execute(
        select(VacancySwipe.vacancy_id, VacancySwipe.candidate_user_id, func.min(VacancySwipe.created_at))
        .join(pairs, and_(
            VacancySwipe.vacancy_id == pairs.c.vacancy_id,
            VacancySwipe.candidate_user_id == pairs.c.candidate_user_id,
        ))
        .where(VacancySwipe.action == "like", VacancySwipe.created_at <= now_utc)
        .group_by(VacancySwipe.vacancy_id, VacancySwipe.candidate_user_id)
    )
    matched = {(m.vacancy_id, m.candidate_user_id) for m in matches}
    events = _FunnelEvents(swipes, matches, {}, Counter(), Counter())
    for vid, uid, first_at in first_rows:
        first = _to_utc_aware(first_at)
        if first is None:
            continue
        events.first_likes[vid, uid] = first
        if first >= cutoff:
            events.new_pairs[vid] += 1
            if (vid, uid) in matched:
                events.converted[vid] += 1
    return events


async def get_employer_funnel_analytics(
    db: AsyncSession,
    employer_id: int,
    *,
    days: int = 30,
    vacancy_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    clean_days = 30 if days not in (7, 30, 90) else days
    now_utc = datetime.now(timezone.utc)

    vacancies = await list_employer_vacancies(db, employer_id)
    if vacancy_id is not None:
        vacancies = [v for v in vacancies if v.id == vacancy_id]
    vac_ids = [v.id for v in vacancies]

    stage_keys = ("new", "screening", "interview", "offer", "hired", "rejected", "archived")
    empty_stages = {k: 0 for k in stage_keys}

    if not vac_ids:
        return {
            "days": clean_days,
            "vacancy_id": str(vacancy_id) if vacancy_id else None,
            "summary": {
                "vacancies_total": 0,
                "active_vacancies": 0,
                "candidate_likes": 0,
                "candidate_skips": 0,
                "hr_likes": 0,
                "hr_skips": 0,
                "matches_count": 0,
                "tg_unlocked_count": 0,
                "first_like_pairs": 0,
                "converted_pairs": 0,
                "match_rate_pct": 0.0,
                "interview_rate_pct": 0.0,
                "offer_rate_pct": 0.0,
                "hire_rate_pct": 0.0,
                "median_match_hours": None,
                "stages": dict(empty_stages),
            },
            "per_vacancy": [],
            "daily_series": [],
        }

    events = await _funnel_events(db, clean_days, now_utc, vac_ids)
    swipes, matches = events.swipes, events.matches

    access_res = await db.execute(
        select(EmployerProfileAccess).where(
            EmployerProfileAccess.employer_id == employer_id,
            EmployerProfileAccess.vacancy_id.in_(vac_ids),
            EmployerProfileAccess.source == "vacancy_match",
        )
    )
    accesses = list(access_res.scalars().all())
    access_by_match = {a.vacancy_match_id: a for a in accesses if a.vacancy_match_id}

    per_vac_map: Dict[uuid.UUID, Dict[str, Any]] = {}
    for v in vacancies:
        per_vac_map[v.id] = {
            "vacancy_id": str(v.id),
            "title": v.title,
            "status": v.status,
            "direction": v.direction,
            "work_format": v.work_format,
            "candidate_likes": 0,
            "candidate_skips": 0,
            "hr_likes": 0,
            "hr_skips": 0,
            "matches_count": 0,
            "tg_unlocked_count": 0,
            "stages": dict(empty_stages),
        }

    summary_stages = dict(empty_stages)
    cand_likes = cand_skips = hr_likes = hr_skips = 0
    daily_buckets: Dict[str, Dict[str, int]] = {}
    for offset in range(clean_days - 1, -1, -1):
        d_str = (now_utc + timedelta(hours=3) - timedelta(days=offset)).strftime("%Y-%m-%d")
        daily_buckets[d_str] = {"date": d_str, "candidate_likes": 0, "hr_likes": 0, "matches": 0}

    for sw in swipes:
        bucket = per_vac_map.get(sw.vacancy_id)
        d_str = _msk_today_str(sw.created_at) if sw.created_at else None
        if sw.actor_side == "candidate":
            if sw.action == "like":
                cand_likes += 1
                if bucket:
                    bucket["candidate_likes"] += 1
                if d_str and d_str in daily_buckets:
                    daily_buckets[d_str]["candidate_likes"] += 1
            elif sw.action == "skip":
                cand_skips += 1
                if bucket:
                    bucket["candidate_skips"] += 1
        elif sw.actor_side == "hr":
            if sw.action == "like":
                hr_likes += 1
                if bucket:
                    bucket["hr_likes"] += 1
                if d_str and d_str in daily_buckets:
                    daily_buckets[d_str]["hr_likes"] += 1
            elif sw.action == "skip":
                hr_skips += 1
                if bucket:
                    bucket["hr_skips"] += 1

    match_durations: List[float] = []
    tg_unlocked_total = 0

    for m in matches:
        bucket = per_vac_map.get(m.vacancy_id)
        if bucket:
            bucket["matches_count"] += 1
        d_str = _msk_today_str(m.created_at) if m.created_at else None
        if d_str and d_str in daily_buckets:
            daily_buckets[d_str]["matches"] += 1

        if m.is_tg_unlocked:
            tg_unlocked_total += 1
            if bucket:
                bucket["tg_unlocked_count"] += 1

        acc = access_by_match.get(m.id)
        st_bucket = _normalize_kanban_stage_bucket(acc.status if acc else "new")
        summary_stages[st_bucket] += 1
        if bucket:
            bucket["stages"][st_bucket] += 1

        first_dt = events.first_likes.get((m.vacancy_id, m.candidate_user_id))
        match_dt = _to_utc_aware(m.created_at)
        if first_dt and match_dt and match_dt >= first_dt:
            match_durations.append((match_dt - first_dt).total_seconds())

    matches_total = len(matches)

    reached_interview = (
        summary_stages["interview"] + summary_stages["offer"] + summary_stages["hired"]
    )
    reached_offer = summary_stages["offer"] + summary_stages["hired"]
    hired_count = summary_stages["hired"]

    per_vacancy_list: List[Dict[str, Any]] = []
    for vid, row in per_vac_map.items():
        row.update(events.conversion(vid))
        v_matches = row["matches_count"]
        v_st = row["stages"]
        row["interview_count"] = v_st["interview"] + v_st["offer"] + v_st["hired"]
        row["offer_count"] = v_st["offer"] + v_st["hired"]
        row["hired_count"] = v_st["hired"]
        row["hire_rate_pct"] = (
            round((v_st["hired"] / v_matches) * 100.0, 1) if v_matches > 0 else 0.0
        )
        per_vacancy_list.append(row)

    per_vacancy_list.sort(
        key=lambda r: (r["matches_count"], r["candidate_likes"] + r["hr_likes"]),
        reverse=True,
    )

    return {
        "days": clean_days,
        "vacancy_id": str(vacancy_id) if vacancy_id else None,
        "summary": {
            "vacancies_total": len(vacancies),
            "active_vacancies": sum(1 for v in vacancies if v.status == "active"),
            "candidate_likes": cand_likes,
            "candidate_skips": cand_skips,
            "hr_likes": hr_likes,
            "hr_skips": hr_skips,
            "matches_count": matches_total,
            "tg_unlocked_count": tg_unlocked_total,
            **events.conversion(),
            "interview_rate_pct": (
                round((reached_interview / matches_total) * 100.0, 1) if matches_total > 0 else 0.0
            ),
            "offer_rate_pct": (
                round((reached_offer / matches_total) * 100.0, 1) if matches_total > 0 else 0.0
            ),
            "hire_rate_pct": (
                round((hired_count / matches_total) * 100.0, 1) if matches_total > 0 else 0.0
            ),
            "median_match_hours": _compute_median_hours(match_durations),
            "stages": summary_stages,
        },
        "per_vacancy": per_vacancy_list,
        "daily_series": list(daily_buckets.values()),
    }


async def get_admin_hr_funnel_analytics(
    db: AsyncSession, *, days: int = 30
) -> Dict[str, Any]:
    clean_days = 30 if days not in (7, 30, 90) else days
    events = await _funnel_events(db, clean_days, datetime.now(timezone.utc))
    swipes, matches = events.swipes, events.matches

    match_ids = [m.id for m in matches]
    access_by_match: Dict[uuid.UUID, EmployerProfileAccess] = {}
    if match_ids:
        acc_res = await db.execute(
            select(EmployerProfileAccess).where(
                EmployerProfileAccess.vacancy_match_id.in_(match_ids)
            )
        )
        for a in acc_res.scalars().all():
            if a.vacancy_match_id:
                access_by_match[a.vacancy_match_id] = a

    cand_likes = sum(1 for s in swipes if s.actor_side == "candidate" and s.action == "like")
    hr_likes = sum(1 for s in swipes if s.actor_side == "hr" and s.action == "like")
    matches_count = len(matches)
    tg_unlocked = sum(1 for m in matches if m.is_tg_unlocked)

    stages = {k: 0 for k in ("new", "screening", "interview", "offer", "hired", "rejected", "archived")}
    for m in matches:
        acc = access_by_match.get(m.id)
        stages[_normalize_kanban_stage_bucket(acc.status if acc else "new")] += 1

    interviews = stages["interview"] + stages["offer"] + stages["hired"]
    offers = stages["offer"] + stages["hired"]

    return {
        "days": clean_days,
        "candidate_likes": cand_likes,
        "hr_likes": hr_likes,
        "matches_count": matches_count,
        "tg_unlocked_count": tg_unlocked,
        "interviews_count": interviews,
        "offers_count": offers,
        "hired_count": stages["hired"],
        **events.conversion(),
        "hire_rate_pct": round((stages["hired"] / matches_count) * 100.0, 1) if matches_count > 0 else 0.0,
        "stages": stages,
    }


async def report_vacancy(
    db: AsyncSession,
    vacancy_id: uuid.UUID,
    reporter_user_id: int,
    reason: str,
) -> VacancyReport:
    vacancy = await get_vacancy_by_id(db, vacancy_id)
    if not vacancy:
        raise NotFoundError("Вакансия не найдена")
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ValidationError("Укажите причину жалобы")
    return await create_vacancy_report_atomic(
        db, vacancy_id=vacancy_id, reporter_user_id=reporter_user_id, reason=clean_reason
    )


async def notify_admins_quota_request(
    db: AsyncSession, employer: Employer, message: Optional[str] = None
) -> int:
    quota = await get_employer_vacancy_quota_status(db, employer)
    note_part = f"\n💬 Комментарий: {html.escape(message.strip())}" if (message and message.strip()) else ""
    text = (
        f"📈 <b>Запрос расширения тарифа HR</b>\n"
        f"🏢 Компания: <b>{html.escape(employer.company_name)}</b> (ID {employer.id})\n"
        f"📦 Тариф: {html.escape(quota['tariff_name'])} | Вакансии: {quota['used']}/{quota['limit']}"
        f"{note_part}"
    )
    sent = 0
    for admin_tg_id in settings.admin_ids:
        await _send_tg_safe(admin_tg_id, text, db=db)
        sent += 1
    return sent
