"""Explicit, standalone PostgreSQL 15 checks. Never accepts a database URL."""
import asyncio
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
HOST = '127.0.0.1'


def guard(actual, expected):
    if actual != expected:
        raise RuntimeError('Refusing non-fixture database')


def main():
    if len(sys.argv) != 2 or not __debug__ or (ROOT / '.env').exists():
        raise SystemExit('Use a clean checkout without .env: python scripts/pg15.py PG_BIN')
    binaries = Path(sys.argv[1]).resolve(strict=True)
    for key in list(os.environ):
        if key.lower() not in 'path systemroot windir comspec pathext home userprofile appdata localappdata temp tmp tmpdir programfiles programdata systemdrive'.split():
            del os.environ[key]
    # Load installed Alembic before the checkout's alembic/__init__.py.
    from alembic import command
    from alembic.config import Config
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]

    def offline(event, args):
        if event == 'socket.connect' and args[1] != (HOST, port):
            # Windows asyncio creates a private TCP pair for its wakeup pipe.
            if sys._getframe(1).f_code is not socket._fallback_socketpair.__code__:
                raise RuntimeError('Non-fixture connection blocked')

    sys.addaudithook(offline)
    user = 'fixture_' + secrets.token_hex(8)
    password = secrets.token_hex(24)
    url = f'postgresql+asyncpg://{user}:{password}@{HOST}:{port}/postgres'
    os.environ.update(TESTING='1', DATABASE_URL=url, BOT_TOKEN='123456:offline_test',
                      REDIS_URL='redis://127.0.0.1:1/0')
    import dotenv
    dotenv.load_dotenv = lambda *args, **kwargs: False
    with tempfile.TemporaryDirectory(prefix='studpg-') as tmp:
        data = Path(tmp) / 'data'
        pw = Path(tmp) / 'pw'
        pw.write_text(password + '\n', encoding='ascii')
        subprocess.run([binaries / 'initdb', '-D', data, '-U', user, '--no-locale',
                        '-E', 'UTF8', '--auth=scram-sha-256', f'--pwfile={pw}'], check=True)
        pw.unlink()
        guard((data / 'PG_VERSION').read_text().strip(), '15')
        ctl = [binaries / 'pg_ctl', '-D', data, '-w']
        try:
            subprocess.run([*ctl, '-l', Path(tmp) / 'log', '-o', f'-h {HOST} -p {port}', 'start'], check=True)
            pid = (data / 'postmaster.pid').read_text().splitlines()
            guard((Path(pid[1]), pid[3], pid[5]), (data, str(port), HOST))
            from bot.config import settings
            from database.session import engine
            guard(settings.DATABASE_URL, url)
            guard(engine.url.render_as_string(hide_password=False), url)
            command.upgrade(Config('alembic.ini'), '070_shadow_payout')
            asyncio.run(seed_score(engine))
            command.upgrade(Config('alembic.ini'), 'head')
            asyncio.run(checks(engine, data))
        finally:
            if (data / 'postmaster.pid').exists():
                subprocess.run([*ctl, '-m', 'fast', 'stop'], check=True)


async def seed_score(engine):
    from database.models import User, Profile
    async with engine.begin() as conn:
        from sqlalchemy import inspect
        for table, values in ((User.__table__, dict(id=81001)),
                              (Profile.__table__, dict(user_id=81001, rating_score=42.5))):
            columns = await conn.run_sync(lambda c: inspect(c).get_columns(table.name))
            names = {col['name'] for col in columns}
            # Use only fields present before startup's compatibility DDL.
            from sqlalchemy import MetaData
            old = table.to_metadata(MetaData())
            for col in list(old.columns):
                if col.name not in names:
                    old._columns.remove(col)
            await conn.execute(old.insert().values(**values))
    await engine.dispose()


async def checks(engine, data):
    from sqlalchemy import text
    from database.migrations import ensure_database_schema
    try:
        async with engine.connect() as conn:
            guard(Path(await conn.scalar(text('show data_directory'))), data)
        from database.session import AsyncSessionLocal as session
        from database.models import User, Swipe, SwipeAction, Payment, PaymentProduct, PaymentStatus
        from database import crud, migrations
        from sqlalchemy import select
        from unittest.mock import patch

        async with engine.begin() as conn:
            assert await conn.scalar(text("select to_regclass('league_events')"))
            assert (await conn.execute(text('select before, after from league_events'))).all() == [(42.5, 42.5)]
            await conn.execute(text('update profiles set rating_score=50 where user_id=81001'))
            assert await conn.scalar(text('select sum(after-before) from league_events')) == 7.5
            # Reproduce a 070 installation upgraded by startup alone.
            await conn.execute(text('drop table league_events, league_prizes, league_closes'))
            await conn.execute(text('drop trigger league_rating on profiles'))
            await conn.execute(text("update alembic_version set version_num='070_shadow_payout'"))

        for startup in range(2):
            with patch.object(migrations.logger, 'warning') as warnings:
                await ensure_database_schema(engine)
                warnings.assert_not_called()
            async with session() as db:
                assert (await db.execute(text('select version_num from alembic_version'))).scalar_one() == '071_leagues'
                if startup == 0:
                    from database.models import Profile
                    db.add_all([User(id=101, superlike_balance=3), User(id=102), User(id=103)])
                    await db.flush()
                    db.add(Profile(user_id=102, name='Fixture', is_visible=True, is_complete=True))
                    await db.commit()
                assert (await db.get(User, 101)).superlike_balance == 3
        print('PASS startup twice, retained row')

        from datetime import date
        from database.models import LeagueEvent, LeaguePrize, LeagueClose
        from sqlalchemy import func
        from sqlalchemy.exc import IntegrityError
        async with session() as db:
            for score in (50, 80.25, 30):
                await db.execute(text('update profiles set rating_score=:score where user_id=81001'), {'score': score})
            await db.commit()
            await db.execute(text('update profiles set rating_score=999 where user_id=81001'))
            await db.rollback()
            history = select(LeagueEvent).filter_by(user_id=81001).order_by(LeagueEvent.id)
            rows = (await db.scalars(history)).all()
            assert [(e.before, e.after) for e in rows] == [(50, 50), (50, 80.25), (80.25, 30)]
            assert all(e.at.utcoffset().total_seconds() == 0 for e in rows)
            assert await db.scalar(select(func.max(LeagueEvent.after)).filter_by(user_id=81001)) == 80.25
            assert (await db.scalars(select(LeagueEvent).filter_by(user_id=102))).one().after == 0
            period = dict(kind='week', start=date(2026, 12, 21))
            db.add(LeagueClose(**period, participants=2))
            db.add(LeaguePrize(**period, user_id=81001, rank=1, gain=30.25))
            await db.commit()
            db.add(LeaguePrize(**period, user_id=102, rank=1, gain=20))
            try:
                await db.commit()
            except IntegrityError:
                await db.rollback()
            else:
                raise AssertionError('duplicate rank')
            await db.execute(text('delete from profiles where user_id=81001'))
            await db.execute(text('delete from users where id=81001'))
            await db.commit()
            assert not (await db.scalars(history)).all()
            prize = (await db.scalars(select(LeaguePrize))).one()
            assert (prize.days, prize.credits, prize.superlikes) == (0, 0, 0)
            assert (await db.scalars(select(LeagueClose))).one().participants == 2
        print('PASS league migration, baseline, trigger, peak and prize ledger')

        async def race(operation):
            barrier = asyncio.Barrier(2)

            async def worker():
                async with session() as db:
                    await db.execute(text("set local lock_timeout = '5s'"))
                    await barrier.wait()
                    return await operation(db)

            return await asyncio.wait_for(asyncio.gather(worker(), worker()), 20)

        from services.league_pay import settle
        from services.league import overview
        from datetime import datetime as Clock, timezone as TZ
        from database.models import Profile as LeagueProfile, EconomyTransaction as Tx
        boundary = Clock(2025,2,1,tzinfo=TZ.utc)
        async with session() as db:
            db.add_all(User(id=i,consent_given=True) for i in range(90001,90051))
            await db.flush()
            db.add_all(LeagueProfile(user_id=i,name='Fixture',is_visible=True,is_complete=True,rating_score=10) for i in range(90001,90051))
            await db.flush()
            await db.execute(text('update profiles set rating_score=90100-user_id where user_id between 90001 and 90050'))
            await db.execute(text("update league_events set at='2025-01-28 01:00+00' where user_id between 90001 and 90050"))
            await db.commit()
        async def close_month(db):
            await settle(db,boundary)
            await db.commit()
        await race(close_month)
        async with session() as db:
            assert (await db.get(LeagueClose, ('month', date(2025,1,1)))).participants==50
            assert await db.scalar(select(func.count()).select_from(Tx).where(Tx.tx_type=='league'))==50
            assert (await overview(db,90001,boundary))['prizes'][0]['credits']==500
        print('PASS concurrent season settlement, 50 real ledger effects once')

        from web.routers.admin.partners import review
        from database.models import PartnerApplication, University, Admin, AdminRole
        from fastapi import HTTPException
        async with session() as db:
            admin = Admin(login='review_fixture', password_hash='unused', role=AdminRole.superadmin)
            db.add_all([admin, University(id=9071, name='Campus Test', short_name='Fixture', city='Test')])
            await db.flush()
            db.add(User(id=9071, university_id=9071, consent_given=True))
            await db.flush()
            db.add(PartnerApplication(user_id=9071, campus=9071, plan='Campus activities'))
            await db.commit()
        async def decide(db):
            try:
                return (await review(9071, 'approved', '', admin, db)).status_code
            except HTTPException as error:
                return error.status_code
        assert sorted(await race(decide)) == [303, 409]
        print('PASS concurrent ambassador approval once')
        async with session() as db:
            db.add(University(id=9072,name='Other College',short_name='Other',city='City'))
            await db.flush()
            for uid in (9101,9102,9103):
                db.add(User(id=uid,university_id=9072,consent_given=True))
                await db.flush()
                db.add(PartnerApplication(user_id=uid,campus=9071,plan='Club presentations'))
            await db.commit()
            assert (await review(9101,'approved','',admin,db)).status_code==303
        candidates=iter((9102,9103))
        async def last_place(db):
            try:
                return (await review(next(candidates),'approved','',admin,db)).status_code
            except HTTPException as error:
                return error.status_code
        assert sorted(await race(last_place))==[303,409]
        print('PASS exactly one winner for final campus place')

        from services import invites
        async with session() as db:
            db.add_all([User(id=741, consent_given=True), User(id=742, consent_given=True), User(id=743)])
            await db.commit()
        async def issue_link(db):
            code = await invites.issue(db, 741)
            await db.commit()
            return code
        codes = await race(issue_link)
        assert codes[0] and codes[0] == codes[1]
        async with session() as db:
            codes[1] = await invites.issue(db, 742)
            await db.commit()
        async def compete(db):
            won = await invites.bind(db, 743, codes.pop())
            await db.commit()
            return won
        assert sorted(await race(compete)) == [False, True]
        async with session() as db:
            assert (await db.get(User, 743)).referrer_id in (741, 742)
        print('PASS concurrent invitation issue and competing senders')

        async def swipe(db):
            effects = crud.SwipeEffects()
            await crud.create_swipe(db, 101, 102, SwipeAction.superlike, charge=True, effects=effects)
            return effects.changed

        assert sorted(await race(swipe)) == [False, True]
        async with session() as db:
            assert (await db.get(User, 101)).superlike_balance == 2
            row = (await db.scalars(select(Swipe).where(Swipe.from_user_id == 101))).one()
            assert row.to_user_id == 102 and row.action == SwipeAction.superlike
            db.add(Payment(user_id=103, yookassa_payment_id='local', amount_rub=100,
                           product=PaymentProduct.premium_1m,
                           snapshot=dict(kind='item', code='local', bonus_type='premium', bonus_value=30)))
            await db.commit()
        print('PASS concurrent superlike')
        from services.growth import claim, settle, reverse
        from database.models import GrowthPartner, GrowthEntry
        from datetime import UTC, datetime, timedelta
        now = datetime.now(UTC)
        async with session() as db:
            db.add(GrowthPartner(user_id=101, approved_at=now-timedelta(days=1)))
            await db.commit()
        async def bind(db):
            result = await claim(db, 101, 103, now)
            await db.commit()
            return result
        assert sorted(await race(bind)) == [False, True]
        async with session() as db:
            pid = await db.scalar(select(Payment.id).where(Payment.yookassa_payment_id=='local'))
            assert not await settle(db, pid, now)
            buyer = await db.get(User, 103)
            buyer.consent_given = True
            await db.commit()
        results = await race(lambda db: crud.confirm_payment(db, 'local'))
        assert sum(result is not None for result in results) == 1
        async with session() as db:
            assert (await db.get(GrowthEntry,(pid,0))).delta == 1500
            original = pid
            manual = Payment(user_id=103, yookassa_payment_id='shadow-probe', amount_rub=100,
                             status=PaymentStatus.succeeded, product=PaymentProduct.premium_1m)
            db.add(manual)
            await db.commit()
            pid = manual.id
        async def book(db):
            delta = await settle(db, pid, now)
            await db.commit()
            return delta
        async with session() as db:
            assert await settle(db, pid, now) == 1500
            await db.rollback()
        assert sorted(await race(book)) == [0,1500]
        async def refund(db):
            delta = await reverse(db, pid, 4500)
            await db.commit()
            return delta
        assert sorted(await race(refund)) == [-675,0]
        async with session() as db:
            assert await reverse(db,pid,10000) == -825
            await db.commit()
        async with session() as db:
            assert sorted((await db.scalars(select(GrowthEntry.delta).where(GrowthEntry.payment_id==pid))).all()) == [-825,-675,1500]
            from services.partner_stats import report
            analytics = await report(db, 7)
            row = next(item for item in analytics['partners'] if item['label'] == '101')
            assert (row['buyers'], row['gross'], row['refund'], row['commission']) == (1, 20000, 10000, 1500)
        print('PASS PostgreSQL ambassador analytics: repeat buyer and cumulative refunds')
        print('PASS Growth concurrent attribution, rollback, settlement and refunds')
        from services.shadow_payout import reserve, Intent, decide as payout_decision, wallet
        from database.models import ShadowPayout
        from uuid import uuid4
        async with session() as db:
            (await db.get(User, 101)).consent_given = True
            await db.commit()
        async def hold(db):
            try:
                await reserve(db, 101, Intent(amount=1500, request_id=uuid4()))
                return 200
            except HTTPException as error:
                return error.status_code
        assert sorted(await race(hold)) == [200, 409]
        async with session() as db:
            rid = (await db.scalars(select(ShadowPayout.id))).one()
        async def finalize(db):
            try:
                await payout_decision(db, rid, admin, 'confirmed')
                return 200
            except HTTPException as error:
                return error.status_code
        assert sorted(await race(finalize)) == [200, 409]
        print('PASS exclusive shadow reservation and confirmation')
        for status in (PaymentStatus.succeeded, PaymentStatus.refunded):
            if status == PaymentStatus.refunded:
                await race(lambda db: crud.process_payment_refund(db, 'local'))
            async with session() as db:
                assert await crud.confirm_payment(db, 'local') is None
                assert await db.scalar(select(Payment.status).where(Payment.yookassa_payment_id == 'local')) == status
                assert ((await db.get(User, 103)).premium_until is not None) == (status == PaymentStatus.succeeded)
        async with session() as db:
            assert (await db.get(GrowthEntry,(original,10000))).delta == -1500
            funds = await wallet(db, 101)
            assert funds['shortfall'] == 1500 and funds['available'] == 0
        print('PASS concurrent confirmation, refund and replay')
        from database.models import Match, ModeEnum, ChatMessage
        from web.routers import webapp as api
        from uuid import uuid4
        from unittest.mock import AsyncMock
        from types import SimpleNamespace
        mid, key = uuid4(), uuid4()
        async with session() as db:
            db.add(Match(id=mid,user1_id=101,user2_id=102,mode=ModeEnum.dating))
            await db.commit()
            await api.get_or_create_user_privacy(db,102)
        async def send(db):
            return await api.webapp_send_message(str(mid),api.ChatSendMessageRequest(
                text='fixture',client_message_id=key),SimpleNamespace(id=101,profile=None),db)
        with patch.object(api,'check_webapp_rate_limit',AsyncMock()), patch.object(
                api,'track_daily_quest_event',AsyncMock()) as quest, patch.object(
                api,'notify_partner_about_message',AsyncMock()) as notify, patch.object(
                api.chat_manager,'broadcast_to_match',AsyncMock()) as broadcast:
            a,b = await race(send)
            assert a==b and quest.await_count==notify.await_count==broadcast.await_count==1
        async with session() as db:
            assert (await db.scalars(select(ChatMessage).where(ChatMessage.match_id==mid))).one().client_message_id==key
        print('PASS concurrent chat retry and single effects')
        from web.services.academy import Action
        from database.models import AcademyProgress
        apply_lesson = next(route.endpoint for route in api.router.routes
                            if route.name == 'academy_action')
        async def lesson(db):
            data = await apply_lesson(Action(action='signup'), SimpleNamespace(id=102), db)
            return data['awarded']
        assert sorted(await race(lesson)) == [0, 5]
        async with session() as db:
            progress = await db.get(AcademyProgress, 102)
            assert progress.paid == [2] and not progress.premium_granted
        print('PASS concurrent Academy award once')
        from web.services.academy import GuideAction
        from fastapi import HTTPException
        guide = next(route.endpoint for route in api.router.routes if route.name == 'guide_action')
        async with session() as db:
            student = SimpleNamespace(id=102)
            await guide(GuideAction(topic='privacy', step=0, answer='visibility'), student, db)
        async def finish(db):
            try:
                res = await guide(GuideAction(topic='privacy', step=1, answer='block'), student, db)
                return res['awarded']
            except HTTPException as error:
                assert error.status_code == 409
                return 0
        assert sorted(await race(finish)) == [0,5]
        async with session() as db:
            assert (await db.get(AcademyProgress,102)).paid == [2,10]
        print('PASS concurrent guide completion once')
        from web.routers.admin.academy import analytics
        from datetime import datetime as event_clock, timezone as event_zone
        observed = event_clock.now(event_zone.utc)
        async with session() as db:
            summary = await analytics(db, observed.date(), observed.date(), observed)
            assert summary['total'] == 1 and summary['paid'] == 2
            assert summary['lessons'][2] == summary['lessons'][10] == 1
        print('PASS Academy analytics in PostgreSQL')
        await sessions()
    finally:
        await engine.dispose()


async def sessions():
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from web.routers import webapp

    app = FastAPI()
    app.include_router(webapp.router)

    def auth(uid):
        return {'Authorization': 'Bearer ' + webapp.create_student_token(uid)}

    first, second, other = auth(101), auth(101), auth(102)
    async with AsyncClient(transport=ASGITransport(app=app), base_url='https://test/api/webapp/') as client:
        assert (await client.get('sessions')).status_code == 401
        assert (await client.get('sessions', headers=second)).status_code == 200
        rows = (await client.get('sessions', headers=first)).json()['sessions']
        assert len(rows) == 2 and sum(row['current'] for row in rows) == 1
        target = next(row['id'] for row in rows if not row['current'])
        path = f'sessions/{target}/revoke'
        assert (await client.post(path, headers=other)).status_code == 404
        assert (await client.post(path, headers=first)).status_code == 200
        assert (await client.get('sessions', headers=second)).status_code == 401
        assert (await client.post('logout', headers=first)).status_code == 200
        assert (await client.get('sessions', headers=first)).status_code == 401
    print('PASS session ownership, revocation and logout')


if __name__ == '__main__':
    main()