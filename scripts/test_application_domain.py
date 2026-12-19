"""Synthetic SQLite regression checks; no configured database access."""
from uuid import UUID

import pytest
from sqlalchemy import select

from scripts.test_skip_cooldown import deck  # noqa: F401
from database import applications as apps, crud
from database.models import Match, Project, Swipe, SwipeAction, User, ModeEnum


async def project(db):
    p = Project(user_id=2, title="Test", pitch="x", description="x",
                required_roles=["Backend"], details={"openings": {"Backend": 1}})
    db.add_all([p, User(id=3)])
    await db.commit()
    return p


@pytest.mark.asyncio
async def test_lifecycle(deck):
    db, _ = deck
    p = await project(db)
    row = await apps.submit(db, 1, p.id, message="Hello")
    aid = UUID(row["id"])
    assert row["changed"] and row["role"] == "Backend" and not row["share_portfolio"]
    assert not (await apps.submit(db, 1, p.id))["changed"]
    assert await apps.page_statuses(db, 3, [p.id]) == {}
    for status in ("viewed", "shortlisted", "accepted", "invited", "joined"):
        actor = 1 if status == "joined" else 2
        assert (await apps.transition(db, actor, aid, status))["changed"]
        assert not (await apps.transition(db, actor, aid, status))["changed"]
        assert await apps.page_statuses(db, 1, [p.id]) == {p.id: status}
        assert bool(await crud.get_project_candidates(db, p.id)) == (status in ("viewed", "shortlisted"))
    assert len((await db.scalars(select(Match))).all()) == 1
    assert len((await db.scalars(select(apps.ProjectApplicationHistory))).all()) == 6


@pytest.mark.asyncio
async def test_old_buttons_and_withdrawal(deck):
    db, _ = deck
    p = await project(db)
    await crud.create_swipe(db, 1, 2, SwipeAction.like, ModeEnum.projects, to_project_id=p.id)
    assert await apps.page_statuses(db, 1, [p.id]) == {p.id: 'pending'}
    row = await apps.find_application(db, 1, p.id)
    with pytest.raises(apps.ApplicationError):
        await apps.transition(db, 3, UUID(row['id']), 'invited')
    await apps.transition(db, 1, UUID(row['id']), 'withdrawn')
    assert not await crud.founder_swipe_candidate(db, 2, 1, p.id, SwipeAction.like)
    assert not await crud.get_project_candidates(db, p.id)
    assert not await db.scalar(select(Match))


@pytest.mark.asyncio
async def test_legacy_and_expiry(deck):
    db, _ = deck
    p = await project(db)
    db.add(Swipe(from_user_id=1, to_user_id=2, to_project_id=p.id, mode=ModeEnum.projects,
                 action=SwipeAction.like, comment='old'))
    await db.commit()
    row, = await apps.list_mine(db, 1)
    assert row['message'] == 'old' and not row['share_career']
    p.details = {'deadline': '2001-01-01'}
    await db.commit()
    row, = await apps.list_for_project(db, 2, p.id)
    assert row['status'] == 'expired'
