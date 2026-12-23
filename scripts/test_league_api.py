from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database.models import Base, Profile, University, User
from scripts import test_hall_of_fame  # noqa: F401


@pytest.mark.asyncio
async def test_season():
    from database.models import LeagueEvent as E
    from database.models import LeaguePrize
    from services.league import history, overview, standings, tier

    engine = create_async_engine("sqlite+aiosqlite://")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    now = datetime(2026, 12, 24, 12, tzinfo=UTC)
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        db.add(
            University(
                id=1,
                name="University",
                short_name="U",
                city="City",
                email_domains="@example.org",
            )
        )
        for uid in range(1, 8):
            db.add(
                User(
                    id=uid,
                    university_id=1,
                    consent_given=True,
                    is_fake=uid == 7,
                    created_at=now - timedelta(days=70),
                )
            )
            db.add(
                Profile(
                    user_id=uid,
                    rating_score=120 - uid,
                    name=f"User{uid}",
                    is_complete=True,
                    is_visible=uid != 6,
                )
            )
            db.add(
                E(
                    id=uid,
                    user_id=uid,
                    before=uid,
                    after=uid,
                    at=now - timedelta(days=40),
                )
            )
            db.add(
                E(
                    id=uid + 10,
                    user_id=uid,
                    before=uid,
                    after=uid + 10,
                    at=now - timedelta(hours=uid),
                )
            )
        db.add(E(id=30, user_id=1, before=11, after=1, at=now))
        db.add(E(id=32, user_id=2, before=2, after=6200, at=now - timedelta(days=29)))
        db.add(E(id=31, user_id=2, before=6200, after=2, at=now - timedelta(days=15)))
        db.add(
            LeaguePrize(
                kind="week",
                start=now.date() - timedelta(days=10),
                user_id=2,
                rank=1,
                gain=12,
                days=0,
                credits=0,
                superlikes=0,
            )
        )
        await db.commit()
        rows = await standings(db, now.date(), now.date() + timedelta(days=1))
        assert [r["user_id"] for r in rows] == [5, 4, 3, 2]
        assert tier(6000)["title"] == "Легенда StudMatch"
        d = await overview(db, 2, now)
        assert len(d["week"]["items"]) == 4 and len(d["month"]["items"]) == 3
        assert d["schools"][0]["count"] == 5
        assert d["prizes"][0]["me"] and d["winners"][0]["name"] == "User2"
        ranks, league = await history(db, 2, None, [2, 3], now)
        assert ranks[2] == {"1": 4, "7": 4, "30": 4}
        assert league["level"] == 7
        from database.models import AccountBlock

        db.add(AccountBlock(owner_id=3, target_id=2))
        await db.commit()
        d = await overview(db, 3, now)
        assert not d["winners"] and not d["schools"]
        assert not any(i["name"] == "User2" for i in d["week"]["items"])
        from fastapi import FastAPI
        from httpx import ASGITransport, AsyncClient
        from sqlalchemy import select
        from sqlalchemy.orm import selectinload

        from web.routers import webapp

        student = await db.scalar(
            select(User)
            .where(User.id == 2)
            .options(selectinload(User.profile), selectinload(User.university))
        )
        app = FastAPI()
        app.include_router(webapp.router)
        app.dependency_overrides[webapp.get_current_student] = lambda: student
        app.dependency_overrides[webapp.get_db] = lambda: db
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="https://local.test"
        ) as client:
            reply = await client.get("/api/webapp/league")
            assert reply.status_code == 200
            assert reply.json()["prizes"][0]["rank"] == 1
            hall = (await client.get("/api/webapp/hall_of_fame")).json()
            assert hall["league"]["level"] == 7
            assert "30" in hall["my_history"]
            assert {a["user_id"] for a in hall["leaderboard"]} == {1, 2, 4, 5}
    await engine.dispose()
