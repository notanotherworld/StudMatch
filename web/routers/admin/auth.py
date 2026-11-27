"""
Авторизация модератора в веб-панели.
Защиты: rate limiting (Redis + fallback), Secure cookies, CSRF, JWT revocation, logout только через POST.
"""
import logging
from fastapi import APIRouter, Request, Form, Depends, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, func
from datetime import datetime, timezone

from web.dependencies import (
    get_db,
    verify_password,
    create_token,
    generate_csrf_token,
    check_csrf,
    get_current_admin,
    hash_password,
    validate_password_strength,
    get_client_ip,
    check_login_rate_limit,
    record_login_failure,
    clear_login_failures,
    revoke_jwt_token,
    mark_password_changed,
)
from web.utils.audit import log_admin_action
from database.models import Admin

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")
logger = logging.getLogger(__name__)


# ─── Страница логина ──────────────────────────────────────────
@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    return templates.TemplateResponse("admin/login.html", {"request": request, "error": None})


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
    await check_login_rate_limit("admin", client_ip, clean_login)

    result = await db.execute(
        select(Admin).where(func.lower(Admin.login) == clean_login, Admin.is_active == True)
    )
    admin = result.scalar_one_or_none()

    if not admin or not verify_password(password, admin.password_hash):
        await record_login_failure("admin", client_ip, clean_login)
        return templates.TemplateResponse(
            "admin/login.html",
            {"request": request, "error": "Неверный логин или пароль"},
            status_code=401,
        )

    # Успешный вход — сбрасываем счётчик
    await clear_login_failures("admin", client_ip, clean_login)

    # Обновляем last_login
    await db.execute(
        update(Admin).where(Admin.id == admin.id).values(last_login=datetime.now(timezone.utc))
    )
    await db.commit()

    token = create_token({"admin_id": admin.id, "role": admin.role.value})
    response = RedirectResponse(url="/admin/dashboard", status_code=302)
    is_secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        "admin_token", token,
        httponly=True,
        samesite="lax",
        secure=is_secure,
        max_age=3600 * 8,
    )
    return response


# ─── Logout строго через POST (защита от CSRF-logout + отзыв JWT) ──
@router.post("/logout", dependencies=[Depends(check_csrf)])
async def logout_post(request: Request):
    await revoke_jwt_token(request.cookies.get("admin_token"))
    response = RedirectResponse(url="/admin/login", status_code=302)
    response.delete_cookie("admin_token")
    return response


# ─── Смена пароля администратора ───────────────────────────────
@router.get("/change-password", response_class=HTMLResponse)
async def change_password_page(
    request: Request,
    admin=Depends(get_current_admin),
):
    return templates.TemplateResponse(
        "admin/change_password.html",
        {
            "request": request,
            "admin": admin,
            "error": None,
            "success": None,
            "csrf_token": getattr(request.state, "csrf_token", ""),
        },
    )


@router.post("/change-password", dependencies=[Depends(check_csrf)])
async def change_password(
    request: Request,
    old_password: str = Form(...),
    new_password: str = Form(...),
    confirm_password: str = Form(...),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    if not verify_password(old_password, admin.password_hash):
        return templates.TemplateResponse(
            "admin/change_password.html",
            {
                "request": request,
                "admin": admin,
                "error": "Текущий пароль указан неверно.",
                "success": None,
                "csrf_token": getattr(request.state, "csrf_token", ""),
            },
            status_code=400,
        )

    valid_pwd, pwd_err = validate_password_strength(new_password)
    if not valid_pwd:
        return templates.TemplateResponse(
            "admin/change_password.html",
            {
                "request": request,
                "admin": admin,
                "error": pwd_err or "Пароль недостаточно надёжен.",
                "success": None,
                "csrf_token": getattr(request.state, "csrf_token", ""),
            },
            status_code=400,
        )

    if new_password != confirm_password:
        return templates.TemplateResponse(
            "admin/change_password.html",
            {
                "request": request,
                "admin": admin,
                "error": "Новый пароль и подтверждение не совпадают.",
                "success": None,
                "csrf_token": getattr(request.state, "csrf_token", ""),
            },
            status_code=400,
        )

    new_hash = hash_password(new_password)
    await db.execute(update(Admin).where(Admin.id == admin.id).values(password_hash=new_hash))
    await db.commit()

    # Инвалидируем все ранее выданные сессии и перевыпускаем свежий токен для текущего браузера
    await revoke_jwt_token(request.cookies.get("admin_token"))
    await mark_password_changed("admin", admin.id)
    fresh_token = create_token({"admin_id": admin.id, "role": admin.role.value})
    fresh_csrf = generate_csrf_token(fresh_token)

    client_ip = get_client_ip(request)
    await log_admin_action(
        db, admin, action="admin_password_change",
        target_type="admin", target_id=str(admin.id),
        details="Администратор изменил пароль учетной записи",
        ip_address=client_ip,
    )

    response = templates.TemplateResponse(
        "admin/change_password.html",
        {
            "request": request,
            "admin": admin,
            "error": None,
            "success": "Пароль успешно изменён! Все остальные сессии завершены.",
            "csrf_token": fresh_csrf,
        },
    )
    is_secure = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        "admin_token", fresh_token,
        httponly=True,
        samesite="lax",
        secure=is_secure,
        max_age=3600 * 8,
    )
    return response
