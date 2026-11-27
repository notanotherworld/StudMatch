"""
Настройки компании и профиля HR:
Редактирование контактных данных, описания компании и смена пароля.
"""
from typing import Optional
from urllib.parse import quote_plus
from fastapi import APIRouter, Request, Depends, Form, Query, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update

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
from database.models import Employer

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
    return templates.TemplateResponse(
        "employer/settings.html",
        {
            "request": request,
            "employer": employer,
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
