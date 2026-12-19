from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock
import pytest
from scripts.test_skip_cooldown import deck  # noqa: F401
from database import crud
from database.models import User, Project
from web.routers import webapp as api


@pytest.mark.asyncio
async def test_personal_pages(deck, monkeypatch):
    db, _ = deck
    monkeypatch.setattr(api, "check_webapp_rate_limit", AsyncMock())
    u = await db.get(User, 1)
    await db.refresh(u, ["profile"])
    profile = u.profile
    profile.project_role = "Бэкенд"
    profile.project_skills = "Питон, JS"
    profile.project_preferences = {
        "categories": ["Наука"],
        "hours": 8,
        "format": "Удалённо",
        "conditions": ["оплата"],
    }
    target = Project(
        user_id=2,
        title="Science",
        pitch="x",
        description="d",
        required_roles=["Backend"],
        conditions="paid",
        details={
            "category": "Наука",
            "hours": 6,
            "format": "remote",
            "skills": ["Python", "JavaScript"],
        },
        created_at=datetime.now(timezone.utc) - timedelta(days=1),
    )
    db.add(target)
    for i in range(35):
        db.add(
            Project(
                user_id=2,
                title=str(i),
                pitch="x",
                description="d",
                required_roles=["QA"],
                details={"hours": 30},
            )
        )
    await db.commit()
    assert (await crud.get_projects_feed(db, 1, limit=1))[0].id == target.id
    page = await api.webapp_projects_feed(student=u, db=db)
    best = page["projects"][0]
    assert best["title"] == "Science" and best["compatibility"]["score"] >= 80
    assert "Python" in str(best["compatibility"]["reasons"])
    rest = await api.webapp_projects_feed(student=u, db=db, cursor=page["next_cursor"])
    assert len({p["id"] for p in page["projects"] + rest["projects"]}) == 36
    assert (await api.webapp_projects_feed(student=u, db=db, catalog=True))["projects"][
        0
    ]["title"] != "Science"
    profile.project_role = "QA"
    profile.project_preferences = {}
    profile.project_skills = ""
    await db.commit()
    assert (await crud.get_projects_feed(db, 1, limit=1))[0].id != target.id


@pytest.mark.asyncio
async def test_team_and_hours(deck):
    from database.models import ProjectApplication
    from bot.handlers.browse import _build_project_caption

    db, _ = deck
    u = await db.get(User, 1)
    await db.refresh(u, ["profile"])
    u.profile.project_preferences = {"roles": ["QA"], "hours": 10}
    db.add(User(id=3))
    for name, role, hours in [
        ("fit", "Backend", 8),
        ("same", "QA", 8),
        ("busy", "Backend", 20),
    ]:
        p = Project(
            user_id=2,
            title=name,
            pitch="x",
            description="d",
            required_roles=["QA"],
            details={"hours": hours},
        )
        db.add(p)
        await db.flush()
        db.add(
            ProjectApplication(
                project_id=p.id,
                candidate_id=3,
                role=role,
                status="joined",
                message="SECRET",
                created_at=datetime.now(timezone.utc),
                updated_at=datetime.now(timezone.utc),
            )
        )
    await db.commit()
    rows = await crud.get_projects_feed(db, 1)
    assert [p.title for p in rows] == ["fit", "same", "busy"]
    assert "Дополните состав команды" in _build_project_caption(rows[0])
    assert rows[-1].compatibility["warnings"]
    assert "SECRET" not in str([p.compatibility for p in rows])
    u.profile.project_preferences = {}
    u.profile.career_custom_skills = "QA"
    await db.commit()
    assert all(p.compatibility is None for p in await crud.get_projects_feed(db, 1))


@pytest.mark.asyncio
async def test_card():
    from scripts.test_deck_ui import deck as browser

    async def stub(path, query, request):
        if path == "feed":
            return {"profiles": []}
        if path == "projects/feed":
            return {
                "projects": [
                    dict(
                        id="x",
                        title="Demo",
                        pitch="Test",
                        stage="idea",
                        required_roles=["QA"],
                        founder={"name": "Test"},
                        compatibility=dict(
                            score=81,
                            reasons=["QA <b>тест</b>"],
                            warnings=["Нужно 20 ч/нед."],
                        ),
                    )
                ]
            }

    async with browser(stub) as page:
        await page.locator("#projectsDeckBtn").click()
        badge = page.locator(".project-card-swipe .project-fit").last
        await badge.wait_for()
        assert "81/100" in await badge.inner_text()
        assert "Нужно 20" in await badge.inner_text()
        assert not await badge.locator("b").count()
