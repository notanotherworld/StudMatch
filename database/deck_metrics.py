import hashlib
import hmac
import secrets
import time
from datetime import datetime, timedelta, timezone
from statistics import median
from sqlalchemy import select, func, union_all
from .models import CardView, FirstMatch, Match, User, ModeEnum


def sign(secret, viewer, body):
    return hmac.new(secret.encode(), f'view:v1:{viewer}:{body}'.encode(), hashlib.sha256).hexdigest()


def ticket(secret, viewer, candidate, mode):
    body = f'{secrets.token_hex(16)}:{candidate}:{mode.value}:{int(time.time())}'
    return body + ':' + sign(secret, viewer, body)


async def register(db, secret, viewer, token):
    body, _, mac = token.rpartition(':')
    if not mac.isascii() or not hmac.compare_digest(mac, sign(secret, viewer, body)):
        return False
    event_id, candidate, mode, issued = body.split(':')
    if not 0 <= time.time() - int(issued) <= 86400 or mode not in ('dating', 'career'):
        return False
    if db.get_bind().dialect.name == 'sqlite':
        from sqlalchemy.dialects.sqlite import insert
    else:
        from sqlalchemy.dialects.postgresql import insert
    inserted = await db.execute(insert(CardView).values(id=event_id, viewer_id=viewer, mode=mode,
                                            candidate_id=int(candidate)).on_conflict_do_nothing())
    if inserted.rowcount == 1:
        from services.growth import activity
        await activity(db, viewer, datetime.now(timezone.utc))
    await db.commit()
    return True


MSK = timezone(timedelta(hours=3))


async def report(db, mode: ModeEnum, days):
    start = datetime.now(MSK).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days-1)
    start = start.astimezone(timezone.utc)
    sqlite = db.get_bind().dialect.name == 'sqlite'
    def day(column):
        return func.date(column, '+3 hours') if sqlite else func.date(func.timezone('Europe/Moscow', column))
    view_day = day(CardView.seen_at)
    counts = dict((await db.execute(select(view_day, func.count()).where(
        CardView.mode == mode.value, CardView.seen_at >= start).group_by(view_day))).all())
    unique = await db.scalar(select(func.count()).select_from(select(CardView.viewer_id, CardView.candidate_id)
        .where(CardView.mode == mode.value, CardView.seen_at >= start).distinct().subquery()))
    # Include existing pairs and preserve first milestones even after later unmatching.
    events = union_all(select(FirstMatch.user_id.label('uid'), FirstMatch.matched_at.label('stamp')).where(
        FirstMatch.mode == mode.value), *(select(col, Match.created_at).where(
        Match.mode == mode, Match.project_id.is_(None)) for col in (Match.user1_id, Match.user2_id))).subquery()
    first = select(events.c.uid, func.min(events.c.stamp).label('stamp')).group_by(events.c.uid).subquery()
    rows = await db.execute(select(first.c.stamp, User.created_at).join_from(first, User, User.id == first.c.uid)
        .where(first.c.stamp >= start, first.c.stamp >= User.created_at, User.is_fake.is_not(True)))
    elapsed, milestones = [], {}
    for stamp, created in rows:
        key = str(stamp.replace(tzinfo=timezone.utc).astimezone(MSK).date() if not stamp.tzinfo else stamp.astimezone(MSK).date())
        milestones[key] = milestones.get(key, 0) + 1
        elapsed.append((stamp - created).total_seconds() / 60)
    views = {str(k): v for k, v in counts.items()}
    dates = [(start.astimezone(MSK) + timedelta(days=i)).date() for i in range(days)]
    return dict(unique=unique, views=sum(views.values()), people=len(elapsed),
                median=round(median(elapsed), 1) if elapsed else None,
                days=[dict(label=d.strftime('%d.%m'), views=views.get(str(d), 0),
                           people=milestones.get(str(d), 0)) for d in dates])
