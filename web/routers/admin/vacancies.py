"""Модерация вакансий HR и обработка жалоб на вакансии в админ-панели."""
from typing import Optional
from urllib.parse import quote_plus
import uuid

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from database.models import Employer, ReportStatus, Vacancy, VacancyReport
from database.vacancy_crud import get_vacancy_stats_map
from services.vacancy_matching import (
    NotFoundError,
    ValidationError,
    get_admin_hr_funnel_analytics,
    moderate_vacancy,
)
from web.dependencies import check_csrf, generate_csrf_token, get_current_admin, get_db
from web.utils.audit import log_admin_action

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")

_VACANCY_STATUSES = ("pending_review", "active", "paused", "rejected", "closed", "draft")
_ACTION_TO_STATUS = {
    "approve": "active",
    "activate": "active",
    "reject": "rejected",
    "pause": "paused",
    "close": "closed",
}
_REPORT_ACTION_TO_STATUS = {
    "resolve": ReportStatus.resolved,
    "resolved": ReportStatus.resolved,
    "dismiss": ReportStatus.dismissed,
    "dismissed": ReportStatus.dismissed,
}


@router.get("/vacancies", response_class=HTMLResponse)
async def list_vacancies_admin(
    request: Request,
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
    status: str = Query(default="all"),
    q: str = Query(default=""),
    report_status: str = Query(default="pending"),
    days: int = Query(default=30),
    error: Optional[str] = Query(default=None),
    success: Optional[str] = Query(default=None),
):
    clean_status = (status or "all").strip().lower()
    if clean_status not in ("all", *_VACANCY_STATUSES):
        clean_status = "all"

    clean_q = (q or "").strip()
    clean_rep_status = (report_status or "pending").strip().lower()
    if clean_rep_status not in ("pending", "resolved", "dismissed", "all"):
        clean_rep_status = "pending"

    counts_res = await db.execute(
        select(Vacancy.status, func.count(Vacancy.id)).group_by(Vacancy.status)
    )
    status_counts = {st: 0 for st in _VACANCY_STATUSES}
    total_count = 0
    for st, cnt in counts_res.all():
        c = int(cnt or 0)
        status_counts[st] = c
        total_count += c
    status_counts["all"] = total_count

    vac_query = (
        select(Vacancy)
        .options(
            selectinload(Vacancy.employer),
            selectinload(Vacancy.responsible_recruiter),
        )
        .order_by(Vacancy.created_at.desc())
    )
    if clean_status != "all":
        vac_query = vac_query.where(Vacancy.status == clean_status)
    if clean_q:
        vac_query = vac_query.join(Employer, Vacancy.employer_id == Employer.id).where(
            or_(
                Vacancy.title.ilike(f"%{clean_q}%"),
                Vacancy.short_pitch.ilike(f"%{clean_q}%"),
                Vacancy.city.ilike(f"%{clean_q}%"),
                Employer.company_name.ilike(f"%{clean_q}%"),
            )
        )

    vac_res = await db.execute(vac_query)
    vacancies = list(vac_res.scalars().all())
    stats_map = await get_vacancy_stats_map(db, [v.id for v in vacancies])

    rep_query = (
        select(VacancyReport)
        .options(
            selectinload(VacancyReport.vacancy).selectinload(Vacancy.employer),
            selectinload(VacancyReport.reporter),
            selectinload(VacancyReport.resolver),
        )
        .order_by(VacancyReport.created_at.desc())
    )
    if clean_rep_status != "all":
        rep_query = rep_query.where(VacancyReport.status == ReportStatus(clean_rep_status))
    rep_res = await db.execute(rep_query)
    reports = list(rep_res.scalars().all())

    pending_reports_count = int(
        (
            await db.scalar(
                select(func.count(VacancyReport.id)).where(
                    VacancyReport.status == ReportStatus.pending
                )
            )
        )
        or 0
    )

    funnel_days = days if days in (7, 30, 90) else 30
    hr_funnel = await get_admin_hr_funnel_analytics(db, days=funnel_days)

    token_str = generate_csrf_token(request.cookies.get("admin_token", ""))

    return templates.TemplateResponse(
        "admin/vacancies.html",
        {
            "request": request,
            "admin": admin,
            "vacancies": vacancies,
            "stats_map": stats_map,
            "status_counts": status_counts,
            "current_status": clean_status,
            "q": clean_q,
            "reports": reports,
            "current_report_status": clean_rep_status,
            "pending_reports_count": pending_reports_count,
            "hr_funnel": hr_funnel,
            "funnel_days": funnel_days,
            "csrf_token": token_str,
            "error_msg": error,
            "success_msg": success,
        },
    )


async def _handle_moderate_vacancy(
    *,
    vacancy_id: str,
    status: Optional[str],
    action: Optional[str],
    moderation_note: Optional[str],
    default_action: Optional[str],
    admin,
    db: AsyncSession,
) -> RedirectResponse:
    try:
        vac_uuid = uuid.UUID(str(vacancy_id).strip())
    except ValueError:
        return RedirectResponse(
            f"/admin/vacancies?error={quote_plus('Некорректный ID вакансии')}",
            status_code=302,
        )

    raw_status = (status or "").strip().lower()
    raw_action = (action or default_action or "").strip().lower()
    target_status = raw_status or _ACTION_TO_STATUS.get(raw_action, "")

    try:
        vacancy = await moderate_vacancy(
            db,
            vac_uuid,
            target_status,
            moderation_note=moderation_note,
        )
    except (NotFoundError, ValidationError) as exc:
        return RedirectResponse(
            f"/admin/vacancies?error={quote_plus(exc.message)}",
            status_code=302,
        )

    note_info = f" (комментарий: {moderation_note.strip()})" if moderation_note and moderation_note.strip() else ""
    await log_admin_action(
        db=db,
        admin=admin,
        action=f"moderate_vacancy_{vacancy.status}",
        target_type="vacancy",
        target_id=str(vac_uuid),
        details=f"Статус вакансии «{vacancy.title}» изменён на {vacancy.status}{note_info}",
    )

    return RedirectResponse(
        f"/admin/vacancies?success={quote_plus('Статус вакансии обновлён')}",
        status_code=302,
    )


@router.post("/vacancies/{vacancy_id}/status", dependencies=[Depends(check_csrf)])
async def moderate_vacancy_status(
    vacancy_id: str,
    status: Optional[str] = Form(default=None),
    action: Optional[str] = Form(default=None),
    moderation_note: Optional[str] = Form(default=None),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    return await _handle_moderate_vacancy(
        vacancy_id=vacancy_id,
        status=status,
        action=action,
        moderation_note=moderation_note,
        default_action=None,
        admin=admin,
        db=db,
    )


@router.post("/vacancies/{vacancy_id}/approve", dependencies=[Depends(check_csrf)])
async def approve_vacancy(
    vacancy_id: str,
    status: Optional[str] = Form(default=None),
    action: Optional[str] = Form(default=None),
    moderation_note: Optional[str] = Form(default=None),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    return await _handle_moderate_vacancy(
        vacancy_id=vacancy_id,
        status=status,
        action=action,
        moderation_note=moderation_note,
        default_action="approve",
        admin=admin,
        db=db,
    )


@router.post("/vacancies/{vacancy_id}/reject", dependencies=[Depends(check_csrf)])
async def reject_vacancy(
    vacancy_id: str,
    status: Optional[str] = Form(default=None),
    action: Optional[str] = Form(default=None),
    moderation_note: Optional[str] = Form(default=None),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    return await _handle_moderate_vacancy(
        vacancy_id=vacancy_id,
        status=status,
        action=action,
        moderation_note=moderation_note,
        default_action="reject",
        admin=admin,
        db=db,
    )


@router.post("/vacancies/{vacancy_id}/pause", dependencies=[Depends(check_csrf)])
async def pause_vacancy(
    vacancy_id: str,
    status: Optional[str] = Form(default=None),
    action: Optional[str] = Form(default=None),
    moderation_note: Optional[str] = Form(default=None),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    return await _handle_moderate_vacancy(
        vacancy_id=vacancy_id,
        status=status,
        action=action,
        moderation_note=moderation_note,
        default_action="pause",
        admin=admin,
        db=db,
    )


@router.post("/vacancies/{vacancy_id}/close", dependencies=[Depends(check_csrf)])
async def close_vacancy(
    vacancy_id: str,
    status: Optional[str] = Form(default=None),
    action: Optional[str] = Form(default=None),
    moderation_note: Optional[str] = Form(default=None),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    return await _handle_moderate_vacancy(
        vacancy_id=vacancy_id,
        status=status,
        action=action,
        moderation_note=moderation_note,
        default_action="close",
        admin=admin,
        db=db,
    )


async def _handle_resolve_report(
    *,
    report_id: str,
    status: Optional[str],
    action: Optional[str],
    default_action: Optional[str],
    admin,
    db: AsyncSession,
) -> RedirectResponse:
    try:
        report_uuid = uuid.UUID(str(report_id).strip())
    except ValueError:
        return RedirectResponse(
            f"/admin/vacancies?error={quote_plus('Некорректный ID жалобы')}",
            status_code=302,
        )

    report = await db.scalar(select(VacancyReport).where(VacancyReport.id == report_uuid))
    if not report:
        return RedirectResponse(
            f"/admin/vacancies?error={quote_plus('Жалоба не найдена')}",
            status_code=302,
        )

    raw_key = (status or action or default_action or "resolve").strip().lower()
    target_enum = _REPORT_ACTION_TO_STATUS.get(raw_key)
    if target_enum is None:
        return RedirectResponse(
            f"/admin/vacancies?error={quote_plus('Некорректный статус жалобы')}",
            status_code=302,
        )

    await db.execute(
        update(VacancyReport)
        .where(VacancyReport.id == report_uuid)
        .values(status=target_enum, resolved_by=admin.id)
    )
    await db.commit()

    await log_admin_action(
        db=db,
        admin=admin,
        action=f"vacancy_report_{target_enum.value}",
        target_type="vacancy_report",
        target_id=str(report_uuid),
        details=f"Жалоба #{report_uuid} на вакансию {report.vacancy_id} -> {target_enum.value} (причина: {report.reason[:120]})",
    )

    return RedirectResponse(
        f"/admin/vacancies?success={quote_plus('Жалоба обработана')}",
        status_code=302,
    )


@router.post("/vacancies/reports/{report_id}/resolve", dependencies=[Depends(check_csrf)])
async def resolve_vacancy_report(
    report_id: str,
    status: Optional[str] = Form(default=None),
    action: Optional[str] = Form(default=None),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    return await _handle_resolve_report(
        report_id=report_id,
        status=status,
        action=action,
        default_action="resolve",
        admin=admin,
        db=db,
    )


@router.post("/vacancies/reports/{report_id}/dismiss", dependencies=[Depends(check_csrf)])
async def dismiss_vacancy_report(
    report_id: str,
    status: Optional[str] = Form(default=None),
    action: Optional[str] = Form(default=None),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    return await _handle_resolve_report(
        report_id=report_id,
        status=status,
        action=action,
        default_action="dismiss",
        admin=admin,
        db=db,
    )


@router.post("/vacancies/reports/{report_id}/status", dependencies=[Depends(check_csrf)])
async def update_vacancy_report_status(
    report_id: str,
    status: Optional[str] = Form(default=None),
    action: Optional[str] = Form(default=None),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    return await _handle_resolve_report(
        report_id=report_id,
        status=status,
        action=action,
        default_action="resolve",
        admin=admin,
        db=db,
    )
