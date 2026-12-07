"""Кабинет HR: мэтчи по вакансиям и real-time чаты с кандидатами."""
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.crud import get_employer_profile_counts
from database.models import EmployerProfileAccess
from database.vacancy_crud import (
    get_total_unread_hr_messages_count,
    list_employer_vacancies,
)
from services.vacancy_matching import get_matches_for_actor, serialize_hr_vacancy
from web.dependencies import get_current_employer, get_db

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


@router.get("/chats", response_class=HTMLResponse)
async def employer_chats_page(
    request: Request,
    match_id: Optional[str] = Query(default=None),
    vacancy_id: Optional[str] = Query(default=None),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """SSR-страница мэтчей и real-time чатов HR с кандидатами."""
    vac_uuid: Optional[uuid.UUID] = None
    selected_vacancy_id = ""
    if vacancy_id:
        try:
            vac_uuid = uuid.UUID(vacancy_id)
            selected_vacancy_id = str(vac_uuid)
        except ValueError:
            vac_uuid = None
            selected_vacancy_id = ""

    selected_match_id = ""
    if match_id:
        try:
            selected_match_id = str(uuid.UUID(match_id))
        except ValueError:
            selected_match_id = ""

    vacancies = await list_employer_vacancies(db, employer.id)
    vacancies_data = [serialize_hr_vacancy(v) for v in vacancies]

    matches = await get_matches_for_actor(
        db,
        "hr",
        actor_employer_id=employer.id,
        vacancy_id=vac_uuid,
    )

    acc_res = await db.execute(
        select(EmployerProfileAccess.id, EmployerProfileAccess.vacancy_match_id).where(
            EmployerProfileAccess.employer_id == employer.id,
            EmployerProfileAccess.vacancy_match_id.isnot(None),
        )
    )
    access_map = {str(mid): str(aid) for aid, mid in acc_res.all() if mid}
    for m in matches:
        m["access_id"] = access_map.get(m["id"])

    counts = await get_employer_profile_counts(db, employer.id)
    unread_chats_count = await get_total_unread_hr_messages_count(db, employer.id)

    return templates.TemplateResponse(
        "employer/chats.html",
        {
            "request": request,
            "employer": employer,
            "vacancies": vacancies_data,
            "matches": matches,
            "selected_vacancy_id": selected_vacancy_id,
            "selected_match_id": selected_match_id,
            "counts": counts,
            "unread_chats_count": unread_chats_count,
        },
    )
