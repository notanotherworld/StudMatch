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


@router.get('/projects/reviews', response_class=HTMLResponse)
async def project_reviews(request: Request, status: str = 'pending', page: int = Query(1, ge=1, le=100000),
                          admin=Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    from database.models import ProjectReview as R, Project
    if status not in ('pending', 'approved', 'rejected'):
        status = 'pending'
    rows = (await db.execute(select(R, Project.title).join(Project, Project.id == R.project_id)
                            .where(R.status == status).order_by(R.created, R.id).offset((page-1)*25).limit(26))).all()
    return templates.TemplateResponse(request=request, name='admin/project_reviews.html', context={
        'admin': admin, 'rows': rows[:25], 'more': len(rows)>25, 'status': status, 'page': page,
        'csrf_token': generate_csrf_token(request.cookies.get('admin_token',''))})


@router.post('/projects/reviews/{rid}', dependencies=[Depends(check_csrf)])
async def moderate_review(rid: uuid.UUID, action: str = Form(...), admin=Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    from database.project_reputation import moderate
    from fastapi import HTTPException
    try:
        await moderate(db, rid, action)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    await log_admin_action(db=db, admin=admin, action='project_review_'+action, target_type='project_review', target_id=str(rid))
    return RedirectResponse('/admin/projects/reviews', status_code=303)


_ORG_URL = '/admin/projects/organizations'


@router.get('/projects/organizations', response_class=HTMLResponse)
async def organizations(request: Request, key: uuid.UUID | None = None, days: int = 14,
                        page: int = Query(1, ge=1, le=100000), reps: int = Query(1, ge=1, le=100000),
                        admin=Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    from database import project_organizations as org
    from database.models import Employer, University, Project
    roles = (await db.execute(org.directory().order_by(org.Rep.user_id, org.Rep.id)
                             .offset((reps-1)*25).limit(26))).all()
    rows = (await db.execute(org.directory().join(org.Link, org.Link.representative_id == org.Rep.id)
                             .join(Project, Project.id == org.Link.project_id).add_columns(org.Link, Project)
                             .order_by((org.Link.status == 'pending').desc(), Project.title, Project.id)
                             .offset((page-1)*25).limit(26))).all()
    companies = (await db.execute(select(Employer.id, Employer.company_name).where(Employer.is_active.is_(True)).order_by(Employer.company_name))).all()
    schools = (await db.execute(select(University.id, University.name).where(University.is_active.is_(True)).order_by(University.name))).all()
    try:
        stats = await org.stats(db, None, key, days) if key else None
    except ValueError:
        stats = None
    return templates.TemplateResponse(request=request, name='admin/project_organizations.html', context={
        'admin': admin, 'roles': roles[:25], 'rows': rows[:25], 'stats': stats, 'key': key,
        'page': page, 'reps': reps, 'more': len(rows)>25, 'more_reps': len(roles)>25,
        'groups': [('company','Компания',companies),('university','Вуз',schools)],
        'csrf_token': generate_csrf_token(request.cookies.get('admin_token',''))})


async def org_result(db, admin, operation, action, target):
    from urllib.parse import urlencode
    try:
        result = await operation
    except ValueError as exc:
        await db.rollback()
        return RedirectResponse(_ORG_URL + '?' + urlencode({'error':str(exc)}),status_code=303)
    await log_admin_action(db=db, admin=admin, action='org_'+action, target_type='project_org', target_id=str(result or target))
    return RedirectResponse(_ORG_URL+'?saved=1',status_code=303)


@router.post('/projects/organizations/grant', dependencies=[Depends(check_csrf)])
async def grant_rep(kind: str = Form(...), org_id: int = Form(...), user_id: int = Form(...), role: str = Form(...),
                    admin=Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    from database.project_organizations import grant
    return await org_result(db,admin,grant(db,kind,org_id,user_id,role),'grant',user_id)


@router.post('/projects/organizations/revoke/{key}', dependencies=[Depends(check_csrf)])
async def revoke_rep(key: uuid.UUID, admin=Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    from database.project_organizations import revoke
    return await org_result(db,admin,revoke(db,key),'revoke',key)


@router.post('/projects/organizations/decision/{rid}', dependencies=[Depends(check_csrf)])
async def decide_affiliation(rid: uuid.UUID, action: str = Form(...), admin=Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    from database.project_organizations import decide
    return await org_result(db,admin,decide(db,rid,action),action,rid)
