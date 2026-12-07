"""Кабинет HR: свайп кандидатов по активным вакансиям."""
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from database.crud import get_active_universities, get_employer_profile_counts
from database.vacancy_crud import (
    get_total_unread_hr_messages_count,
    get_vacancy_stats_map,
    list_employer_vacancies,
)
from services.vacancy_matching import (
    get_hr_daily_likes_status,
    serialize_hr_vacancy,
)
from web.dependencies import get_current_employer, get_db

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


@router.get("/swipe", response_class=HTMLResponse)
async def employer_swipe_page(
    request: Request,
    vacancy_id: Optional[str] = Query(default=None),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """SSR-страница свайпа кандидатов для выбранной вакансии."""
    vacancies = await list_employer_vacancies(db, employer.id)
    stats_map = await get_vacancy_stats_map(db, [v.id for v in vacancies])
    vacancies_data = [serialize_hr_vacancy(v, stats_map.get(v.id)) for v in vacancies]

    selected_vacancy_id = ""
    if vacancy_id:
        try:
            req_uuid = str(uuid.UUID(vacancy_id))
            if any(v["id"] == req_uuid for v in vacancies_data):
                selected_vacancy_id = req_uuid
        except ValueError:
            selected_vacancy_id = ""

    if not selected_vacancy_id:
        active_vac = next((v for v in vacancies_data if v["status"] == "active"), None)
        if active_vac:
            selected_vacancy_id = active_vac["id"]
        elif vacancies_data:
            selected_vacancy_id = vacancies_data[0]["id"]

    universities = await get_active_universities(db)
    universities_data = [
        {"id": u.id, "short_name": u.short_name, "name": u.name}
        for u in universities
    ]
    likes_quota = await get_hr_daily_likes_status(db, employer)
    counts = await get_employer_profile_counts(db, employer.id)
    unread_chats_count = await get_total_unread_hr_messages_count(db, employer.id)

    return templates.TemplateResponse(
        "employer/swipe.html",
        {
            "request": request,
            "employer": employer,
            "vacancies": vacancies_data,
            "selected_vacancy_id": selected_vacancy_id,
            "universities": universities_data,
            "likes_quota": likes_quota,
            "counts": counts,
            "unread_chats_count": unread_chats_count,
        },
    )
