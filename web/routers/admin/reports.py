"""
#8 Система жалоб: просмотр, решение (бан / снятие жалобы).
"""
from fastapi import APIRouter, Request, Depends, Form, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, func
from sqlalchemy.orm import selectinload
from datetime import datetime, timezone
import uuid

from web.dependencies import get_db, get_current_admin, check_csrf, generate_csrf_token
from database.models import Report, ReportStatus, User, Profile
from web.utils.audit import log_admin_action

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


@router.get("/reports", response_class=HTMLResponse)
async def reports_page(
    request: Request,
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
    status: str = Query(default="pending"),
):
    status_enum = ReportStatus(status) if status in ("pending", "resolved", "dismissed") else ReportStatus.pending

    result = await db.execute(
        select(Report)
        .options(
            selectinload(Report.reporter).selectinload(User.profile),
            selectinload(Report.reported).selectinload(User.profile),
        )
        .where(Report.status == status_enum)
        .order_by(Report.created_at.desc())
    )
    reports = result.scalars().all()

    # Считаем кол-во жалоб на каждого пользователя (для индикатора опасности)
    count_result = await db.execute(
        select(Report.reported_id, func.count(Report.id).label("cnt"))
        .where(Report.status == ReportStatus.pending)
        .group_by(Report.reported_id)
    )
    report_counts = {row[0]: row[1] for row in count_result.all()}

    token_str = generate_csrf_token(request.cookies.get("admin_token", ""))

    return templates.TemplateResponse(
        "admin/reports.html",
        {
            "request": request,
            "admin": admin,
            "reports": reports,
            "current_status": status,
            "report_counts": report_counts,
            "csrf_token": token_str,
        },
    )


@router.post("/reports/{report_id}/ban", dependencies=[Depends(check_csrf)])
async def resolve_ban(
    report_id: str,
    request: Request,
    note: str = Form(default=""),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Одобрить жалобу + забанить нарушителя."""
    try:
        report_uuid = uuid.UUID(report_id) if isinstance(report_id, str) else report_id
    except Exception:
        return RedirectResponse("/admin/reports?error=Некорректный+ID+жалобы", status_code=302)

    result = await db.execute(select(Report).where(Report.id == report_uuid))
    report = result.scalar_one_or_none()
    if not report:
        return RedirectResponse("/admin/reports?error=Жалоба+не+найдена", status_code=302)

    now = datetime.now(timezone.utc)
    resolution_text = note.strip() or "Забанен по жалобе пользователей"

    await db.execute(
        update(Report).where(Report.id == report_uuid).values(
            status=ReportStatus.resolved,
            resolved_by=admin.id,
            resolution_note=resolution_text,
            resolved_at=now,
        )
    )
    await db.execute(
        update(User).where(User.id == report.reported_id).values(is_active=False)
    )
    await db.execute(
        update(Profile).where(Profile.user_id == report.reported_id).values(is_visible=False)
    )
    await db.commit()

    await log_admin_action(
        db=db,
        admin=admin,
        action="ban_user_by_report",
        target_type="user",
        target_id=str(report.reported_id),
        details=f"Бан по жалобе #{report_id}: {resolution_text}",
    )

    # Уведомляем нарушителя в боте
    try:
        from bot.utils.multi_bot import send_message_to_user
        await send_message_to_user(
            report.reported_id,
            f"🚫 <b>Ваш аккаунт заблокирован</b> модератором.\n\n"
            f"Причина: <i>{resolution_text}</i>\n\n"
            "Если вы считаете это ошибкой — обратитесь в поддержку.",
            db=db,
        )
    except Exception:
        pass

    return RedirectResponse("/admin/reports?status=pending", status_code=302)


@router.post("/reports/{report_id}/dismiss", dependencies=[Depends(check_csrf)])
async def dismiss_report(
    report_id: str,
    request: Request,
    note: str = Form(default=""),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Отклонить жалобу — нарушений не найдено."""
    try:
        report_uuid = uuid.UUID(report_id) if isinstance(report_id, str) else report_id
    except Exception:
        return RedirectResponse("/admin/reports?error=Некорректный+ID+жалобы", status_code=302)

    result = await db.execute(select(Report).where(Report.id == report_uuid))
    report = result.scalar_one_or_none()
    if not report:
        return RedirectResponse("/admin/reports?error=Жалоба+не+найдена", status_code=302)

    dismiss_text = note.strip() or "Нарушений не обнаружено"
    await db.execute(
        update(Report).where(Report.id == report_uuid).values(
            status=ReportStatus.dismissed,
            resolved_by=admin.id,
            resolution_note=dismiss_text,
            resolved_at=datetime.now(timezone.utc),
        )
    )
    await db.commit()

    await log_admin_action(
        db=db,
        admin=admin,
        action="dismiss_report",
        target_type="report",
        target_id=str(report_id),
        details=f"Отклонена жалоба на пользователя #{report.reported_id}: {dismiss_text}",
    )

    return RedirectResponse("/admin/reports?status=pending", status_code=302)


from database.project_metrics import STATES, state_column

_PROJECT_FILTERS = {**STATES, "review": "На проверке", "blocked": "Заблокированы", "reported": "С жалобами", "all": "Все"}
_PROJECT_PAGE_SIZE = 20


@router.get("/projects/analytics", response_class=HTMLResponse)
async def project_analytics(request: Request, days: int = Query(14),
                            admin=Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    from fastapi import HTTPException
    from database.project_metrics import report
    if days not in (7, 14, 30):
        raise HTTPException(422, 'Выберите 7, 14 или 30 дней')
    return templates.TemplateResponse(request=request, name="admin/project_metrics.html",
        context={"admin": admin, "stats": await report(db, days)})


@router.get("/projects", response_class=HTMLResponse)
async def projects_page(
    request: Request,
    status: str = Query("review"),
    page: int = Query(1, ge=1, le=100000000),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    from database.models import Project
    from database.project_lifecycle import policy, state

    if status not in _PROJECT_FILTERS:
        status = "review"
    query = select(Project)
    if status == "reported":
        query = query.where(Project.details["_reports"].as_string() != "{}")
    elif status != "all":
        query = query.where(state_column() == status)
    rows = (await db.scalars(
        query.order_by(Project.created_at.desc(), Project.id.desc())
        .offset((page - 1) * _PROJECT_PAGE_SIZE).limit(_PROJECT_PAGE_SIZE + 1)
    )).all()
    return templates.TemplateResponse(request=request, name="admin/projects.html", context={
        "admin": admin, "filters": _PROJECT_FILTERS, "status": status, "page": page,
        "projects": rows[:_PROJECT_PAGE_SIZE], "has_next": len(rows) > _PROJECT_PAGE_SIZE,
        "state": state, "days": await policy(db),
        "csrf_token": generate_csrf_token(request.cookies.get("admin_token", "")),
    })


def _project_redirect(status, page, error=None):
    from urllib.parse import urlencode

    params = {"status": status if status in _PROJECT_FILTERS else "review", "page": page}
    if error:
        params["error"] = error
    else:
        params["saved"] = "1"
    return RedirectResponse("/admin/projects?" + urlencode(params), status_code=303)


@router.post("/projects/{project_id}/moderate", dependencies=[Depends(check_csrf)])
async def moderate_project(
    request: Request,
    project_id: uuid.UUID,
    action: str = Form(...),
    reason: str = Form("", max_length=500),
    version: str = Form(""),
    status: str = Form("review"),
    page: int = Form(1, ge=1, le=100000000),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    from database.project_lifecycle import moderate

    reason = reason.strip()
    if action not in ("approve", "block", "dismiss") or "version" not in await request.form():
        return _project_redirect(status, page, "Обновите страницу и повторите действие.")
    if action == "block" and not reason:
        return _project_redirect(status, page, "Укажите причину блокировки.")
    try:
        await moderate(db, project_id, action, reason, version)
    except ValueError as exc:
        return _project_redirect(status, page, str(exc) or "Не удалось изменить проект.")
    await log_admin_action(db=db, admin=admin, action=f"project_{action}", target_type="project",
                           target_id=str(project_id), details=reason)
    return _project_redirect(status, page)


@router.post("/projects/settings", dependencies=[Depends(check_csrf)])
async def project_settings(
    days: str = Form("", max_length=200),
    status: str = Form("review"),
    page: int = Form(1, ge=1, le=100000000),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    from database.project_lifecycle import set_policy

    try:
        values = [int(value) for value in days.split(",")]
    except ValueError:
        return _project_redirect(status, page, "Введите целые числа через запятую.")
    try:
        await set_policy(db, values)
    except ValueError as exc:
        return _project_redirect(status, page, str(exc) or "Проверьте сроки.")
    await log_admin_action(db=db, admin=admin, action="project_settings", target_type="project_policy",
                           details=f"days={values}")
    return _project_redirect(status, page)
