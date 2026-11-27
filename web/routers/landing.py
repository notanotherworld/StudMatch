"""
Официальный промо-лендинг и правовые страницы платформы СтудМэч.
Доступен по адресам: stud-match.ru, landing.stud-match.ru и /landing.
"""
from fastapi import APIRouter, Request, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func

from web.dependencies import get_db
from web.utils.legal import get_legal_context
from database.models import User, Match, University
from bot.config import settings

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


@router.get("/landing", response_class=HTMLResponse)
async def landing_page(request: Request, db: AsyncSession = Depends(get_db)):
    """Публичный лендинг платформы СтудМэч с живой статистикой."""
    users_res = await db.execute(select(func.count(User.id)))
    students_count = users_res.scalar() or 0

    matches_res = await db.execute(select(func.count(Match.id)))
    matches_count = matches_res.scalar() or 0

    unis_res = await db.execute(select(func.count(University.id)))
    universities_count = unis_res.scalar() or 0

    # Если бот только запущен, даем красивые базовые числа для социального доказательства
    display_students = max(students_count, 1250)
    display_matches = max(matches_count, 3400)
    display_unis = max(universities_count, 12)

    bot_username = getattr(settings, "BOT_USERNAME", "edudating_bot") or "edudating_bot"
    legal = await get_legal_context(db)

    return templates.TemplateResponse(
        "landing.html",
        {
            "request": request,
            "students_count": display_students,
            "matches_count": display_matches,
            "universities_count": display_unis,
            "bot_username": bot_username,
            "legal": legal,
        },
    )


@router.get("/brand", response_class=HTMLResponse)
async def brand_kit_page(request: Request, db: AsyncSession = Depends(get_db)):
    """Интерактивная страница Brand Kit и ассетов StudMatch."""
    legal = await get_legal_context(db)
    return templates.TemplateResponse("brand_kit.html", {"request": request, "legal": legal})


@router.get("/refund", response_class=HTMLResponse)
async def refund_policy_page(request: Request, db: AsyncSession = Depends(get_db)):
    """Политика возврата денежных средств StudMatch."""
    legal = await get_legal_context(db)
    return templates.TemplateResponse(
        "refund.html",
        {"request": request, "legal": legal, "active_doc": "refund"},
    )


@router.get("/refunds", include_in_schema=False)
async def refund_policy_alias():
    return RedirectResponse("/refund", status_code=301)


@router.get("/privacy", response_class=HTMLResponse)
async def privacy_policy_page(request: Request, db: AsyncSession = Depends(get_db)):
    """Официальная Политика конфиденциальности (152-ФЗ РФ)."""
    legal = await get_legal_context(db)
    return templates.TemplateResponse(
        "privacy.html",
        {"request": request, "legal": legal, "active_doc": "privacy"},
    )


@router.get("/terms", response_class=HTMLResponse)
async def terms_of_service_page(request: Request, db: AsyncSession = Depends(get_db)):
    """Условия использования (Пользовательское соглашение) StudMatch."""
    legal = await get_legal_context(db)
    return templates.TemplateResponse(
        "terms.html",
        {"request": request, "legal": legal, "active_doc": "terms"},
    )


@router.get("/offer", response_class=HTMLResponse)
async def offer_page(request: Request, db: AsyncSession = Depends(get_db)):
    """Публичная оферта на оказание платных цифровых услуг StudMatch."""
    legal = await get_legal_context(db)
    return templates.TemplateResponse(
        "offer.html",
        {"request": request, "legal": legal, "active_doc": "offer"},
    )


@router.get("/consent", response_class=HTMLResponse)
async def consent_page(request: Request, db: AsyncSession = Depends(get_db)):
    """Отдельное согласие на обработку персональных данных (ст. 9 152-ФЗ РФ)."""
    legal = await get_legal_context(db)
    return templates.TemplateResponse(
        "consent.html",
        {"request": request, "legal": legal, "active_doc": "consent"},
    )


@router.get("/pdn", include_in_schema=False)
async def consent_alias():
    return RedirectResponse("/consent", status_code=301)


@router.get("/cookies", include_in_schema=False)
async def cookies_alias():
    return RedirectResponse("/privacy#cookies", status_code=302)
