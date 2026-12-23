from datetime import date, datetime, timedelta, timezone

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database.models import Base, EconomyTransaction, LeagueClose, LeagueEvent, LeaguePrize, User

pytestmark = pytest.mark.asyncio
END = datetime(2026, 1, 31, 21, tzinfo=timezone.utc)  # 1 February MSK


@pytest_asyncio.fixture
async def sessions(tmp_path, monkeypatch):
    from services import league_pay

    async def scores(db, start, end):
        assert start < end
        return [dict(user_id=i, gain=60-i) for i in range(1, 50)]

    monkeypatch.setattr(league_pay, 'standings', scores)
    engine = create_async_engine('sqlite+aiosqlite:///' + (tmp_path / 'league.db').as_posix())
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory.begin() as db:
            db.add_all(User(id=i) for i in range(1, 52))
            db.add(LeagueEvent(id=1, user_id=1, at=END-timedelta(days=31), before=0, after=1))
        yield factory
    finally:
        await engine.dispose()


async def test_moscow_catchup(sessions):
    from services.league_pay import settle
    async with sessions.begin() as db:
        await settle(db, END-timedelta(seconds=1))
        assert set(await db.scalars(select(LeagueClose.start))) == {
            date(2025, 12, 29), date(2026, 1, 5), date(2026, 1, 12), date(2026, 1, 19)}
        await settle(db, END)
        await settle(db, END)
        assert (await db.get(LeagueClose, ('month', date(2026, 1, 1)))).participants == 49
        prizes = list(await db.scalars(select(LeaguePrize)))
        assert len(prizes) == 15
        assert all(p.rank == p.user_id <= 3 and not (p.days or p.credits or p.superlikes) for p in prizes)
        assert not await db.scalar(select(EconomyTransaction))


async def test_payment_once(sessions, monkeypatch):
    from services import league_pay

    async def fifty(db, start, end):
        return [{'user_id': i, 'gain': 60-i} for i in range(1,51)]

    monkeypatch.setattr(league_pay, 'standings', fifty)
    async with sessions.begin() as db:
        await league_pay.settle(db, END)
    async with sessions.begin() as db:
        await league_pay.settle(db, END)
        assert len(list(await db.scalars(select(EconomyTransaction)))) == 50
        first = await db.get(LeaguePrize, ('month',date(2026,1,1),1))
        assert (first.days,first.credits,first.superlikes)==(30,500,10)
        assert (await db.get(User,1)).premium_until.replace(tzinfo=timezone.utc) == END+timedelta(days=30)
