"""
FastAPI приложение: admin panel + HR cabinet + YooKassa webhook.
Защиты: CSRF context processor, security headers, OpenAPI отключён в prod.
"""
from fastapi import FastAPI, Request, Depends
from fastapi.responses import FileResponse, RedirectResponse, PlainTextResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from contextlib import asynccontextmanager
from urllib.parse import urlparse

from web.routers import landing, webapp, vacancies_api
from web.routers.admin import academy as admin_academy, partners as admin_partners
from web.routers.admin import (
    auth as admin_auth, dashboard, users, documents, ratings,
    payments as admin_payments, tariffs as admin_tariffs, employers, vacancies as admin_vacancies, universities,
    broadcast, tags, reports, health, audit, promos, settings as admin_settings,
    consents, fake_users, support as admin_support, economy as admin_economy,
)
from web.routers.employer import (
    analytics as employer_analytics,
    auth as employer_auth,
    billing as employer_billing,
    chats as employer_chats,
    dashboard as employer_dashboard,
    profiles as employer_profiles,
    requests as employer_requests,
    settings as employer_settings,
    swipe as employer_swipe,
    vacancies as employer_vacancies,
)
from web.dependencies import generate_csrf_token, get_db
from bot.config import settings


import logging

logger = logging.getLogger(__name__)

_WEAK_SECRET_DEFAULTS = {
    "",
    "change_me",
    "change_me_in_production",
    "super-secret-change-in-production",
    "secret",
}


def _validate_production_secret_key() -> None:
    """В production требует явно заданный постоянный SECRET_KEY (ADM-H11)."""
    is_dev_or_test = (
        getattr(settings, "DEBUG", False)
        or os.getenv("DEBUG", "false").lower() == "true"
        or os.getenv("TESTING", "").lower() in ("1", "true")
        or str(getattr(settings, "DATABASE_URL", "")).startswith("sqlite")
    )
    if is_dev_or_test:
        return

    env_secret = os.getenv("SECRET_KEY", "").strip()
    if not env_secret or env_secret in _WEAK_SECRET_DEFAULTS or len(env_secret) < 16:
        logger.critical(
            "FATAL: SECRET_KEY must be explicitly configured (>= 16 chars) in production! "
            "Auto-generated ephemeral keys invalidate all sessions and CSRF tokens on restart."
        )
        raise RuntimeError("SECRET_KEY must be explicitly set to a strong persistent secret in production")


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure("web")
    _validate_production_secret_key()
    # Синхронизируем схему базы данных (добавление новых колонок)
    from database.session import engine
    from database.migrations import ensure_database_schema
    await ensure_database_schema(engine)
    from redis.asyncio import Redis
    from contextlib import suppress
    client = None
    if getattr(settings, 'REDIS_URL', None):
        with suppress(ValueError, TypeError):
            client = Redis.from_url(str(settings.REDIS_URL), socket_connect_timeout=.4, socket_timeout=3)
    try:
        await webapp.chat_manager.start(client)
        yield
    finally:
        await webapp.chat_manager.stop()
        if client is not None:
            await client.aclose()


# OpenAPI только в dev (не в prod) — убираем /docs из production (#12)
import os
_DEBUG = getattr(settings, "DEBUG", False) or os.getenv("DEBUG", "false").lower() == "true"

app = FastAPI(
    title="СтудМэч Admin",
    lifespan=lifespan,
    docs_url="/docs" if _DEBUG else None,          # /docs только в DEBUG-режиме
    redoc_url="/redoc" if _DEBUG else None,        # /redoc только в DEBUG-режиме
    openapi_url="/openapi.json" if _DEBUG else None,  # Схема OpenAPI только в DEBUG-режиме (#12)
)

# ─── Security Headers middleware (#15) ───────────────────────
from starlette.middleware.base import BaseHTTPMiddleware

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        path = request.url.path

        # H9: Telegram Mini App открывается в iframe внутри Telegram Web/Desktop/Mobile.
        # Для путей WebApp разрешаем frame-ancestors Telegram, а для остальных (/admin, /employer) блокируем iframes.
        if path.startswith(("/app", "/webapp", "/api/webapp", "/static")):
            response.headers["Content-Security-Policy"] = (
                "frame-ancestors 'self' https://web.telegram.org https://*.telegram.org https://t.me;"
            )
        else:
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Content-Security-Policy"] = "frame-ancestors 'none';"

        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        return response

app.add_middleware(SecurityHeadersMiddleware)

# ─── CORS Middleware ───────────────────────────────────────
from fastapi.middleware.cors import CORSMiddleware
from bot.config import settings

origins = [settings.DOMAIN]
if _DEBUG:
    origins.extend(["http://localhost:8000", "http://127.0.0.1:8000"])

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

# ─── CSRF context processor ────────────────────────────────
# Добавляем csrf_token в каждый Jinja2-контекст
# Это позволяет base.html использовать csrf_token в meta-теге
templates = Jinja2Templates(directory="web/templates")

from services.prod_logs import RequestLog, configure


@app.exception_handler(Exception)
async def internal_error(request: Request, exc: Exception):
    return PlainTextResponse('Internal Server Error', status_code=500,
                             headers={'X-Request-ID': request.state.request_id})


@app.middleware("http")
async def inject_csrf_into_templates(request: Request, call_next):
    """Добавляем csrf_token в request.state с выбором cookie строго по пути (ADM-M2)."""
    path = request.url.path or ""
    if path.startswith("/employer"):
        token_cookie = request.cookies.get("employer_token") or ""
    elif path.startswith("/admin"):
        token_cookie = request.cookies.get("admin_token") or ""
    else:
        token_cookie = request.cookies.get("admin_token") or request.cookies.get("employer_token") or ""
    request.state.csrf_token = generate_csrf_token(token_cookie) if token_cookie else ""
    response = await call_next(request)
    return response

# Обработчик ошибок для предотвращения белого экрана
from fastapi import HTTPException
from fastapi.exception_handlers import http_exception_handler


def _safe_csrf_redirect_target(request: Request) -> str:
    """Возвращает безопасный same-origin URL для редиректа при ошибке CSRF (ADM-H3)."""
    path = request.url.path or ""
    default_target = "/employer/dashboard" if path.startswith("/employer") else "/admin/dashboard"
    raw_referer = (request.headers.get("referer") or "").strip()
    if not raw_referer:
        return default_target
    try:
        parsed = urlparse(raw_referer)
        # Относительный путь без протокола и без //host
        if not parsed.scheme and not parsed.netloc:
            if parsed.path.startswith("/") and not parsed.path.startswith("//"):
                return f"{parsed.path}?{parsed.query}" if parsed.query else parsed.path
            return default_target
        # Абсолютный URL строго того же хоста
        req_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc or "").lower()
        if parsed.scheme in ("http", "https") and parsed.netloc.lower() == req_host:
            safe_path = parsed.path if parsed.path.startswith("/") and not parsed.path.startswith("//") else default_target
            return f"{safe_path}?{parsed.query}" if parsed.query else safe_path
    except Exception:
        pass
    return default_target


@app.exception_handler(HTTPException)
async def custom_http_exception_handler(request: Request, exc: HTTPException):
    # Если зависимость вернула редирект (302 на /admin/login)
    if exc.status_code in (301, 302, 303, 307, 308) and exc.headers and "Location" in exc.headers:
        return RedirectResponse(exc.headers["Location"], status_code=exc.status_code)

    if exc.status_code == 403 and "Invalid CSRF token" in str(exc.detail):
        accept = (request.headers.get("accept") or "").lower()
        content_type = (request.headers.get("content-type") or "").lower()
        xrw = (request.headers.get("x-requested-with") or "").lower()
        path = request.url.path or ""
        is_ajax = (
            "application/json" in accept
            or "application/json" in content_type
            or xrw == "xmlhttprequest"
            or path.startswith("/api/")
            or path.endswith(("/status", "/quick-toggle", "/update-single", "/count-recipients"))
        )
        if is_ajax:
            return JSONResponse({"success": False, "detail": "Invalid CSRF token"}, status_code=403)

        target = _safe_csrf_redirect_target(request)
        sep = "&" if "?" in target else "?"
        return RedirectResponse(f"{target}{sep}error=Сессия+обновлена,+повторите+действие", status_code=302)

    return await http_exception_handler(request, exc)

# Статика
app.mount("/static", StaticFiles(directory="web/static"), name="static")


@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    return FileResponse("web/static/img/favicon.ico")


@app.get("/robots.txt", include_in_schema=False)
async def robots_txt():
    content = (
        "User-agent: *\n"
        "Disallow: /admin/\n"
        "Disallow: /employer/\n"
        "Disallow: /api/\n"
        "Disallow: /app\n"
        "Disallow: /webapp\n"
        "Allow: /\n"
        "Allow: /landing\n"
        "Allow: /refund\n"
        "Allow: /privacy\n"
        "Allow: /terms\n"
        "Allow: /offer\n"
        "Allow: /consent\n"
        "Allow: /brand\n"
        "Allow: /static/\n"
    )
    return PlainTextResponse(content)


@app.get("/", include_in_schema=False)
async def root_redirect(request: Request, db: AsyncSession = Depends(get_db)):
    """Главная страница: умный роутинг в зависимости от поддомена и авторизации."""
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").lower()

    # 1. Поддомен HR: hr.stud-match.ru
    if host.startswith("hr."):
        if request.cookies.get("employer_token"):
            return RedirectResponse("/employer/dashboard", status_code=302)
        return RedirectResponse("/employer/login", status_code=302)

    # 2. Поддомен Админки: admin.stud-match.ru
    if host.startswith("admin."):
        if request.cookies.get("admin_token"):
            return RedirectResponse("/admin/dashboard", status_code=302)
        return RedirectResponse("/admin/login", status_code=302)

    # 3. Основной сайт / промо-поддомен: stud-match.ru, landing.stud-match.ru или прямой вход
    from web.routers.landing import landing_page
    return await landing_page(request, db)


# Публичный промо-лендинг
@app.get('/health/live', include_in_schema=False)
async def health_live():
    return JSONResponse({'status': 'ok'}, headers={'Cache-Control': 'no-store'})


@app.get('/health/ready', include_in_schema=False)
async def health_ready():
    from services.prod_health import ready
    ok = await ready()
    return JSONResponse({'status': 'ok' if ok else 'unavailable'},
                        status_code=200 if ok else 503, headers={'Cache-Control': 'no-store'})


app.include_router(landing.router, tags=["Landing"])

# Telegram Mini App (WebApp)
app.include_router(webapp.router, tags=["WebApp"])

# Vacancies Matching REST + WebSocket API
app.include_router(vacancies_api.router, tags=["Vacancies API"])

app.include_router(admin_auth.router, prefix="/admin", tags=["Admin Auth"])
app.include_router(dashboard.router, prefix="/admin", tags=["Dashboard"])
app.include_router(admin_partners.router, prefix="/admin")
app.include_router(admin_academy.router, prefix="/admin", tags=["Academy"])
app.include_router(fake_users.router, prefix="/admin", tags=["Fake Users"])
app.include_router(users.router, prefix="/admin", tags=["Users"])
app.include_router(documents.router, prefix="/admin", tags=["Documents"])
app.include_router(ratings.router, prefix="/admin", tags=["Ratings"])
app.include_router(admin_payments.router, prefix="/admin", tags=["Payments"])
app.include_router(admin_tariffs.router, prefix="/admin", tags=["Tariffs"])
app.include_router(admin_economy.router, prefix="/admin", tags=["Economy"])
app.include_router(employers.router, prefix="/admin", tags=["Employers"])
app.include_router(admin_vacancies.router, prefix="/admin", tags=["Admin Vacancies"])
app.include_router(universities.router, prefix="/admin", tags=["Universities"])
app.include_router(broadcast.router, prefix="/admin", tags=["Broadcast"])
app.include_router(tags.router, prefix="/admin", tags=["Tags"])
app.include_router(reports.router, prefix="/admin", tags=["Reports"])
app.include_router(admin_support.router, prefix="/admin", tags=["Support"])
app.include_router(health.router, prefix="/admin", tags=["Health"])
app.include_router(audit.router, prefix="/admin", tags=["Audit"])
app.include_router(promos.router, prefix="/admin", tags=["Promos"])
app.include_router(admin_settings.router, prefix="/admin", tags=["Settings"])
app.include_router(consents.router, prefix="/admin", tags=["Consents"])

# Роутеры — Кабинет HR / Работодателя
app.include_router(employer_auth.router, prefix="/employer", tags=["Employer Auth"])
app.include_router(employer_dashboard.router, prefix="/employer", tags=["Employer Dashboard"])
app.include_router(employer_vacancies.router, prefix="/employer", tags=["Employer Vacancies"])
app.include_router(employer_swipe.router, prefix="/employer", tags=["Employer Swipe"])
app.include_router(employer_chats.router, prefix="/employer", tags=["Employer Chats"])
app.include_router(employer_profiles.router, prefix="/employer", tags=["Employer Profiles"])
app.include_router(employer_requests.router, prefix="/employer", tags=["Employer Requests"])
app.include_router(employer_settings.router, prefix="/employer", tags=["Employer Settings"])
app.include_router(employer_billing.router, prefix="/employer", tags=["Employer Billing"])
app.include_router(employer_analytics.router, prefix="/employer", tags=["Employer Analytics"])

app.add_middleware(RequestLog)
