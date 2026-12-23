"""One transaction for season records, medals and wallet effects."""
import asyncio
import logging
from datetime import UTC, datetime, timedelta
from sqlalchemy import func, select, text
from database.crud import add_superlikes, add_user_credits
from database.models import LeagueClose, LeagueEvent, LeaguePrize, User
from database.session import AsyncSessionLocal
from services.league import MSK, standings

REWARDS = ((1,30,500,10),(2,21,350,7),(3,14,250,5),(10,7,150,3),(25,0,75,2),(50,0,30,1))

def periods(first,today):
    start=first-timedelta(days=first.weekday())
    while start+timedelta(days=7)<=today:
        yield 'week',start,start+timedelta(days=7)
        start+=timedelta(days=7)
    start=first.replace(day=1)
    while start<today.replace(day=1):
        end=(start+timedelta(days=32)).replace(day=1)
        yield 'month',start,end
        start=end

async def settle(db,now):
    if now.tzinfo is None:
        raise ValueError('timezone required')
    if db.get_bind().dialect.name=='postgresql':
        await db.execute(text('select pg_advisory_xact_lock(710071)'))
    first=await db.scalar(select(func.min(LeagueEvent.at)))
    if not first:
        return
    if not first.tzinfo:
        first=first.replace(tzinfo=UTC)
    done=set((await db.execute(select(LeagueClose.kind,LeagueClose.start))).all())
    for kind,start,end in periods(first.astimezone(MSK).date(),now.astimezone(MSK).date()):
        if (kind,start) in done:
            continue
        rows=await standings(db,start,end)
        db.add(LeagueClose(kind=kind,start=start,participants=len(rows)))
        await db.flush()
        paid=kind=='month' and len(rows)>=50
        for rank,row in enumerate(rows[:50 if paid else 3],1):
            uid=row['user_id']
            days,credits,likes=next((d,c,l) for n,d,c,l in REWARDS if rank<=n) if paid else (0,0,0)
            db.add(LeaguePrize(kind=kind,start=start,user_id=uid,rank=rank,gain=row['gain'],days=days,credits=credits,superlikes=likes))
            if not paid:
                continue
            user=await db.get(User,uid,with_for_update=True,populate_existing=True)
            if days:
                until=user.premium_until or now
                if not until.tzinfo:
                    until=until.replace(tzinfo=UTC)
                user.premium_until=max(now,until)+timedelta(days=days)
                await db.flush()
            await add_user_credits(db,user_id=uid,amount=credits,tx_type='league',description=f'Зал славы · {start:%m.%Y} · место {rank}',reference_id=f'league:{start}:{uid}',auto_commit=False)
            await add_superlikes(db,uid,likes,auto_commit=False)
        await db.flush()

async def league_loop():
    while True:
        try:
            async with AsyncSessionLocal() as db, db.begin():
                await settle(db,datetime.now(UTC)-timedelta(minutes=5))
        except Exception as exc:
            logging.getLogger(__name__).error('League settlement rolled back: %s',type(exc).__name__)
        await asyncio.sleep(600)
