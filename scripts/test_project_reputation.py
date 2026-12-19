import pytest
from scripts.test_skip_cooldown import deck
from scripts.test_team_domain import invited
from scripts.test_application_domain import project
from scripts.test_team_api import client_for
from database import applications, teams
from database.models import User

pytestmark = pytest.mark.asyncio


async def joined(db):
    p = await project(db)
    aid = await invited(db, p)
    await applications.transition(db, 1, aid, "joined")
    return p


async def test_reviews(deck):
    from database import project_reputation as rep

    db, _ = deck
    p = await joined(db)
    assert (await rep.mine(db, 1))["completed"] == 0
    with pytest.raises(ValueError):
        await rep.review(db, 1, p.id, 2, 5, "")
    await teams.change(db, 2, p.id, "complete")
    for actor, target in [(1, 1), (3, 1), (1, 3)]:
        with pytest.raises(ValueError):
            await rep.review(db, actor, p.id, target, 5, "")
    rid = await rep.review(db, 1, p.id, 2, 5, "private feedback")
    with pytest.raises(ValueError):
        await rep.review(db, 1, p.id, 2, 1, "")
    assert (await rep.mine(db, 2))["rating"] is None
    await rep.moderate(db, rid, "approve")
    with pytest.raises(ValueError):
        await rep.moderate(db, rid, "reject")
    mine = await rep.mine(db, 2)
    assert (
        mine["rating"] == 5
        and mine["led"] == 1
        and mine["badges"]
        and "private feedback" in str(mine)
    )
    assert not await rep.public(db, [2])
    await rep.visibility(db, 2, True)
    public = await rep.public(db, [2])
    assert public[2]["rating"] == 5 and "private feedback" not in str(public)
    await rep.visibility(db, 2, False)
    assert not await rep.public(db, [2])


async def test_lost_access(deck):
    from database import project_reputation as rep

    db, _ = deck
    p = await joined(db)
    await teams.change(db, 2, p.id, "complete")
    await rep.review(db, 1, p.id, 2, 4, "ok")
    await teams.change(db, 1, p.id, "leave")
    with pytest.raises(ValueError):
        await rep.review(db, 2, p.id, 1, 4, "")
    assert (await rep.mine(db, 2))["completed"] == 0


async def test_routes(deck, monkeypatch):
    from web.routers.admin import reports
    from fastapi import FastAPI
    from types import SimpleNamespace
    from httpx import AsyncClient, ASGITransport

    db, _ = deck
    p = await joined(db)
    await teams.change(db, 2, p.id, "complete")
    url = "project-reputation"
    async with (
        client_for(db, await db.get(User, 1), monkeypatch) as api,
        client_for(db, await db.get(User, 2), monkeypatch) as other,
    ):
        assert (await api.get(url)).json()["reputation"]["completed"] == 1
        endpoint = f"projects/{p.id}/reviews"
        data = {"target": 2, "score": 5, "note": "<script>test</script>"}
        assert (await api.post(endpoint, json=dict(data, score=0))).status_code == 422
        result = (await api.post(endpoint, json=data)).json()
        rid = result["id"]
        assert (await api.post(endpoint, json=data)).status_code == 409
        await db.get(User, 1)
        await db.get(User, 2)  # refresh shared fixture after rollback
        assert (await api.get("teams")).json()["teams"][0]["members"][0][
            "review_status"
        ] == "pending"
        app = FastAPI()
        app.include_router(reports.router, prefix="/admin")
        app.dependency_overrides[reports.get_db] = lambda: db
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="https://test"
        ) as client:
            path = "/admin/projects/reviews"
            action = path + "/" + rid
            assert (await client.get(path)).status_code == 302
            app.dependency_overrides[reports.get_current_admin] = lambda: (
                SimpleNamespace(id=1, login="tester")
            )
            client.cookies.set("admin_token", "session")
            assert "&lt;script&gt;test" in (await client.get(path)).text
            assert (
                await client.post(action, data={"action": "approve"})
            ).status_code == 403
            form = dict(
                action="approve", csrf_token=reports.generate_csrf_token("session")
            )
            assert (await client.post(action, data=form)).status_code == 303
            assert (await other.get(url)).json()["reputation"]["rating"] == 5
            assert "Основатель" not in str(
                (await api.get("teams"))
                .json()["teams"][0]["members"][0]
                .get("reputation")
            )
            assert (await other.post(url, json={"visible": True})).status_code == 200
            row = (await api.get("teams")).json()["teams"][0]["members"][0]
            assert row["reputation"]["rating"] == 5 and "script" not in str(row)
            assert (
                await client.post(action, data=dict(form, action="hide"))
            ).status_code == 303
            assert (await other.get(url)).json()["reputation"]["rating"] is None


async def test_bot(deck):
    from bot.handlers import applications as bot
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from aiogram.fsm.context import FSMContext
    from aiogram.fsm.storage.memory import MemoryStorage
    from aiogram.fsm.storage.base import StorageKey

    db, _ = deck
    p = await joined(db)
    await teams.change(db, 2, p.id, "complete")
    u = await db.get(User, 1)
    state = FSMContext(
        storage=MemoryStorage(), key=StorageKey(bot_id=10, chat_id=1, user_id=1)
    )
    msg = SimpleNamespace(answer=AsyncMock(), text="Спасибо")
    await bot.team_panel(msg, await teams.get_team(db, 1, p.id), 1)
    keys = [
        x.callback_data
        for row in msg.answer.await_args.kwargs["reply_markup"].inline_keyboard
        for x in row
    ]
    assert f"pr:{p.id.hex}:2" in keys
    cb = SimpleNamespace(message=msg, answer=AsyncMock(), data=f"pr:{p.id.hex}:2")
    await bot.peer_action(cb, db, u, state)
    cb.data = (
        msg.answer.await_args.kwargs["reply_markup"]
        .inline_keyboard[0][-1]
        .callback_data
    )
    await bot.peer_action(cb, db, u, state)
    await bot.peer_text(msg, db, u, state)
    assert "проверку" in msg.answer.await_args.args[0]
    assert (await teams.get_team(db, 1, p.id))["members"][0][
        "review_status"
    ] == "pending"


async def test_ui():
    from scripts.test_deck_ui import deck as browser

    calls = []
    opts = dict(visible=False, text="Завершено: 1", pending=0, feedback=[])

    async def api(path, query, request):
        if path == "project-reputation":
            if request.method == "POST":
                opts.update(request.post_data_json)
            return dict(status="ok", reputation=opts)
        if path == "teams":
            return dict(
                status="ok",
                teams=[
                    dict(
                        project_id="7",
                        owner_id=2,
                        title="Команда",
                        lifecycle="completed",
                        openings={},
                        history=[],
                        members=[dict(id=2, name="Анна", role="Основатель")],
                    )
                ],
            )
        if path == "projects/7/reviews":
            calls.append(request.post_data_json)
            return dict(status="ok" if len(calls) > 1 else "error")

    async with browser(api) as page:
        await page.click("#pillProjects")
        await page.click("#btnProjectsSubnavMy")
        await page.click("#pxReputation")
        await page.click("#repToggle")
        await page.get_by_text("Скрыть репутацию", exact=True).wait_for()
        assert opts["visible"]
        await page.click("#repTeams")
        await page.click('[data-peer="2"]')
        await page.fill("#peerText", "Спасибо")
        await page.select_option("#peerScore", "5")
        await page.click("#peerSend")
        await page.click("#peerSend")
        await page.get_by_text("На проверке", exact=True).wait_for()
        assert calls == [dict(score=5, note="Спасибо", target=2)] * 2


async def test_badges_and_weight(deck):
    from database import project_reputation as rep
    from database.models import Project, ProjectApplication as App
    from datetime import datetime, timezone

    db, _ = deck
    p = await joined(db)
    await teams.change(db, 2, p.id, "complete")
    stamp = datetime.now(timezone.utc)
    for uid in (4, 5):
        db.add(User(id=uid))
    await db.commit()
    for n, uid in enumerate([1, 1, 3, 4]):
        q = Project(
            user_id=2,
            title="Finished",
            pitch="x",
            description="x",
            details={"_state": "completed"},
        )
        db.add(q)
        await db.flush()
        db.add(
            App(
                project_id=q.id,
                candidate_id=uid,
                role="QA",
                status="joined",
                created_at=stamp,
                updated_at=stamp,
            )
        )
        await db.commit()
        await rep.moderate(
            db, await rep.review(db, uid, q.id, 2, 3 if n == 0 else 5), "approve"
        )
    info = await rep.mine(db, 2)
    assert info["peers"] == 3 and info["rating"] == 4.7 and info["completed"] == 5
    assert "Выбор команды" in info["badges"] and "Опытный участник" in info["badges"]
    (await db.get(User, 4)).is_fake = True
    await db.commit()
    info = await rep.mine(db, 2)
    assert info["peers"] == 2 and "Выбор команды" not in info["badges"]


async def test_public_founder(deck, monkeypatch):
    from database import project_reputation as rep
    from database.models import Project
    from bot.handlers.applications import show_collection
    from unittest.mock import AsyncMock

    db, _ = deck
    p = await joined(db)
    await teams.change(db, 2, p.id, "complete")
    await rep.visibility(db, 2, True)
    q = Project(
        user_id=2, title="Next", pitch="x", description="x", required_roles=["QA"]
    )
    db.add(q)
    await db.commit()
    async with client_for(db, await db.get(User, 1), monkeypatch) as api:
        founder = (await api.get("projects/feed")).json()["projects"][0]["founder"]
        assert founder["reputation"]["led"] == 1
    msg = AsyncMock()
    await show_collection(msg, db, 1, str(q.id))
    assert "Завершено: 1" in msg.answer.await_args.args[0]
