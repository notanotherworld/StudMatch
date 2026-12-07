"""Кабинет HR: управление вакансиями, квотами и статусами."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession

from database.crud import get_employer_profile_counts
from database.vacancy_crud import (
    get_active_recruiters_for_employer,
    get_total_unread_hr_messages_count,
    get_vacancy_stats_map,
    list_employer_vacancies,
)
from services.vacancy_matching import (
    get_employer_vacancy_quota_status,
    get_hr_daily_likes_status,
    is_premoderation_enabled,
    serialize_hr_vacancy,
)
from web.dependencies import get_current_employer, get_db

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


@router.get("/vacancies", response_class=HTMLResponse)
async def employer_vacancies_page(
    request: Request,
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """SSR-страница управления вакансиями компании."""
    vacancies = await list_employer_vacancies(db, employer.id)
    stats_map = await get_vacancy_stats_map(db, [v.id for v in vacancies])
    vacancies_data = [serialize_hr_vacancy(v, stats_map.get(v.id)) for v in vacancies]
    quota = await get_employer_vacancy_quota_status(db, employer)
    likes_quota = await get_hr_daily_likes_status(db, employer)
    recruiters = await get_active_recruiters_for_employer(db, employer.id)
    recruiters_data = [
        {
            "id": str(r.id),
            "display_name": r.display_name,
            "role": r.role,
        }
        for r in recruiters
    ]
    premoderation = await is_premoderation_enabled()
    counts = await get_employer_profile_counts(db, employer.id)
    unread_chats_count = await get_total_unread_hr_messages_count(db, employer.id)

    return templates.TemplateResponse(
        "employer/vacancies.html",
        {
            "request": request,
            "employer": employer,
            "vacancies": vacancies_data,
            "quota": quota,
            "likes_quota": likes_quota,
            "recruiters": recruiters_data,
            "premoderation": premoderation,
            "counts": counts,
            "unread_chats_count": unread_chats_count,
        },
    )
