"""
Главный Дашборд работодателя / HR-портал.
Метрики подбора, вакансии, отклики, мэтчи, воронка найма, последние кандидаты и заявки.
"""
from fastapi import APIRouter, Request, Depends
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, or_
from sqlalchemy.orm import selectinload

from web.dependencies import get_db, get_current_employer
from database import visibility
from database.models import EmployerProfileAccess, Profile, User, EmployerRequest, UserPrivacy
from database.crud import get_employer_profile_counts
from database.vacancy_crud import (
    get_total_unread_hr_messages_count,
    get_vacancy_stats_map,
    list_employer_vacancies,
)
from services.vacancy_matching import (
    get_employer_funnel_analytics,
    get_employer_vacancy_quota_status,
    get_hr_daily_likes_status,
)

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


@router.get("/", response_class=HTMLResponse)
@router.get("/dashboard", response_class=HTMLResponse)
async def employer_dashboard(
    request: Request,
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """Главный дашборд HR: метрики вакансий и кандидатов, воронка, последние анкеты и заявки."""
    counts = await get_employer_profile_counts(db, employer.id)

    vacancy_quota = await get_employer_vacancy_quota_status(db, employer)
    likes_quota = await get_hr_daily_likes_status(db, employer)
    vacancies = await list_employer_vacancies(db, employer.id)
    stats_map = await get_vacancy_stats_map(db, [v.id for v in vacancies])
    total_responses = sum(s.get("responses_count", 0) for s in stats_map.values())
    total_matches = sum(s.get("matches_count", 0) for s in stats_map.values())
    unread_chats_count = await get_total_unread_hr_messages_count(db, employer.id)

    privacy_filter = (
        EmployerProfileAccess.employer_id == employer.id,
        User.is_active == True,
        Profile.is_visible == True,
        visibility.permitted('employers'),
        or_(UserPrivacy.allow_employer_access.is_(None), UserPrivacy.allow_employer_access == True),
    )

    viewed_res = await db.execute(
        select(func.count(EmployerProfileAccess.id))
        .select_from(EmployerProfileAccess)
        .join(Profile, EmployerProfileAccess.profile_id == Profile.id)
        .join(User, Profile.user_id == User.id)
        .outerjoin(UserPrivacy, UserPrivacy.user_id == User.id)
        .where(*privacy_filter, EmployerProfileAccess.viewed_at.isnot(None))
    )
    viewed_count = viewed_res.scalar() or 0
    total_count = counts.get("all", 0)
    viewed_pct = int((viewed_count / total_count * 100)) if total_count > 0 else 0
    suitable_pct = int((counts.get("suitable", 0) / total_count * 100)) if total_count > 0 else 0

    avg_score_res = await db.execute(
        select(func.avg(Profile.rating_score))
        .select_from(EmployerProfileAccess)
        .join(Profile, EmployerProfileAccess.profile_id == Profile.id)
        .join(User, Profile.user_id == User.id)
        .outerjoin(UserPrivacy, UserPrivacy.user_id == User.id)
        .where(*privacy_filter)
    )
    avg_score = avg_score_res.scalar() or 0.0

    recent_accesses_res = await db.execute(
        select(EmployerProfileAccess)
        .join(Profile, EmployerProfileAccess.profile_id == Profile.id)
        .join(User, Profile.user_id == User.id)
        .outerjoin(UserPrivacy, UserPrivacy.user_id == User.id)
        .options(
            selectinload(EmployerProfileAccess.profile)
            .selectinload(Profile.user)
            .selectinload(User.university),
            selectinload(EmployerProfileAccess.profile)
            .selectinload(Profile.user)
            .selectinload(User.privacy),
            selectinload(EmployerProfileAccess.vacancy),
        )
        .where(*privacy_filter)
        .order_by(EmployerProfileAccess.granted_at.desc())
        .limit(6)
    )
    recent_accesses = list(recent_accesses_res.scalars().all())

    recent_requests_res = await db.execute(
        select(EmployerRequest)
        .where(EmployerRequest.employer_id == employer.id)
        .order_by(EmployerRequest.created_at.desc())
        .limit(4)
    )
    recent_requests = list(recent_requests_res.scalars().all())
    funnel_analytics = await get_employer_funnel_analytics(db, employer.id, days=30)

    return templates.TemplateResponse(
        "employer/dashboard.html",
        {
            "request": request,
            "employer": employer,
            "counts": counts,
            "viewed_count": viewed_count,
            "viewed_pct": viewed_pct,
            "suitable_pct": suitable_pct,
            "avg_score": round(avg_score, 1),
            "recent_accesses": recent_accesses,
            "recent_requests": recent_requests,
            "vacancy_quota": vacancy_quota,
            "likes_quota": likes_quota,
            "total_responses": total_responses,
            "total_matches": total_matches,
            "unread_chats_count": unread_chats_count,
            "funnel_analytics": funnel_analytics,
        },
    )
