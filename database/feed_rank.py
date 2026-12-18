"""Soft ranking signals; hard eligibility is handled by get_next_profile."""
from collections import OrderedDict
from time import monotonic
from datetime import timedelta
from sqlalchemy import case, func, select, literal, union_all
from .feed_policy import DEFAULT, ROTATION
from .models import User, Profile, DeckDelivery
from .campuses import _fold, _major_column


def _recency(column, now, tiers):
    return case(*((column >= now - timedelta(minutes=minutes), points)
                  for minutes, points in tiers), else_=0)


def _interest_score(tags, sqlite):
    # One correlated aggregate; ignore duplicate tags on both sides.
    values = (func.json_each(Profile.interest_ids).table_valued('value') if sqlite else
              func.unnest(Profile.interest_ids).table_valued('value').render_derived())
    value = values.c.value
    common = func.count(value.distinct()).filter(value.in_(tags))
    union = func.count(value.distinct()) + len(tags) - common
    return select(25.0 * common / union).select_from(values).correlate(Profile).scalar_subquery()


async def personal_score(db, viewer, now, policy=DEFAULT):
    active = _recency(User.last_active_at, now, [(15, 20), (60, 18), (360, 16), (1440, 14),
                                                (4320, 10), (10080, 6), (20160, 2)])
    fresh = _recency(Profile.first_completed_at, now, [(360, 10), (1440, 8), (4320, 5), (10080, 2)])
    score = case((User.is_fake.is_(True), 0), else_=active * (policy['active'] / 20) + fresh * (policy['fresh'] / 10))
    if viewer is None:
        return score
    school = select(User.university_id).where(User.id == viewer.user_id).correlate(None).scalar_subquery()
    score += case((User.university_id == school, policy['school']), else_=0)
    if viewer.major and viewer.major.strip():
        score += case(((await _major_column(db)) == _fold(viewer.major), policy['major']), else_=0)
    if viewer.year:
        score += case((Profile.year == viewer.year, policy['year']), else_=0)
    tags = sorted(set(viewer.interest_ids or []))
    if tags:
        score += _interest_score(tags, db.get_bind().dialect.name == 'sqlite') * (policy['tags'] / 25)
    return score


async def delivery_count(db, viewer_id, mode):
    return await db.scalar(select(func.count()).select_from(DeckDelivery).where(
        DeckDelivery.viewer_id == viewer_id, DeckDelivery.mode == mode.value))


async def record_delivery(db, viewer_id, mode, ids):
    if not ids:
        return
    if db.get_bind().dialect.name == 'sqlite':
        from sqlalchemy.dialects.sqlite import insert
    else:
        from sqlalchemy.dialects.postgresql import insert
    rows = [dict(viewer_id=viewer_id, mode=mode.value, candidate_id=uid) for uid in set(ids)]
    await db.execute(insert(DeckDelivery).values(rows).on_conflict_do_nothing())
    await db.commit()


def rotation_order(position, mode, now, priority, random_value, rotation=ROTATION):
    slot = rotation[position % len(ROTATION)]
    boosted = User.boost_until > now
    premium = User.premium_until > now
    return _order(slot, priority, boosted, premium, random_value, _reach(mode))


def _reach(mode):
    return select(func.count()).select_from(DeckDelivery).where(
        DeckDelivery.candidate_id == Profile.user_id, DeckDelivery.mode == mode.value
    ).correlate(Profile).scalar_subquery()


def _order(slot, priority, boosted, premium, random_value, reach):
    organic = (priority == 2) & (boosted.is_not(True)) & (premium.is_not(True))
    if slot == 'incoming':
        return [priority.desc()]
    if slot in ('boost', 'premium'):
        paid = boosted if slot == 'boost' else premium
        return [case((paid & (priority == 2), 1), else_=0).desc(), priority.desc()]
    if slot == 'random':
        return [case((priority == 2, 1), else_=0).desc(), random_value.desc()]
    if slot == 'reach':
        return [case((priority == 2, 1), else_=0).desc(), reach.asc()]
    return [case((organic, 1), else_=0).desc(), priority.desc()]


# Per-process, bounded cache of tie-breakers. Never cache eligibility or private fields.

_hints = OrderedDict()


def _cached_ids(key):
    entry = _hints.get(key)
    if entry and entry[0] > monotonic():
        return entry[1]
    _hints.pop(key, None)
    return ()


async def batch_ids(db, viewer_id, mode, now, position, priority, score, conditions, random_value, rotation=ROTATION):
    key = (viewer_id, mode)
    cached = _cached_ids(key)
    # Compute expensive eligibility, affinity and reach only once, without photos or bios.
    pool = (select(Profile.user_id.label('uid'), priority.label('tier'), score.label('score'),
                   User.email_verified.label('verified'), (User.boost_until > now).label('boosted'),
                   (User.premium_until > now).label('premium'), _reach(mode).label('reach'),
                   random_value.label('jitter'))
            .select_from(Profile).join(User, Profile.user_id == User.id).where(*conditions)
            .cte('eligible').prefix_with('MATERIALIZED', dialect='postgresql'))
    p = pool.c
    tie = [p.score.desc(), p.verified.desc()]
    if cached:
        tie.append(case({uid: n for n, uid in enumerate(cached)}, value=p.uid, else_=10))
    tie.extend([p.jitter.desc(), p.uid])
    # Ten best IDs per category suffice: at most nine can have been taken earlier.
    branches = []
    for slot in dict.fromkeys(rotation):
        order = _order(slot, p.tier, p.boosted, p.premium, p.jitter, p.reach) + tie
        top = select(p.uid, func.row_number().over(order_by=order).label('pos')).order_by(*order).limit(10).subquery()
        branches.append(select(literal(slot).label('slot'), top.c.uid, top.c.pos))
    choices = {slot: [] for slot in rotation}
    for slot, uid, pos in await db.execute(union_all(*branches)):
        choices[slot].append((pos, uid))
    ids = []
    for n in range(10):
        slot = rotation[(position + n) % len(ROTATION)]
        uid = next((uid for _, uid in sorted(choices[slot]) if uid not in ids), None)
        if uid is None:
            break
        ids.append(uid)
    _hints[key] = (monotonic() + 30, tuple(ids))
    _hints.move_to_end(key)
    if len(_hints) > 1024:
        _hints.popitem(last=False)
    return ids
