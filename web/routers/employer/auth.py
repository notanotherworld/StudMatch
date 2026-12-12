"""
Авторизация работодателя/HR.
Защиты: rate limiting (Redis + fallback), Secure cookies, CSRF, JWT revocation, logout только через POST.
"""
from typing import Optional

from fastapi import APIRouter, Request, Form, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from web.dependencies import (
    get_db,
    verify_password,
    create_token,
    check_csrf,
    get_client_ip,
    check_login_rate_limit,
    record_login_failure,
    clear_login_failures,
    revoke_jwt_token,
)
from database.models import Employer
from web.utils.legal import get_legal_context

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


# ─── Страница логина ──────────────────────────────────────────
@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, db: AsyncSession = Depends(get_db)):
    legal = await get_legal_context(db)
    return templates.TemplateResponse("employer/login.html", {"request": request, "error": None, "legal": legal})


@router.post("/login")
async def login(
    request: Request,
    login: str = Form(...),
    password: str = Form(...),
    db: AsyncSession = Depends(get_db),
):
    clean_login = login.strip().lower()
    client_ip = get_client_ip(request)

    # Брутфорс-защита по (IP, login) и по IP (ADM-H11)
    await check_login_rate_limit("employer", client_ip, clean_login)

    result = await db.execute(
        select(Employer).where(func.lower(Employer.login) == clean_login, Employer.is_active == True)
    )
    employer = result.scalar_one_or_none()

    if not employer or not verify_password(password, employer.password_hash):
        await record_login_failure("employer", client_ip, clean_login)
        legal = await get_legal_context(db)
        return templates.TemplateResponse(
            "employer/login.html",
            {"request": request, "error": "Неверный логин или пароль", "legal": legal},
            status_code=401,
        )

    await clear_login_failures("employer", client_ip, clean_login)

    token = create_token({"employer_id": employer.id})
    response = RedirectResponse(url="/employer/dashboard", status_code=302)
    is_secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        "employer_token", token,
        httponly=True,
        samesite="lax",
        secure=is_secure,
        max_age=3600 * 8,
    )
    return response


# ─── Саморегистрация компании / HR ───────────────────────────
@router.get("/register", response_class=HTMLResponse)
async def register_page(request: Request, db: AsyncSession = Depends(get_db)):
    legal = await get_legal_context(db)
    return templates.TemplateResponse(
        "employer/register.html",
        {"request": request, "error": None, "success": False, "form": {}, "legal": legal},
    )


@router.post("/register", response_class=HTMLResponse)
async def register_submit(
    request: Request,
    company_name: str = Form(...),
    contact_name: str = Form(...),
    desired_login: str = Form(...),
    password: str = Form(...),
    inn: str = Form(default=""),
    website: str = Form(default=""),
    contact_email: str = Form(default=""),
    tg_contact: str = Form(default=""),
    company_description: str = Form(default=""),
    agree_terms: Optional[str] = Form(default=None),
    db: AsyncSession = Depends(get_db),
):
    from services.hr_registration import submit_employer_registration
    from services.vacancy_matching import VacancyDomainError

    client_ip = get_client_ip(request)
    await check_login_rate_limit("employer_register", client_ip, desired_login.strip().lower() or "anon")

    form_data = {
        "company_name": company_name,
        "contact_name": contact_name,
        "desired_login": desired_login,
        "inn": inn,
        "website": website,
        "contact_email": contact_email,
        "tg_contact": tg_contact,
        "company_description": company_description,
    }
    legal = await get_legal_context(db)

    if not agree_terms:
        return templates.TemplateResponse(
            "employer/register.html",
            {
                "request": request,
                "error": "Подтвердите согласие с Условиями использования и Политикой конфиденциальности",
                "success": False,
                "form": form_data,
                "legal": legal,
            },
            status_code=400,
        )

    try:
        reg = await submit_employer_registration(
            db,
            company_name=company_name,
            contact_name=contact_name,
            desired_login=desired_login,
            password=password,
            inn=inn,
            website=website,
            company_description=company_description,
            contact_email=contact_email,
            tg_contact=tg_contact,
            source="web",
        )
    except VacancyDomainError as exc:
        await record_login_failure("employer_register", client_ip, desired_login.strip().lower() or "anon")
        return templates.TemplateResponse(
            "employer/register.html",
            {
                "request": request,
                "error": exc.message,
                "success": False,
                "form": form_data,
                "legal": legal,
            },
            status_code=exc.status_code,
        )

    return templates.TemplateResponse(
        "employer/register.html",
        {
            "request": request,
            "error": None,
            "success": True,
            "registration": reg,
            "form": {},
            "legal": legal,
        },
    )


# ─── Logout строго через POST (защита от CSRF-logout + отзыв JWT) ──
@router.post("/logout", dependencies=[Depends(check_csrf)])
async def logout_post(request: Request):
    await revoke_jwt_token(request.cookies.get("employer_token"))
    response = RedirectResponse(url="/employer/login", status_code=302)
    response.delete_cookie("employer_token")
    return response
