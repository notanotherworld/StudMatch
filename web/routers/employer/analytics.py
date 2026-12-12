"""Кабинет HR: аналитика воронки найма по вакансиям и экспорт CSV."""
import csv
import io
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from database.crud import get_employer_profile_counts
from database.vacancy_crud import get_total_unread_hr_messages_count, list_employer_vacancies
from services.vacancy_matching import get_employer_funnel_analytics
from web.dependencies import get_current_employer, get_db
from web.utils.csv_export import sanitize_csv_row

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


@router.get("/analytics", response_class=HTMLResponse)
async def employer_analytics_page(
    request: Request,
    days: int = Query(default=30),
    vacancy_id: Optional[str] = Query(default=None),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    vac_uuid = None
    if vacancy_id and vacancy_id.strip():
        try:
            vac_uuid = uuid.UUID(vacancy_id.strip())
        except ValueError:
            vac_uuid = None

    analytics = await get_employer_funnel_analytics(
        db, employer.id, days=days, vacancy_id=vac_uuid
    )
    vacancies = await list_employer_vacancies(db, employer.id)
    counts = await get_employer_profile_counts(db, employer.id)
    unread_chats_count = await get_total_unread_hr_messages_count(db, employer.id)

    return templates.TemplateResponse(
        "employer/analytics.html",
        {
            "request": request,
            "employer": employer,
            "analytics": analytics,
            "vacancies": vacancies,
            "selected_days": analytics["days"],
            "selected_vacancy_id": str(vac_uuid) if vac_uuid else "",
            "counts": counts,
            "unread_chats_count": unread_chats_count,
        },
    )


@router.get("/analytics/export/csv")
async def employer_analytics_export_csv(
    days: int = Query(default=30),
    vacancy_id: Optional[str] = Query(default=None),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    vac_uuid = None
    if vacancy_id and vacancy_id.strip():
        try:
            vac_uuid = uuid.UUID(vacancy_id.strip())
        except ValueError:
            vac_uuid = None

    analytics = await get_employer_funnel_analytics(
        db, employer.id, days=days, vacancy_id=vac_uuid
    )

    output = io.StringIO()
    output.write("\ufeff")
    writer = csv.writer(output, delimiter=";")
    writer.writerow([
        "Вакансия", "Статус", "Направление", "Отклики студентов",
        "Лайки HR", "Мэтчи", "Конверсия новых пар (%)", "Раскрыто TG",
        "Интервью+", "Оффер+", "Нанято", "Отказы",
        "Новые пары", "Мэтчи новых пар",
    ])
    for row in analytics["per_vacancy"]:
        st = row["stages"]
        writer.writerow(sanitize_csv_row([
            row["title"],
            row["status"],
            row["direction"],
            row["candidate_likes"],
            row["hr_likes"],
            row["matches_count"],
            row["match_rate_pct"] if row["first_like_pairs"] else "",
            row["tg_unlocked_count"],
            row["interview_count"],
            row["offer_count"],
            row["hired_count"],
            st.get("rejected", 0),
            row["first_like_pairs"],
            row["converted_pairs"],
        ]))

    return Response(
        content=output.getvalue().encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="hr_funnel_{analytics["days"]}d.csv"'
        },
    )
