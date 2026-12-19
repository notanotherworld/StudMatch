"""Team domain tests on a disposable SQLite deck."""

from uuid import UUID

import pytest
from sqlalchemy import select

from database import applications as apps, project_lifecycle as life
from database.models import Match
from scripts.test_application_domain import project
from scripts.test_skip_cooldown import deck  # noqa: F401

pytestmark = pytest.mark.asyncio


async def invited(db, p, uid=1):
    aid = UUID((await apps.submit(db, uid, p.id))["id"])
    await apps.transition(db, 2, aid, "invited")
    return aid


async def test_join_exit(deck):
    db, _ = deck
    p = await project(db)
    aid = await invited(db, p)
    from database import teams

    assert not await teams.list_teams(db, 1)
    assert (await teams.get_team(db, 2, p.id))["remaining"] == {"Backend": 0}
    with pytest.raises(ValueError):
        await apps.submit(db, 3, p.id)
    await apps.transition(db, 1, aid, "joined")
    assert not (await apps.transition(db, 1, aid, "joined"))["changed"]
    (team,) = await teams.list_teams(db, 1)
    assert len(team["members"]) == 2 and len(team["history"]) == 1
    await teams.change(db, 1, p.id, "leave")
    assert (await apps.find_application(db, 1, p.id))["status"] == "withdrawn"
    with pytest.raises(ValueError):
        await apps.transition(db, 1, aid, "joined")
    assert await db.scalar(select(Match))
    assert not await teams.list_teams(db, 1)
    await invited(db, p, 3)


async def test_history_private_and_retained(deck):
    from database import teams

    db, _ = deck
    p = await project(db)
    aid = await invited(db, p)
    await apps.transition(db, 1, aid, "joined")
    await teams.change(db, 2, p.id, "chat", chat="https://t.me/team_test")
    assert "team_test" not in str(life.public(p))
    with pytest.raises(ValueError):
        await teams.get_team(db, 3, p.id)
    await teams.change(db, 2, p.id, "remove", target=1)
    with pytest.raises(ValueError):
        await teams.get_team(db, 1, p.id)
    team = await teams.get_team(db, 2, p.id)
    assert [e["action"] for e in team["history"]] == ["joined", "chat", "remove"]
    assert team["remaining"]["Backend"] == 1
