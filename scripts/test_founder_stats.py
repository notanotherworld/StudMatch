from datetime import datetime, timezone, timedelta
import pytest
from scripts.test_skip_cooldown import deck  # noqa: F401
from scripts.test_team_api import client_for
from scripts.test_application_domain import project
from database.models import User
from database import applications


@pytest.mark.asyncio
async def test_owner_stats(deck, monkeypatch):
    db, _ = deck
    p = await project(db)
    user, owner = await db.get(User, 1), await db.get(User, 2)
    async with (
        client_for(db, user, monkeypatch) as visitor,
        client_for(db, owner, monkeypatch) as founder,
    ):
        url = f"projects/{p.id}/stats"
        assert (await visitor.get(url)).status_code == 403
        assert (await founder.get(url + "?days=8")).status_code == 422
        token = (await visitor.get("projects/feed")).json()["projects"][0]["exposure"]
        assert (await founder.get(url)).json()["stats"]["views"] == 0
        payload = dict(token=token, event="view")
        assert (await founder.post("projects/event", json=payload)).status_code == 404
        from database.models import ProjectExposure
        from uuid import UUID

        item = await db.get(ProjectExposure, UUID(token))
        item.sent_at = datetime.now(timezone.utc) - timedelta(seconds=3)
        await db.commit()
        for event in ("view", "view", "detail", "save"):
            assert (
                await visitor.post(
                    "projects/event", json=dict(token=token, event=event)
                )
            ).status_code == 200
        await applications.submit(db, 1, p.id, message="never expose")
        result = await founder.get(url + "?days=7")
        data = result.json()["stats"]
        assert "never expose" not in result.text
        assert [
            data[k]
            for k in (
                "deliveries",
                "views",
                "unique",
                "details",
                "saves",
                "applications",
                "converted",
            )
        ] == [1] * 7
        assert len(data["daily"]) == 7 and data["sources"]["deck"] == 1


@pytest.mark.asyncio
async def test_visible_and_stats():
    from scripts.test_deck_ui import deck as browser

    events = []
    p = dict(
        id="7",
        title="Demo",
        pitch="Test",
        stage="idea",
        required_roles=["QA"],
        founder={"name": "Test"},
        exposure="top",
    )

    async def api(path, query, request):
        if path == "projects/feed":
            return dict(projects=[p, dict(p, id="8", exposure="hidden")])
        if path == "projects/event":
            events.append(request.post_data_json)
            return dict(status="ok")
        if path == "projects/my":
            return dict(status="ok", projects=[p])
        if path == "projects/7/stats":
            return dict(
                status="ok",
                stats=dict(
                    title="Demo",
                    days=int(query["days"][0]),
                    deliveries=10,
                    views=5,
                    unique=4,
                    converted=1,
                    applications=3,
                    joined=1,
                    invited=2,
                    saves=0,
                    details=1,
                    roles={"QA": 3},
                    sources={"deck": 5},
                    daily=[dict(date="2026-01-01", views=5, applications=3)],
                ),
            )

    async with browser(api) as page:
        await page.click("#projectsDeckBtn")
        await page.wait_for_timeout(450)
        assert not events
        await page.wait_for_timeout(1400)
        assert events == [dict(token="top", event="view")]
        await page.click("#btnProjectsSubnavMy")
        await page.click("[data-action=stats]")
        await page.get_by_text("25.0%", exact=True).wait_for()
        await page.click('[data-period="30"]')
        await page.locator('[data-period="30"][aria-pressed=true]').wait_for()


@pytest.mark.asyncio
async def test_telegram_stats(deck):
    from bot.handlers import applications as bot
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    db, _ = deck
    p = await project(db)
    cb = SimpleNamespace(
        data="pstats:7:" + p.id.hex,
        answer=AsyncMock(),
        message=SimpleNamespace(answer=AsyncMock()),
    )
    await bot.project_stats(cb, db, SimpleNamespace(id=2))
    assert "Просмотры" in cb.message.answer.await_args.args[0]
    await bot.project_stats(cb, db, SimpleNamespace(id=1))
    assert cb.message.answer.await_count == 1
