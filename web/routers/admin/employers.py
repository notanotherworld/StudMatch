"""Управление работодателями, вакансиями и выдача доступа к анкетам."""
from fastapi import APIRouter, Request, Depends, Form, Query, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, or_
from sqlalchemy.orm import selectinload
from typing import Optional
from urllib.parse import quote_plus
from datetime import datetime, timezone
import html
import logging
import uuid

from web.dependencies import get_db, get_current_admin, require_superadmin, hash_password, check_csrf, generate_csrf_token, validate_password_strength
from web.routers.webapp import sanitize_portfolio_url
from database import visibility
from database.crud import _to_utc_aware
from database.models import Employer, EmployerProfileAccess, Profile, User, University, EmployerRequest, UserPrivacy
from database.vacancy_crud import (
    create_invite_token,
    list_employer_invites,
    get_active_recruiters_for_employer,
    revoke_recruiter_by_id,
)
from services.vacancy_matching import (
    VacancyDomainError,
    get_effective_employer_quotas,
    get_employer_vacancy_quota_status,
    get_hr_daily_likes_status,
)
from services.hr_registration import (
    approve_employer_registration,
    list_employer_registrations,
    reject_employer_registration,
)
from bot.config import settings as app_settings
from web.utils.audit import log_admin_action

logger = logging.getLogger(__name__)

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


@router.get("/employers", response_class=HTMLResponse)
async def list_employers(
    request: Request,
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
    error: Optional[str] = Query(default=None),
    success: Optional[str] = Query(default=None),
):
    result = await db.execute(
        select(Employer).options(selectinload(Employer.profile_accesses)).order_by(Employer.created_at.desc())
    )
    employers = result.scalars().all()

    # Заявки работодателей на подбор
    req_res = await db.execute(
        select(EmployerRequest).options(selectinload(EmployerRequest.employer)).order_by(EmployerRequest.created_at.desc())
    )
    requests_list = req_res.scalars().all()

    registrations = await list_employer_registrations(db, limit=100)
    pending_reg_count = sum(1 for r in registrations if r.status == "pending")

    token_str = generate_csrf_token(request.cookies.get("admin_token", ""))

    return templates.TemplateResponse(
        "admin/employers.html",
        {
            "request": request,
            "admin": admin,
            "employers": employers,
            "requests_list": requests_list,
            "registrations": registrations,
            "pending_reg_count": pending_reg_count,
            "csrf_token": token_str,
            "error_msg": error,
            "success_msg": success,
        },
    )


@router.post("/employers/registrations/{request_id}/approve", dependencies=[Depends(check_csrf)])
async def approve_registration_route(
    request_id: str,
    moderation_note: str = Form(default=""),
    admin=Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    try:
        req_uuid = uuid.UUID(str(request_id).strip())
    except ValueError:
        return RedirectResponse(f"/admin/employers?error={quote_plus('Некорректный ID заявки')}", status_code=302)

    try:
        res = await approve_employer_registration(
            db,
            request_id=req_uuid,
            admin_id=admin.id,
            moderation_note=moderation_note.strip() or None,
        )
    except VacancyDomainError as exc:
        return RedirectResponse(f"/admin/employers?error={quote_plus(exc.message)}", status_code=302)

    emp = res["employer"]
    await log_admin_action(
        db=db,
        admin=admin,
        action="approve_employer_registration",
        target_type="employer_registration",
        target_id=str(req_uuid),
        details=f"Одобрена регистрация компании «{emp.company_name}» (employer_id={emp.id}, login={emp.login})",
    )
    return RedirectResponse(
        f"/admin/employers?success={quote_plus(f'Компания «{emp.company_name}» одобрена и активирована')}",
        status_code=302,
    )


@router.post("/employers/registrations/{request_id}/reject", dependencies=[Depends(check_csrf)])
async def reject_registration_route(
    request_id: str,
    moderation_note: str = Form(default=""),
    admin=Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    try:
        req_uuid = uuid.UUID(str(request_id).strip())
    except ValueError:
        return RedirectResponse(f"/admin/employers?error={quote_plus('Некорректный ID заявки')}", status_code=302)

    try:
        reg = await reject_employer_registration(
            db,
            request_id=req_uuid,
            admin_id=admin.id,
            moderation_note=moderation_note.strip() or None,
        )
    except VacancyDomainError as exc:
        return RedirectResponse(f"/admin/employers?error={quote_plus(exc.message)}", status_code=302)

    await log_admin_action(
        db=db,
        admin=admin,
        action="reject_employer_registration",
        target_type="employer_registration",
        target_id=str(req_uuid),
        details=f"Отклонена заявка компании «{reg.company_name}»",
    )
    return RedirectResponse(
        f"/admin/employers?success={quote_plus(f'Заявка «{reg.company_name}» отклонена')}",
        status_code=302,
    )


@router.post("/employers/create", dependencies=[Depends(check_csrf)])
async def create_employer(
    request: Request,
    company_name: str = Form(...),
    contact_name: str = Form(...),
    login: str = Form(...),
    password: str = Form(...),
    company_description: str = Form(default=""),
    vacancies_description: str = Form(default=""),
    tg_contact: str = Form(default=""),
    website: str = Form(default=""),
    admin=Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy import func, text
    clean_login = login.strip().lower()

    # H11: Проверка сложности пароля (мин. 8 символов, буква и цифра)
    valid_pwd, pwd_err = validate_password_strength(password)
    if not valid_pwd:
        return RedirectResponse(f"/admin/employers?error={quote_plus(pwd_err or 'Слабый пароль')}", status_code=302)

    # ADM-C3: Валидация URL сайта компании (только http:// / https://)
    clean_website = None
    if website and website.strip():
        try:
            clean_website = sanitize_portfolio_url(website.strip())
        except HTTPException:
            clean_website = None
        if not clean_website:
            return RedirectResponse(
                f"/admin/employers?error={quote_plus('Некорректный URL сайта (разрешены только http:// и https://)')}",
                status_code=302,
            )

    # Проверяем уникальность логина
    existing = await db.scalar(select(Employer).where(Employer.login == clean_login))
    if existing:
        return RedirectResponse("/admin/employers?error=Работодатель+с+таким+логином+уже+существует", status_code=302)

    try:
        max_id = await db.scalar(select(func.max(Employer.id))) or 0
        next_id = max_id + 1

        employer = Employer(
            id=next_id,
            company_name=company_name.strip(),
            contact_name=contact_name.strip(),
            login=clean_login,
            password_hash=hash_password(password),
            company_description=company_description.strip() or None,
            vacancies_description=vacancies_description.strip() or None,
            tg_contact=tg_contact.strip() or None,
            website=clean_website,
            created_by=admin.id,
        )
        db.add(employer)
        await db.commit()
        await db.refresh(employer)

        try:
            await db.execute(text("SELECT setval('employers_id_seq', (SELECT MAX(id) FROM employers))"))
            await db.commit()
        except Exception:
            pass

        await log_admin_action(
            db=db,
            admin=admin,
            action="create_employer",
            target_type="employer",
            target_id=str(employer.id),
            details=f"Создан аккаунт работодателя #{employer.id} «{company_name.strip()}» (логин: {clean_login})",
        )
        return RedirectResponse("/admin/employers?success=Аккаунт+работодателя+успешно+создан", status_code=302)
    except Exception as e:
        await db.rollback()
        return RedirectResponse(f"/admin/employers?error=Ошибка+создания:+{str(e)[:50]}", status_code=302)


@router.get("/employers/{employer_id}", response_class=HTMLResponse)
async def employer_detail(
    employer_id: int,
    request: Request,
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
    q: str = Query(default=""),
    university_id: int = Query(default=0),
    year: int = Query(default=0),
    error: Optional[str] = Query(default=None),
    success: Optional[str] = Query(default=None),
):
    result = await db.execute(
        select(Employer)
        .options(
            selectinload(Employer.profile_accesses)
            .selectinload(EmployerProfileAccess.profile)
            .selectinload(Profile.user)
            .selectinload(User.university)
        )
        .where(Employer.id == employer_id)
    )
    employer = result.scalar_one_or_none()
    if not employer:
        return RedirectResponse("/admin/employers", status_code=302)

    # Получаем список вузов для фильтра
    unis_res = await db.execute(select(University).where(University.is_active == True).order_by(University.name))
    universities = unis_res.scalars().all()

    # Комплексный поиск студентов для выдачи доступа
    search_profiles = []
    clean_q = q.strip()
    clean_q_term = clean_q.lstrip("@")

    conditions = [
        or_(Profile.is_complete == True, Profile.career_is_complete == True),
        User.is_active == True,
        Profile.is_visible == True,
        visibility.permitted('employers'),
        or_(UserPrivacy.allow_employer_access.is_(None), UserPrivacy.allow_employer_access == True),
    ]

    if clean_q_term:
        q_filters = [
            Profile.name.ilike(f"%{clean_q_term}%"),
            Profile.major.ilike(f"%{clean_q_term}%"),
            Profile.goal.ilike(f"%{clean_q_term}%"),
            Profile.custom_interests.ilike(f"%{clean_q_term}%"),
            Profile.career_goal.ilike(f"%{clean_q_term}%"),
            Profile.career_custom_skills.ilike(f"%{clean_q_term}%"),
            Profile.career_work_format.ilike(f"%{clean_q_term}%"),
            User.tg_username.ilike(f"%{clean_q_term}%"),
            User.email.ilike(f"%{clean_q_term}%"),
        ]
        if clean_q_term.isdigit():
            q_filters.append(User.id == int(clean_q_term))
        conditions.append(or_(*q_filters))

    if university_id:
        conditions.append(User.university_id == university_id)
    if year:
        conditions.append(Profile.year == year)

    # Исключаем анкеты, к которым уже выдан legacy-доступ этому работодателю (vacancy_id IS NULL)
    already_granted_profile_ids = [
        acc.profile_id
        for acc in employer.profile_accesses
        if acc.profile_id and acc.vacancy_id is None
    ]
    if already_granted_profile_ids:
        conditions.append(~Profile.id.in_(already_granted_profile_ids))

    if clean_q or university_id or year:
        search_result = await db.execute(
            select(Profile)
            .options(
                selectinload(Profile.user).selectinload(User.university),
                selectinload(Profile.user).selectinload(User.achievements),
                selectinload(Profile.user).selectinload(User.privacy),
            )
            .join(User, Profile.user_id == User.id)
            .outerjoin(UserPrivacy, UserPrivacy.user_id == User.id)
            .where(*conditions)
            .order_by(Profile.rating_score.desc())
            .limit(20)
        )
        search_profiles = search_result.scalars().all()

    invites = await list_employer_invites(db, employer_id)
    recruiters = await get_active_recruiters_for_employer(db, employer_id)
    effective_quotas = await get_effective_employer_quotas(employer)
    vacancy_quota = await get_employer_vacancy_quota_status(db, employer)
    likes_quota = await get_hr_daily_likes_status(db, employer)

    now_utc = datetime.now(timezone.utc)
    bot_username = (getattr(app_settings, "BOT_USERNAME", "") or "edudating_bot").strip().lstrip("@")
    invite_rows = []
    for inv in invites:
        exp_utc = _to_utc_aware(inv.expires_at)
        is_expired = bool(exp_utc is not None and exp_utc <= now_utc)
        is_exhausted = bool(inv.uses_count >= inv.max_uses or not inv.is_active)
        invite_rows.append(
            {
                "id": inv.id,
                "token": inv.token,
                "max_uses": inv.max_uses,
                "uses_count": inv.uses_count,
                "expires_at": exp_utc,
                "is_active": inv.is_active,
                "is_expired": is_expired,
                "is_exhausted": is_exhausted,
                "start_cmd": f"/start hr_{inv.token}",
                "deep_link": f"https://t.me/{bot_username}?start=hr_{inv.token}",
                "created_at": _to_utc_aware(inv.created_at),
            }
        )

    tariff_until_dt = _to_utc_aware(employer.tariff_until)
    tariff_until_input = tariff_until_dt.strftime("%Y-%m-%d") if tariff_until_dt else ""

    token_str = generate_csrf_token(request.cookies.get("admin_token", ""))

    return templates.TemplateResponse(
        "admin/employer_detail.html",
        {
            "request": request,
            "admin": admin,
            "employer": employer,
            "q": q,
            "university_id": university_id,
            "year": year,
            "universities": universities,
            "search_profiles": search_profiles,
            "invite_rows": invite_rows,
            "recruiters": recruiters,
            "bot_username": bot_username,
            "effective_quotas": effective_quotas,
            "vacancy_quota": vacancy_quota,
            "likes_quota": likes_quota,
            "tariff_until_input": tariff_until_input,
            "csrf_token": token_str,
            "error_msg": error,
            "success_msg": success,
        },
    )


@router.post("/employers/{employer_id}/update", dependencies=[Depends(check_csrf)])
async def update_employer(
    employer_id: int,
    company_name: str = Form(...),
    contact_name: str = Form(...),
    company_description: str = Form(default=""),
    vacancies_description: str = Form(default=""),
    tg_contact: str = Form(default=""),
    website: str = Form(default=""),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    clean_website = None
    if website and website.strip():
        try:
            clean_website = sanitize_portfolio_url(website.strip())
        except HTTPException:
            clean_website = None
        if not clean_website:
            return RedirectResponse(
                f"/admin/employers/{employer_id}?error={quote_plus('Некорректный URL сайта (разрешены только http:// и https://)')}",
                status_code=302,
            )

    clean_company = company_name.strip()
    await db.execute(
        update(Employer)
        .where(Employer.id == employer_id)
        .values(
            company_name=clean_company,
            contact_name=contact_name.strip(),
            company_description=company_description.strip() or None,
            vacancies_description=vacancies_description.strip() or None,
            tg_contact=tg_contact.strip() or None,
            website=clean_website,
        )
    )
    await db.commit()

    await log_admin_action(
        db=db,
        admin=admin,
        action="update_employer",
        target_type="employer",
        target_id=str(employer_id),
        details=f"Обновлены данные работодателя #{employer_id} «{clean_company}»",
    )

    return RedirectResponse(f"/admin/employers/{employer_id}?success=Данные+компании+обновлены", status_code=302)


@router.post("/employers/{employer_id}/grant", dependencies=[Depends(check_csrf)])
async def grant_access(
    employer_id: int,
    profile_id: str = Form(...),
    note: str = Form(default=""),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        profile_uuid = uuid.UUID(str(profile_id).strip())
    except Exception:
        return RedirectResponse(f"/admin/employers/{employer_id}?error=Некорректный+идентификатор+анкеты", status_code=302)

    try:
        # ADM-C7: Проверяем статус и приватность студента ДО выдачи доступа
        prof_res = await db.execute(
            select(Profile)
            .options(selectinload(Profile.user).selectinload(User.privacy))
            .where(Profile.id == profile_uuid)
        )
        student_prof = prof_res.scalar_one_or_none()
        if not student_prof or not student_prof.user or not student_prof.user.is_active or not student_prof.is_visible:
            return RedirectResponse(
                f"/admin/employers/{employer_id}?error={quote_plus('Анкета недоступна или скрыта пользователем')}",
                status_code=302,
            )
        if not await visibility.allowed(db, student_prof.user_id, 'employers') or (student_prof.user.privacy and student_prof.user.privacy.allow_employer_access is False):
            return RedirectResponse(
                f"/admin/employers/{employer_id}?error={quote_plus('Студент запретил передачу анкеты работодателям в настройках приватности')}",
                status_code=302,
            )

        # Проверяем, существует ли уже legacy-доступ (vacancy_id IS NULL)
        existing = await db.scalar(
            select(EmployerProfileAccess).where(
                EmployerProfileAccess.employer_id == employer_id,
                EmployerProfileAccess.profile_id == profile_uuid,
                EmployerProfileAccess.vacancy_id.is_(None),
            )
        )
        if existing:
            if note.strip():
                existing.note = note.strip()
                await db.commit()
            return RedirectResponse(f"/admin/employers/{employer_id}?success=Доступ+к+анкете+уже+был+выдан+ранее", status_code=302)

        access = EmployerProfileAccess(
            id=uuid.uuid4(),
            employer_id=employer_id,
            profile_id=profile_uuid,
            vacancy_id=None,
            source="admin_grant",
            granted_by=admin.id,
            note=note.strip() or None,
        )
        db.add(access)
        await db.commit()

        emp_res = await db.execute(select(Employer).where(Employer.id == employer_id))
        emp = emp_res.scalar_one_or_none()

        student_name = student_prof.name if student_prof else str(profile_uuid)
        emp_name = emp.company_name if emp else str(employer_id)

        await log_admin_action(
            db=db,
            admin=admin,
            action="grant_employer_profile_access",
            target_type="employer",
            target_id=str(employer_id),
            details=f"Выдан доступ к анкете студента {student_name} работодателю «{emp_name}» (заметка: {note})",
        )

        # Уведомляем студента в Telegram с информацией о работодателе и открытых вакансиях
        if student_prof and emp:
            from bot.utils.multi_bot import send_message_to_user
            try:
                msg = (
                    f"👔 <b>Вашей анкетой заинтересовался работодатель!</b>\n\n"
                    f"🏢 <b>Компания:</b> {html.escape(emp.company_name or '')}\n"
                )
                if emp.company_description:
                    msg += f"📝 <b>О компании:</b> {html.escape(emp.company_description)}\n"
                if emp.vacancies_description:
                    msg += f"💼 <b>Свободные вакансии:</b> {html.escape(emp.vacancies_description)}\n"
                if emp.tg_contact:
                    contact = html.escape(emp.tg_contact.strip().lstrip("@"))
                    msg += f"\n🔗 <b>Контакт для связи:</b> @{contact}"
                elif emp.website:
                    msg += f"\n🌐 <b>Сайт компании:</b> {html.escape(emp.website)}"

                await send_message_to_user(student_prof.user_id, msg, db=db)
            except Exception as notify_err:
                logger.warning(f"Failed to notify student {student_prof.user_id} on employer grant: {notify_err}")

        return RedirectResponse(f"/admin/employers/{employer_id}?success=Кандидат+успешно+выдан+работодателю", status_code=302)
    except Exception as e:
        await db.rollback()
        return RedirectResponse(f"/admin/employers/{employer_id}?error=Ошибка+выдачи:+{quote_plus(str(e)[:50])}", status_code=302)


@router.post("/employers/{employer_id}/toggle", dependencies=[Depends(check_csrf)])
async def toggle_employer(
    employer_id: int,
    admin=Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Employer).where(Employer.id == employer_id))
    employer = result.scalar_one_or_none()
    if employer:
        new_status = not employer.is_active
        await db.execute(
            update(Employer).where(Employer.id == employer_id).values(is_active=new_status)
        )
        await db.commit()

        await log_admin_action(
            db=db,
            admin=admin,
            action="toggle_employer",
            target_type="employer",
            target_id=str(employer_id),
            details=f"Изменён статус активности работодателя #{employer_id} «{employer.company_name}» -> {'Активен' if new_status else 'Отключён'}",
        )
    return RedirectResponse("/admin/employers", status_code=302)


@router.post("/employers/requests/{request_id}/status", dependencies=[Depends(check_csrf)])
async def update_employer_request_status(
    request_id: str,
    status: str = Form(...),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        req_uuid = uuid.UUID(request_id)
    except Exception:
        return RedirectResponse("/admin/employers", status_code=302)

    req_obj = await db.scalar(select(EmployerRequest).where(EmployerRequest.id == req_uuid))
    if req_obj and status in ("pending", "in_progress", "completed", "rejected"):
        req_obj.status = status
        await db.commit()

        await log_admin_action(
            db=db,
            admin=admin,
            action="update_employer_request_status",
            target_type="employer_request",
            target_id=str(request_id),
            details=f"Изменён статус заявки «{req_obj.title}» -> {status}",
        )

    return RedirectResponse("/admin/employers?success=Статус+заявки+обновлен", status_code=302)


@router.post("/employers/{employer_id}/tariff", dependencies=[Depends(check_csrf)])
async def update_employer_tariff(
    employer_id: int,
    tariff_name: str = Form(default="free"),
    max_active_vacancies: int = Form(default=3),
    daily_likes_limit: int = Form(default=30),
    tariff_until: Optional[str] = Form(default=None),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    employer = await db.scalar(select(Employer).where(Employer.id == employer_id))
    if not employer:
        return RedirectResponse("/admin/employers", status_code=302)

    clean_tariff = (tariff_name or "free").strip()[:30] or "free"
    clean_vac_limit = min(100_000, max(0, int(max_active_vacancies)))
    clean_likes_limit = min(100_000, max(0, int(daily_likes_limit)))

    parsed_until: Optional[datetime] = None
    raw_until = (tariff_until or "").strip()
    if raw_until:
        try:
            if len(raw_until) == 10:
                parsed_until = datetime.strptime(raw_until, "%Y-%m-%d").replace(
                    hour=23, minute=59, second=59, tzinfo=timezone.utc
                )
            else:
                parsed_until = _to_utc_aware(datetime.fromisoformat(raw_until))
        except ValueError:
            return RedirectResponse(
                f"/admin/employers/{employer_id}?error={quote_plus('Некорректный формат даты тарифа')}",
                status_code=302,
            )

    employer.tariff_name = clean_tariff
    employer.max_active_vacancies = clean_vac_limit
    employer.daily_likes_limit = clean_likes_limit
    employer.tariff_until = parsed_until
    await db.commit()

    until_label = parsed_until.strftime("%Y-%m-%d") if parsed_until else "бессрочно"
    await log_admin_action(
        db=db,
        admin=admin,
        action="update_employer_tariff",
        target_type="employer",
        target_id=str(employer_id),
        details=(
            f"Обновлён тариф работодателя #{employer_id} «{employer.company_name}»: "
            f"tariff={clean_tariff}, max_vac={clean_vac_limit}, daily_likes={clean_likes_limit}, until={until_label}"
        ),
    )

    return RedirectResponse(
        f"/admin/employers/{employer_id}?success={quote_plus('Тариф и квоты обновлены')}",
        status_code=302,
    )


@router.post("/employers/{employer_id}/invites", dependencies=[Depends(check_csrf)])
async def create_employer_invite(
    employer_id: int,
    max_uses: int = Form(default=1),
    expires_hours: Optional[int] = Form(default=None),
    expires_days: Optional[int] = Form(default=None),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    employer = await db.scalar(select(Employer).where(Employer.id == employer_id))
    if not employer:
        return RedirectResponse("/admin/employers", status_code=302)

    if expires_hours is not None:
        resolved_hours = int(expires_hours)
    elif expires_days is not None:
        resolved_hours = int(expires_days) * 24
    else:
        resolved_hours = 72
    resolved_hours = max(1, min(resolved_hours, 24 * 365))
    resolved_uses = max(1, min(int(max_uses), 1000))

    invite = await create_invite_token(
        db,
        employer_id=employer_id,
        created_by_admin_id=admin.id,
        max_uses=resolved_uses,
        expires_hours=resolved_hours,
    )

    await log_admin_action(
        db=db,
        admin=admin,
        action="create_employer_invite",
        target_type="employer",
        target_id=str(employer_id),
        details=(
            f"Создана инвайт-ссылка для работодателя #{employer_id} «{employer.company_name}»: "
            f"max_uses={resolved_uses}, expires_hours={resolved_hours}, token_prefix={invite.token[:8]}"
        ),
    )

    return RedirectResponse(
        f"/admin/employers/{employer_id}?success={quote_plus('Инвайт-ссылка создана')}",
        status_code=302,
    )


@router.post("/employers/{employer_id}/recruiters/revoke", dependencies=[Depends(check_csrf)])
async def revoke_employer_recruiter(
    employer_id: int,
    recruiter_id: str = Form(...),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        rec_uuid = uuid.UUID(str(recruiter_id).strip())
    except ValueError:
        return RedirectResponse(
            f"/admin/employers/{employer_id}?error={quote_plus('Некорректный ID рекрутера')}",
            status_code=302,
        )

    ok = await revoke_recruiter_by_id(db, rec_uuid, employer_id=employer_id)
    if not ok:
        return RedirectResponse(
            f"/admin/employers/{employer_id}?error={quote_plus('Рекрутер не найден или уже отозван')}",
            status_code=302,
        )

    await log_admin_action(
        db=db,
        admin=admin,
        action="revoke_employer_recruiter",
        target_type="employer",
        target_id=str(employer_id),
        details=f"Отозван доступ рекрутера {rec_uuid} у работодателя #{employer_id}",
    )

    return RedirectResponse(
        f"/admin/employers/{employer_id}?success={quote_plus('Доступ рекрутера отозван')}",
        status_code=302,
    )


@router.post("/employers/{employer_id}/recruiters/{recruiter_id}/revoke", dependencies=[Depends(check_csrf)])
async def revoke_employer_recruiter_by_path(
    employer_id: int,
    recruiter_id: str,
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    return await revoke_employer_recruiter(
        employer_id=employer_id,
        recruiter_id=recruiter_id,
        admin=admin,
        db=db,
    )
