import pytest
from sqlalchemy import select
from scripts.test_skip_cooldown import deck  # noqa: F401
from scripts.test_application_domain import project
from scripts.test_team_api import client_for
from database.models import Profile, User, ProjectApplication, Match, Report

pytestmark = pytest.mark.asyncio


async def test_scout(deck, monkeypatch):
    from unittest.mock import AsyncMock
    from web.routers import webapp

    monkeypatch.setattr(webapp, "_notify_project_founder", AsyncMock())
    db, _ = deck
    p = await project(db)
    profile = await db.scalar(select(Profile).where(Profile.user_id == 1))
    profile.project_role = "Backend"
    profile.project_skills = "Python"
    profile.project_preferences = {"portfolio": ["https://private.test"]}
    await db.commit()
    url = f"projects/{p.id}/scout"
    async with (
        client_for(db, await db.get(User, 1), monkeypatch) as student,
        client_for(db, await db.get(User, 2), monkeypatch) as owner,
    ):
        assert (await student.get(url)).status_code == 403
        assert not (await owner.get(url)).json()["people"]
        assert (
            await student.post("scouting", json={"enabled": True})
        ).status_code == 200
        res = await owner.get(url)
        (person,) = res.json()["people"]
        assert (
            person["role"] == "Backend"
            and "private.test" not in res.text
            and "user_id" not in res.text
        )
        payload = {"key": person["key"], "role": "Backend", "action": "invite"}
        assert (await owner.post(url, json=payload)).status_code == 200
        assert (await owner.post(url, json=payload)).status_code == 409
        assert not await db.scalar(select(ProjectApplication)) and not await db.scalar(
            select(Match)
        )
        (item,) = (await student.get("scouting")).json()["inbox"]
        link = "scouting/" + item["id"] + "/join"
        assert (await owner.post(link)).status_code == 403
        assert (await student.post(link)).status_code == 200
        assert (await db.scalar(select(ProjectApplication))).status == "joined"
        assert (await student.post(link)).status_code == 409


async def test_privacy(deck):
    from database import scouting as s

    db, _ = deck
    p = await project(db)
    me = await db.scalar(select(Profile).where(Profile.user_id == 1))
    me.project_role = "Backend"
    await db.commit()
    await s.toggle(db, 1, True)
    (row,) = (await s.search(db, 2, p.id))["people"]
    await s.toggle(db, 1, False)
    with pytest.raises(ValueError):
        await s.send(db, 2, p.id, row["key"], "Backend", "invite")
    await s.toggle(db, 1, True)
    (row,) = (await s.search(db, 2, p.id))["people"]
    await s.send(db, 2, p.id, row["key"], "Backend", "invite")
    (item,) = (await s.inbox(db, 1))["inbox"]
    await s.answer(db, 1, item["id"], "report")
    assert await db.scalar(select(Report))
    assert not (await s.search(db, 2, p.id))["people"]


async def test_clients(deck):
    from scripts.test_deck_ui import deck as browser
    from bot.handlers import applications as bot
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    db, _ = deck
    p = await project(db)
    posts = []

    async def api(path, query, request):
        if request.method == "POST" and path in ("scouting", "projects/7/scout"):
            posts.append(request.post_data_json)
            return {"status": "ok"}
        if path == "projects/my":
            return dict(
                status="ok",
                projects=[
                    dict(
                        id="7",
                        title="Demo",
                        pitch="x",
                        stage="idea",
                        required_roles=["QA"],
                    )
                ],
            )
        if path == "scouting":
            return dict(status="ok", enabled=bool(posts), inbox=[])
        if path == "projects/7/scout":
            return dict(
                status="ok",
                roles=["QA"],
                people=[dict(role="QA", key="test", score=80, reasons=["Опыт"])]
                if len(posts) == 1
                else [],
            )

    async with browser(api) as page:
        await page.click("#projectsDeckBtn")
        await page.click("#btnProjectsSubnavMy")
        await page.click("#scoutSettings")
        await page.get_by_text("Включить поиск", exact=True).click()
        await page.get_by_text("Отключить поиск", exact=True).wait_for()
        await page.click("#founderCandidatesCloseBtn")
        await page.click("[data-action=scout]")
        await (
            page.locator("#founderCandidatesList")
            .get_by_text("Пригласить", exact=True)
            .click()
        )
        await page.get_by_text("Нет подходящих участников").wait_for()
        assert posts == [
            {"enabled": True},
            dict(key="test", role="QA", action="invite"),
        ]
    msg = SimpleNamespace(answer=AsyncMock())
    await bot.scout_home(msg, db, SimpleNamespace(id=1))
    assert "Включить поиск" in str(msg.answer.await_args.kwargs["reply_markup"])
    cb = SimpleNamespace(message=msg, answer=AsyncMock(), data="sc:find:" + p.id.hex)
    await bot.scout_click(cb, db, SimpleNamespace(id=2))
    assert "Backend" in str(msg.answer.await_args.kwargs["reply_markup"])


async def test_limits_and_expiry(deck, monkeypatch):
    from database import scouting as s
    from datetime import timedelta

    db, _ = deck
    p = await project(db)
    me = await db.scalar(select(Profile).where(Profile.user_id == 1))
    me.project_role = "Backend"
    await db.commit()
    await s.toggle(db, 1, True)
    (row,) = (await s.search(db, 2, p.id))["people"]
    monkeypatch.setattr(s, "LIMIT", 0)
    with pytest.raises(ValueError, match="Лимит"):
        await s.send(db, 2, p.id, row["key"], "Backend", "invite")
    monkeypatch.setattr(s, "LIMIT", 10)
    await s.send(db, 2, p.id, row["key"], "Backend", "invite")
    (item,) = (await s.inbox(db, 1))["inbox"]
    stamp = s.now()
    monkeypatch.setattr(s, "now", lambda: stamp + timedelta(days=8))
    assert not (await s.inbox(db, 1))["inbox"]
    with pytest.raises(ValueError):
        await s.answer(db, 1, item["id"], "join")


async def test_join_history(deck):
    from database import scouting as s, teams

    db, _ = deck
    p = await project(db)
    me = await db.scalar(select(Profile).where(Profile.user_id == 1))
    me.project_role = "Backend"
    await db.commit()
    await teams.change(db, 2, p.id, "chat", chat="https://t.me/team_test")
    await s.toggle(db, 1, True)
    (row,) = (await s.search(db, 2, p.id))["people"]
    await s.send(db, 2, p.id, row["key"], "Backend", "invite")
    (item,) = (await s.inbox(db, 1))["inbox"]
    await s.answer(db, 1, item["id"], "join")
    assert (await teams.get_team(db, 1, p.id))["history"][-1]["action"] == "joined"
