"""Team API: isolated SQLite, synthetic Telegram users."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
import database
from database import applications as apps
from database.models import User, UserPrivacy, Project
from scripts.test_skip_cooldown import deck  # noqa: F401
from web.routers import webapp as api


def client_for(db, user, monkeypatch):
    monkeypatch.setattr(api, "check_webapp_rate_limit", AsyncMock())
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.get_db] = lambda: db
    app.dependency_overrides[api.get_current_student] = lambda: user
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test/api/webapp/"
    )


@pytest.mark.asyncio
async def test_contract(deck, monkeypatch):
    db, _ = deck
    user = await db.get(User, 1)
    pid = uuid4()
    service = SimpleNamespace(
        list_teams=AsyncMock(
            return_value=[dict(project_id=str(pid), members=[{"id": 2}, {"id": 1}])]
        ),
        change=AsyncMock(),
    )
    monkeypatch.setattr(database, "teams", service, raising=False)
    db.add(UserPrivacy(user_id=2, private_photos=["photo"]))
    await db.commit()
    async with client_for(db, user, monkeypatch) as client:
        response = await client.get("teams")
        assert response.status_code == 200
        members = response.json()["teams"][0]["members"]
        assert not members[0]["avatar_url"] and members[1]["avatar_url"].endswith(
            "/photo"
        )
        url = f"projects/{pid}/team"
        for body in [
            dict(action="remove"),
            dict(action="portfolio", enabled="true"),
            dict(action="leave", target=2),
            dict(action="role", target=2, role=" "),
            dict(action="openings", openings={"QA": True}),
            dict(action="promote", target=2, owner_id=2),
        ]:
            assert (await client.post(url, json=body)).status_code == 422
        assert not service.change.await_count
        assert (
            await client.post(url, json={"action": "promote", "target": 2})
        ).status_code == 200
        service.change.assert_awaited_once_with(db, 1, pid, "promote", target=2)
        service.change.side_effect = ValueError("Недоступно")
        assert (await client.post(url, json={"action": "leave"})).status_code == 409


@pytest.mark.asyncio
async def test_team_flow(deck, monkeypatch):
    db, _ = deck
    candidate = await db.get(User, 1)
    owner = await db.get(User, 2)
    p = Project(
        user_id=2,
        title="Map",
        pitch="x",
        description="d",
        required_roles=["QA"],
        details={"openings": {"QA": 1}},
    )
    db.add(p)
    await db.commit()
    row = await apps.submit(db, 1, p.id, role="QA")
    aid = UUID(row["id"])
    await apps.transition(db, 2, aid, "accepted")
    url = f"projects/{p.id}/team"
    async with (
        client_for(db, candidate, monkeypatch) as member,
        client_for(db, owner, monkeypatch) as leader,
    ):
        assert not (await member.get("teams")).json()["teams"]
        await apps.transition(db, 2, aid, "invited")
        await apps.transition(db, 1, aid, "joined")
        assert (await member.get("teams")).json()["teams"][0]["project_id"] == str(p.id)
        assert (
            await member.post(url, json=dict(action="remove", target=2))
        ).status_code == 409
        assert (
            await leader.post(url, json=dict(action="promote", target=1))
        ).status_code == 200
        assert (
            await leader.post(
                url, json=dict(action="chat", chat="https://t.me/test_team")
            )
        ).status_code == 200
        assert (await member.get("teams")).json()["teams"][0][
            "chat"
        ] == "https://t.me/test_team"
        assert (await leader.post(url, json=dict(action="complete"))).status_code == 200
        from database import teams

        assert not await teams.career_projects(db, 1)
        assert (
            await member.post(url, json=dict(action="portfolio", enabled=True))
        ).status_code == 200
        assert (await teams.career_projects(db, 1))[0]["title"] == "Map"


@pytest.mark.asyncio
async def test_portfolio_visibility(deck, monkeypatch):
    db, _ = deck
    user = await db.get(User, 1)
    project = {
        "title": "OnlyCareer",
        "role": "QA",
        "project_id": str(uuid4()),
        "chat": "NOT_PUBLIC",
    }
    lookup = AsyncMock(return_value={2: [project]})
    monkeypatch.setattr(
        database, "teams", SimpleNamespace(career_map=lookup), raising=False
    )
    async with client_for(db, user, monkeypatch) as client:
        user.mode = api.ModeEnum.dating
        response = await client.get("feed")
        assert response.json()["profiles"] and "OnlyCareer" not in response.text
        lookup.assert_not_awaited()
        user.mode = api.ModeEnum.career
        await db.commit()
        response = await client.get("feed")
        assert response.json()["profiles"][0]["career_projects"] == [
            {"title": "OnlyCareer", "role": "QA"}
        ]
        lookup.assert_awaited_once()
        assert "NOT_PUBLIC" not in response.text
