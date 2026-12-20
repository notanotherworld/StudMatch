"""Rules for student edits. Signup still owns consent and initial visibility."""
from sqlalchemy import select

from database.models import Profile, User


def valid_age(age):
    return type(age) is int and 18 <= age <= 60


def nonempty(value):
    return bool((value or "").strip(" ,\t\r\n"))


def refresh_readiness(p, fields):
    fields = set(fields)
    if fields & {"name", "age", "major", "year", "photos", "avatar_file_id", "is_complete"}:
        p.is_complete = bool(nonempty(p.name) and p.name.strip() != "Студент" and valid_age(p.age)
                             and 1 <= (p.year or 0) <= 6 and nonempty(p.major)
                             and (p.photos or p.avatar_file_id))
    if any(key.startswith("career_") for key in fields):
        p.career_is_complete = all(nonempty(value) for value in (
            p.career_goal, p.career_custom_skills, p.career_work_format))
    if any(key.startswith("project_") for key in fields):
        p.project_is_complete = nonempty(p.project_role) and (
            nonempty(p.project_skills) or nonempty(p.project_bio))


async def locked_profile(db, user_id):
    # Lock the parent first, including when there is no profile yet.
    await db.scalar(select(User.id).where(User.id == user_id).with_for_update())
    p = await db.scalar(select(Profile).where(Profile.user_id == user_id)
                        .with_for_update().execution_options(populate_existing=True))
    if p is None:
        p = Profile(user_id=user_id)
        db.add(p)
    return p


def matches_original(p, expected, university_id=None):
    for key, old in expected.items():
        current = university_id if key == "university_id" else getattr(p, key)
        if key == "project_preferences":
            current = current or {}
        elif key == "interest_ids":
            current = current or []
            old = old or []
        if current != old and not (current in (None, "") and old in (None, "")):
            return False
    return True


class ProfileConflict(Exception):
    pass


def snapshot(profile, fields):
    return {key: getattr(profile, key, None) for key in fields.split()}
