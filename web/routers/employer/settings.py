"""
Настройки компании и профиля HR:
Редактирование контактных данных, загрузка логотипа, привязанные рекрутеры и смена пароля.
"""
from typing import Optional
from urllib.parse import quote_plus
import uuid

from fastapi import APIRouter, Request, Depends, Form, Query, HTTPException, UploadFile, File
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import update

from web.dependencies import (
    get_db,
    get_current_employer,
    verify_password,
    hash_password,
    check_csrf,
    validate_password_strength,
    create_token,
    revoke_jwt_token,
    mark_password_changed,
)
from web.routers.webapp import sanitize_portfolio_url
from web.utils.uploads import save_avatar_upload
from database.models import Employer
from database.crud import get_employer_profile_counts
from database.vacancy_crud import (
    get_active_recruiters_for_employer,
    get_total_unread_hr_messages_count,
    revoke_recruiter_by_id,
)
from services.vacancy_matching import (
    get_employer_vacancy_quota_status,
    get_hr_daily_likes_status,
)

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(
    request: Request,
    success: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """Страница настроек работодателя."""
    recruiters = await get_active_recruiters_for_employer(db, employer.id)
    vacancy_quota = await get_employer_vacancy_quota_status(db, employer)
    likes_quota = await get_hr_daily_likes_status(db, employer)
    counts = await get_employer_profile_counts(db, employer.id)
    unread_chats_count = await get_total_unread_hr_messages_count(db, employer.id)

    return templates.TemplateResponse(
        "employer/settings.html",
        {
            "request": request,
            "employer": employer,
            "recruiters": recruiters,
            "vacancy_quota": vacancy_quota,
            "likes_quota": likes_quota,
            "counts": counts,
            "unread_chats_count": unread_chats_count,
            "success": success,
            "error": error,
        },
    )


@router.post("/settings/profile", dependencies=[Depends(check_csrf)])
async def update_profile(
    request: Request,
    contact_name: str = Form(...),
    tg_contact: str = Form(default=""),
    website: str = Form(default=""),
    company_description: str = Form(default=""),
    vacancies_description: str = Form(default=""),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """Обновление контактной информации компании."""
    clean_website = None
    if website and website.strip():
        try:
            clean_website = sanitize_portfolio_url(website.strip())
        except HTTPException:
            clean_website = None
        if not clean_website:
            return RedirectResponse(
                f"/employer/settings?error={quote_plus('Некорректный URL сайта (разрешены только http:// и https://)')}",
                status_code=302,
            )

    await db.execute(
        update(Employer)
        .where(Employer.id == employer.id)
        .values(
            contact_name=contact_name.strip(),
            tg_contact=tg_contact.strip() if tg_contact else None,
            website=clean_website,
            company_description=company_description.strip() if company_description else None,
            vacancies_description=vacancies_description.strip() if vacancies_description else None,
        )
    )
    await db.commit()
    return RedirectResponse("/employer/settings?success=Профиль+успешно+обновлен", status_code=302)


@router.post("/settings/logo", dependencies=[Depends(check_csrf)])
async def upload_company_logo(
    request: Request,
    logo: UploadFile = File(...),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """Загрузка и сохранение логотипа компании."""
    logo_url = await save_avatar_upload(logo)
    if not logo_url:
        return RedirectResponse(
            f"/employer/settings?error={quote_plus('Не удалось загрузить логотип. Допустимы JPG, PNG или WEBP до 10 МБ.')}",
            status_code=302,
        )

    await db.execute(
        update(Employer)
        .where(Employer.id == employer.id)
        .values(logo_url=logo_url)
    )
    await db.commit()
    return RedirectResponse("/employer/settings?success=Логотип+компании+обновлен", status_code=302)


@router.post("/settings/recruiters/revoke", dependencies=[Depends(check_csrf)])
async def revoke_recruiter_form(
    request: Request,
    recruiter_id: str = Form(...),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """Отзыв доступа привязанного рекрутера (через form field)."""
    return await _handle_revoke_recruiter(recruiter_id, employer, db)


@router.post("/settings/recruiters/{recruiter_id}/revoke", dependencies=[Depends(check_csrf)])
async def revoke_recruiter_path(
    recruiter_id: str,
    request: Request,
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """Отзыв доступа привязанного рекрутера (через path param)."""
    return await _handle_revoke_recruiter(recruiter_id, employer, db)


async def _handle_revoke_recruiter(
    raw_recruiter_id: str,
    employer: Employer,
    db: AsyncSession,
) -> RedirectResponse:
    try:
        rec_uuid = uuid.UUID(str(raw_recruiter_id).strip())
    except ValueError:
        return RedirectResponse(
            f"/employer/settings?error={quote_plus('Некорректный идентификатор рекрутера')}",
            status_code=302,
        )

    ok = await revoke_recruiter_by_id(db, rec_uuid, employer_id=employer.id)
    if not ok:
        return RedirectResponse(
            f"/employer/settings?error={quote_plus('Рекрутер не найден или уже отозван')}",
            status_code=302,
        )
    return RedirectResponse("/employer/settings?success=Доступ+рекрутера+отозван", status_code=302)


@router.post("/settings/password", dependencies=[Depends(check_csrf)])
async def change_password(
    request: Request,
    current_password: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """Смена пароля от кабинета работодателя."""
    if not verify_password(current_password, employer.password_hash):
        return RedirectResponse("/employer/settings?error=Текущий+пароль+введен+неверно", status_code=302)

    # H11: Проверка сложности пароля (мин. 8 символов, буква и цифра)
    valid_pwd, pwd_err = validate_password_strength(new_password)
    if not valid_pwd:
        return RedirectResponse(f"/employer/settings?error={quote_plus(pwd_err or 'Слабый пароль')}", status_code=302)

    if new_password != confirm_password:
        return RedirectResponse("/employer/settings?error=Новые+пароли+не+совпадают", status_code=302)

    new_hash = hash_password(new_password)
    await db.execute(
        update(Employer)
        .where(Employer.id == employer.id)
        .values(password_hash=new_hash)
    )
    await db.commit()

    # ADM-H11: Отзываем старые JWT-сессии и перевыпускаем куку для текущего браузера
    await revoke_jwt_token(request.cookies.get("employer_token"))
    await mark_password_changed("employer", employer.id)
    fresh_token = create_token({"employer_id": employer.id})
    response = RedirectResponse("/employer/settings?success=Пароль+успешно+изменен", status_code=302)
    is_secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        "employer_token",
        fresh_token,
        httponly=True,
        samesite="lax",
        secure=is_secure,
        max_age=3600 * 8,
    )
    return response
