"""Кабинет HR: тарифы, квоты и онлайн-оплата через ЮКассу."""
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from database.crud import get_employer_profile_counts
from database.vacancy_crud import get_total_unread_hr_messages_count
from services.hr_billing import (
    check_hr_payment_status,
    create_hr_payment,
    get_purchasable_hr_tariffs,
    list_employer_payments,
)
from services.vacancy_matching import (
    VacancyDomainError,
    get_employer_vacancy_quota_status,
    get_hr_daily_likes_status,
)
from web.dependencies import check_csrf, generate_csrf_token, get_current_employer, get_db

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


@router.get("/billing", response_class=HTMLResponse)
async def employer_billing_page(
    request: Request,
    payment_id: Optional[str] = Query(default=None),
    success: Optional[str] = Query(default=None),
    error: Optional[str] = Query(default=None),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    checked_payment = None
    if payment_id:
        try:
            checked_payment = await check_hr_payment_status(
                db, employer_id=employer.id, payment_id=uuid.UUID(str(payment_id).strip())
            )
            await db.refresh(employer)
        except Exception:
            checked_payment = None

    tariffs = await get_purchasable_hr_tariffs()
    quota = await get_employer_vacancy_quota_status(db, employer)
    likes_quota = await get_hr_daily_likes_status(db, employer)
    payments = await list_employer_payments(db, employer.id, limit=30)
    counts = await get_employer_profile_counts(db, employer.id)
    unread_chats_count = await get_total_unread_hr_messages_count(db, employer.id)
    csrf_token = generate_csrf_token(request.cookies.get("employer_token", ""))

    return templates.TemplateResponse(
        "employer/billing.html",
        {
            "request": request,
            "employer": employer,
            "tariffs": tariffs,
            "quota": quota,
            "likes_quota": likes_quota,
            "payments": payments,
            "checked_payment": checked_payment,
            "counts": counts,
            "unread_chats_count": unread_chats_count,
            "csrf_token": csrf_token,
            "success_msg": success,
            "error_msg": error,
        },
    )


@router.post("/billing/checkout", dependencies=[Depends(check_csrf)])
async def employer_billing_checkout_form(
    request: Request,
    tariff_code: str = Form(...),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    from urllib.parse import quote_plus

    base_url = str(request.base_url).rstrip("/")
    if settings.DOMAIN and settings.DOMAIN.startswith("http"):
        # Используем текущий host запроса, если он на hr. или совпадает
        host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").strip()
        if host:
            scheme = request.headers.get("x-forwarded-proto") or request.url.scheme or "https"
            base_url = f"{scheme}://{host}"

    return_url = f"{base_url}/employer/billing"
    try:
        res = await create_hr_payment(
            db,
            employer=employer,
            tariff_code=tariff_code,
            return_url=return_url,
        )
    except VacancyDomainError as exc:
        return RedirectResponse(
            f"/employer/billing?error={quote_plus(exc.message)}",
            status_code=302,
        )

    if res.get("payment_url"):
        return RedirectResponse(res["payment_url"], status_code=302)

    pay_id = res.get("payment", {}).get("id", "")
    msg = quote_plus("Тариф успешно активирован!")
    return RedirectResponse(
        f"/employer/billing?payment_id={pay_id}&success={msg}",
        status_code=302,
    )
