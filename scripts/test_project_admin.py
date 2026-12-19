from contextlib import AsyncExitStack
from database import project_lifecycle as lifecycle
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from database.models import Base, Project, AdminAuditLog
from web.routers.admin import reports


@pytest.mark.asyncio
async def test_project_admin():
    app = FastAPI()
    app.include_router(reports.router, prefix="/admin")
    url = "/admin/projects"
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with AsyncExitStack() as stack:
        stack.push_async_callback(engine.dispose)
        await exercise(app, engine, url)


async def exercise(app, engine, url):
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with AsyncSession(engine, expire_on_commit=False) as db, AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test"
    ) as client:
        app.dependency_overrides[reports.get_db] = lambda: db
        assert (await client.get(url)).status_code == 302
        app.dependency_overrides[reports.get_current_admin] = lambda: SimpleNamespace(id=1, login="tester")
        client.cookies.set("admin_token", "session")
        project = Project(user_id=12, title="ReviewMe", pitch="Pitch", description="<script>unsafe</script>",
                          demo_url="https://example.org/demo", details={"_state": "review", "_version": "v1", "_reports": {"23": "bad"}})
        db.add(project)
        await db.commit()
        html = (await client.get(url)).text
        assert 'href="/admin/projects"' in html and "ReviewMe" in html
        assert "&lt;script&gt;unsafe" in html and project.demo_url in html
        assert f'href="{project.demo_url}"' not in html

        for i in range(21):
            db.add(Project(user_id=13, title=f"Blocked{i}", pitch="P", description="D",
                           details={"_state": "blocked", "_reports": {"23": "spam"} if not i else {}}))
        db.add(Project(user_id=12, title="Legacy", pitch="P", description="D"))
        await db.commit()
        assert (await client.get(url + "?status=blocked")).text.count("<h2>Blocked") == 20
        assert (await client.get(url + "?status=blocked&page=2")).text.count("<h2>Blocked") == 1
        reported = (await client.get(url + "?status=reported")).text
        assert reported.count("<h2>Blocked") == 1 and "ReviewMe" in reported and "#23: spam" in reported
        pages = [(await client.get(url + f"?status=all&page={i}")).text for i in (1, 2)]
        assert "Legacy" in "".join(pages)
        endpoint = f"{url}/{project.id}/moderate"
        settings = url + "/settings"
        token = reports.generate_csrf_token("session")
        form = dict(action="block", version="v1", reason="spam")
        assert (await client.post(endpoint, data=form)).status_code == 403
        assert (await client.post(settings, data={"days": "7,14"})).status_code == 403
        assert await lifecycle.policy(db) == [3, 7, 14, 30]
        form["csrf_token"] = token
        for action, expected in (("dismiss", "review"), ("block", "blocked"), ("approve", "open")):
            form.update(action=action, version=project.details["_version"])
            result = await client.post(endpoint, data=form)
            assert result.status_code == 303 and "saved=1" in result.headers["location"]
            await db.refresh(project)
            assert lifecycle.state(project) == expected and not project.details["_reports"]
            if action == "block":
                assert project.details["_reason"] == "spam"
        form["action"] = "block"
        assert "error=" in (await client.post(endpoint, data=form)).headers["location"]
        assert lifecycle.state(project) == "open"
        invalid = await client.post(settings, data={"csrf_token": token, "days": "7,14"})
        assert "error=" in invalid.headers["location"]
        result = await client.post(settings, data={"csrf_token": token, "days": "2, 5, 10, 20"})
        assert result.status_code == 303 and await lifecycle.policy(db) == [2, 5, 10, 20]
        actions = (await db.scalars(select(AdminAuditLog.action))).all()
        assert sorted(actions) == ["project_approve", "project_block", "project_dismiss", "project_settings"]
