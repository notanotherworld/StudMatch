"""Управление университетами и статистика по текущему вузу."""
import re
from datetime import datetime, timedelta, timezone
from typing import Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Request, Depends, Form, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.exc import SQLAlchemyError

from web.dependencies import get_db, get_current_admin, check_csrf, generate_csrf_token
from database.models import Profile, University, User
from web.utils.audit import log_admin_action

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


async def university_stats(db: AsyncSession, now: datetime) -> dict:
    """Одна строка на студента (Profile.user_id уникален); неизвестные вузы идут в None."""
    week = now - timedelta(days=7)
    new = User.created_at.between(week, now)
    complete = Profile.is_complete.is_(True)
    # Даты заполнения анкеты нет: считаем заполненные анкеты среди новых пользователей.
    rows = await db.execute(
        select(
            University.id.label("university_id"),
            func.count().label("users"),
            func.count().filter(complete).label("completed"),
            func.count().filter(new).label("new_users"),
            func.count().filter(new, complete).label("new_completed"),
            func.count().filter(User.last_active_at.between(now - timedelta(hours=24), now)).label("active_24h"),
            func.count().filter(User.last_active_at.between(week, now)).label("active_7d"),
        )
        .select_from(User)
        .outerjoin(University, University.id == User.university_id)
        .outerjoin(Profile, Profile.user_id == User.id)
        .where(User.is_fake.is_not(True))
        .group_by(University.id)
    )
    return {row["university_id"]: row for row in rows.mappings()}


@router.get("/universities", response_class=HTMLResponse)
async def list_universities(
    request: Request,
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
    error: Optional[str] = Query(default=None),
    success: Optional[str] = Query(default=None),
):
    result = await db.execute(select(University).order_by(University.id))
    universities = result.scalars().all()
    now = datetime.now(timezone.utc)

    token_str = generate_csrf_token(request.cookies.get("admin_token", ""))

    return templates.TemplateResponse(
        request=request,
        name="admin/universities.html",
        context={
            "admin": admin,
            "universities": universities,
            "stats": await university_stats(db, now),
            "as_of": now,
            "csrf_token": token_str,
            "error_msg": error,
            "success_msg": success,
        },
    )


def _csv(value: str) -> str:
    """Сохраняем исходное написание первого из повторяющихся вариантов."""
    items = {}
    for part in value.split(","):
        part = part.strip()
        if part:
            items.setdefault(part.casefold(), part)
    return ",".join(items.values())


def _domain_error(domains: str, confirmed: bool, previous: str = "") -> Optional[str]:
    # Не требуем повторного подтверждения при правке только вариантов названия.
    added = set(domains.split(",")) - set(_csv(previous.lower()).split(",")) - {""}
    label = r"[а-яёa-z0-9](?:[а-яёa-z0-9-]{0,61}[а-яёa-z0-9])?"
    if any(len(d) > 254 or not re.fullmatch(rf"@{label}(?:\.{label})+", d) for d in added):
        return "Укажите домены в формате @site.ru через запятую, без имени пользователя."
    if added and not confirmed:
        return "Подтвердите проверку новых доменов или не добавляйте их."
    return None


def _error(message: str) -> RedirectResponse:
    return RedirectResponse("/admin/universities?" + urlencode({"error": message}), status_code=302)


@router.post("/universities/create", dependencies=[Depends(check_csrf)])
async def create_university(
    request: Request,
    name: str = Form(...),
    short_name: str = Form(..., max_length=20),
    email_domains: str = Form(""),
    city: str = Form(..., max_length=100),
    aliases: str = Form(""),
    domains_confirmed: bool = Form(False),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    if not name.strip() or not short_name.strip() or not city.strip():
        return _error("Заполните все обязательные поля")
    domains = _csv(email_domains.lower())
    error = _domain_error(domains, domains_confirmed)
    if error:
        return _error(error)

    try:
        uni = University(
            name=name.strip(),
            short_name=short_name.strip(),
            aliases=_csv(aliases) or None,
            email_domains=domains,
            city=city.strip(),
        )
        db.add(uni)
        await db.commit()
        await log_admin_action(
            db=db,
            admin=admin,
            action="create_university",
            details=f"Создан вуз #{uni.id} «{uni.name}» ({uni.short_name})",
        )
        return RedirectResponse("/admin/universities?success=Университет+успешно+добавлен", status_code=302)
    except SQLAlchemyError:
        await db.rollback()
        return _error("Не удалось добавить вуз")


@router.post("/universities/{uni_id}/edit", dependencies=[Depends(check_csrf)])
async def edit_university(
    uni_id: int,
    request: Request,
    aliases: str = Form(""),
    email_domains: str = Form(""),
    domains_confirmed: bool = Form(False),
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        uni = await db.get(University, uni_id, with_for_update=True)
        if not uni:
            return _error("Вуз не найден")
        # Form("") не различает пропущенное поле и явную очистку значения.
        fields = await request.form()
        if "email_domains" in fields:
            domains = _csv(email_domains.lower())
            error = _domain_error(domains, domains_confirmed, uni.email_domains or "")
            if error:
                return _error(error)
            uni.email_domains = domains
        if "aliases" in fields:
            uni.aliases = _csv(aliases) or None
        await db.commit()
        await log_admin_action(
            db=db,
            admin=admin,
            action="edit_university",
            details=f"Обновлена карточка вуза #{uni_id} ({uni.short_name})",
        )
        return RedirectResponse("/admin/universities?success=Изменения+сохранены", status_code=302)
    except SQLAlchemyError:
        await db.rollback()
        return _error("Не удалось обновить вуз")


@router.post("/universities/{uni_id}/toggle", dependencies=[Depends(check_csrf)])
async def toggle_university(
    uni_id: int,
    request: Request,
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    try:
        uni = await db.get(University, uni_id, with_for_update=True)
        if not uni:
            return _error("Вуз не найден")
        uni.is_active = not uni.is_active
        await db.commit()
        status = "активирован" if uni.is_active else "деактивирован"
        await log_admin_action(
            db=db,
            admin=admin,
            action="toggle_university",
            details=f"Вуз #{uni_id} ({uni.short_name}) {status}",
        )
        return RedirectResponse("/admin/universities?success=Статус+вуза+изменен", status_code=302)
    except SQLAlchemyError:
        await db.rollback()
        return _error("Не удалось изменить статус вуза")


@router.post("/universities/{uni_id}/delete", dependencies=[Depends(check_csrf)])
async def delete_university(
    uni_id: int,
    request: Request,
    admin=Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
):
    """Нельзя отвязывать студентов с подтверждённым вузом, даже при отключённых FK."""
    try:
        uni = await db.get(University, uni_id, with_for_update=True)
        if not uni:
            return _error("Вуз не найден")
        details = f"Удалён вуз #{uni_id} «{uni.name}» ({uni.short_name})"
        # Сначала блокируем изменяемые строки. При наличии подтверждённых — откат целиком.
        await db.execute(
            update(User).where(User.university_id == uni_id, User.email_verified.is_not(True))
            .values(university_id=None)
        )
        if await db.scalar(select(exists().where(User.university_id == uni_id))):
            await db.rollback()
            return _error("Есть студенты с подтверждённым вузом. Вместо удаления отключите вуз.")

        # В SQLite ON DELETE SET NULL может быть отключён. Не меняем дату правки анкеты.
        await db.execute(
            update(Profile).where(Profile.filter_university_id == uni_id)
            .values(filter_university_id=None, updated_at=Profile.updated_at)
        )
        await db.execute(delete(University).where(University.id == uni_id))
        await db.commit()
        await log_admin_action(db=db, admin=admin, action="delete_university", details=details)
        return RedirectResponse("/admin/universities?success=Университет+успешно+удалён", status_code=302)
    except SQLAlchemyError:
        await db.rollback()
        return _error("Не удалось удалить вуз")
