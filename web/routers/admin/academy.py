"""Anonymous summaries by first observed Academy launch, UTC."""
from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import (
    AcademyEvent as Event, AcademyProgress, ChatMessage, Match, Payment,
    PaymentStatus, ProjectApplication, Swipe, SwipeAction, VacancySwipe,
)
from web.dependencies import get_current_admin, get_db

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")
STAGES = {
    "welcome": "Приветствие", "goals": "Выбрали цели", "swipe": "Учебный свайп",
    "signup_start": "Начали регистрацию", "signup_complete": "Новая регистрация",
    "complete": "Завершили Академию", "skip": "Пропустили обучение",
    "resume": "Вернулись к обучению",
}
GOALS = {"dating": "Знакомства", "career": "Карьера", "projects": "Проекты", "browse": "Осмотреться"}
OUTCOMES = {
    "like": "Лайк или суперлайк", "vacancy": "Отклик на вакансию",
    "swipe": "Реальный свайп", "match": "Мэтч", "message": "Отправили сообщение",
    "application": "Заявка на проект", "payment": "Успешная оплата",
}


def utc(value):
    # SQLite drops the timezone from persisted UTC timestamps.
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def analytics(db: AsyncSession, start: date, end: date, now: datetime):
    first = func.min(Event.created_at)
    launches = (select(Event.user_id.label("uid"), first.label("started"))
                .where(Event.kind == "launch", Event.created_at <= now)
                .group_by(Event.user_id)
                .having(first >= datetime.combine(start, time.min, timezone.utc),
                        first < datetime.combine(end + timedelta(days=1), time.min, timezone.utc))
                .cte("launches"))
    cohort = launches.c
    counts = dict.fromkeys(STAGES, 0)
    goals = dict.fromkeys(GOALS, 0)
    lessons = dict.fromkeys(range(1, 11), 0)
    eligible = dict.fromkeys((1, 7, 30), 0)
    returned = eligible.copy()
    total = elapsed = paid = rewarded = premium = 0

    # Reduce replays and cross-client events before joining the current reward state.
    milestones = select(
        cohort.uid, cohort.started,
        *(func.min(case((Event.kind == key, Event.created_at))).label(key) for key in counts),
        *(func.max(case(((Event.kind == "lesson") & (Event.step == str(n)), 1), else_=0))
          .label(f"lesson_{n}") for n in lessons),
    ).join(Event, Event.user_id == cohort.uid).where(
        Event.created_at.between(cohort.started, now), Event.kind != "active"
    ).group_by(cohort.uid, cohort.started).subquery()
    rows = await db.stream(select(
        milestones, AcademyProgress.goals.label("selected"), AcademyProgress.paid,
        AcademyProgress.premium_granted,
    ).outerjoin(AcademyProgress, AcademyProgress.user_id == milestones.c.uid)
        .execution_options(yield_per=500))
    async for row in rows.mappings():
        total += 1
        started = utc(row["started"])
        for key in counts:
            counts[key] += row[key] is not None
        if row["complete"]:
            elapsed += (utc(row["complete"]) - started).total_seconds()
        for n in lessons:
            lessons[n] += row[f"lesson_{n}"]
        for key in goals:
            goals[key] += key in (row["selected"] or [])
        awards = len(set(row["paid"] or []).intersection(lessons))
        paid += awards
        rewarded += bool(awards)
        premium += bool(row["premium_granted"])
        for day in eligible:
            eligible[day] += (now.date() - started.date()).days > day

    # Only fully observed UTC dates count. Deduplicate even if a client retries.
    active = await db.stream(select(cohort.uid, cohort.started, Event.created_at)
                             .join(Event, Event.user_id == cohort.uid)
                             .where(Event.kind == "active", Event.created_at.between(cohort.started, now))
                             .order_by(cohort.uid).execution_options(yield_per=500))
    previous = None
    seen = set()
    async for uid, started, stamp in active:
        if uid != previous:
            previous = uid
            seen.clear()
        day = (utc(stamp).date() - utc(started).date()).days
        if day in eligible and day not in seen and utc(stamp).date() < now.date():
            returned[day] += 1
            seen.add(day)

    def users(model, on, *conditions):
        return (select(func.count(func.distinct(cohort.uid))).select_from(launches)
                .join(model, on).where(model.created_at.between(cohort.started, now), *conditions)
                .scalar_subquery())

    outcomes = (await db.execute(select(
        users(Swipe, Swipe.from_user_id == cohort.uid).label("swipe"),
        users(Swipe, Swipe.from_user_id == cohort.uid, Swipe.action.in_([SwipeAction.like, SwipeAction.superlike]),
              Swipe.to_project_id.is_(None)).label("like"),
        users(VacancySwipe, VacancySwipe.candidate_user_id == cohort.uid,
              VacancySwipe.actor_side == 'candidate', VacancySwipe.action == 'like',
              VacancySwipe.is_response_to_incoming.is_(False)).label("vacancy"),
        users(Match, or_(Match.user1_id == cohort.uid, Match.user2_id == cohort.uid)).label("match"),
        users(ChatMessage, ChatMessage.sender_id == cohort.uid,
              ChatMessage.msg_type.not_in(["system", "tg_request", "tg_approved"])).label("message"),
        users(ProjectApplication, ProjectApplication.candidate_id == cohort.uid).label("application"),
        users(Payment, Payment.user_id == cohort.uid, Payment.status == PaymentStatus.succeeded,
              Payment.amount_rub > 0).label("payment"),
    ))).mappings().one()
    return dict(total=total, counts=counts, goals=goals, lessons=lessons, outcomes=dict(outcomes),
                paid=paid, rewarded=rewarded, premium=premium,
                seconds=round(elapsed / counts["complete"]) if counts["complete"] else None,
                retention={day: (returned[day], eligible[day]) for day in eligible})


@router.get("/academy", response_class=HTMLResponse)
async def dashboard(request: Request, start: date | None = None, end: date | None = None,
                    admin=Depends(get_current_admin), db: AsyncSession = Depends(get_db)):
    now = datetime.now(timezone.utc)
    end = end or now.date()
    start = start or date.fromordinal(max(1, end.toordinal() - 59))
    if start > end or end > now.date():
        raise HTTPException(422, "Проверьте даты: начало не позже конца, конец не позже сегодня (UTC).")
    response = templates.TemplateResponse(request=request, name="admin/academy.html", context=dict(
        admin=admin, csrf_token=getattr(request.state, "csrf_token", ""),
        start=start, end=end, today=now.date(), stages=STAGES, goal_labels=GOALS,
        outcome_labels=OUTCOMES, report=await analytics(db, start, end, now),
    ))
    response.headers['Cache-Control'] = 'private, no-store'
    return response
