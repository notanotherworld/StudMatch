from datetime import datetime, timedelta, timezone
from uuid import UUID
import pytest
from scripts.test_skip_cooldown import deck  # noqa: F401
from database import crud, applications as apps, project_lifecycle as life
from database.models import User


@pytest.mark.asyncio
async def test_review(deck):
    db, _ = deck
    p = await crud.create_project(db, 2, "A", "B", "C", publication="draft")
    assert not await crud.get_projects_feed(db, 1)
    with pytest.raises(ValueError):
        await life.act(db, 1, p.id, "review")
    await life.act(db, 2, p.id, "review")
    with pytest.raises(ValueError):
        await apps.submit(db, 1, p.id)
    await life.moderate(db, p.id, "approve", "", p.details["_version"])
    assert await crud.get_projects_feed(db, 1) == [p]
    await life.act(db, 1, p.id, "report", "Спам")
    assert "_reports" not in life.public(p)
    await life.moderate(db, p.id, "block", "Спам", p.details["_version"])
    with pytest.raises(ValueError):
        await life.act(db, 2, p.id, "open")
    assert not await crud.get_projects_feed(db, 1)


@pytest.mark.asyncio
async def test_activity(deck):
    db, _ = deck
    p = await crud.create_project(db, 2, "A", "B", "C")
    owner = await db.get(User, 2)
    now = datetime.now(timezone.utc)
    owner.last_active_at = p.created_at = now - timedelta(days=8)
    await db.commit()
    assert len(await life.sweep(db)) == 1
    assert not await life.sweep(db)
    owner.last_active_at = p.created_at = now - timedelta(days=31)
    await db.commit()
    assert not await crud.get_projects_feed(db, 1)
    await life.sweep(db)
    assert life.state(p) == "paused"
    await life.act(db, 2, p.id, "confirm")
    assert await crud.get_projects_feed(db, 1) == [p]
    owner.is_active = False
    await db.commit()
    assert not await crud.get_projects_feed(db, 1)
    with pytest.raises(ValueError):
        await apps.submit(db, 1, p.id)


@pytest.mark.asyncio
async def test_capacity(deck):
    db, _ = deck
    p = await crud.create_project(
        db, 2, "A", "B", "C", required_roles=["QA"], details={"openings": {"QA": 1}}
    )
    row = await apps.submit(db, 1, p.id)
    await apps.transition(db, 2, UUID(row["id"]), "invited")
    assert not await crud.get_projects_feed(db, 3)
    await apps.transition(db, 1, UUID(row["id"]), "withdrawn")
    assert await crud.get_projects_feed(db, 3) == [p]


@pytest.mark.asyncio
async def test_mixed_positions_and_limits(deck):
    db, _ = deck
    p = await crud.create_project(
        db,
        2,
        "A",
        "B",
        "C",
        required_roles=["QA", "Design"],
        details={"openings": {"QA": 1}},
    )
    row = await apps.submit(db, 1, p.id, role="QA")
    await apps.transition(db, 2, UUID(row["id"]), "invited")
    assert not await crud.get_projects_feed(db, 3, role="QA")
    assert await crud.get_projects_feed(db, 3, role="Design") == [p]
    with pytest.raises(ValueError):
        await crud.create_project(db, 2, " a ", "B", "C", publication="review")
    with pytest.raises(ValueError):
        await life.set_policy(db, [3, 7, 5, 30])
    await life.set_policy(db, [1, 2, 3, 5])
    assert await life.policy(db) == [1, 2, 3, 5]


@pytest.mark.parametrize(
    "bad",
    [
        "http://localhost",
        "https://user@example.com",
        "http://127.0.0.1",
        "file:///a",
        "https://invalid.local",
        "/static/uploads/projects/../bad",
    ],
)
def test_links(bad):
    with pytest.raises(ValueError):
        life.check_link(bad)


@pytest.mark.asyncio
async def test_review_api(deck, monkeypatch):
    from web.routers import webapp as api
    from unittest.mock import AsyncMock
    from fastapi import HTTPException, UploadFile
    from io import BytesIO

    db, _ = deck
    owner = await db.get(User, 2)
    payload = api.ProjectCreateRequest(
        title="Demo", pitch="Pitch", description="Description"
    )
    result = await api.webapp_create_project(payload, owner, db)
    p = await db.get(life.Project, UUID(result["project_id"]))
    assert life.state(p) == "review"
    version = p.details["_version"]
    await life.moderate(db, p.id, "approve", "", version)
    payload.title = "Changed"
    await api.webapp_update_project(str(p.id), payload, owner, db)
    assert life.state(p) == "review"
    with pytest.raises(ValueError):
        await life.moderate(db, p.id, "approve", "", version)
    monkeypatch.setattr(api, "check_webapp_rate_limit", AsyncMock())
    with pytest.raises(HTTPException) as exc:
        await api.webapp_upload_project_deck(
            UploadFile(
                BytesIO(b"%PDF-1.4 /JavaScript startxref %%EOF"), filename="test.pdf"
            ),
            owner,
        )
    assert exc.value.status_code == 400
    monkeypatch.setattr(api, "check_webapp_rate_limit", AsyncMock())
    assert (
        await api.project_action(p.id, api.ProjectAction(action="archived"), owner, db)
    )["lifecycle"] == "archived"
