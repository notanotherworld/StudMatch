"""
Авторизация работодателя/HR.
Защиты: rate limiting (Redis + fallback), Secure cookies, CSRF, JWT revocation, logout только через POST.
"""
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


# ─── Logout строго через POST (защита от CSRF-logout + отзыв JWT) ──
@router.post("/logout", dependencies=[Depends(check_csrf)])
async def logout_post(request: Request):
    await revoke_jwt_token(request.cookies.get("employer_token"))
    response = RedirectResponse(url="/employer/login", status_code=302)
    response.delete_cookie("employer_token")
    return response
