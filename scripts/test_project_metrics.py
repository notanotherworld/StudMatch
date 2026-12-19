from types import SimpleNamespace
from datetime import timedelta
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from scripts.test_skip_cooldown import deck  # noqa: F401
from scripts.test_team_domain import invited, project
from database import applications, teams
from database.models import User, ProjectApplication
from web.routers.admin import reports


@pytest.mark.asyncio
async def test_project_dashboard(deck):
    db, _ = deck
    app = FastAPI()
    app.include_router(reports.router, prefix="/admin")
    app.dependency_overrides[reports.get_db] = lambda: db
    url = "/admin/projects/analytics"
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test"
    ) as client:
        assert (await client.get(url)).status_code == 302
        app.dependency_overrides[reports.get_current_admin] = lambda: SimpleNamespace(
            id=1, login="tester"
        )
        client.cookies.set("admin_token", "session")
        assert "Нет откликов" in (await client.get(url)).text
        assert (await client.get(url + "?days=8")).status_code == 422
        p = await project(db)
        p.title = "<b>Demo</b>"
        await db.commit()
        aid = await invited(db, p)
        await applications.transition(db, 1, aid, "joined")
        await teams.change(db, 2, p.id, "chat", chat="https://t.me/never_show")
        await teams.change(db, 1, p.id, "leave")
        await applications.submit(db, 3, p.id, message="never_show")
        html = (await client.get(url + "?days=7")).text
        assert (
            html.count('class="pm-day"') == 7
            and "50.0%" in html
            and "never_show" not in html
            and "&lt;b&gt;Demo" in html
        )
        from database.project_metrics import report

        data = await report(db, 7)
        assert (data["total"], data["joined"], data["members"], data["invited"]) == (
            2,
            1,
            0,
            1,
        )
        (await db.get(User, 3)).is_fake = True
        entry = await db.get(ProjectApplication, aid)
        entry.created_at -= timedelta(days=20)
        await db.commit()
        assert (await report(db, 7))["total"] == 0
        assert (await report(db, 30))["total"] == 1
