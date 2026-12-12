"""
Доменный сервис саморегистрации компаний / HR с модерацией администратором.
Поддерживает подачу заявок с веба (/employer/register) и из Telegram Mini App (/api/webapp/hr/register).
"""
from __future__ import annotations

import html
import logging
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from bot.config import settings
from database.models import (
    Admin,
    Employer,
    EmployerInviteToken,
    EmployerRecruiter,
    EmployerRegistrationRequest,
    User,
)
from database.vacancy_crud import get_employer_by_login, upsert_recruiter_link
from services.vacancy_matching import (
    ConflictError,
    NotFoundError,
    ValidationError,
    _get_domain_lock,
    _safe_int_setting,
    _send_tg_safe,
)
from web.dependencies import hash_password, validate_password_strength

logger = logging.getLogger(__name__)

_LOGIN_RE = re.compile(r"^[a-z0-9_.-]{3,64}$")
_INN_RE = re.compile(r"^\d{10}(\d{2})?$")


def _clean_http_url(raw: Optional[str]) -> Optional[str]:
    if not raw or not str(raw).strip():
        return None
    val = str(raw).strip()[:200]
    low = val.lower()
    if low.startswith(("javascript:", "data:", "vbscript:", "file:")):
        raise ValidationError("Недопустимый URL сайта компании")
    if not (low.startswith("http://") or low.startswith("https://")):
        val = f"https://{val}"
    parsed = urlparse(val)
    if parsed.scheme not in ("http", "https") or not parsed.netloc or "." not in parsed.netloc:
        raise ValidationError("Укажите корректный URL сайта компании (например, https://company.ru)")
    return val[:200]


def serialize_registration_request(req: EmployerRegistrationRequest) -> Dict[str, Any]:
    return {
        "id": str(req.id),
        "company_name": req.company_name,
        "inn": req.inn,
        "website": req.website,
        "company_description": req.company_description,
        "contact_name": req.contact_name,
        "contact_email": req.contact_email,
        "tg_contact": req.tg_contact,
        "desired_login": req.desired_login,
        "applicant_tg_user_id": req.applicant_tg_user_id,
        "source": req.source,
        "status": req.status,
        "moderation_note": req.moderation_note,
        "created_employer_id": req.created_employer_id,
        "created_at": req.created_at.isoformat() if req.created_at else None,
        "reviewed_at": req.reviewed_at.isoformat() if req.reviewed_at else None,
    }


async def submit_employer_registration(
    db: AsyncSession,
    *,
    company_name: str,
    contact_name: str,
    desired_login: str,
    password: str,
    inn: Optional[str] = None,
    website: Optional[str] = None,
    company_description: Optional[str] = None,
    contact_email: Optional[str] = None,
    tg_contact: Optional[str] = None,
    applicant_tg_user_id: Optional[int] = None,
    source: str = "web",
) -> EmployerRegistrationRequest:
    clean_company = str(company_name or "").strip()[:200]
    clean_contact = str(contact_name or "").strip()[:100]
    clean_login = str(desired_login or "").strip().lower()
    clean_source = "webapp" if source == "webapp" else "web"

    if len(clean_company) < 2:
        raise ValidationError("Укажите название компании (минимум 2 символа)")
    if len(clean_contact) < 2:
        raise ValidationError("Укажите контактное имя рекрутера")
    if not _LOGIN_RE.match(clean_login):
        raise ValidationError("Логин должен содержать 3–64 символа: латиница a–z, цифры, _, ., -")

    ok_pwd, pwd_err = validate_password_strength(password)
    if not ok_pwd:
        raise ValidationError(pwd_err or "Слабый пароль")

    clean_inn: Optional[str] = None
    if inn and str(inn).strip():
        clean_inn = re.sub(r"\s+", "", str(inn).strip())
        if not _INN_RE.match(clean_inn):
            raise ValidationError("ИНН должен содержать 10 или 12 цифр")

    clean_website = _clean_http_url(website)
    clean_email = str(contact_email or "").strip()[:255] or None
    if clean_email and ("@" not in clean_email or "." not in clean_email.split("@")[-1]):
        raise ValidationError("Некорректный формат email")

    clean_tg = str(tg_contact or "").strip()[:100] or None
    if clean_tg:
        clean_tg = clean_tg.lstrip("@")
    clean_desc = str(company_description or "").strip()[:2000] or None

    async with _get_domain_lock("employer_reg_submit"):
        existing_emp = await get_employer_by_login(db, clean_login)
        if existing_emp is not None:
            raise ConflictError("Работодатель с таким логином уже зарегистрирован", code="LOGIN_TAKEN")

        pending_same_login = await db.scalar(
            select(EmployerRegistrationRequest.id).where(
                func.lower(EmployerRegistrationRequest.desired_login) == clean_login,
                EmployerRegistrationRequest.status == "pending",
            )
        )
        if pending_same_login is not None:
            raise ConflictError("Заявка с таким логином уже находится на модерации", code="LOGIN_PENDING")

        if applicant_tg_user_id is not None:
            pending_user_req = await db.scalar(
                select(EmployerRegistrationRequest.id).where(
                    EmployerRegistrationRequest.applicant_tg_user_id == applicant_tg_user_id,
                    EmployerRegistrationRequest.status == "pending",
                )
            )
            if pending_user_req is not None:
                raise ConflictError("У вас уже есть активная заявка на рассмотрении", code="REGISTRATION_PENDING")

        req_obj = EmployerRegistrationRequest(
            id=uuid.uuid4(),
            company_name=clean_company,
            inn=clean_inn,
            website=clean_website,
            company_description=clean_desc,
            contact_name=clean_contact,
            contact_email=clean_email,
            tg_contact=clean_tg,
            desired_login=clean_login,
            password_hash=hash_password(password),
            applicant_tg_user_id=applicant_tg_user_id,
            source=clean_source,
            status="pending",
        )
        db.add(req_obj)
        await db.commit()
        await db.refresh(req_obj)

    # Best-effort уведомление админам в Telegram
    try:
        admin_res = await db.execute(
            select(Admin).where(Admin.tg_user_id.isnot(None), Admin.is_active == True)
        )
        target_ids = {adm.tg_user_id for adm in admin_res.scalars().all() if adm.tg_user_id}
        if settings.SUPERADMIN_ID:
            target_ids.add(settings.SUPERADMIN_ID)
        msg = (
            f"🏢 <b>Новая заявка на регистрацию компании (HR)!</b>\n\n"
            f"Название: <b>{html.escape(clean_company)}</b>\n"
            f"Контакт: {html.escape(clean_contact)} (логин: <code>{html.escape(clean_login)}</code>)\n"
            f"Источник: {clean_source}\n\n"
            f"👉 Проверьте заявку в разделе <b>/admin/employers</b>."
        )
        for chat_id in target_ids:
            await _send_tg_safe(chat_id, msg, db=db)
    except Exception as exc:
        logger.debug(f"Admin registration notification skipped: {exc}")

    return req_obj


async def list_employer_registrations(
    db: AsyncSession, status: Optional[str] = None, limit: int = 100
) -> List[EmployerRegistrationRequest]:
    stmt = (
        select(EmployerRegistrationRequest)
        .options(
            selectinload(EmployerRegistrationRequest.applicant_user),
            selectinload(EmployerRegistrationRequest.created_employer),
        )
        .order_by(EmployerRegistrationRequest.created_at.desc())
        .limit(limit)
    )
    if status and status in ("pending", "approved", "rejected"):
        stmt = stmt.where(EmployerRegistrationRequest.status == status)
    res = await db.execute(stmt)
    return list(res.scalars().all())


async def get_latest_registration_for_tg_user(
    db: AsyncSession, tg_user_id: int
) -> Optional[EmployerRegistrationRequest]:
    res = await db.execute(
        select(EmployerRegistrationRequest)
        .where(EmployerRegistrationRequest.applicant_tg_user_id == tg_user_id)
        .order_by(EmployerRegistrationRequest.created_at.desc())
        .limit(1)
    )
    return res.scalar_one_or_none()


async def approve_employer_registration(
    db: AsyncSession,
    *,
    request_id: uuid.UUID,
    admin_id: int,
    moderation_note: Optional[str] = None,
) -> Dict[str, Any]:
    async with _get_domain_lock(f"emp_reg_review:{request_id}"):
        req_obj = await db.scalar(
            select(EmployerRegistrationRequest).where(EmployerRegistrationRequest.id == request_id)
        )
        if req_obj is None:
            raise NotFoundError("Заявка на регистрацию не найдена")
        if req_obj.status != "pending":
            raise ConflictError("Заявка уже обработана", code="ALREADY_REVIEWED")

        existing_emp = await get_employer_by_login(db, req_obj.desired_login)
        if existing_emp is not None:
            raise ConflictError(
                f"Логин '{req_obj.desired_login}' уже занят другим работодателем",
                code="LOGIN_TAKEN",
            )

        default_vacancies = await _safe_int_setting("default_hr_max_active_vacancies", 3)
        default_likes = await _safe_int_setting("default_hr_daily_likes_limit", 30)

        max_id = await db.scalar(select(func.max(Employer.id))) or 0
        next_id = int(max_id) + 1

        employer = Employer(
            id=next_id,
            company_name=req_obj.company_name,
            contact_name=req_obj.contact_name,
            login=req_obj.desired_login,
            password_hash=req_obj.password_hash,
            company_description=req_obj.company_description,
            tg_contact=req_obj.tg_contact,
            website=req_obj.website,
            max_active_vacancies=default_vacancies,
            daily_likes_limit=default_likes,
            tariff_name="free",
            created_by=admin_id,
            is_active=True,
        )
        db.add(employer)
        await db.flush()

        # Генерируем одноразовый инвайт-токен
        invite = EmployerInviteToken(
            id=uuid.uuid4(),
            employer_id=employer.id,
            token=secrets.token_urlsafe(18),
            created_by_admin_id=admin_id,
            max_uses=3,
            uses_count=0,
            expires_at=datetime.now(timezone.utc) + timedelta(days=14),
            is_active=True,
        )
        db.add(invite)

        linked_recruiter: Optional[EmployerRecruiter] = None
        if req_obj.applicant_tg_user_id:
            applicant_user = await db.scalar(
                select(User).where(User.id == req_obj.applicant_tg_user_id)
            )
            if applicant_user is not None:
                linked_recruiter = await upsert_recruiter_link(
                    db,
                    employer_id=employer.id,
                    tg_user_id=req_obj.applicant_tg_user_id,
                    display_name=req_obj.contact_name,
                    role="owner",
                    linked_via="self_register",
                )

        req_obj.status = "approved"
        req_obj.moderation_note = str(moderation_note or "").strip()[:1000] or None
        req_obj.reviewed_by_admin_id = admin_id
        req_obj.reviewed_at = datetime.now(timezone.utc)
        req_obj.created_employer_id = employer.id

        await db.commit()
        await db.refresh(employer)
        await db.refresh(req_obj)

        try:
            await db.execute(text("SELECT setval('employers_id_seq', (SELECT MAX(id) FROM employers))"))
            await db.commit()
        except Exception:
            pass

    if req_obj.applicant_tg_user_id:
        await _send_tg_safe(
            req_obj.applicant_tg_user_id,
            f"🎉 <b>Заявка компании «{html.escape(employer.company_name)}» одобрена!</b>\n\n"
            f"Ваш кабинет HR активирован, а ваш Telegram-аккаунт уже привязан к компании.\n"
            f"Логин веб-кабинета: <code>{html.escape(employer.login)}</code>\n\n"
            f"Откройте Mini App и переключитесь в режим HR, чтобы публиковать вакансии и свайпать кандидатов!",
            db=db,
            startapp="hr_home",
            btn_text="💼 Открыть HR-кабинет",
        )

    return {
        "registration": req_obj,
        "employer": employer,
        "invite_token": invite.token,
        "recruiter": linked_recruiter,
    }


async def reject_employer_registration(
    db: AsyncSession,
    *,
    request_id: uuid.UUID,
    admin_id: int,
    moderation_note: Optional[str] = None,
) -> EmployerRegistrationRequest:
    async with _get_domain_lock(f"emp_reg_review:{request_id}"):
        req_obj = await db.scalar(
            select(EmployerRegistrationRequest).where(EmployerRegistrationRequest.id == request_id)
        )
        if req_obj is None:
            raise NotFoundError("Заявка на регистрацию не найдена")
        if req_obj.status != "pending":
            raise ConflictError("Заявка уже обработана", code="ALREADY_REVIEWED")

        clean_note = str(moderation_note or "").strip()[:1000] or None
        req_obj.status = "rejected"
        req_obj.moderation_note = clean_note
        req_obj.reviewed_by_admin_id = admin_id
        req_obj.reviewed_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(req_obj)

    if req_obj.applicant_tg_user_id:
        reason_line = f"\nПричина: <i>{html.escape(clean_note)}</i>" if clean_note else ""
        await _send_tg_safe(
            req_obj.applicant_tg_user_id,
            f"❌ <b>Заявка компании «{html.escape(req_obj.company_name)}» отклонена.</b>{reason_line}",
            db=db,
        )

    return req_obj
