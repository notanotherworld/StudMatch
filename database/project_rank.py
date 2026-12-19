"""Explainable project fit. Use project data only, never career or dating fields."""

import re
from sqlalchemy import select
from .models import Project, ProjectApplication, Profile, User
from .project_directory import ROLES, SKILLS


def norm(value):
    return " ".join((value or "").casefold().replace("ё", "е").split())


def aliases(directory):
    return {
        norm(word): norm(key)
        for key, words in directory.items()
        for word in (key, *words)
    }


ROLE = aliases(ROLES)
SKILL = aliases(SKILLS)
FORMAT = aliases(
    {
        "remote": ("удаленно", "удаленка", "онлайн"),
        "offline": ("очно", "офис", "в офисе"),
        "hybrid": ("гибрид", "гибридный"),
    }
)
TERMS = aliases(
    {
        "paid": ("оплата", "оплачиваемый проект", "зарплата"),
        "equity": ("доля", "за долю в стартапе (equity)"),
        "grant": ("грант", "грант / хакатон"),
        "pet": ("experience", "опыт", "за опыт / pet-проект"),
    }
)


def key(v, lookup):
    word = norm(v)
    return lookup.get(word, word)


def labels(values, lookup):
    if isinstance(values, str):
        values = re.split(r"[,;\n|]", values)
    return {key(v, lookup) for v in values or [] if isinstance(v, str) and v.strip()}


def preferences(row):
    d = row.project_preferences or {}
    primary = labels(row.project_role, ROLE)
    return dict(
        primary=primary,
        roles=primary | labels(d.get("roles"), ROLE),
        skills=labels(row.project_skills, SKILL),
        categories=labels(d.get("categories"), {}),
        hours=d.get("hours"),
        format=key(d.get("format"), FORMAT),
        conditions=labels(d.get("conditions"), TERMS),
        university=row.university_id,
    )


def score(me, p, joined):
    d = {k: getattr(p, k) for k in ("_taken", "skills", "category", "hours", "format")}
    needs = labels(p.required_roles, ROLE) - labels(d.get("_taken"), ROLE)
    matches = needs & me["roles"]
    points = possible = 0
    reasons = []
    warnings = []

    def add(weight, earned, text):
        nonlocal points, possible
        possible += weight
        points += earned
        if earned and text:
            reasons.append(text)

    if needs and me["roles"]:
        best = matches & me["primary"] or matches
        title = next((v for v in p.required_roles if key(v, ROLE) in best), "")
        add(
            25,
            25 if matches & me["primary"] else 20 if matches else 0,
            "Нужна роль: " + title,
        )
        if matches and joined:
            adds_role = bool(matches - joined)
            add(
                10,
                10 if adds_role else 5,
                "Дополните состав команды"
                if adds_role
                else "Команда расширяет вашу роль",
            )
    skills = labels(d.get("skills"), SKILL)
    if skills and me["skills"]:
        overlap = skills & me["skills"]
        names = list(dict.fromkeys(v for v in d["skills"] if key(v, SKILL) in overlap))
        add(
            20,
            round(20 * len(overlap) / len(skills)),
            "Навыки: " + ", ".join(names[:3]),
        )
    if d.get("category") and me["categories"]:
        add(
            15,
            15 if norm(d["category"]) in me["categories"] else 0,
            "Интерес: " + d["category"],
        )
    if me["hours"] and d.get("hours"):
        fits = me["hours"] >= d["hours"]
        add(10, 10 if fits else 0, f"Подходит график: {d['hours']} ч/нед.")
        if not fits:
            warnings.append(f"Нужно {d['hours']} ч/нед., у вас {me['hours']}")
    if me["format"] and d.get("format"):
        add(
            5,
            5 if key(d["format"], FORMAT) == me["format"] else 0,
            "Подходит формат работы",
        )
    if me["conditions"] and p.conditions:
        add(
            5,
            5 if key(p.conditions, TERMS) in me["conditions"] else 0,
            "Подходят условия участия",
        )
    if not possible:
        return None
    if me["university"] and p.university_id:
        add(5, 5 if me["university"] == p.university_id else 0, "Ваш вуз")
    add(5, 0 if p.tier else 5, None)
    # Missing criteria contribute a neutral half-weight; one field cannot give 100%.
    return dict(
        score=round(points + (100 - possible) / 2), reasons=reasons, warnings=warnings
    )


async def rank(db, stmt, priority, viewer, personal, before, offset, limit):
    row = (
        await db.execute(
            select(
                Profile.project_role,
                Profile.project_skills,
                Profile.project_preferences,
                User.university_id,
            )
            .join(User, Profile.user_id == User.id)
            .where(Profile.user_id == viewer)
        )
    ).first()
    me = preferences(row) if row else None
    if not me or not any(v for k, v in me.items() if k != "university"):
        return None
    # Rank compact rows before loading full objects, photos and founder profiles.
    query = stmt.with_only_columns(
        Project.id,
        Project.user_id,
        Project.required_roles,
        Project.conditions,
        *(
            Project.details[k].label(k)
            for k in ("_taken", "skills", "category", "hours", "format")
        ),
        User.university_id,
        priority.label("tier"),
    ).order_by(priority, Project.created_at.desc(), Project.id.desc())
    if not personal:
        query = query.offset(offset).limit(limit)
    rows = (await db.execute(query)).all()
    teams = {}
    for i in range(0, len(rows) if me["roles"] else 0, 500):
        ids = [p.id for p in rows[i : i + 500]]
        for pid, role in await db.execute(
            select(ProjectApplication.project_id, ProjectApplication.role)
            .where(
                ProjectApplication.project_id.in_(ids),
                ProjectApplication.status == "joined",
            )
            .distinct()
        ):
            teams.setdefault(pid, set()).add(key(role, ROLE))
    fits = {
        p.id: score(me, p, teams.get(p.id, set())) if p.user_id != viewer else None
        for p in rows
    }
    if personal:
        rows.sort(key=lambda p: fits[p.id]["score"] if fits[p.id] else 49, reverse=True)
        if before:
            offset += next((i + 1 for i, p in enumerate(rows) if p.id == before[1]), 0)
        rows = rows[offset : offset + limit]
    if not rows:
        return []
    data = {
        p.id: p
        for p, _ in await db.execute(stmt.where(Project.id.in_([r.id for r in rows])))
    }
    result = []
    for row in rows:
        if row.id in data:
            p = data[row.id]
            p.feed_priority = row.tier
            p.compatibility = fits[row.id]
            result.append(p)
    return result
