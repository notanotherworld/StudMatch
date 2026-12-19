from datetime import datetime, timezone, timedelta
from uuid import uuid4
import pytest
from sqlalchemy import select
from scripts.test_skip_cooldown import deck
from scripts.test_application_domain import project
from database.models import User, EconomyTransaction, Profile, Project
from database import crud

pytestmark = pytest.mark.asyncio


async def test_payment(deck):
    from database import project_boost as promo

    db, _ = deck
    p = await project(db)
    u = await db.get(User, 2)
    key = uuid4()
    with pytest.raises(ValueError):
        await promo.buy(db, 1, p.id, "day", key)
    with pytest.raises(ValueError):
        await promo.buy(db, 2, p.id, "day", key)
    u.credits_balance = 500
    await db.commit()
    for _ in range(2):
        await promo.buy(db, 2, p.id, "day", key)
    assert u.credits_balance == 350
    assert (await db.scalars(select(EconomyTransaction.amount))).all() == [-150]
    with pytest.raises(ValueError):
        await promo.buy(db, 2, p.id, "day", uuid4())


async def test_bonus(deck):
    from database import project_boost as promo

    db, _ = deck
    p = await project(db)
    u = await db.get(User, 2)
    with pytest.raises(ValueError):
        await promo.buy(db, 2, p.id, "bonus", uuid4())
    u.premium_until = datetime.now(timezone.utc) + timedelta(days=1)
    await db.commit()
    await promo.buy(db, 2, p.id, "bonus", uuid4())
    other = Project(user_id=2, title="Second", pitch="x", description="x")
    db.add(other)
    await db.commit()
    with pytest.raises(ValueError):
        await promo.buy(db, 2, other.id, "bonus", uuid4())
    assert not (await db.scalars(select(EconomyTransaction))).all()


async def test_rank(deck):
    from database import project_boost as promo

    db, _ = deck
    p = await project(db)
    u = await db.get(User, 2)
    u.credits_balance = 500
    me = await db.scalar(select(Profile).where(Profile.user_id == 1))
    me.project_role = "Backend"
    db.add_all(
        [
            Project(
                user_id=2,
                title=str(i),
                pitch="x",
                description="x",
                required_roles=["Backend"],
                created_at=datetime.now(timezone.utc) + timedelta(seconds=i + 1),
            )
            for i in range(12)
        ]
    )
    await db.commit()
    before = await crud.get_projects_feed(db, 1)
    score = p.compatibility["score"]
    assert before[0] != p
    await promo.buy(db, 2, p.id, "day", uuid4())
    cards = await crud.get_projects_feed(db, 1)
    assert cards[0] == p and p.promoted and p.compatibility["score"] == score
    assert sum(x.promoted for x in cards) == 1
    assert (await crud.get_projects_feed(db, 1, exclude_swiped=False))[0] != p
    p.is_active = False
    await db.commit()
    assert p not in await crud.get_projects_feed(db, 1)


async def test_api(deck, monkeypatch):
    from scripts.test_team_api import client_for

    db, _ = deck
    p = await project(db)
    u = await db.get(User, 2)
    u.credits_balance = 300
    await db.commit()
    url = f"projects/{p.id}/boost"
    async with client_for(db, u, monkeypatch) as client:
        assert (await client.get(url)).json()["plans"]["day"]
        body = dict(plan="day", key=str(uuid4()))
        assert (await client.post(url, json=dict(body, cost=0))).status_code == 422
        for _ in range(2):
            assert (await client.post(url, json=body)).json()["balance"] == 150


async def test_bot(deck):
    from bot.handlers import applications as bot
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    db, _ = deck
    p = await project(db)
    u = await db.get(User, 2)
    u.credits_balance = 300
    await db.commit()
    msg = SimpleNamespace(answer=AsyncMock())
    cb = SimpleNamespace(data=f"pb:{p.id.hex}", answer=AsyncMock(), message=msg)
    await bot.boost_menu(cb, db, u)

    def first():
        return (
            msg.answer.await_args.kwargs["reply_markup"]
            .inline_keyboard[0][0]
            .callback_data
        )

    cb.data = first()
    await bot.boost_menu(cb, db, u)
    assert u.credits_balance == 300
    cb.data = first()
    assert len(cb.data) <= 64
    await bot.boost_menu(cb, db, u)
    await bot.boost_menu(cb, db, u)
    assert u.credits_balance == 150


async def test_ui():
    from scripts.test_deck_ui import deck as browser

    calls = []

    async def api(path, query, request):
        if path == "projects/my":
            return dict(
                status="ok",
                projects=[
                    dict(
                        id=7, title="Маяк", stage="idea", pitch="Тест", lifecycle="open"
                    )
                ],
            )
        if path == "projects/7/boost":
            if request.method == "POST":
                calls.append(request.post_data_json)
                if len(calls) == 1:
                    return dict(status="error")
            return dict(
                status="ok",
                text="Активно" if len(calls) > 1 else "Баланс",
                plans={} if len(calls) > 1 else {"day": "24 ч · 150 зачётов"},
            )

    async with browser(api) as page:
        await page.click("#pillProjects")
        await page.click("#btnProjectsSubnavMy")
        await page.click("[data-action=boost]")
        await page.click("[data-plan=day]")
        await page.click("#boostCancel")
        assert not calls
        await page.click("[data-plan=day]")
        await page.click("#boostBuy")
        await page.click("#boostBuy")
        await page.get_by_text("Активно", exact=True).wait_for()
        assert calls[0] == calls[1]


async def test_full(deck):
    from database import project_boost as promo

    db, _ = deck
    p = await project(db)
    p.details = {"_full": True}
    await db.commit()
    assert not (await promo.options(db, 2, p.id))["plans"]


async def test_premium_end(deck):
    from database import project_boost as promo

    db, _ = deck
    p = await project(db)
    u = await db.get(User, 2)
    u.credits_balance = 300
    u.premium_until = datetime.now(timezone.utc) + timedelta(days=1)
    await db.commit()
    assert "plus" in (await promo.options(db, 2, p.id))["plans"]
    u.premium_until = datetime.now(timezone.utc) - timedelta(seconds=30)
    await db.commit()
    with pytest.raises(ValueError):
        await promo.buy(db, 2, p.id, "plus", uuid4())
    assert u.credits_balance == 300


async def test_source(deck, monkeypatch):
    from database import project_boost as promo, founder_stats
    from database.models import ProjectExposure
    from scripts.test_team_api import client_for
    from uuid import UUID

    db, _ = deck
    p = await project(db)
    u = await db.get(User, 2)
    u.credits_balance = 300
    me = await db.scalar(select(Profile).where(Profile.user_id == 1))
    me.project_role = "Backend"
    await db.commit()
    await promo.buy(db, 2, p.id, "day", uuid4())
    async with client_for(db, await db.get(User, 1), monkeypatch) as visitor:
        card = (await visitor.get("projects/feed")).json()["projects"][0]
        assert card["promoted"]
        assert (await founder_stats.stats(db, 2, p.id, 7))["views"] == 0
        item = await db.get(ProjectExposure, UUID(card["exposure"]))
        item.sent_at = datetime.now(timezone.utc) - timedelta(seconds=2)
        await db.commit()
        await founder_stats.record(db, 1, item.id, "view")
        assert (await founder_stats.stats(db, 2, p.id, 7))["sources"] == {"boost": 1}


async def test_spacing_and_expiry(deck):
    from database import project_boost as promo
    from database.models import Swipe, ModeEnum, SwipeAction, ProjectBoost

    db, _ = deck
    p = await project(db)
    u = await db.get(User, 2)
    u.credits_balance = 600
    me = await db.scalar(select(Profile).where(Profile.user_id == 1))
    me.project_role = "Backend"
    others = [
        Project(
            user_id=2,
            title=str(i),
            pitch="x",
            description="x",
            required_roles=["Backend"],
        )
        for i in range(10)
    ]
    db.add_all(others)
    await db.commit()
    for item in (p, others[0]):
        await promo.buy(db, 2, item.id, "day", uuid4())
    first = await crud.get_projects_feed(db, 1)
    assert sum(x.promoted for x in first) == 1
    stamp = datetime.now(timezone.utc)

    def swipe(item, i):
        db.add(
            Swipe(
                from_user_id=1,
                to_user_id=2,
                to_project_id=item.id,
                mode=ModeEnum.projects,
                action=SwipeAction.skip,
                created_at=stamp + timedelta(seconds=i),
            )
        )

    swipe(first[0], 0)
    await db.commit()
    assert not any(x.promoted for x in await crud.get_projects_feed(db, 1))
    for i, item in enumerate(others[1:], 1):
        swipe(item, i)
    await db.commit()
    remaining = await crud.get_projects_feed(db, 1)
    assert len(remaining) == 1 and remaining[0].promoted
    for x in await db.scalars(select(ProjectBoost)):
        x.expires = stamp - timedelta(days=1)
    await db.commit()
    assert not (await crud.get_projects_feed(db, 1))[0].promoted
