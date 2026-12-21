"""Campus Growth: aggregate statistics for the caller's own university only."""

from datetime import UTC, datetime, timedelta
from sqlalchemy import select, func, or_
from database.models import Profile, User, University, UserPrivacy, Project
from database.project_availability import STOPPED_RECRUITMENT, moscow_today

LEVELS = (
    (0, "Новый кампус"),
    (10, "Сообщество растёт"),
    (25, "Активный кампус"),
    (50, "Популярный кампус"),
    (100, "Крупное сообщество"),
    (250, "Продвинутый кампус"),
    (500, "Легендарный кампус"),
)


def stage(count):
    n = sum(count >= minimum for minimum, _ in LEVELS)
    return {
        "level": n,
        "title": LEVELS[n - 1][1],
        "next": LEVELS[n][0] if n < len(LEVELS) else None,
    }


async def overview(db, uid):
    school = await db.scalar(
        select(University)
        .join(User, User.university_id == University.id)
        .where(
            User.id == uid,
            User.consent_given,
            User.is_active,
            ~User.deactivated,
            University.is_active,
        )
    )
    if not school:
        return None
    now = datetime.now(UTC)
    start = now - timedelta(days=7)
    members = (
        User.university_id == school.id,
        User.consent_given,
        User.is_active,
        ~User.is_fake,
        ~User.deactivated,
        Profile.is_complete,
    )
    total, active, new = (
        await db.execute(
            select(
                func.count(User.id),
                func.count(User.id).filter(
                    User.last_active_at.between(start, now),
                    func.coalesce(UserPrivacy.online_visibility, "all") == "all",
                ),
                func.count(User.id).filter(User.created_at.between(start, now)),
            )
            .select_from(User)
            .join(Profile, Profile.user_id == User.id)
            .outerjoin(UserPrivacy, UserPrivacy.user_id == User.id)
            .where(*members)
        )
    ).one()
    result = {
        "name": school.short_name,
        "city": school.city,
        **stage(active),
        "active": None,
        "total": None,
        "new": None,
        "projects": None,
    }
    if total < 10:
        return result
    details = Project.details
    deadline = details["deadline"].as_string()
    projects = await db.scalar(
        select(func.count(Project.id))
        .join(User, User.id == Project.user_id)
        .join(Profile, Profile.user_id == User.id)
        .where(
            *members,
            Project.is_active,
            func.coalesce(details["_state"].as_string(), "open") == "open",
            func.coalesce(details["recruitment"].as_string(), "").not_in(
                STOPPED_RECRUITMENT
            ),
            or_(deadline.is_(None), deadline == "", deadline >= moscow_today()),
        )
    )
    result.update(total=total, active=active, new=new, projects=projects)
    return result
