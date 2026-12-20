"""
Единый REST + WebSocket API роутер для двустороннего мэтчинга «Вакансии (HR) ↔ Соискатели».
Тонкий адаптер поверх services/vacancy_matching.py, database/vacancy_crud.py и web/services/vacancy_ws.py.
"""
import asyncio
import logging
import os
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple, Union

import aiofiles
from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request, WebSocket
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database import visibility
from database.crud import get_user, update_user_last_active
from database.models import Admin, EmployerProfileAccess, VacancyMatch
from database.vacancy_crud import (
    delete_vacancy_row,
    get_recruiter_link,
    get_total_unread_hr_messages_count,
    get_vacancy_by_id,
    get_vacancy_match_by_id,
    get_vacancy_stats_map,
    list_employer_vacancies,
)
from services.hr_billing import (
    check_hr_payment_status,
    create_hr_payment,
    get_purchasable_hr_tariffs,
    list_employer_payments,
    _serialize_hr_payment,
)
from services.hr_registration import (
    get_latest_registration_for_tg_user,
    serialize_registration_request,
    submit_employer_registration,
)
from services.vacancy_matching import (
    ForbiddenError,
    HRContext,
    InvalidCredentialsError,
    NotFoundError,
    VacancyDomainError,
    change_vacancy_status,
    create_vacancy,
    delete_vacancy,
    get_candidates_feed_for_vacancy,
    get_employer_funnel_analytics,
    get_employer_vacancy_quota_status,
    get_hr_daily_likes_status,
    get_hr_profiles_for_user,
    get_matches_for_actor,
    get_vacancies_feed_for_student,
    get_vacancy_match_messages_for_actor,
    link_recruiter_by_credentials,
    link_recruiter_by_invite,
    notify_admins_quota_request,
    perform_vacancy_swipe,
    report_vacancy,
    request_vacancy_match_telegram,
    resolve_hr_context,
    send_vacancy_chat_message,
    serialize_hr_vacancy,
    unlink_recruiter,
    unmatch_vacancy_match_for_actor,
    update_vacancy,
    update_vacancy_match_stage,
)
from web.dependencies import (
    check_login_rate_limit,
    clear_login_failures,
    decode_token,
    get_client_ip,
    get_db,
    is_token_revoked,
    record_login_failure,
)
from web.routers.webapp import get_current_student
from web.services.vacancy_ws import vacancy_chat_manager, vacancy_chat_websocket_endpoint

logger = logging.getLogger(__name__)

router = APIRouter()


# ─────────────────────────────────────────────────────────────
# Вспомогательные функции и схемы
# ─────────────────────────────────────────────────────────────
def _domain_error_response(exc: VacancyDomainError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content=exc.to_dict())


def _parse_uuid(raw: str, label: str = "ID") -> uuid.UUID:
    try:
        return uuid.UUID(str(raw).strip())
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(status_code=400, detail=f"Некорректный {label}")


def _serialize_recruiter(rec: Any) -> Dict[str, Any]:
    return {
        "id": str(rec.id),
        "employer_id": rec.employer_id,
        "tg_user_id": rec.tg_user_id,
        "display_name": rec.display_name,
        "role": rec.role,
        "linked_via": rec.linked_via,
        "is_active": bool(rec.is_active),
    }


def _serialize_employer_brief(emp: Any) -> Dict[str, Any]:
    return {
        "id": emp.id,
        "company_name": emp.company_name,
        "logo_url": emp.logo_url,
        "tariff_name": emp.tariff_name,
    }


def _extract_auth_token(
    request: Request,
    authorization: Optional[str],
    *,
    prefer_student_cookie: bool = False,
) -> Optional[str]:
    if authorization and authorization.strip().lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
        if token:
            return token
    if prefer_student_cookie:
        return request.cookies.get("student_token") or request.cookies.get("employer_token")
    return request.cookies.get("employer_token") or request.cookies.get("student_token")


async def _resolve_hr_context_or_raise(
    request: Request,
    authorization: Optional[str],
    x_employer_id: Optional[int],
    employer_id: Optional[int],
    db: AsyncSession,
) -> HRContext:
    token = _extract_auth_token(request, authorization, prefer_student_cookie=False)
    if not token:
        raise HTTPException(status_code=401, detail="Требуется авторизация HR или привязанного рекрутера")

    payload = decode_token(token)
    if payload and 'user_id' in payload:
        from web.services.mini_sessions import require_session
        await require_session(db, payload)
    if not payload:
        raise HTTPException(status_code=401, detail="Неверный или истёкший токен")

    if "employer_id" in payload:
        try:
            emp_id = int(payload["employer_id"])
        except (TypeError, ValueError):
            raise HTTPException(status_code=401, detail="Неверный токен")
        if await is_token_revoked(payload, "employer", emp_id):
            raise HTTPException(status_code=401, detail="Сессия работодателя отозвана")
        return await resolve_hr_context(db, employer_id=emp_id)

    if "user_id" in payload:
        try:
            uid = int(payload["user_id"])
        except (TypeError, ValueError):
            raise HTTPException(status_code=401, detail="Неверный токен")
        user = await get_user(db, uid)
        if not user or not user.is_active or user.deactivated:
            raise HTTPException(status_code=401, detail="Пользователь заблокирован или не найден")
        await update_user_last_active(db, user.id)
        req_emp_id = x_employer_id if x_employer_id is not None else employer_id
        return await resolve_hr_context(
            db,
            user_id=user.id,
            requested_employer_id=req_emp_id,
        )

    raise HTTPException(status_code=401, detail="Неверный токен")


class _HRAuthParams:
    def __init__(
        self,
        request: Request,
        authorization: Optional[str] = Header(None),
        x_employer_id: Optional[int] = Header(None, alias="X-Employer-Id"),
        employer_id: Optional[int] = Query(None),
    ):
        self.request = request
        self.authorization = authorization
        self.x_employer_id = x_employer_id
        self.employer_id = employer_id


async def _resolve_match_actor(
    match_id_raw: str,
    request: Request,
    role: Optional[str],
    as_role: Optional[str],
    employer_id: Optional[int],
    x_employer_id: Optional[int],
    authorization: Optional[str],
    db: AsyncSession,
) -> Tuple[uuid.UUID, str, Optional[int], Optional[int], Optional[uuid.UUID], Optional[str]]:
    """
    Разрешает участника мэтча (actor_side, actor_user_id, actor_employer_id, actor_recruiter_id, sender_name).
    Поддерживает employer_token, student_token (candidate) и student_token (привязанный рекрутер).
    """
    eff_role = (role or as_role or "").strip().lower() or None
    req_emp_id = x_employer_id if x_employer_id is not None else employer_id
    prefer_employer_cookie = (eff_role == "hr") or (
        req_emp_id is not None and eff_role != "candidate"
    )

    token = _extract_auth_token(
        request,
        authorization,
        prefer_student_cookie=not prefer_employer_cookie,
    )
    if not token:
        raise HTTPException(status_code=401, detail="Требуется авторизация")

    payload = decode_token(token)
    if payload and 'user_id' in payload:
        from web.services.mini_sessions import require_session
        await require_session(db, payload)
    if not payload:
        raise HTTPException(status_code=401, detail="Неверный или истёкший токен")

    if "employer_id" in payload:
        try:
            emp_id = int(payload["employer_id"])
        except (TypeError, ValueError):
            raise HTTPException(status_code=401, detail="Неверный токен")
        if await is_token_revoked(payload, "employer", emp_id):
            raise HTTPException(status_code=401, detail="Сессия работодателя отозвана")
        ctx = await resolve_hr_context(db, employer_id=emp_id)
        if eff_role == "candidate":
            raise ForbiddenError("Токен работодателя не может использоваться от имени соискателя")
        match_uuid = _parse_uuid(match_id_raw, "ID мэтча")
        match = await get_vacancy_match_by_id(db, match_uuid)
        if not match:
            raise NotFoundError("Мэтч не найден")
        return match_uuid, "hr", None, ctx.employer.id, None, ctx.employer.company_name

    if "user_id" in payload:
        try:
            uid = int(payload["user_id"])
        except (TypeError, ValueError):
            raise HTTPException(status_code=401, detail="Неверный токен")
        user = await get_user(db, uid)
        if not user or not user.is_active or user.deactivated:
            raise HTTPException(status_code=401, detail="Пользователь заблокирован или не найден")
        await update_user_last_active(db, user.id)

        match_uuid = _parse_uuid(match_id_raw, "ID мэтча")
        cand_name = user.profile.name if (user.profile and user.profile.name) else None

        if eff_role == "hr" or (req_emp_id is not None and eff_role != "candidate"):
            ctx = await resolve_hr_context(
                db, user_id=user.id, requested_employer_id=req_emp_id
            )
            match = await get_vacancy_match_by_id(db, match_uuid)
            if not match:
                raise NotFoundError("Мэтч не найден")
            return (
                match_uuid,
                "hr",
                None,
                ctx.employer.id,
                ctx.recruiter.id if ctx.recruiter else None,
                ctx.display_name,
            )

        match = await get_vacancy_match_by_id(db, match_uuid)
        if not match:
            raise NotFoundError("Мэтч не найден")

        if eff_role == "candidate":
            return match_uuid, "candidate", user.id, None, None, cand_name

        # Автоопределение роли по участникам мэтча
        if match.candidate_user_id == user.id:
            return match_uuid, "candidate", user.id, None, None, cand_name

        rec_link = await get_recruiter_link(db, match.employer_id, user.id)
        if (
            rec_link
            and rec_link.is_active
            and match.employer
            and match.employer.is_active
        ):
            return (
                match_uuid,
                "hr",
                None,
                match.employer_id,
                rec_link.id,
                rec_link.display_name,
            )

        return match_uuid, "candidate", user.id, None, None, cand_name

    raise HTTPException(status_code=401, detail="Неверный токен")


# ─────────────────────────────────────────────────────────────
# Pydantic-модели запросов
# ─────────────────────────────────────────────────────────────
class LinkCredentialsBody(BaseModel):
    login: str
    password: str
    display_name: Optional[str] = None


class LinkInviteBody(BaseModel):
    token: str
    display_name: Optional[str] = None


class UnlinkBody(BaseModel):
    employer_id: int


class VacancyCreateBody(BaseModel):
    title: str
    direction: Optional[str] = "it"
    employment_type: Optional[str] = "internship"
    work_format: Optional[str] = "remote"
    city: Optional[str] = None
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    is_paid: bool = True
    salary_comment: Optional[str] = None
    required_skills: Optional[Union[List[str], str]] = None
    target_min_year: Optional[int] = None
    target_max_year: Optional[int] = None
    short_pitch: str
    description: str
    status: Optional[str] = None
    responsible_recruiter_id: Optional[str] = None


class VacancyUpdateBody(BaseModel):
    title: Optional[str] = None
    direction: Optional[str] = None
    employment_type: Optional[str] = None
    work_format: Optional[str] = None
    city: Optional[str] = None
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None
    is_paid: Optional[bool] = None
    salary_comment: Optional[str] = None
    required_skills: Optional[Union[List[str], str]] = None
    target_min_year: Optional[int] = None
    target_max_year: Optional[int] = None
    short_pitch: Optional[str] = None
    description: Optional[str] = None
    responsible_recruiter_id: Optional[str] = None


class VacancyStatusBody(BaseModel):
    status: str


class HRSwipeBody(BaseModel):
    candidate_user_id: int
    action: str
    comment: Optional[str] = None


class QuotaRequestBody(BaseModel):
    message: Optional[str] = None


class StudentSwipeBody(BaseModel):
    vacancy_id: str
    action: str
    comment: Optional[str] = None


class ReportVacancyBody(BaseModel):
    reason: str


class ChatMessageCreateBody(BaseModel):
    text: str


class MatchStageBody(BaseModel):
    status: str
    notify_student: bool = False
    notify_message: Optional[str] = None


class HRRegisterBody(BaseModel):
    company_name: str
    contact_name: str
    desired_login: str
    password: str
    inn: Optional[str] = None
    website: Optional[str] = None
    company_description: Optional[str] = None
    contact_email: Optional[str] = None
    tg_contact: Optional[str] = None


class HRCheckoutBody(BaseModel):
    tariff_code: str
    return_url: Optional[str] = None


class HRCheckPaymentBody(BaseModel):
    payment_id: str


# ─────────────────────────────────────────────────────────────
# 1. Mini App HR-статус и привязка рекрутера (/api/webapp/hr/*)
# ─────────────────────────────────────────────────────────────
@router.get("/api/webapp/hr/status")
async def webapp_hr_status(
    employer_id: Optional[int] = Query(None),
    x_employer_id: Optional[int] = Header(None, alias="X-Employer-Id"),
    student=Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    hr_profiles = await get_hr_profiles_for_user(db, student.id)
    selected_id = x_employer_id if x_employer_id is not None else employer_id
    if selected_id is None and len(hr_profiles) == 1:
        selected_id = hr_profiles[0]["employer_id"]

    payload: Dict[str, Any] = {
        "status": "ok",
        "is_hr": bool(hr_profiles),
        "hr_profiles": hr_profiles,
    }
    if selected_id is not None and any(p["employer_id"] == selected_id for p in hr_profiles):
        ctx = await resolve_hr_context(db, user_id=student.id, requested_employer_id=selected_id)
        quota = await get_employer_vacancy_quota_status(db, ctx.employer)
        daily_likes = await get_hr_daily_likes_status(db, ctx.employer)
        unread_count = await get_total_unread_hr_messages_count(db, ctx.employer.id)
        payload["active_employer_id"] = ctx.employer.id
        payload["quota"] = {**quota, "active_count": quota["used"]}
        payload["daily_likes"] = daily_likes
        payload["unread_count"] = unread_count
    return payload


@router.post("/api/webapp/hr/link-credentials")
async def webapp_hr_link_credentials(
    payload: LinkCredentialsBody,
    request: Request,
    student=Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    clean_login = (payload.login or "").strip().lower()
    client_ip = get_client_ip(request)
    await check_login_rate_limit("employer", client_ip, clean_login)

    try:
        recruiter, employer = await link_recruiter_by_credentials(
            db, student.id, clean_login, payload.password, payload.display_name
        )
    except InvalidCredentialsError as exc:
        await record_login_failure("employer", client_ip, clean_login)
        return _domain_error_response(exc)
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    await clear_login_failures("employer", client_ip, clean_login)
    hr_profiles = await get_hr_profiles_for_user(db, student.id)
    return {
        "status": "ok",
        "recruiter": _serialize_recruiter(recruiter),
        "employer": _serialize_employer_brief(employer),
        "hr_profiles": hr_profiles,
    }


@router.post("/api/webapp/hr/link-invite")
async def webapp_hr_link_invite(
    payload: LinkInviteBody,
    student=Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    try:
        recruiter, employer, newly_linked = await link_recruiter_by_invite(
            db, student.id, payload.token, payload.display_name
        )
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    hr_profiles = await get_hr_profiles_for_user(db, student.id)
    return {
        "status": "ok",
        "newly_linked": newly_linked,
        "newly_consumed": newly_linked,
        "recruiter": _serialize_recruiter(recruiter),
        "employer": _serialize_employer_brief(employer),
        "hr_profiles": hr_profiles,
    }


@router.post("/api/webapp/hr/unlink")
async def webapp_hr_unlink(
    payload: UnlinkBody,
    student=Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    removed = await unlink_recruiter(db, student.id, payload.employer_id)
    hr_profiles = await get_hr_profiles_for_user(db, student.id)
    return {
        "status": "ok",
        "unlinked": removed,
        "hr_profiles": hr_profiles,
    }


# ─────────────────────────────────────────────────────────────
# 2. HR-кабинет и Mini App HR: вакансии, квоты, фид и свайпы (/api/hr/*)
# ─────────────────────────────────────────────────────────────
@router.get("/api/hr/vacancies")
async def hr_list_vacancies(
    status: Optional[str] = Query(None),
    auth: _HRAuthParams = Depends(),
    db: AsyncSession = Depends(get_db),
):
    try:
        ctx = await _resolve_hr_context_or_raise(
            auth.request, auth.authorization, auth.x_employer_id, auth.employer_id, db
        )
        vacancies = await list_employer_vacancies(db, ctx.employer.id, status=status)
        stats_map = await get_vacancy_stats_map(db, [v.id for v in vacancies])
        quota = await get_employer_vacancy_quota_status(db, ctx.employer)
        daily_likes = await get_hr_daily_likes_status(db, ctx.employer)
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    return {
        "status": "ok",
        "items": [serialize_hr_vacancy(v, stats_map.get(v.id)) for v in vacancies],
        "quota": {**quota, "active_count": quota["used"]},
        "likes_quota": daily_likes,
        "daily_likes": daily_likes,
    }


@router.post("/api/hr/vacancies")
async def hr_create_vacancy(
    payload: VacancyCreateBody,
    auth: _HRAuthParams = Depends(),
    db: AsyncSession = Depends(get_db),
):
    try:
        ctx = await _resolve_hr_context_or_raise(
            auth.request, auth.authorization, auth.x_employer_id, auth.employer_id, db
        )
        vac = await create_vacancy(db, ctx, payload.model_dump())
        quota = await get_employer_vacancy_quota_status(db, ctx.employer)
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    return {
        "status": "ok",
        "vacancy": serialize_hr_vacancy(vac),
        "quota": {**quota, "active_count": quota["used"]},
    }


@router.put("/api/hr/vacancies/{vacancy_id}")
async def hr_update_vacancy(
    vacancy_id: str,
    payload: VacancyUpdateBody,
    auth: _HRAuthParams = Depends(),
    db: AsyncSession = Depends(get_db),
):
    vac_uuid = _parse_uuid(vacancy_id, "ID вакансии")
    try:
        ctx = await _resolve_hr_context_or_raise(
            auth.request, auth.authorization, auth.x_employer_id, auth.employer_id, db
        )
        vac = await update_vacancy(db, ctx, vac_uuid, payload.model_dump(exclude_unset=True))
        stats_map = await get_vacancy_stats_map(db, [vac.id])
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    return {
        "status": "ok",
        "vacancy": serialize_hr_vacancy(vac, stats_map.get(vac.id)),
    }


@router.post("/api/hr/vacancies/{vacancy_id}/status")
async def hr_change_vacancy_status(
    vacancy_id: str,
    payload: VacancyStatusBody,
    auth: _HRAuthParams = Depends(),
    db: AsyncSession = Depends(get_db),
):
    vac_uuid = _parse_uuid(vacancy_id, "ID вакансии")
    try:
        ctx = await _resolve_hr_context_or_raise(
            auth.request, auth.authorization, auth.x_employer_id, auth.employer_id, db
        )
        vac = await change_vacancy_status(db, ctx, vac_uuid, payload.status)
        quota = await get_employer_vacancy_quota_status(db, ctx.employer)
        stats_map = await get_vacancy_stats_map(db, [vac.id])
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    return {
        "status": "ok",
        "vacancy": serialize_hr_vacancy(vac, stats_map.get(vac.id)),
        "quota": {**quota, "active_count": quota["used"]},
    }


@router.delete("/api/hr/vacancies/{vacancy_id}")
async def hr_delete_vacancy(
    vacancy_id: str,
    auth: _HRAuthParams = Depends(),
    db: AsyncSession = Depends(get_db),
):
    vac_uuid = _parse_uuid(vacancy_id, "ID вакансии")
    try:
        ctx = await _resolve_hr_context_or_raise(
            auth.request, auth.authorization, auth.x_employer_id, auth.employer_id, db
        )
        await delete_vacancy(db, ctx, vac_uuid)
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    return {
        "status": "ok",
        "deleted": True,
        "vacancy_id": str(vac_uuid),
    }


@router.get("/api/hr/vacancies/{vacancy_id}/feed")
async def hr_vacancy_candidates_feed(
    vacancy_id: str,
    university_id: Optional[int] = Query(None),
    min_year: Optional[int] = Query(None),
    max_year: Optional[int] = Query(None),
    work_format: Optional[str] = Query(None),
    only_verified: bool = Query(False),
    min_rating: Optional[float] = Query(None),
    skills_q: Optional[str] = Query(None),
    limit: int = Query(20, ge=1, le=100),
    auth: _HRAuthParams = Depends(),
    db: AsyncSession = Depends(get_db),
):
    vac_uuid = _parse_uuid(vacancy_id, "ID вакансии")
    try:
        ctx = await _resolve_hr_context_or_raise(
            auth.request, auth.authorization, auth.x_employer_id, auth.employer_id, db
        )
        data = await get_candidates_feed_for_vacancy(
            db,
            ctx,
            vac_uuid,
            university_id=university_id,
            min_year=min_year,
            max_year=max_year,
            work_format=work_format,
            only_verified=only_verified,
            min_rating=min_rating,
            skills_q=skills_q,
            limit=limit,
        )
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    return {"status": "ok", **data}


@router.post("/api/hr/vacancies/{vacancy_id}/swipe")
async def hr_vacancy_swipe(
    vacancy_id: str,
    payload: HRSwipeBody,
    auth: _HRAuthParams = Depends(),
    db: AsyncSession = Depends(get_db),
):
    vac_uuid = _parse_uuid(vacancy_id, "ID вакансии")
    try:
        ctx = await _resolve_hr_context_or_raise(
            auth.request, auth.authorization, auth.x_employer_id, auth.employer_id, db
        )
        res = await perform_vacancy_swipe(
            db,
            vacancy_id=vac_uuid,
            candidate_user_id=payload.candidate_user_id,
            actor_side="hr",
            action=payload.action,
            comment=payload.comment,
            actor_employer_id=ctx.employer.id,
            actor_recruiter_id=ctx.recruiter.id if ctx.recruiter else None,
        )
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    return res


@router.post("/api/hr/quota-request")
async def hr_quota_request(
    payload: Optional[QuotaRequestBody] = Body(default=None),
    auth: _HRAuthParams = Depends(),
    db: AsyncSession = Depends(get_db),
):
    try:
        ctx = await _resolve_hr_context_or_raise(
            auth.request, auth.authorization, auth.x_employer_id, auth.employer_id, db
        )
        sent = await notify_admins_quota_request(
            db, ctx.employer, message=(payload.message if payload else None)
        )
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    return {"status": "ok", "notified_admins": sent}


# ─────────────────────────────────────────────────────────────
# 3. Студенческие вакансии: фид, свайпы, жалобы (/api/webapp/vacancies/*)
# ─────────────────────────────────────────────────────────────
@router.get("/api/webapp/vacancies/feed")
async def webapp_vacancies_feed(
    direction: Optional[str] = Query(None),
    work_format: Optional[str] = Query(None),
    employment_type: Optional[str] = Query(None),
    only_paid: bool = Query(False),
    q: Optional[str] = Query(None),
    limit: int = Query(20, ge=1, le=100),
    student=Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    try:
        data = await get_vacancies_feed_for_student(
            db,
            student,
            direction=direction,
            work_format=work_format,
            employment_type=employment_type,
            only_paid=only_paid,
            q=q,
            limit=limit,
        )
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    return {"status": "ok", **data}


@router.post("/api/webapp/vacancies/swipe")
async def webapp_vacancies_swipe(
    payload: StudentSwipeBody,
    student=Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    vac_uuid = _parse_uuid(payload.vacancy_id, "ID вакансии")
    try:
        res = await perform_vacancy_swipe(
            db,
            vacancy_id=vac_uuid,
            candidate_user_id=student.id,
            actor_side="candidate",
            action=payload.action,
            comment=payload.comment,
        )
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    return res


@router.post("/api/webapp/vacancies/{vacancy_id}/report")
async def webapp_report_vacancy(
    vacancy_id: str,
    payload: ReportVacancyBody,
    student=Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    vac_uuid = _parse_uuid(vacancy_id, "ID вакансии")
    try:
        report = await report_vacancy(db, vac_uuid, student.id, payload.reason)
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    return {"status": "ok", "report_id": str(report.id)}


# ─────────────────────────────────────────────────────────────
# 4. Мэтчи, чаты, раскрытие Telegram, unmatch и WebSocket (/api/vacancy-matches*)
# ─────────────────────────────────────────────────────────────
@router.get("/api/vacancy-matches")
async def list_vacancy_matches_endpoint(
    request: Request,
    role: Optional[str] = Query(None),
    as_role: Optional[str] = Query(None),
    vacancy_id: Optional[str] = Query(None),
    employer_id: Optional[int] = Query(None),
    x_employer_id: Optional[int] = Header(None, alias="X-Employer-Id"),
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    eff_role = (role or as_role or "").strip().lower() or None
    req_emp_id = x_employer_id if x_employer_id is not None else employer_id
    prefer_employer_cookie = (eff_role == "hr") or (
        req_emp_id is not None and eff_role != "candidate"
    )

    token = _extract_auth_token(
        request,
        authorization,
        prefer_student_cookie=not prefer_employer_cookie,
    )
    if not token:
        raise HTTPException(status_code=401, detail="Требуется авторизация")

    payload = decode_token(token)
    if payload and 'user_id' in payload:
        from web.services.mini_sessions import require_session
        await require_session(db, payload)
    if not payload:
        raise HTTPException(status_code=401, detail="Неверный или истёкший токен")

    vac_uuid = _parse_uuid(vacancy_id, "ID вакансии") if vacancy_id else None

    try:
        if "employer_id" in payload:
            try:
                emp_id = int(payload["employer_id"])
            except (TypeError, ValueError):
                raise HTTPException(status_code=401, detail="Неверный токен")
            if await is_token_revoked(payload, "employer", emp_id):
                raise HTTPException(status_code=401, detail="Сессия работодателя отозвана")
            ctx = await resolve_hr_context(db, employer_id=emp_id)
            if eff_role == "candidate":
                raise ForbiddenError("Токен работодателя не может использоваться от имени соискателя")
            items = await get_matches_for_actor(
                db,
                "hr",
                actor_employer_id=ctx.employer.id,
                vacancy_id=vac_uuid,
            )
        elif "user_id" in payload:
            try:
                uid = int(payload["user_id"])
            except (TypeError, ValueError):
                raise HTTPException(status_code=401, detail="Неверный токен")
            user = await get_user(db, uid)
            if not user or not user.is_active or user.deactivated:
                raise HTTPException(status_code=401, detail="Пользователь заблокирован или не найден")
            await update_user_last_active(db, user.id)

            if eff_role == "hr" or (req_emp_id is not None and eff_role != "candidate"):
                ctx = await resolve_hr_context(
                    db, user_id=user.id, requested_employer_id=req_emp_id
                )
                items = await get_matches_for_actor(
                    db,
                    "hr",
                    actor_employer_id=ctx.employer.id,
                    vacancy_id=vac_uuid,
                )
            else:
                items = await get_matches_for_actor(
                    db,
                    "candidate",
                    actor_user_id=user.id,
                    vacancy_id=vac_uuid,
                )
        else:
            raise HTTPException(status_code=401, detail="Неверный токен")
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    return {"status": "ok", "items": items}


@router.get("/api/vacancy-matches/{match_id}/messages")
async def get_vacancy_match_messages_endpoint(
    match_id: str,
    request: Request,
    limit: int = Query(100, ge=1, le=500),
    role: Optional[str] = Query(None),
    as_role: Optional[str] = Query(None),
    employer_id: Optional[int] = Query(None),
    x_employer_id: Optional[int] = Header(None, alias="X-Employer-Id"),
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    try:
        (
            match_uuid,
            actor_side,
            actor_user_id,
            actor_employer_id,
            _rec_id,
            _sender_name,
        ) = await _resolve_match_actor(
            match_id,
            request,
            role,
            as_role,
            employer_id,
            x_employer_id,
            authorization,
            db,
        )
        data = await get_vacancy_match_messages_for_actor(
            db,
            match_uuid,
            actor_side,
            actor_user_id=actor_user_id,
            actor_employer_id=actor_employer_id,
            limit=limit,
        )
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    return {"status": "ok", "items": data["messages"], **data}


@router.post("/api/vacancy-matches/{match_id}/messages")
async def post_vacancy_match_message_endpoint(
    match_id: str,
    payload: ChatMessageCreateBody,
    request: Request,
    role: Optional[str] = Query(None),
    as_role: Optional[str] = Query(None),
    employer_id: Optional[int] = Query(None),
    x_employer_id: Optional[int] = Header(None, alias="X-Employer-Id"),
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    try:
        (
            match_uuid,
            actor_side,
            actor_user_id,
            actor_employer_id,
            actor_recruiter_id,
            sender_name,
        ) = await _resolve_match_actor(
            match_id,
            request,
            role,
            as_role,
            employer_id,
            x_employer_id,
            authorization,
            db,
        )
        recipient_side = "hr" if actor_side == "candidate" else "candidate"
        is_online = vacancy_chat_manager.is_side_online(str(match_uuid), recipient_side)
        msg_dto = await send_vacancy_chat_message(
            db,
            match_uuid,
            actor_side,
            payload.text,
            actor_user_id=actor_user_id,
            actor_employer_id=actor_employer_id,
            actor_recruiter_id=actor_recruiter_id,
            sender_name=sender_name,
            is_recipient_online_in_ws=is_online,
        )
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    await vacancy_chat_manager.broadcast_to_match(
        str(match_uuid),
        {"message": msg_dto, **msg_dto, "type": "new_message"},
    )
    return {"status": "ok", "message": msg_dto, **msg_dto}


@router.post("/api/vacancy-matches/{match_id}/request-telegram")
async def request_vacancy_match_telegram_endpoint(
    match_id: str,
    request: Request,
    role: Optional[str] = Query(None),
    as_role: Optional[str] = Query(None),
    employer_id: Optional[int] = Query(None),
    x_employer_id: Optional[int] = Header(None, alias="X-Employer-Id"),
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    try:
        (
            match_uuid,
            actor_side,
            actor_user_id,
            actor_employer_id,
            actor_recruiter_id,
            _sender_name,
        ) = await _resolve_match_actor(
            match_id,
            request,
            role,
            as_role,
            employer_id,
            x_employer_id,
            authorization,
            db,
        )
        res = await request_vacancy_match_telegram(
            db,
            match_uuid,
            actor_side,
            actor_user_id=actor_user_id,
            actor_employer_id=actor_employer_id,
            actor_recruiter_id=actor_recruiter_id,
        )
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    if res.get("system_message") is not None or res.get("newly_unlocked"):
        await vacancy_chat_manager.broadcast_to_match(
            str(match_uuid),
            {
                "type": "tg_approval_update",
                "is_tg_unlocked": res["is_tg_unlocked"],
                "newly_unlocked": bool(res.get("newly_unlocked")),
                "candidate_tg_approved": res["candidate_tg_approved"],
                "hr_tg_approved": res["hr_tg_approved"],
                "candidate_tg_username": res["candidate_tg_username"],
                "candidate_email": res["candidate_email"],
                "employer_tg_contact": res["employer_tg_contact"],
                "system_message": res["system_message"],
            },
        )
    return {"status": "ok", **res}


@router.post("/api/vacancy-matches/{match_id}/unmatch")
async def unmatch_vacancy_match_endpoint(
    match_id: str,
    request: Request,
    role: Optional[str] = Query(None),
    as_role: Optional[str] = Query(None),
    employer_id: Optional[int] = Query(None),
    x_employer_id: Optional[int] = Header(None, alias="X-Employer-Id"),
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    try:
        (
            match_uuid,
            actor_side,
            actor_user_id,
            actor_employer_id,
            _rec_id,
            _sender_name,
        ) = await _resolve_match_actor(
            match_id,
            request,
            role,
            as_role,
            employer_id,
            x_employer_id,
            authorization,
            db,
        )
        ok = await unmatch_vacancy_match_for_actor(
            db,
            match_uuid,
            actor_side,
            actor_user_id=actor_user_id,
            actor_employer_id=actor_employer_id,
        )
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    await vacancy_chat_manager.broadcast_to_match(
        str(match_uuid),
        {
            "type": "unmatched",
            "match_id": str(match_uuid),
            "actor_side": actor_side,
        },
    )
    return {"status": "ok", "unmatched": ok}


@router.post("/api/vacancy-matches/{match_id}/stage")
async def update_vacancy_match_stage_endpoint(
    match_id: str,
    payload: MatchStageBody,
    request: Request,
    role: Optional[str] = Query(None),
    as_role: Optional[str] = Query(None),
    employer_id: Optional[int] = Query(None),
    x_employer_id: Optional[int] = Header(None, alias="X-Employer-Id"),
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    try:
        (
            match_uuid,
            actor_side,
            _actor_user_id,
            actor_employer_id,
            _rec_id,
            _sender_name,
        ) = await _resolve_match_actor(
            match_id,
            request,
            role,
            as_role,
            employer_id,
            x_employer_id,
            authorization,
            db,
        )
        if actor_side != "hr" or actor_employer_id is None:
            raise ForbiddenError("Изменение этапа доступно только HR")
        res = await update_vacancy_match_stage(
            db,
            match_uuid,
            actor_employer_id,
            payload.status,
            notify_student=bool(payload.notify_student),
            notify_message=payload.notify_message,
        )
    except VacancyDomainError as exc:
        return _domain_error_response(exc)

    sys_msg = res.get("system_message")
    await vacancy_chat_manager.broadcast_to_match(
        str(match_uuid),
        {
            "type": "stage_update",
            "match_id": res["match_id"],
            "kanban_status": res["kanban_status"],
            "access_id": res["access_id"],
            "notified": res.get("notified", False),
            "notified_student": res.get("notified", False),
            "system_message": sys_msg,
        },
    )
    if sys_msg:
        await vacancy_chat_manager.broadcast_to_match(
            str(match_uuid),
            {"message": sys_msg, **sys_msg, "type": "new_message"},
        )
    return {
        "status": "ok",
        "match_id": res["match_id"],
        "kanban_status": res["kanban_status"],
        "access_id": res["access_id"],
        "notified": res.get("notified", False),
        "notified_student": res.get("notified", False),
        "system_message": sys_msg,
    }


@router.websocket("/api/ws/vacancy-chat/{match_id}")
async def ws_vacancy_chat(websocket: WebSocket, match_id: str):
    await vacancy_chat_websocket_endpoint(websocket, match_id)


# ─────────────────────────────────────────────────────────────
# 5. Защищённый прокси PDF-резюме студента
# ─────────────────────────────────────────────────────────────
_PRIVATE_RESUME_DIR = os.path.abspath("uploads/resumes")


async def _read_resume_bytes(resume_ref: str) -> bytes:
    if resume_ref.startswith("local_resume:"):
        fname = os.path.basename(resume_ref.split("local_resume:", 1)[1])
        local_path = os.path.abspath(os.path.join(_PRIVATE_RESUME_DIR, fname))
        if not local_path.startswith(_PRIVATE_RESUME_DIR + os.sep) or not os.path.exists(local_path):
            raise HTTPException(status_code=404, detail="Файл резюме не найден")
        async with aiofiles.open(local_path, "rb") as f_in:
            return await f_in.read()

    from bot.utils.minio_client import get_object_data

    try:
        data, _ = await asyncio.to_thread(get_object_data, resume_ref)
        return data
    except Exception as exc:
        logger.warning(f"Failed reading resume from MinIO ({resume_ref}): {exc}")
        raise HTTPException(status_code=404, detail="Файл резюме недоступен")


@router.get("/api/vacancies/resume/{user_id}")
async def get_candidate_resume_pdf(
    user_id: int,
    request: Request,
    employer_id: Optional[int] = Query(None),
    x_employer_id: Optional[int] = Header(None, alias="X-Employer-Id"),
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
):
    """
    Отдача PDF-резюме студента с проверкой прав доступа:
    - сам студент;
    - администратор (admin_token);
    - авторизованный HR (employer_token или привязанный рекрутер) при соблюдении приватности.
    """
    token = None
    if authorization and authorization.strip().lower().startswith("bearer "):
        token = authorization.split(" ", 1)[1].strip()
    if not token:
        token = (
            request.cookies.get("employer_token")
            or request.cookies.get("student_token")
            or request.cookies.get("admin_token")
        )
    if not token:
        raise HTTPException(status_code=401, detail="Требуется авторизация")

    payload = decode_token(token)
    if payload and 'user_id' in payload:
        from web.services.mini_sessions import require_session
        await require_session(db, payload)
    if not payload:
        raise HTTPException(status_code=401, detail="Неверный или истёкший токен")

    is_owner_student = False
    is_admin = False
    hr_employer_id: Optional[int] = None

    if "admin_id" in payload:
        try:
            adm_id = int(payload["admin_id"])
        except (TypeError, ValueError):
            raise HTTPException(status_code=401, detail="Неверный токен")
        if await is_token_revoked(payload, "admin", adm_id):
            raise HTTPException(status_code=401, detail="Сессия администратора отозвана")
        adm = await db.scalar(select(Admin).where(Admin.id == adm_id, Admin.is_active == True))
        if not adm:
            raise HTTPException(status_code=401, detail="Администратор не найден")
        is_admin = True
    elif "employer_id" in payload:
        try:
            emp_id = int(payload["employer_id"])
        except (TypeError, ValueError):
            raise HTTPException(status_code=401, detail="Неверный токен")
        if await is_token_revoked(payload, "employer", emp_id):
            raise HTTPException(status_code=401, detail="Сессия работодателя отозвана")
        try:
            ctx = await resolve_hr_context(db, employer_id=emp_id)
        except VacancyDomainError as exc:
            return _domain_error_response(exc)
        hr_employer_id = ctx.employer.id
    elif "user_id" in payload:
        try:
            uid = int(payload["user_id"])
        except (TypeError, ValueError):
            raise HTTPException(status_code=401, detail="Неверный токен")
        actor = await get_user(db, uid)
        if not actor or not actor.is_active:
            raise HTTPException(status_code=401, detail="Пользователь заблокирован или не найден")
        if uid == user_id:
            is_owner_student = True
        else:
            req_emp_id = x_employer_id if x_employer_id is not None else employer_id
            try:
                ctx = await resolve_hr_context(db, user_id=uid, requested_employer_id=req_emp_id)
            except VacancyDomainError:
                raise HTTPException(status_code=403, detail="Доступ к резюме запрещён")
            hr_employer_id = ctx.employer.id
    else:
        raise HTTPException(status_code=401, detail="Неверный токен")

    target_user = await get_user(db, user_id)
    if not target_user or not target_user.profile or not target_user.profile.career_resume_url:
        raise HTTPException(status_code=404, detail="Резюме не найдено")

    prof = target_user.profile
    priv = target_user.privacy

    if not is_owner_student and not is_admin:
        if not target_user.is_active or not prof.is_visible:
            raise HTTPException(status_code=403, detail="Анкета кандидата скрыта")
        if not await visibility.allowed(db, target_user.id, 'employers') or (priv and priv.allow_employer_access is False):
            raise HTTPException(status_code=403, detail="Кандидат запретил доступ работодателям")
        if not prof.career_is_complete and hr_employer_id is not None:
            has_rel = await db.scalar(
                select(VacancyMatch.id).where(
                    VacancyMatch.employer_id == hr_employer_id,
                    VacancyMatch.candidate_user_id == user_id,
                )
            )
            if has_rel is None:
                has_rel = await db.scalar(
                    select(EmployerProfileAccess.id).where(
                        EmployerProfileAccess.employer_id == hr_employer_id,
                        EmployerProfileAccess.profile_id == prof.id,
                    )
                )
            if has_rel is None:
                raise HTTPException(status_code=403, detail="Карьерная анкета кандидата не завершена")

    pdf_bytes = await _read_resume_bytes(prof.career_resume_url)
    safe_fname = re.sub(r'[^A-Za-z0-9._-]+', '_', prof.career_resume_filename or f"resume_{user_id}.pdf").strip("._")
    if not safe_fname.lower().endswith(".pdf"):
        safe_fname = f"{safe_fname or 'resume'}.pdf"

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{safe_fname}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


# ─────────────────────────────────────────────────────────────
# 6. Саморегистрация компаний / HR из Mini App
# ─────────────────────────────────────────────────────────────
@router.get("/api/webapp/hr/register/status")
async def webapp_hr_register_status(
    student=Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    reg = await get_latest_registration_for_tg_user(db, student.id)
    return {
        "status": "ok",
        "registration": serialize_registration_request(reg) if reg else None,
    }


@router.post("/api/webapp/hr/register")
async def webapp_hr_register(
    payload: HRRegisterBody,
    student=Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    try:
        reg = await submit_employer_registration(
            db,
            company_name=payload.company_name,
            contact_name=payload.contact_name,
            desired_login=payload.desired_login,
            password=payload.password,
            inn=payload.inn,
            website=payload.website,
            company_description=payload.company_description,
            contact_email=payload.contact_email,
            tg_contact=payload.tg_contact or student.tg_username,
            applicant_tg_user_id=student.id,
            source="webapp",
        )
    except VacancyDomainError as exc:
        return _domain_error_response(exc)
    return {"status": "ok", "registration": serialize_registration_request(reg)}


# ─────────────────────────────────────────────────────────────
# 7. Аналитика воронки и биллинг HR (ЮКасса)
# ─────────────────────────────────────────────────────────────
@router.get("/api/hr/analytics")
async def hr_analytics_endpoint(
    days: int = Query(30),
    vacancy_id: Optional[str] = Query(None),
    auth: _HRAuthParams = Depends(),
    db: AsyncSession = Depends(get_db),
):
    try:
        ctx = await _resolve_hr_context_or_raise(
            auth.request, auth.authorization, auth.x_employer_id, auth.employer_id, db
        )
        vac_uuid = _parse_uuid(vacancy_id, "ID вакансии") if vacancy_id else None
        analytics = await get_employer_funnel_analytics(
            db, ctx.employer.id, days=days, vacancy_id=vac_uuid
        )
    except VacancyDomainError as exc:
        return _domain_error_response(exc)
    return {"status": "ok", **analytics}


@router.get("/api/hr/billing/tariffs")
async def hr_billing_tariffs(
    auth: _HRAuthParams = Depends(),
    db: AsyncSession = Depends(get_db),
):
    try:
        ctx = await _resolve_hr_context_or_raise(
            auth.request, auth.authorization, auth.x_employer_id, auth.employer_id, db
        )
        tariffs = await get_purchasable_hr_tariffs()
        quota = await get_employer_vacancy_quota_status(db, ctx.employer)
        daily_likes = await get_hr_daily_likes_status(db, ctx.employer)
        payments = await list_employer_payments(db, ctx.employer.id, limit=20)
    except VacancyDomainError as exc:
        return _domain_error_response(exc)
    return {
        "status": "ok",
        "tariffs": tariffs,
        "quota": quota,
        "daily_likes": daily_likes,
        "payments": [_serialize_hr_payment(p) for p in payments],
    }


@router.post("/api/hr/billing/checkout")
async def hr_billing_checkout(
    payload: HRCheckoutBody,
    auth: _HRAuthParams = Depends(),
    db: AsyncSession = Depends(get_db),
):
    try:
        ctx = await _resolve_hr_context_or_raise(
            auth.request, auth.authorization, auth.x_employer_id, auth.employer_id, db
        )
        res = await create_hr_payment(
            db,
            employer=ctx.employer,
            tariff_code=payload.tariff_code,
            return_url=payload.return_url,
            recruiter_id=ctx.recruiter.id if ctx.recruiter else None,
        )
        quota = await get_employer_vacancy_quota_status(db, ctx.employer)
        daily_likes = await get_hr_daily_likes_status(db, ctx.employer)
    except VacancyDomainError as exc:
        return _domain_error_response(exc)
    return {
        **res,
        "quota": quota,
        "daily_likes": daily_likes,
    }


@router.post("/api/hr/billing/check-status")
async def hr_billing_check_status(
    payload: HRCheckPaymentBody,
    auth: _HRAuthParams = Depends(),
    db: AsyncSession = Depends(get_db),
):
    try:
        ctx = await _resolve_hr_context_or_raise(
            auth.request, auth.authorization, auth.x_employer_id, auth.employer_id, db
        )
        pay_uuid = _parse_uuid(payload.payment_id, "ID платежа")
        pay_data = await check_hr_payment_status(
            db, employer_id=ctx.employer.id, payment_id=pay_uuid
        )
        quota = await get_employer_vacancy_quota_status(db, ctx.employer)
        daily_likes = await get_hr_daily_likes_status(db, ctx.employer)
    except VacancyDomainError as exc:
        return _domain_error_response(exc)
    return {
        "status": "ok",
        "payment": pay_data,
        "quota": quota,
        "daily_likes": daily_likes,
    }
