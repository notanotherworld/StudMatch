from datetime import datetime, UTC
import pytest
from scripts.test_webapp_signup import mini  # noqa: F401
from scripts.test_deck_ui import deck
from database.models import User, University, Profile, UserPrivacy

URL = "/api/webapp/campus/growth"
pytestmark = pytest.mark.asyncio


async def test_campus(mini):
    client, sessions, _ = mini
    assert (await client.get(URL)).json() == {"campus": None}
    async with sessions() as db:
        db.add(University(id=1, name="Test", short_name="Test", city="City"))
        u = await db.get(User, 401)
        u.university_id = 1
        u.consent_given = True
        await db.commit()
    small = (await client.get(URL)).json()["campus"]
    assert small["active"] is None and small["level"] == 1
    async with sessions() as db:
        for uid in range(500, 513):
            db.add(
                User(
                    id=uid,
                    university_id=1,
                    consent_given=True,
                    is_fake=uid == 510,
                    deactivated=uid == 511,
                    is_active=uid != 512,
                    last_active_at=datetime.now(UTC),
                )
            )
        await db.flush()
        for uid in range(500, 513):
            db.add(Profile(user_id=uid, is_complete=True, name="Secret"))
        db.add(UserPrivacy(user_id=500, online_visibility="nobody"))
        await db.commit()
    data = (await client.get(URL + "?university_id=2")).json()["campus"]
    assert (
        data["name"] == "Test"
        and data["level"] == 1
        and data["active"] == 9
        and data["next"] == 10
        and data["total"] == 10
    )
    assert "Secret" not in str(data)
    calls = []

    async def api(path, q, req):
        if path == "campus/growth":
            calls.append(req.method)
            if len(calls) == 1:
                return {"code": 503}
            return (await client.get(URL)).json()

    async with deck(api) as p:
        await p.set_viewport_size(dict(width=320, height=568))
        await p.click(".nav-tab-btn[data-tab=profile]")
        await p.click("#campusBtn")
        await p.click("#campusRetry")
        await p.wait_for_selector("#campusDialog progress")
        assert "Test" in await p.inner_text("#campusDialog")
        assert await p.locator("#campusDialog").evaluate(
            "e=>e.scrollWidth<=e.clientWidth"
        )
        await p.click("#campusInvite")
        await p.wait_for_selector("#inviteSheet[open]")
        assert calls == ["GET", "GET"]


@pytest.mark.parametrize(
    "count,level,goal",
    [
        (0, 1, 10),
        (10, 2, 25),
        (25, 3, 50),
        (50, 4, 100),
        (100, 5, 250),
        (250, 6, 500),
        (500, 7, None),
    ],
)
async def test_threshold(count, level, goal):
    from services.campus_growth import stage

    result = stage(count)
    assert result["level"] == level and result["next"] == goal
