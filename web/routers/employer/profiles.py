"""Кабинет HR: просмотр выданных анкет студентов и управление статусами кандидатов."""
from typing import Any, List, Optional
from datetime import datetime, timezone
import csv
import io
import logging
import urllib.parse
import uuid

from fastapi import APIRouter, Request, Depends, Form, Query
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from web.dependencies import get_db, get_current_employer, check_csrf
from web.services.vacancy_ws import vacancy_chat_manager
from web.utils.csv_export import sanitize_csv_row
from database import visibility
from database.models import EmployerProfileAccess, Profile, Achievement, VerifiedStatus, User
from database.crud import get_employer_profiles, get_employer_profile_counts, update_employer_candidate_status
from database.vacancy_crud import get_total_unread_hr_messages_count, list_employer_vacancies
from services.vacancy_matching import notify_kanban_stage_change

logger = logging.getLogger(__name__)

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


def _parse_optional_uuid(raw: Optional[str]) -> Optional[uuid.UUID]:
    if not raw or not str(raw).strip():
        return None
    try:
        return uuid.UUID(str(raw).strip())
    except ValueError:
        return None


def _is_contacts_unlocked(acc: EmployerProfileAccess) -> bool:
    """Для мэтчей по вакансии контакты открываются только после взаимного подтверждения в чате."""
    if getattr(acc, "source", None) != "vacancy_match":
        return True
    vm = getattr(acc, "vacancy_match", None)
    if vm is None:
        return False
    return bool(vm.tg_unlocked_at or (vm.candidate_tg_approved and vm.hr_tg_approved))


@router.get("/profiles", response_class=HTMLResponse)
async def profiles_list(
    request: Request,
    tab: str = Query(default="all"),
    view: str = Query(default="table"),
    q: Optional[str] = Query(default=None),
    year: Optional[str] = Query(default=None),
    vacancy_id: Optional[str] = Query(default=None),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """Список выданных HR анкет с переключением Таблица/Канбан, фильтрацией и поиском."""
    year_int: Optional[int] = None
    if year is not None and str(year).strip().isdigit():
        year_int = int(str(year).strip())

    vacancy_uuid = _parse_optional_uuid(vacancy_id)
    selected_vacancy_id = str(vacancy_uuid) if vacancy_uuid else ""

    filter_status = tab if tab in ("suitable", "archived", "new", "screening", "interview", "offer", "hired", "rejected") else None
    accesses = await get_employer_profiles(db, employer.id, status=filter_status, vacancy_id=vacancy_uuid)
    counts = await get_employer_profile_counts(db, employer.id, vacancy_id=vacancy_uuid)
    vacancies = await list_employer_vacancies(db, employer.id)
    unread_chats_count = await get_total_unread_hr_messages_count(db, employer.id)

    # Фильтрация по поисковому запросу и курсу (не раскрываем скрытый курс через фильтр)
    filtered_accesses = []
    for acc in accesses:
        prof = acc.profile
        user = prof.user if prof else None
        if not prof or not user or not user.is_active or not prof.is_visible:
            continue
        if user.privacy and user.privacy.allow_employer_access is False:
            continue
        hide_course = bool(user.privacy and user.privacy.hide_course)
        if year_int is not None:
            if hide_course or prof.year != year_int:
                continue
        if q and q.strip():
            query_lower = q.strip().lower()
            name_match = prof.name and query_lower in prof.name.lower()
            major_match = prof.major and query_lower in prof.major.lower()
            skills_match = prof.career_custom_skills and query_lower in prof.career_custom_skills.lower()
            goal_match = prof.career_goal and query_lower in prof.career_goal.lower()
            if not (name_match or major_match or skills_match or goal_match):
                continue
        filtered_accesses.append(acc)

    # Для канбан-доски группируем кандидатов по колонкам
    kanban_groups = {
        "new": [],
        "screening": [],
        "interview": [],
        "offer": [],
        "hired": [],
        "archived": [],
    }
    for acc in filtered_accesses:
        st = acc.status or "new"
        if st in ("active", None):
            st = "new"
        elif st == "suitable":
            st = "interview"
        elif st == "rejected":
            st = "archived"

        if st in kanban_groups:
            kanban_groups[st].append(acc)
        else:
            kanban_groups["new"].append(acc)

    return templates.TemplateResponse(
        "employer/profiles.html",
        {
            "request": request,
            "employer": employer,
            "accesses": filtered_accesses,
            "kanban_groups": kanban_groups,
            "current_tab": tab,
            "current_view": view,
            "counts": counts,
            "q": q or "",
            "year": year_int if year_int is not None else "",
            "vacancies": vacancies,
            "selected_vacancy_id": selected_vacancy_id,
            "unread_chats_count": unread_chats_count,
        },
    )


@router.get("/profiles/export/csv")
async def export_profiles_csv(
    tab: str = Query(default="all"),
    vacancy_id: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    year: Optional[str] = Query(default=None),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """Экспорт списка кандидатов в CSV для HR с учётом фильтра по вакансии и маскирования контактов."""
    year_int: Optional[int] = None
    if year is not None and str(year).strip().isdigit():
        year_int = int(str(year).strip())

    vacancy_uuid = _parse_optional_uuid(vacancy_id)
    filter_status = tab if tab in ("suitable", "archived", "new", "screening", "interview", "offer", "hired", "rejected") else None
    accesses = await get_employer_profiles(db, employer.id, status=filter_status, vacancy_id=vacancy_uuid)

    output = io.StringIO()
    output.write('\ufeff')
    writer = csv.writer(output, delimiter=';')
    writer.writerow([
        "Имя", "ВУЗ", "Курс", "Специальность", "Рейтинг (баллы)",
        "Оценка HR (1-5)", "Навыки и стек", "Формат работы", "Портфолио",
        "Telegram", "Этап воронки", "Вакансия / Источник", "Заметка HR", "Дата выдачи"
    ])

    stage_names = {
        "new": "Новый",
        "screening": "Скрининг",
        "interview": "Собеседование",
        "offer": "Оффер",
        "hired": "Нанят",
        "suitable": "Шортлист",
        "archived": "В архиве",
        "rejected": "Отказ",
    }

    for acc in accesses:
        prof = acc.profile
        user = prof.user if prof else None
        if not prof or not user or not user.is_active or not prof.is_visible:
            continue
        if user.privacy and user.privacy.allow_employer_access is False:
            continue
        hide_course = bool(user.privacy and user.privacy.hide_course)
        if year_int is not None:
            if hide_course or prof.year != year_int:
                continue
        if q and q.strip():
            query_lower = q.strip().lower()
            name_match = prof.name and query_lower in prof.name.lower()
            major_match = prof.major and query_lower in prof.major.lower()
            skills_match = prof.career_custom_skills and query_lower in prof.career_custom_skills.lower()
            goal_match = prof.career_goal and query_lower in prof.career_goal.lower()
            if not (name_match or major_match or skills_match or goal_match):
                continue

        status_label = stage_names.get(acc.status, "Новый")
        unlocked = _is_contacts_unlocked(acc)
        tg = f"@{user.tg_username}" if (unlocked and user and user.tg_username) else "Скрыт"
        univ = user.university.short_name if user and user.university else "Вуз не указан"
        granted_str = acc.granted_at.strftime("%d.%m.%Y") if acc.granted_at else ""
        course_str = "Скрыт" if hide_course else (f"{prof.year} курс" if prof.year else "—")
        vacancy_label = acc.vacancy.title if acc.vacancy else "Выдача модератором"

        writer.writerow(sanitize_csv_row([
            prof.name or "—",
            univ,
            course_str,
            prof.major or "—",
            int(prof.rating_score or 0),
            acc.hr_rating or 0,
            prof.career_custom_skills or "—",
            prof.career_work_format or "Любой",
            prof.career_portfolio_url or "—",
            tg,
            status_label,
            vacancy_label,
            acc.hr_comment or acc.note or "",
            granted_str,
        ]))

    raw_filename = f"candidates_{employer.company_name}_{tab}.csv"
    encoded_filename = urllib.parse.quote(raw_filename)
    ascii_filename = f"candidates_{tab}.csv"

    csv_data = output.getvalue().encode("utf-8")
    return Response(
        content=csv_data,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{ascii_filename}"; filename*=UTF-8\'\'{encoded_filename}'
        },
    )


@router.get("/profiles/{access_id}", response_class=HTMLResponse)
async def profile_detail(
    access_id: str,
    request: Request,
    saved: Optional[str] = Query(default=None),
    vacancy_id: Optional[str] = Query(default=None),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """Детальный просмотр анкеты студента с гарантированной отметкой о просмотре."""
    try:
        access_uuid = uuid.UUID(access_id)
    except ValueError:
        return RedirectResponse("/employer/profiles")

    result = await db.execute(
        select(EmployerProfileAccess)
        .options(
            selectinload(EmployerProfileAccess.profile)
            .selectinload(Profile.user)
            .selectinload(User.university),
            selectinload(EmployerProfileAccess.profile)
            .selectinload(Profile.user)
            .selectinload(User.privacy),
            selectinload(EmployerProfileAccess.vacancy),
            selectinload(EmployerProfileAccess.vacancy_match),
        )
        .where(
            EmployerProfileAccess.id == access_uuid,
            EmployerProfileAccess.employer_id == employer.id,
        )
    )
    access = result.scalar_one_or_none()
    if not access or not access.profile or not access.profile.user:
        return RedirectResponse("/employer/profiles")

    profile = access.profile
    user = profile.user
    # ADM-C7: Соблюдаем настройки приватности и активности студента
    if not await visibility.allowed(db, user.id, 'employers') or not user.is_active or not profile.is_visible or (user.privacy and user.privacy.allow_employer_access is False):
        return RedirectResponse("/employer/profiles")

    # Гарантированно отмечаем просмотр в БД
    if not access.viewed_at:
        access.viewed_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(access)

    # Подтверждённые достижения студента
    achievements = []
    if user:
        result2 = await db.execute(
            select(Achievement).where(
                Achievement.user_id == user.id,
                Achievement.verified == VerifiedStatus.approved,
            )
        )
        achievements = result2.scalars().all()

    contacts_unlocked = _is_contacts_unlocked(access)
    unread_chats_count = await get_total_unread_hr_messages_count(db, employer.id)
    vac_uuid = _parse_optional_uuid(vacancy_id)

    return templates.TemplateResponse(
        "employer/profile_detail.html",
        {
            "request": request,
            "employer": employer,
            "access": access,
            "profile": profile,
            "user": user,
            "achievements": achievements,
            "saved": bool(saved),
            "contacts_unlocked": contacts_unlocked,
            "selected_vacancy_id": str(vac_uuid) if vac_uuid else "",
            "unread_chats_count": unread_chats_count,
        },
    )


@router.get("/profiles/{access_id}/json")
async def profile_detail_json(
    access_id: str,
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """JSON данные кандидата для Quick View Drawer."""
    try:
        access_uuid = uuid.UUID(access_id)
    except ValueError:
        return {"error": "Invalid ID"}

    result = await db.execute(
        select(EmployerProfileAccess)
        .options(
            selectinload(EmployerProfileAccess.profile)
            .selectinload(Profile.user)
            .selectinload(User.university),
            selectinload(EmployerProfileAccess.profile)
            .selectinload(Profile.user)
            .selectinload(User.privacy),
            selectinload(EmployerProfileAccess.vacancy),
            selectinload(EmployerProfileAccess.vacancy_match),
        )
        .where(
            EmployerProfileAccess.id == access_uuid,
            EmployerProfileAccess.employer_id == employer.id,
        )
    )
    access = result.scalar_one_or_none()
    if not access or not access.profile or not access.profile.user:
        return {"success": False, "error": "Not found"}

    prof = access.profile
    user = prof.user
    # ADM-C7: Не раскрываем скрытые/неактивные/закрытые для HR анкеты
    if not await visibility.allowed(db, user.id, 'employers') or not user.is_active or not prof.is_visible or (user.privacy and user.privacy.allow_employer_access is False):
        return {"success": False, "error": "Profile unavailable"}

    hide_course = bool(user.privacy and user.privacy.hide_course)
    hide_email = bool(user.privacy and user.privacy.hide_email)
    contacts_unlocked = _is_contacts_unlocked(access)

    # Отмечаем просмотр
    if not access.viewed_at:
        access.viewed_at = datetime.now(timezone.utc)
        await db.commit()

    # Достижения
    achievements = []
    if user:
        res2 = await db.execute(
            select(Achievement).where(
                Achievement.user_id == user.id,
                Achievement.verified == VerifiedStatus.approved,
            )
        )
        for a in res2.scalars().all():
            achievements.append({
                "title": a.title,
                "type": a.type.value,
                "score": int(a.score or 0),
            })

    # Расчёт Match Score % на основе рейтинга (от 70% до 99%)
    base_match = min(99, max(72, int(70 + (prof.rating_score or 0) / 15)))

    return {
        "success": True,
        "id": str(access.id),
        "name": prof.name or "Студент",
        "university": user.university.short_name if user and user.university else "Вуз не указан",
        "university_full": user.university.name if user and user.university else "Вуз не указан",
        "year": None if hide_course else prof.year,
        "major": prof.major or "Специальность не указана",
        "rating_score": int(prof.rating_score or 0),
        "match_score": base_match,
        "status": access.status or "new",
        "hr_rating": access.hr_rating or 0,
        "hr_recommendation": access.hr_recommendation or "neutral",
        "hr_tags": access.hr_tags or "",
        "hr_comment": access.hr_comment or "",
        "skills": [s.strip() for s in (prof.career_custom_skills or "").split(",") if s.strip()],
        "goal": prof.career_goal or prof.goal or "Цели не указаны",
        "work_format": prof.career_work_format or "Любой формат",
        "portfolio_url": prof.career_portfolio_url or "",
        "has_resume": bool(prof.career_resume_url),
        "resume_filename": prof.career_resume_filename or ("resume.pdf" if prof.career_resume_url else None),
        "resume_url": f"/api/vacancies/resume/{user.id}" if prof.career_resume_url else None,
        "tg_username": user.tg_username if (contacts_unlocked and user and user.tg_username) else None,
        "email": None if (hide_email or not contacts_unlocked) else (user.email if user else None),
        "email_verified": user.email_verified if user else False,
        "is_premium": user.is_premium if user else False,
        "granted_at": access.granted_at.strftime("%d.%m.%Y") if access.granted_at else "",
        "note": access.note or "",
        "achievements": achievements,
        "source": access.source or "admin_grant",
        "vacancy_id": str(access.vacancy_id) if access.vacancy_id else None,
        "vacancy_title": access.vacancy.title if access.vacancy else None,
        "vacancy_match_id": str(access.vacancy_match_id) if access.vacancy_match_id else None,
        "is_tg_unlocked": contacts_unlocked,
    }


VALID_EMPLOYER_PROFILE_STATUSES = (
    "new",
    "screening",
    "interview",
    "offer",
    "hired",
    "archived",
    "rejected",
    "suitable",
    "active",
)

VALID_HR_RECOMMENDATIONS = (
    "strong_yes",
    "yes",
    "neutral",
    "no",
    "strong_no",
)
_MAX_HR_COMMENT_LEN = 2000
_MAX_HR_TAGS_LEN = 500
_MAX_HR_TAGS_COUNT = 20
_MAX_HR_TAG_ITEM_LEN = 64


def _validate_hr_rating(val: Any) -> Optional[int]:
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, int) or not (0 <= val <= 5):
        raise ValueError("Оценка hr_rating должна быть целым числом от 0 до 5")
    return val


def _validate_hr_recommendation(val: Any) -> Optional[str]:
    if val is None:
        return None
    if not isinstance(val, str) or val not in VALID_HR_RECOMMENDATIONS:
        raise ValueError("Недопустимая рекомендация hr_recommendation")
    return val


def _validate_hr_tags(val: Any) -> Optional[str]:
    if val is None:
        return None
    if isinstance(val, str):
        cleaned = val.strip()
        if len(cleaned) > _MAX_HR_TAGS_LEN:
            raise ValueError(f"Поле hr_tags не должно превышать {_MAX_HR_TAGS_LEN} символов")
        return cleaned
    if isinstance(val, list):
        if len(val) > _MAX_HR_TAGS_COUNT:
            raise ValueError(f"Слишком много тегов hr_tags (макс. {_MAX_HR_TAGS_COUNT})")
        parts: List[str] = []
        for item in val:
            if not isinstance(item, str):
                raise ValueError("Все элементы hr_tags должны быть строками")
            s = item.strip()
            if len(s) > _MAX_HR_TAG_ITEM_LEN:
                raise ValueError(f"Длина тега не должна превышать {_MAX_HR_TAG_ITEM_LEN} символов")
            if s:
                parts.append(s)
        joined = ",".join(parts)
        if len(joined) > _MAX_HR_TAGS_LEN:
            raise ValueError(f"Поле hr_tags не должно превышать {_MAX_HR_TAGS_LEN} символов")
        return joined
    raise ValueError("Поле hr_tags должно быть строкой или списком строк")


def _validate_hr_comment(val: Any) -> Optional[str]:
    if val is None:
        return None
    if not isinstance(val, str):
        raise ValueError("Поле hr_comment должно быть строкой")
    if len(val) > _MAX_HR_COMMENT_LEN:
        raise ValueError(f"Комментарий hr_comment не должен превышать {_MAX_HR_COMMENT_LEN} символов")
    return val


async def _notify_stage_change_best_effort(
    db: AsyncSession,
    acc: Optional[EmployerProfileAccess],
    new_status: Optional[str],
    *,
    notify_message: Optional[str] = None,
) -> bool:
    if not acc or not new_status:
        return False
    if getattr(acc, "source", None) != "vacancy_match" or not getattr(acc, "vacancy_match_id", None):
        return False
    try:
        sys_msg = await notify_kanban_stage_change(
            db,
            acc,
            new_status,
            notify_message=notify_message,
            send_telegram=True,
        )
        if sys_msg:
            await vacancy_chat_manager.broadcast_to_match(
                str(acc.vacancy_match_id),
                {"type": "new_message", "message": sys_msg, **sys_msg},
            )
            return True
    except Exception as exc:
        logger.debug(f"Kanban stage chat notification failed: {exc}")
    return False


@router.post("/profiles/{access_id}/status", dependencies=[Depends(check_csrf)])
async def set_candidate_status(
    access_id: str,
    request: Request,
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """Смена статуса и скоринга кандидата (поддержка Form и JSON)."""
    content_type = request.headers.get("content-type", "")
    is_json = "application/json" in content_type

    try:
        access_uuid = uuid.UUID(access_id)
    except ValueError:
        if is_json:
            return JSONResponse(
                status_code=400,
                content={"success": False, "error": "Некорректный ID кандидата"},
            )
        return RedirectResponse("/employer/profiles")

    if is_json:
        try:
            body = await request.json()
            if not isinstance(body, dict):
                return JSONResponse(
                    status_code=400,
                    content={"success": False, "error": "Некорректное тело запроса"},
                )
            status = body.get("status")
            if status is not None:
                if not isinstance(status, str) or status not in VALID_EMPLOYER_PROFILE_STATUSES:
                    return JSONResponse(
                        status_code=400,
                        content={"success": False, "error": "Недопустимый статус кандидата"},
                    )
            hr_rating = _validate_hr_rating(body.get("hr_rating"))
            hr_recommendation = _validate_hr_recommendation(body.get("hr_recommendation"))
            hr_tags = _validate_hr_tags(body.get("hr_tags"))
            hr_comment = _validate_hr_comment(body.get("hr_comment"))
            notify_student = bool(body.get("notify_student", False))
            raw_notify_msg = body.get("notify_message")
            notify_message = (
                str(raw_notify_msg).strip()[:300]
                if isinstance(raw_notify_msg, str) and str(raw_notify_msg).strip()
                else None
            )

            acc = await update_employer_candidate_status(
                db, access_uuid, employer.id,
                new_status=status,
                hr_rating=hr_rating,
                hr_recommendation=hr_recommendation,
                hr_tags=hr_tags,
                hr_comment=hr_comment,
            )
            if acc is None:
                return JSONResponse(
                    status_code=404,
                    content={"success": False, "error": "Запись кандидата не найдена или нет доступа"},
                )
            notified = False
            if status is not None and notify_student:
                notified = await _notify_stage_change_best_effort(
                    db,
                    acc,
                    status,
                    notify_message=notify_message,
                )
            return {
                "success": True,
                "status": status if status is not None else acc.status,
                "notified_student": notified,
            }
        except Exception as e:
            return JSONResponse(
                status_code=400,
                content={"success": False, "error": str(e)},
            )
    else:
        form = await request.form()
        status = form.get("status")
        next_url = form.get("next_url")
        notify_student = str(form.get("notify_student", "")).strip().lower() in ("1", "true", "on", "yes")
        raw_msg = str(form.get("notify_message") or "").strip()[:300]
        notify_message = raw_msg or None
        if status in VALID_EMPLOYER_PROFILE_STATUSES:
            acc = await update_employer_candidate_status(db, access_uuid, employer.id, new_status=status)
            if notify_student:
                await _notify_stage_change_best_effort(db, acc, status, notify_message=notify_message)

        if next_url and next_url.startswith("/employer"):
            return RedirectResponse(next_url, status_code=302)
        return RedirectResponse(f"/employer/profiles/{access_id}", status_code=302)


@router.post("/profiles/{access_id}/comment", dependencies=[Depends(check_csrf)])
async def update_candidate_comment(
    access_id: str,
    request: Request,
    hr_comment: str = Form(default=""),
    hr_rating: Optional[str] = Form(default=None),
    hr_recommendation: Optional[str] = Form(default=None),
    hr_tags: Optional[str] = Form(default=None),
    employer=Depends(get_current_employer),
    db: AsyncSession = Depends(get_db),
):
    """Сохранение личной заметки и оценки HR по кандидату."""
    try:
        access_uuid = uuid.UUID(access_id)
    except ValueError:
        return RedirectResponse("/employer/profiles")

    try:
        parsed_rating: Optional[int] = None
        if hr_rating is not None and hr_rating.strip() != "":
            raw_r = hr_rating.strip()
            if raw_r.startswith("+"):
                raw_r = raw_r[1:]
            if not (raw_r.isdigit() or (raw_r.startswith("-") and raw_r[1:].isdigit())):
                raise ValueError("Оценка hr_rating должна быть целым числом от 0 до 5")
            parsed_rating = _validate_hr_rating(int(raw_r))
        validated_rec = (
            _validate_hr_recommendation(hr_recommendation)
            if (hr_recommendation is not None and hr_recommendation != "")
            else None
        )
        validated_tags = _validate_hr_tags(hr_tags) if hr_tags is not None else None
        validated_comment = _validate_hr_comment(hr_comment.strip())
    except ValueError as exc:
        return JSONResponse(
            status_code=400,
            content={"success": False, "error": str(exc)},
        )

    await update_employer_candidate_status(
        db, access_uuid, employer.id,
        hr_comment=validated_comment,
        hr_rating=parsed_rating,
        hr_recommendation=validated_rec,
        hr_tags=validated_tags,
    )
    return RedirectResponse(f"/employer/profiles/{access_id}?saved=1", status_code=302)
