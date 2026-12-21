"""
Асинхронные CRUD-операции для системы двустороннего мэтчинга
«Вакансии (HR) ↔ Соискатели».
Совместимо с PostgreSQL и SQLite (aiosqlite).
"""
import json
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from database import visibility
from database.crud import _today_start_msk_utc, _to_utc_aware
from database.models import (
    AccountBlock,
    Employer,
    EmployerInviteToken,
    EmployerProfileAccess,
    EmployerRecruiter,
    InterestTag,
    Profile,
    ReportStatus,
    User,
    UserPrivacy,
    Vacancy,
    VacancyChatMessage,
    VacancyMatch,
    VacancyReport,
    VacancySwipe,
)


def as_str_list(val: Any) -> List[str]:
    """Нормализует список строк из list, JSON-строки или строки с разделителями."""
    if val is None:
        return []
    if isinstance(val, list):
        return [str(x).strip() for x in val if x is not None and str(x).strip()]
    if isinstance(val, (tuple, set)):
        return [str(x).strip() for x in val if x is not None and str(x).strip()]
    if isinstance(val, str):
        raw = val.strip()
        if not raw:
            return []
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [str(x).strip() for x in parsed if x is not None and str(x).strip()]
            except Exception:
                pass
        return [part.strip() for part in raw.replace(";", ",").split(",") if part.strip()]
    text_val = str(val).strip()
    return [text_val] if text_val else []


def dedupe_skills(skills: List[str], limit: int = 25) -> List[str]:
    seen = set()
    out: List[str] = []
    for item in skills:
        clean = str(item).strip()
        if not clean:
            continue
        low = clean.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(clean[:60])
        if len(out) >= limit:
            break
    return out


def candidate_skill_ids(value: Any) -> List[int]:
    # PostgreSQL возвращает ARRAY, SQLite — текст JSON. Сохраняем порядок тегов.
    return [int(tid) for tid in as_str_list(value) if tid.isdecimal()]


def candidate_skill_names(ids: List[int], custom: Optional[str], tag_map: Dict[int, str]) -> List[str]:
    """Одинаковые порядок и состав навыков для поиска, скоринга и карточки."""
    skills = [tag_map[tid] for tid in ids if tid in tag_map]
    skills.extend(as_str_list(custom))
    return dedupe_skills(skills, limit=30)


def next_msk_reset_utc() -> datetime:
    """Время следующего сброса суточных лимитов (00:00 МСК) в UTC-aware."""
    return _today_start_msk_utc() + timedelta(days=1)


# ─────────────────────────────────────────────────────────────
# Работодатели, рекрутеры и инвайт-токены
# ─────────────────────────────────────────────────────────────
async def get_employer_by_id(db: AsyncSession, employer_id: int) -> Optional[Employer]:
    res = await db.execute(select(Employer).where(Employer.id == employer_id))
    return res.scalar_one_or_none()


async def get_employer_by_login(db: AsyncSession, login: str) -> Optional[Employer]:
    clean = (login or "").strip().lower()
    if not clean:
        return None
    res = await db.execute(select(Employer).where(func.lower(Employer.login) == clean))
    return res.scalar_one_or_none()


async def create_invite_token(
    db: AsyncSession,
    employer_id: int,
    created_by_admin_id: Optional[int] = None,
    max_uses: int = 1,
    expires_hours: int = 72,
) -> EmployerInviteToken:
    # Telegram /start лимит — 64 символа. Префикс "hr_" (3) + токен (32) = 35 символов.
    token = secrets.token_urlsafe(24)[:48]
    invite = EmployerInviteToken(
        employer_id=employer_id,
        token=token,
        created_by_admin_id=created_by_admin_id,
        max_uses=max(1, int(max_uses)),
        uses_count=0,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=max(1, int(expires_hours))),
        is_active=True,
    )
    db.add(invite)
    await db.commit()
    await db.refresh(invite)
    return invite


async def get_invite_token(db: AsyncSession, token: str) -> Optional[EmployerInviteToken]:
    clean = (token or "").strip()
    if not clean:
        return None
    res = await db.execute(
        select(EmployerInviteToken)
        .options(selectinload(EmployerInviteToken.employer))
        .where(EmployerInviteToken.token == clean)
    )
    return res.scalar_one_or_none()


async def consume_invite_token_atomic(
    db: AsyncSession, invite_id: uuid.UUID
) -> Optional[EmployerInviteToken]:
    """Атомарно увеличивает uses_count инвайт-токена. Возвращает None, если лимит исчерпан или неактивен."""
    stmt = (
        update(EmployerInviteToken)
        .where(
            EmployerInviteToken.id == invite_id,
            EmployerInviteToken.is_active == True,
            EmployerInviteToken.uses_count < EmployerInviteToken.max_uses,
        )
        .values(uses_count=EmployerInviteToken.uses_count + 1)
        .returning(EmployerInviteToken.uses_count, EmployerInviteToken.max_uses)
    )
    res = await db.execute(stmt)
    row = res.first()
    if not row:
        return None
    uses_count, max_uses = row[0], row[1]
    if uses_count >= max_uses:
        await db.execute(
            update(EmployerInviteToken)
            .where(EmployerInviteToken.id == invite_id)
            .values(is_active=False)
        )
    refetched = await db.execute(
        select(EmployerInviteToken)
        .options(selectinload(EmployerInviteToken.employer))
        .where(EmployerInviteToken.id == invite_id)
    )
    return refetched.scalar_one_or_none()


async def list_employer_invites(db: AsyncSession, employer_id: int) -> List[EmployerInviteToken]:
    res = await db.execute(
        select(EmployerInviteToken)
        .where(EmployerInviteToken.employer_id == employer_id)
        .order_by(EmployerInviteToken.created_at.desc())
    )
    return list(res.scalars().all())


async def get_recruiter_link(
    db: AsyncSession, employer_id: int, tg_user_id: int
) -> Optional[EmployerRecruiter]:
    res = await db.execute(
        select(EmployerRecruiter)
        .options(selectinload(EmployerRecruiter.employer))
        .where(
            EmployerRecruiter.employer_id == employer_id,
            EmployerRecruiter.tg_user_id == tg_user_id,
        )
    )
    return res.scalar_one_or_none()


async def get_recruiter_by_id(
    db: AsyncSession, recruiter_id: uuid.UUID
) -> Optional[EmployerRecruiter]:
    res = await db.execute(
        select(EmployerRecruiter)
        .options(selectinload(EmployerRecruiter.employer))
        .where(EmployerRecruiter.id == recruiter_id)
    )
    return res.scalar_one_or_none()


async def get_active_recruiters_for_user(
    db: AsyncSession, tg_user_id: int
) -> List[EmployerRecruiter]:
    res = await db.execute(
        select(EmployerRecruiter)
        .join(Employer, EmployerRecruiter.employer_id == Employer.id)
        .options(selectinload(EmployerRecruiter.employer))
        .where(
            EmployerRecruiter.tg_user_id == tg_user_id,
            EmployerRecruiter.is_active == True,
            Employer.is_active == True,
        )
        .order_by(EmployerRecruiter.created_at.asc())
    )
    return list(res.scalars().all())


async def get_active_recruiters_for_employer(
    db: AsyncSession, employer_id: int
) -> List[EmployerRecruiter]:
    res = await db.execute(
        select(EmployerRecruiter)
        .options(selectinload(EmployerRecruiter.user))
        .where(
            EmployerRecruiter.employer_id == employer_id,
            EmployerRecruiter.is_active == True,
        )
        .order_by(EmployerRecruiter.created_at.asc())
    )
    return list(res.scalars().all())


async def upsert_recruiter_link(
    db: AsyncSession,
    employer_id: int,
    tg_user_id: int,
    display_name: str,
    linked_via: str,
    role: str = "recruiter",
) -> EmployerRecruiter:
    clean_name = (display_name or "").strip()[:100] or f"HR #{tg_user_id}"
    existing = await get_recruiter_link(db, employer_id, tg_user_id)
    if existing:
        existing.is_active = True
        if clean_name:
            existing.display_name = clean_name
        existing.linked_via = linked_via
        if role:
            existing.role = role
        await db.flush()
        return existing

    recruiter = EmployerRecruiter(
        employer_id=employer_id,
        tg_user_id=tg_user_id,
        display_name=clean_name,
        role=role or "recruiter",
        is_active=True,
        linked_via=linked_via,
    )
    try:
        async with db.begin_nested():
            db.add(recruiter)
            await db.flush()
        return recruiter
    except IntegrityError:
        existing = await get_recruiter_link(db, employer_id, tg_user_id)
        if existing:
            existing.is_active = True
            if clean_name:
                existing.display_name = clean_name
            existing.linked_via = linked_via
            await db.flush()
            return existing
        raise


async def deactivate_recruiter_link(
    db: AsyncSession, employer_id: int, tg_user_id: int
) -> bool:
    res = await db.execute(
        update(EmployerRecruiter)
        .where(
            EmployerRecruiter.employer_id == employer_id,
            EmployerRecruiter.tg_user_id == tg_user_id,
            EmployerRecruiter.is_active == True,
        )
        .values(is_active=False)
    )
    await db.commit()
    return (res.rowcount or 0) > 0


async def revoke_recruiter_by_id(
    db: AsyncSession, recruiter_id: uuid.UUID, employer_id: Optional[int] = None
) -> bool:
    conds = [EmployerRecruiter.id == recruiter_id, EmployerRecruiter.is_active == True]
    if employer_id is not None:
        conds.append(EmployerRecruiter.employer_id == employer_id)
    res = await db.execute(
        update(EmployerRecruiter).where(*conds).values(is_active=False)
    )
    await db.commit()
    return (res.rowcount or 0) > 0


# ─────────────────────────────────────────────────────────────
# Вакансии и статистика
# ─────────────────────────────────────────────────────────────
async def create_vacancy_row(
    db: AsyncSession,
    *,
    employer_id: int,
    responsible_recruiter_id: Optional[uuid.UUID],
    title: str,
    direction: str,
    employment_type: str,
    work_format: str,
    city: Optional[str],
    salary_min: Optional[int],
    salary_max: Optional[int],
    is_paid: bool,
    salary_comment: Optional[str],
    required_skills: List[str],
    target_min_year: Optional[int],
    target_max_year: Optional[int],
    short_pitch: str,
    description: str,
    status: str,
    published_at: Optional[datetime],
) -> Vacancy:
    vacancy = Vacancy(
        employer_id=employer_id,
        responsible_recruiter_id=responsible_recruiter_id,
        title=title,
        direction=direction,
        employment_type=employment_type,
        work_format=work_format,
        city=city,
        salary_min=salary_min,
        salary_max=salary_max,
        is_paid=is_paid,
        salary_comment=salary_comment,
        required_skills=required_skills,
        target_min_year=target_min_year,
        target_max_year=target_max_year,
        short_pitch=short_pitch,
        description=description,
        status=status,
        published_at=published_at,
    )
    db.add(vacancy)
    await db.commit()
    return await get_vacancy_by_id(db, vacancy.id) or vacancy


async def get_vacancy_by_id(
    db: AsyncSession, vacancy_id: uuid.UUID
) -> Optional[Vacancy]:
    res = await db.execute(
        select(Vacancy)
        .options(
            selectinload(Vacancy.employer),
            selectinload(Vacancy.responsible_recruiter),
        )
        .where(Vacancy.id == vacancy_id)
    )
    return res.scalar_one_or_none()


async def list_employer_vacancies(
    db: AsyncSession, employer_id: int, status: Optional[str] = None
) -> List[Vacancy]:
    query = (
        select(Vacancy)
        .options(
            selectinload(Vacancy.employer),
            selectinload(Vacancy.responsible_recruiter),
        )
        .where(Vacancy.employer_id == employer_id)
    )
    if status and status != "all":
        query = query.where(Vacancy.status == status)
    query = query.order_by(Vacancy.created_at.desc())
    res = await db.execute(query)
    return list(res.scalars().all())


async def count_employer_active_slots(db: AsyncSession, employer_id: int) -> int:
    res = await db.execute(
        select(func.count(Vacancy.id)).where(
            Vacancy.employer_id == employer_id,
            Vacancy.status.in_(("active", "pending_review")),
        )
    )
    return int(res.scalar() or 0)


async def get_vacancy_stats_map(
    db: AsyncSession, vacancy_ids: List[uuid.UUID]
) -> Dict[uuid.UUID, Dict[str, int]]:
    stats: Dict[uuid.UUID, Dict[str, int]] = {
        vid: {"responses_count": 0, "hr_likes_count": 0, "matches_count": 0}
        for vid in vacancy_ids
    }
    if not vacancy_ids:
        return stats

    sw_res = await db.execute(
        select(VacancySwipe.vacancy_id, VacancySwipe.actor_side, func.count(VacancySwipe.id))
        .where(
            VacancySwipe.vacancy_id.in_(vacancy_ids),
            VacancySwipe.action == "like",
        )
        .group_by(VacancySwipe.vacancy_id, VacancySwipe.actor_side)
    )
    for vid, actor_side, cnt in sw_res.all():
        if vid in stats:
            if actor_side == "candidate":
                stats[vid]["responses_count"] += int(cnt or 0)
            elif actor_side == "hr":
                stats[vid]["hr_likes_count"] += int(cnt or 0)

    m_res = await db.execute(
        select(VacancyMatch.vacancy_id, func.count(VacancyMatch.id))
        .where(
            VacancyMatch.vacancy_id.in_(vacancy_ids),
            VacancyMatch.status == "active",
        )
        .group_by(VacancyMatch.vacancy_id)
    )
    for vid, cnt in m_res.all():
        if vid in stats:
            stats[vid]["matches_count"] += int(cnt or 0)

    return stats


async def update_vacancy_row(db: AsyncSession, vacancy: Vacancy, **fields: Any) -> Vacancy:
    for k, v in fields.items():
        if hasattr(vacancy, k):
            setattr(vacancy, k, v)
    await db.commit()
    return await get_vacancy_by_id(db, vacancy.id) or vacancy


async def delete_vacancy_row(db: AsyncSession, vacancy: Vacancy) -> None:
    await db.delete(vacancy)
    await db.commit()


async def vacancy_has_matches_or_access(
    db: AsyncSession, vacancy_id: uuid.UUID
) -> bool:
    m_res = await db.execute(
        select(VacancyMatch.id)
        .where(VacancyMatch.vacancy_id == vacancy_id)
        .limit(1)
    )
    if m_res.scalar_one_or_none() is not None:
        return True
    a_res = await db.execute(
        select(EmployerProfileAccess.id)
        .where(EmployerProfileAccess.vacancy_id == vacancy_id)
        .limit(1)
    )
    return a_res.scalar_one_or_none() is not None


# ─────────────────────────────────────────────────────────────
# Квоты, свайпы и выборки фидов
# ─────────────────────────────────────────────────────────────
async def count_hr_daily_likes(
    db: AsyncSession, employer_id: int, since_utc: datetime
) -> int:
    res = await db.execute(
        select(func.count(VacancySwipe.id)).where(
            VacancySwipe.employer_id == employer_id,
            VacancySwipe.actor_side == "hr",
            VacancySwipe.action == "like",
            VacancySwipe.created_at >= since_utc,
        )
    )
    return int(res.scalar() or 0)


async def count_student_daily_likes(
    db: AsyncSession, candidate_user_id: int, since_utc: datetime
) -> int:
    res = await db.execute(
        select(func.count(VacancySwipe.id)).where(
            VacancySwipe.candidate_user_id == candidate_user_id,
            VacancySwipe.actor_side == "candidate",
            VacancySwipe.action == "like",
            VacancySwipe.is_response_to_incoming == False,
            VacancySwipe.created_at >= since_utc,
        )
    )
    return int(res.scalar() or 0)


async def get_vacancy_swipe(
    db: AsyncSession,
    vacancy_id: uuid.UUID,
    candidate_user_id: int,
    actor_side: str,
) -> Optional[VacancySwipe]:
    res = await db.execute(
        select(VacancySwipe).where(
            VacancySwipe.vacancy_id == vacancy_id,
            VacancySwipe.candidate_user_id == candidate_user_id,
            VacancySwipe.actor_side == actor_side,
        )
    )
    return res.scalar_one_or_none()


async def insert_vacancy_swipe_atomic(
    db: AsyncSession,
    *,
    vacancy_id: uuid.UUID,
    employer_id: int,
    candidate_user_id: int,
    actor_side: str,
    action: str,
    comment: Optional[str] = None,
    actor_recruiter_id: Optional[uuid.UUID] = None,
    is_response_to_incoming: bool = False,
) -> Tuple[Optional[VacancySwipe], bool]:
    swipe = VacancySwipe(
        vacancy_id=vacancy_id,
        employer_id=employer_id,
        candidate_user_id=candidate_user_id,
        actor_side=actor_side,
        actor_recruiter_id=actor_recruiter_id,
        action=action,
        comment=comment,
        is_response_to_incoming=is_response_to_incoming,
    )
    try:
        async with db.begin_nested():
            db.add(swipe)
            await db.flush()
        return swipe, True
    except IntegrityError:
        existing = await get_vacancy_swipe(db, vacancy_id, candidate_user_id, actor_side)
        return existing, False


async def list_active_vacancies_for_student_feed(
    db: AsyncSession,
    candidate_user_id: int,
    direction: Optional[str] = None,
    work_format: Optional[str] = None,
    employment_type: Optional[str] = None,
    only_paid: bool = False,
    limit: int = 200,
) -> Tuple[List[Vacancy], Dict[uuid.UUID, VacancySwipe]]:
    already_swiped = exists(
        select(VacancySwipe.id).where(
            VacancySwipe.vacancy_id == Vacancy.id,
            VacancySwipe.candidate_user_id == candidate_user_id,
            VacancySwipe.actor_side == "candidate",
        )
    )
    incoming_exists = exists(
        select(VacancySwipe.id).where(
            VacancySwipe.vacancy_id == Vacancy.id,
            VacancySwipe.candidate_user_id == candidate_user_id,
            VacancySwipe.actor_side == "hr",
            VacancySwipe.action == "like",
        )
    )
    own_recruiter_exists = exists(
        select(EmployerRecruiter.id).where(
            EmployerRecruiter.employer_id == Vacancy.employer_id,
            EmployerRecruiter.tg_user_id == candidate_user_id,
            EmployerRecruiter.is_active == True,
        )
    )
    conditions = [
        Vacancy.status == "active",
        Employer.is_active == True,
        ~already_swiped,
        ~own_recruiter_exists,
    ]
    if direction:
        conditions.append(Vacancy.direction == direction)
    if work_format:
        conditions.append(Vacancy.work_format == work_format)
    if employment_type:
        conditions.append(Vacancy.employment_type == employment_type)
    if only_paid:
        conditions.append(Vacancy.is_paid == True)

    vac_res = await db.execute(
        select(Vacancy)
        .join(Employer, Vacancy.employer_id == Employer.id)
        .options(
            selectinload(Vacancy.employer),
            selectinload(Vacancy.responsible_recruiter),
        )
        .where(*conditions)
        .order_by(incoming_exists.desc(), Vacancy.published_at.desc(), Vacancy.created_at.desc())
        .limit(limit)
    )
    vacancies = list(vac_res.scalars().all())
    if not vacancies:
        return [], {}

    vac_ids = [v.id for v in vacancies]
    inc_res = await db.execute(
        select(VacancySwipe).where(
            VacancySwipe.vacancy_id.in_(vac_ids),
            VacancySwipe.candidate_user_id == candidate_user_id,
            VacancySwipe.actor_side == "hr",
            VacancySwipe.action == "like",
        )
    )
    incoming_map = {sw.vacancy_id: sw for sw in inc_res.scalars().all()}
    return vacancies, incoming_map


def candidate_access(vacancy_id):
    # The vacancy deck and its likes are shared by all active recruiters.
    blocked = (
        select(EmployerRecruiter.id)
        .join(Vacancy, Vacancy.employer_id == EmployerRecruiter.employer_id)
        .join(AccountBlock, or_(
            and_(AccountBlock.owner_id == User.id, AccountBlock.target_id == EmployerRecruiter.tg_user_id),
            and_(AccountBlock.target_id == User.id, AccountBlock.owner_id == EmployerRecruiter.tg_user_id),
        ))
        .where(Vacancy.id == vacancy_id, EmployerRecruiter.is_active.is_(True))
        .correlate(User).exists()
    )
    return and_(User.is_active.is_(True), User.deactivated.is_(False), ~blocked,
                Profile.is_visible.is_(True), visibility.permitted('employers'),
                Profile.career_is_complete.is_(True),
                or_(UserPrivacy.allow_employer_access.is_(None), UserPrivacy.allow_employer_access.is_(True)))


async def list_candidates_for_vacancy_feed(
    db: AsyncSession,
    vacancy_id: uuid.UUID,
    university_id: Optional[int] = None,
    min_year: Optional[int] = None,
    max_year: Optional[int] = None,
    only_verified: bool = False,
    min_rating: Optional[float] = None,
    limit: int = 250,
    *,
    work_formats: Optional[set[str]] = None,
    skills_tokens: Optional[List[str]] = None,
) -> Tuple[List[User], Dict[int, VacancySwipe]]:
    already_swiped = exists(
        select(VacancySwipe.id).where(
            VacancySwipe.vacancy_id == vacancy_id,
            VacancySwipe.candidate_user_id == User.id,
            VacancySwipe.actor_side == "hr",
        )
    )
    incoming_exists = exists(
        select(VacancySwipe.id).where(
            VacancySwipe.vacancy_id == vacancy_id,
            VacancySwipe.candidate_user_id == User.id,
            VacancySwipe.actor_side == "candidate",
            VacancySwipe.action == "like",
        )
    )
    own_recruiter_exists = exists(
        select(EmployerRecruiter.id)
        .join(Vacancy, Vacancy.employer_id == EmployerRecruiter.employer_id)
        .where(
            Vacancy.id == vacancy_id,
            EmployerRecruiter.tg_user_id == User.id,
            EmployerRecruiter.is_active == True,
        )
    )
    conditions = [
        candidate_access(vacancy_id),
        ~already_swiped,
        ~own_recruiter_exists,
    ]
    if university_id is not None:
        conditions.append(User.university_id == university_id)
    if min_year is not None:
        conditions.append(
            and_(
                or_(UserPrivacy.hide_course.is_(None), UserPrivacy.hide_course == False),
                Profile.year.is_not(None),
                Profile.year >= min_year,
            )
        )
    if max_year is not None:
        conditions.append(
            and_(
                or_(UserPrivacy.hide_course.is_(None), UserPrivacy.hide_course == False),
                Profile.year.is_not(None),
                Profile.year <= max_year,
            )
        )
    if only_verified:
        conditions.append(User.email_verified == True)
    if min_rating is not None:
        conditions.append(Profile.rating_score >= min_rating)

    # Сначала фильтруем, затем ограничиваем пул для скоринга. Читаем только поля
    # поиска порциями, не загружая полные анкеты для каждого пропущенного ряда.
    order = (incoming_exists.desc(), Profile.rating_score.desc(), User.last_active_at.desc(), User.id)
    eligible = (
        select(User)
        .join(Profile, Profile.user_id == User.id)
        .outerjoin(UserPrivacy, UserPrivacy.user_id == User.id)
        .where(*conditions)
        .order_by(*order)
    )
    if skills_tokens or work_formats:
        tokens = skills_tokens or []
        tag_map: Dict[int, str] = {}
        if tokens:
            tags = await db.execute(select(InterestTag.id, InterestTag.name))
            tag_map = {tid: name for tid, name in tags}
        matches = []
        fields = eligible.with_only_columns(
            User.id, Profile.career_work_format, Profile.career_skills,
            Profile.career_custom_skills, Profile.career_goal, Profile.major,
        )
        rows = await db.stream(fields.execution_options(yield_per=250))
        try:
            async for uid, fmt, skills, custom, goal, major in rows:
                if work_formats and (fmt or "").strip().lower() not in work_formats:
                    continue
                if tokens:
                    # Поисковая фраза может охватывать несколько соседних навыков.
                    names = candidate_skill_names(candidate_skill_ids(skills), custom, tag_map)
                    haystack = " ".join([" ".join(names), goal or "", major or ""]).lower()
                    if not any(token in haystack for token in tokens):
                        continue
                matches.append(uid)
                if len(matches) >= limit:
                    break
        finally:
            await rows.close()
        if not matches:
            return [], {}
        eligible = eligible.where(User.id.in_(matches))

    users_res = await db.execute(
        eligible.options(
            selectinload(User.profile),
            selectinload(User.university),
            selectinload(User.privacy),
        )
        .limit(limit)
    )
    users = list(users_res.scalars().all())
    if not users:
        return [], {}

    user_ids = [u.id for u in users]
    inc_res = await db.execute(
        select(VacancySwipe).where(
            VacancySwipe.vacancy_id == vacancy_id,
            VacancySwipe.candidate_user_id.in_(user_ids),
            VacancySwipe.actor_side == "candidate",
            VacancySwipe.action == "like",
        )
    )
    incoming_map = {sw.candidate_user_id: sw for sw in inc_res.scalars().all()}
    return users, incoming_map


# ─────────────────────────────────────────────────────────────
# Мэтчи, Канбан-доступ, чат и жалобы
# ─────────────────────────────────────────────────────────────
async def get_vacancy_match_by_id(
    db: AsyncSession, match_id: uuid.UUID, *, populate_existing: bool = False
) -> Optional[VacancyMatch]:
    stmt = (
        select(VacancyMatch)
        .options(
            selectinload(VacancyMatch.vacancy).selectinload(Vacancy.employer),
            selectinload(VacancyMatch.vacancy).selectinload(Vacancy.responsible_recruiter),
            selectinload(VacancyMatch.employer),
            selectinload(VacancyMatch.candidate_user).selectinload(User.profile),
            selectinload(VacancyMatch.candidate_user).selectinload(User.university),
            selectinload(VacancyMatch.candidate_user).selectinload(User.privacy),
        )
        .where(VacancyMatch.id == match_id)
    )
    if populate_existing:
        stmt = stmt.execution_options(populate_existing=True)
    res = await db.execute(stmt)
    return res.scalar_one_or_none()


async def get_vacancy_match_by_pair(
    db: AsyncSession, vacancy_id: uuid.UUID, candidate_user_id: int
) -> Optional[VacancyMatch]:
    res = await db.execute(
        select(VacancyMatch)
        .options(
            selectinload(VacancyMatch.vacancy).selectinload(Vacancy.employer),
            selectinload(VacancyMatch.employer),
            selectinload(VacancyMatch.candidate_user).selectinload(User.profile),
            selectinload(VacancyMatch.candidate_user).selectinload(User.university),
            selectinload(VacancyMatch.candidate_user).selectinload(User.privacy),
        )
        .where(
            VacancyMatch.vacancy_id == vacancy_id,
            VacancyMatch.candidate_user_id == candidate_user_id,
        )
    )
    return res.scalar_one_or_none()


async def create_vacancy_match_atomic(
    db: AsyncSession,
    vacancy_id: uuid.UUID,
    employer_id: int,
    candidate_user_id: int,
) -> Tuple[VacancyMatch, bool]:
    match = VacancyMatch(
        vacancy_id=vacancy_id,
        employer_id=employer_id,
        candidate_user_id=candidate_user_id,
        status="active",
    )
    try:
        async with db.begin_nested():
            db.add(match)
            await db.flush()
        loaded = await get_vacancy_match_by_id(db, match.id)
        return (loaded or match), True
    except IntegrityError:
        existing = await get_vacancy_match_by_pair(db, vacancy_id, candidate_user_id)
        if not existing:
            raise
        return existing, False


async def create_vacancy_profile_access_atomic(
    db: AsyncSession,
    employer_id: int,
    profile_id: uuid.UUID,
    vacancy_id: uuid.UUID,
    vacancy_match_id: uuid.UUID,
) -> Tuple[EmployerProfileAccess, bool]:
    access = EmployerProfileAccess(
        employer_id=employer_id,
        profile_id=profile_id,
        vacancy_id=vacancy_id,
        vacancy_match_id=vacancy_match_id,
        source="vacancy_match",
        status="new",
    )
    try:
        async with db.begin_nested():
            db.add(access)
            await db.flush()
        return access, True
    except IntegrityError:
        res = await db.execute(
            select(EmployerProfileAccess).where(
                EmployerProfileAccess.employer_id == employer_id,
                EmployerProfileAccess.profile_id == profile_id,
                EmployerProfileAccess.vacancy_id == vacancy_id,
            )
        )
        existing = res.scalar_one_or_none()
        if existing:
            if existing.vacancy_match_id is None:
                existing.vacancy_match_id = vacancy_match_id
                await db.flush()
            return existing, False
        raise


async def list_vacancy_matches(
    db: AsyncSession,
    *,
    candidate_user_id: Optional[int] = None,
    employer_id: Optional[int] = None,
    vacancy_id: Optional[uuid.UUID] = None,
    include_unmatched: bool = False,
) -> List[VacancyMatch]:
    query = (
        select(VacancyMatch)
        .options(
            selectinload(VacancyMatch.vacancy).selectinload(Vacancy.employer),
            selectinload(VacancyMatch.employer),
            selectinload(VacancyMatch.candidate_user).selectinload(User.profile),
            selectinload(VacancyMatch.candidate_user).selectinload(User.university),
            selectinload(VacancyMatch.candidate_user).selectinload(User.privacy),
        )
    )
    if candidate_user_id is not None:
        query = query.where(VacancyMatch.candidate_user_id == candidate_user_id)
    if employer_id is not None:
        query = query.where(VacancyMatch.employer_id == employer_id)
    if vacancy_id is not None:
        query = query.where(VacancyMatch.vacancy_id == vacancy_id)
    if not include_unmatched:
        query = query.where(VacancyMatch.status != "unmatched")
    query = query.order_by(VacancyMatch.created_at.desc())
    res = await db.execute(query)
    return list(res.scalars().all())


async def create_vacancy_chat_message(
    db: AsyncSession,
    *,
    match_id: uuid.UUID,
    sender_side: str,
    sender_user_id: Optional[int] = None,
    sender_recruiter_id: Optional[uuid.UUID] = None,
    sender_name: Optional[str] = None,
    text: str,
    msg_type: str = "text",
    is_read_by_candidate: bool = False,
    is_read_by_hr: bool = False,
) -> VacancyChatMessage:
    msg = VacancyChatMessage(
        match_id=match_id,
        sender_side=sender_side,
        sender_user_id=sender_user_id,
        sender_recruiter_id=sender_recruiter_id,
        sender_name=sender_name,
        text=text,
        msg_type=msg_type,
        is_read_by_candidate=is_read_by_candidate,
        is_read_by_hr=is_read_by_hr,
    )
    db.add(msg)
    await db.flush()
    return msg


async def get_vacancy_chat_messages(
    db: AsyncSession, match_id: uuid.UUID, limit: int = 100
) -> List[VacancyChatMessage]:
    res = await db.execute(
        select(VacancyChatMessage)
        .where(VacancyChatMessage.match_id == match_id)
        .order_by(VacancyChatMessage.created_at.asc())
        .limit(limit)
    )
    return list(res.scalars().all())


async def get_last_vacancy_chat_message(
    db: AsyncSession, match_id: uuid.UUID
) -> Optional[VacancyChatMessage]:
    res = await db.execute(
        select(VacancyChatMessage)
        .where(VacancyChatMessage.match_id == match_id)
        .order_by(VacancyChatMessage.created_at.desc())
        .limit(1)
    )
    return res.scalar_one_or_none()


async def get_unread_vacancy_messages_count(
    db: AsyncSession, match_id: uuid.UUID, reader_side: str
) -> int:
    if reader_side == "candidate":
        conds = [
            VacancyChatMessage.match_id == match_id,
            VacancyChatMessage.sender_side != "candidate",
            VacancyChatMessage.is_read_by_candidate == False,
        ]
    else:
        conds = [
            VacancyChatMessage.match_id == match_id,
            VacancyChatMessage.sender_side != "hr",
            VacancyChatMessage.is_read_by_hr == False,
        ]
    res = await db.execute(select(func.count(VacancyChatMessage.id)).where(*conds))
    return int(res.scalar() or 0)


async def get_total_unread_hr_messages_count(db: AsyncSession, employer_id: int) -> int:
    res = await db.execute(
        select(func.count(VacancyChatMessage.id))
        .join(VacancyMatch, VacancyChatMessage.match_id == VacancyMatch.id)
        .where(
            VacancyMatch.employer_id == employer_id,
            VacancyMatch.status != "unmatched",
            VacancyChatMessage.sender_side != "hr",
            VacancyChatMessage.is_read_by_hr == False,
        )
    )
    return int(res.scalar() or 0)


async def mark_vacancy_messages_read(
    db: AsyncSession, match_id: uuid.UUID, reader_side: str
) -> int:
    if reader_side == "candidate":
        stmt = (
            update(VacancyChatMessage)
            .where(
                VacancyChatMessage.match_id == match_id,
                VacancyChatMessage.sender_side != "candidate",
                VacancyChatMessage.is_read_by_candidate == False,
            )
            .values(is_read_by_candidate=True)
        )
    else:
        stmt = (
            update(VacancyChatMessage)
            .where(
                VacancyChatMessage.match_id == match_id,
                VacancyChatMessage.sender_side != "hr",
                VacancyChatMessage.is_read_by_hr == False,
            )
            .values(is_read_by_hr=True)
        )
    res = await db.execute(stmt)
    await db.commit()
    return int(res.rowcount or 0)


async def approve_vacancy_match_telegram(
    db: AsyncSession,
    match_id: uuid.UUID,
    actor_side: str,
    *,
    match: Optional[VacancyMatch] = None,
) -> Tuple[Optional[VacancyMatch], bool]:
    if match is None:
        match = await get_vacancy_match_by_id(db, match_id, populate_existing=True)
    if not match:
        return None, False

    if actor_side == "candidate":
        match.candidate_tg_approved = True
    elif actor_side == "hr":
        match.hr_tg_approved = True

    newly_unlocked = False
    if match.candidate_tg_approved and match.hr_tg_approved and match.tg_unlocked_at is None:
        match.tg_unlocked_at = datetime.now(timezone.utc)
        newly_unlocked = True

    await db.flush()
    return match, newly_unlocked


async def unmatch_vacancy_match(db: AsyncSession, match_id: uuid.UUID) -> bool:
    res = await db.execute(
        update(VacancyMatch)
        .where(VacancyMatch.id == match_id, VacancyMatch.status != "unmatched")
        .values(status="unmatched")
    )
    await db.commit()
    return (res.rowcount or 0) > 0


async def create_vacancy_report_atomic(
    db: AsyncSession,
    vacancy_id: uuid.UUID,
    reporter_user_id: int,
    reason: str,
) -> VacancyReport:
    res = await db.execute(
        select(VacancyReport).where(
            VacancyReport.vacancy_id == vacancy_id,
            VacancyReport.reporter_user_id == reporter_user_id,
        )
    )
    existing = res.scalar_one_or_none()
    if existing:
        return existing

    report = VacancyReport(
        vacancy_id=vacancy_id,
        reporter_user_id=reporter_user_id,
        reason=(reason or "").strip()[:500],
        status=ReportStatus.pending,
    )
    try:
        async with db.begin_nested():
            db.add(report)
            await db.flush()
        await db.commit()
        await db.refresh(report)
        return report
    except IntegrityError:
        res2 = await db.execute(
            select(VacancyReport).where(
                VacancyReport.vacancy_id == vacancy_id,
                VacancyReport.reporter_user_id == reporter_user_id,
            )
        )
        existing2 = res2.scalar_one_or_none()
        if existing2:
            return existing2
        raise


async def get_employer_access_by_match(
    db: AsyncSession, vacancy_match_id: uuid.UUID
) -> Optional[EmployerProfileAccess]:
    res = await db.execute(
        select(EmployerProfileAccess).where(
            EmployerProfileAccess.vacancy_match_id == vacancy_match_id
        )
    )
    return res.scalar_one_or_none()
