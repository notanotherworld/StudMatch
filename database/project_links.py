"""Public live lists, with no private profile, saved filters or Telegram IDs in URLs."""

from uuid import UUID
import secrets
from sqlalchemy import select, update
from .models import ProjectLink, Project, User, Profile
from .project_lifecycle import available

LISTS = {
    "company": ("Корпоративные проекты", {"organization": "company", "sort": "new"}),
    "university": ("Университетские проекты", {"organization": "university", "sort": "new"}),
    "it": ("Разработка", {"group": "it", "sort": "new"}),
    "ai": ("ИИ и данные", {"group": "ai", "sort": "new"}),
    "design": ("Дизайн", {"group": "design", "sort": "new"}),
    "marketing": ("Маркетинг", {"group": "marketing", "sort": "new"}),
    "founder": ("Ищут сооснователя", {"group": "founder", "sort": "new"}),
    "light": ("До 10 часов в неделю", {"hours": 10, "sort": "new"}),
    "popular": ("Популярные", {"sort": "popular"}),
    "new": ("Новые проекты", {"sort": "new"}),
}


def filters(target):
    if target in LISTS:
        return dict(LISTS[target][1])
    return {"ids": [UUID(target)]}


async def valid(db, target):
    if target in LISTS:
        return True
    try:
        pid = UUID(target)
    except ValueError:
        return False
    p = await db.get(Project, pid)
    return bool(p and not (p.details or {}).get("_full") and await available(db, p))


async def create(db, uid, target):
    if not await valid(db, target):
        raise ValueError("Проект недоступен")
    if target not in LISTS:
        target = str(UUID(target))
    user = await db.scalar(
        select(User)
        .where(User.id == uid)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if not user or not user.consent_given or not user.is_active or user.is_fake:
        raise ValueError("Для отправки ссылки завершите регистрацию")
    token = await db.scalar(
        select(ProjectLink.token).where(
            ProjectLink.sender == uid, ProjectLink.target == target
        )
    )
    if not token:
        token = "px_" + secrets.token_urlsafe(18)
        db.add(ProjectLink(sender=uid, target=target, token=token))
    await db.commit()
    return token


async def resolve(db, token):
    if not token.startswith("px_") or len(token) != 27:
        return None
    link = await db.scalar(
        select(ProjectLink)
        .join(User, User.id == ProjectLink.sender)
        .where(
            ProjectLink.token == token,
            User.is_active.is_(True),
            User.is_fake.is_not(True),
            User.consent_given.is_(True),
        )
    )
    if link and await valid(db, link.target):
        return link


async def visit(db, uid, token):
    link = await resolve(db, token)
    if not link:
        return None
    target = link.target
    if uid != link.sender:
        # Registration owns the reward transaction, never a click or preview.
        await db.execute(
            update(User)
            .where(
                User.id == uid,
                User.is_active.is_(True),
                User.is_fake.is_not(True),
                User.consent_given.is_(False),
                User.referral_rewarded.is_(False),
                User.referrer_id.is_(None),
                ~select(Profile.user_id)
                .where(Profile.user_id == uid, Profile.is_complete.is_(True))
                .exists(),
            )
            .values(referrer_id=link.sender)
            .execution_options(synchronize_session="fetch")
        )
        await db.commit()
    return target


def url(username, token, mini=False):
    return (
        f"https://t.me/{username.lstrip('@')}?{'startapp' if mini else 'start'}={token}"
    )
