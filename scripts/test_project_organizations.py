import pytest
from scripts.test_skip_cooldown import deck
from scripts.test_application_domain import project
from scripts.test_team_api import client_for
from database.models import User, University, Employer, Project
from database import crud

pytestmark = pytest.mark.asyncio


async def setup(db):
    p = await project(db)
    for uid in (1, 2, 3):
        (await db.get(User, uid)).consent_given = True
    db.add_all(
        [
            University(id=41, name="Университет", short_name="ВУЗ", city="Москва"),
            Employer(
                id=41,
                company_name="Компания",
                contact_name="private",
                login="example",
                password_hash="unused",
            ),
        ]
    )
    await db.commit()
    return p


@pytest.mark.parametrize("kind", ["company", "university"])
async def test_rights(deck, kind):
    from database import project_organizations as org

    db, _ = deck
    p = await setup(db)
    rep = await org.grant(db, kind, 41, 2, "publisher")
    analyst = await org.grant(db, kind, 41, 1, "analyst")
    with pytest.raises(ValueError):
        await org.grant(db, kind, 41, 2, "publisher")
    with pytest.raises(ValueError):
        await org.submit(db, 3, p.id, rep)
    with pytest.raises(ValueError):
        await org.submit(db, 1, p.id, analyst)
    req = await org.submit(db, 2, p.id, rep)
    assert not await org.labels(db, [p.id])
    await org.decide(db, req, "approve")
    assert (await org.labels(db, [p.id]))[p.id]["kind"] == kind
    assert (await org.stats(db, 1, analyst, 7))["projects"] == 1
    with pytest.raises(ValueError):
        await org.stats(db, 3, analyst, 7)
    await org.revoke(db, rep)
    assert not await org.labels(db, [p.id])
    with pytest.raises(ValueError):
        await org.submit(db, 2, p.id, rep)
    assert (await org.stats(db, 1, analyst, 7))["projects"] == 0


async def test_edit(deck):
    from database import project_organizations as org

    db, _ = deck
    p = await setup(db)
    rep = await org.grant(db, "company", 41, 2, "publisher")
    req = await org.submit(db, 2, p.id, rep)
    await crud.update_project(db, p.id, 2, title="New")
    with pytest.raises(ValueError):
        await org.decide(db, req, "approve")
    req = await org.submit(db, 2, p.id, rep)
    await org.decide(db, req, "approve")
    await crud.update_project(db, p.id, 2, title="Changed")
    assert not await org.labels(db, [p.id])


async def test_flow(deck, monkeypatch):
    from web.routers.admin import reports
    from types import SimpleNamespace
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from database import project_organizations as org
    from sqlalchemy import select

    db, _ = deck
    p = await setup(db)
    app = FastAPI()
    app.include_router(reports.router, prefix="/admin")
    app.dependency_overrides[reports.get_db] = lambda: db
    url = "/admin/projects/organizations"
    root = "project-organizations"
    async with (
        AsyncClient(
            transport=ASGITransport(app=app), base_url="https://test"
        ) as client,
        client_for(db, await db.get(User, 2), monkeypatch) as owner,
        client_for(db, await db.get(User, 1), monkeypatch) as visitor,
    ):
        assert (await client.get(url)).status_code == 302
        app.dependency_overrides[reports.get_current_admin] = lambda: SimpleNamespace(
            id=1, login="tester"
        )
        client.cookies.set("admin_token", "session")
        form = dict(kind="company", org_id=41, user_id=2, role="publisher")
        assert (await client.post(url + "/grant", data=form)).status_code == 403
        csrf = dict(csrf_token=reports.generate_csrf_token("session"))
        assert (
            await client.post(url + "/grant", data=dict(form, **csrf))
        ).status_code == 303
        data = (await owner.get(root)).json()
        rep = data["roles"][0]["id"]
        assert not (await visitor.get(root)).json()["roles"]
        assert (
            await owner.post(
                root + "/submit", json=dict(project_id=str(p.id), representative=rep)
            )
        ).status_code == 200
        req = (await owner.get(root)).json()["projects"][0]["request"]
        assert not (
            await visitor.get("projects/feed?catalog=true&collection=company")
        ).json()["projects"]
        page = (await client.get(url)).text
        assert "Компания" in page and "Test" in page
        assert (
            await client.post(
                url + "/decision/" + req, data=dict(csrf, action="approve")
            )
        ).status_code == 303
        card = (
            await visitor.get("projects/feed?catalog=true&collection=company")
        ).json()["projects"][0]
        assert card["organization"]["name"] == "Компания" and "private" not in str(
            card["organization"]
        )
        assert not (
            await visitor.get("projects/feed?catalog=true&collection=university")
        ).json()["projects"]
        assert (await visitor.get(root + "/" + rep + "/stats")).status_code == 403
        assert (await owner.get(root + "/" + rep + "/stats?days=14")).json()["stats"][
            "projects"
        ] == 1
        assert (await client.post(url + "/revoke/" + rep, data=csrf)).status_code == 303
        assert not await org.labels(db, [p.id])


async def test_totals(deck):
    from database import project_organizations as org, applications
    from database.models import ProjectExposure, ProjectApplicationHistory
    from uuid import uuid4, UUID
    from datetime import datetime, timezone, timedelta

    db, _ = deck
    p = await setup(db)
    rep = await org.grant(db, "university", 41, 2, "publisher")
    req = await org.submit(db, 2, p.id, rep)
    await org.decide(db, req, "approve")
    now = datetime.now(timezone.utc)
    for stamp in [now, now, now - timedelta(days=1)]:
        db.add(
            ProjectExposure(
                id=uuid4(),
                project_id=p.id,
                viewer=1,
                source="deck",
                sent_at=stamp,
                viewed=now,
            )
        )
    await db.commit()
    aid = UUID((await applications.submit(db, 1, p.id, message="secret"))["id"])
    await applications.transition(db, 2, aid, "invited")
    await applications.transition(db, 1, aid, "joined")
    stats = await org.stats(db, 2, rep, 30)
    assert [
        stats[k] for k in ("views", "unique", "applications", "invited", "joined")
    ] == [2, 1, 1, 1, 1] and "secret" not in str(stats)
    uni = await db.get(University, 41)
    uni.is_active = False
    await db.commit()
    assert not await org.labels(db, [p.id])
    with pytest.raises(ValueError):
        await org.stats(db, 2, rep, 30)


async def test_bot(deck):
    from bot.handlers import applications as bot
    from database import project_organizations as org
    from unittest.mock import AsyncMock
    from types import SimpleNamespace

    db, _ = deck
    p = await setup(db)
    rep = await org.grant(db, "company", 41, 2, "publisher")
    u = await db.get(User, 2)
    msg = AsyncMock()
    await bot.organization_menu(msg, db, u)

    def action(prefix):
        buttons = [
            v.callback_data
            for call in reversed(msg.answer.await_args_list)
            if call.kwargs.get("reply_markup")
            for row in call.kwargs["reply_markup"].inline_keyboard
            for v in row
        ]
        assert all(len(v.encode()) <= 64 for v in buttons)
        return next(v for v in buttons if v.startswith(prefix))

    cb = SimpleNamespace(data=action("org:pick:"), message=msg, answer=AsyncMock())
    await bot.organization_action(cb, db, u)
    cb.data = action("org:send:")
    await bot.organization_action(cb, db, u)
    data = await org.dashboard(db, 2)
    assert data["projects"][0]["status"] == "pending"
    from uuid import UUID

    await org.decide(db, UUID(data["projects"][0]["request"]), "approve")
    await bot.show_collection(msg, db, 1, str(p.id))
    assert "Компания · Компания" in msg.answer.await_args.args[0]
    await bot.organization_menu(msg, db, u)
    cb.data = action("org:stats:")
    await bot.organization_action(cb, db, u)
    assert "Просмотры" in msg.answer.await_args.args[0]


async def test_ui():
    from scripts.test_deck_ui import deck as browser

    calls = []
    project = dict(title="Маяк", id="7", status=None, request=None)

    async def api(path, query, request):
        if path == "project-organizations/R/stats":
            return dict(
                status="ok",
                stats=dict(
                    name="Вуз",
                    days=7,
                    projects=1,
                    completed=0,
                    views=5,
                    unique=3,
                    applications=2,
                    invited=1,
                    joined=1,
                ),
            )
        if path == "projects/feed":
            return dict(
                status="ok",
                projects=[
                    dict(
                        id="7",
                        title="Маяк",
                        stage="idea",
                        pitch="Тест",
                        founder={"name": "Тест"},
                        organization={"label": "Вуз · Университет"},
                    )
                ]
                if query.get("collection") == ["university"]
                else [],
            )
        if path.startswith("project-organizations"):
            if request.method == "POST":
                calls.append(request.post_data_json)
                if len(calls) == 1:
                    return dict(status="error")
                project.update(status="pending", request="link", name="Университет")
            return dict(
                status="ok",
                roles=[
                    dict(
                        name="Университет", kind="university", id="R", role="publisher"
                    )
                ],
                projects=[project],
            )

    async with browser(api) as page:
        await page.click("#pillProjects")
        await page.click("#btnProjectsSubnavFeed")
        await page.select_option("#pxCollection", "university")
        await page.get_by_text("Вуз · Университет", exact=True).wait_for()
        await page.click("#btnProjectsSubnavMy")
        await page.click("#pxOrganizations")
        await page.click('[data-org-days="7"]')
        await page.get_by_text("Просмотры: 5", exact=False).wait_for()
        await page.click("[data-org-submit]")
        await page.click("[data-org-submit]")
        await page.get_by_text("На проверке · Университет").wait_for()
        assert calls == [dict(representative="R", project_id="7")] * 2


async def test_stale_and_cross_org(deck):
    from database import project_organizations as org

    db, _ = deck
    p = await setup(db)
    rep = await org.grant(db, "company", 41, 2, "publisher")
    other = await org.grant(db, "university", 41, 1, "analyst")
    rid = await org.submit(db, 2, p.id, rep)
    await org.decide(db, rid, "reject")
    fresh = await org.submit(db, 2, p.id, rep)
    with pytest.raises(ValueError):
        await org.decide(db, rid, "approve")
    with pytest.raises(ValueError):
        await org.decide(db, fresh, "remove", 1)
    await org.decide(db, fresh, "approve")
    assert (await org.stats(db, 1, other, 7))["projects"] == 0
    assert not (await org.dashboard(db, 1))["projects"]
    await org.decide(db, fresh, "remove", 2)
    assert not await org.labels(db, [p.id])


async def test_admin_pages(deck):
    from web.routers.admin import reports
    from types import SimpleNamespace
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from database import project_organizations as org

    db, _ = deck
    p = await setup(db)
    key = await org.grant(db, "company", 41, 2, "publisher")
    for i in range(26):
        q = Project(user_id=2, title=f"OrgProject{i:02}", pitch="P", description="D")
        db.add(q)
        await db.flush()
        db.add(org.Link(project_id=q.id, representative_id=key))
    await db.commit()
    app = FastAPI()
    app.include_router(reports.router, prefix="/admin")
    app.dependency_overrides[reports.get_db] = lambda: db
    app.dependency_overrides[reports.get_current_admin] = lambda: SimpleNamespace(
        id=1, login="tester"
    )
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test"
    ) as client:
        client.cookies.set("admin_token", "session")
        url = "/admin/projects/organizations"
        page = (await client.get(url)).text
        assert "OrgProject00" in page and "OrgProject25" not in page
        page = (await client.get(url + "?page=2")).text
        assert "OrgProject00" not in page and "OrgProject25" in page
