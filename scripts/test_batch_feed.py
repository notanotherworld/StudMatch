import pytest
from sqlalchemy import event
from scripts.test_skip_cooldown import deck  # noqa: F401
from database import crud
from database.models import ModeEnum, User, Profile, SwipeAction


@pytest.mark.asyncio
async def test_batch_reads_and_cache(deck):
    db, clock = deck
    for uid in range(3, 25):
        db.add(User(id=uid, is_active=True))
        db.add(Profile(user_id=uid, name=str(uid), is_complete=True, avatar_file_id='photo', interest_ids=[1, 2]))
    (await crud.get_profile(db, 1)).interest_ids = [2]
    await db.commit()
    reads = []
    event.listen(db.get_bind(), 'before_cursor_execute',
                 lambda conn, cur, sql, *args: reads.append(sql) if sql.startswith(('SELECT', 'WITH')) else None)
    async def page():
        return await crud.get_profile_batch(db, 1, ModeEnum.dating)
    rows = await page()
    assert len({p.user_id for p in rows}) == 10
    assert all(p.user.privacy is None and p.user.university is None for p in rows)
    print('reads:', len(reads))
    assert len(reads) <= 4
    from database.feed_rank import _cached_ids
    assert _cached_ids((1, ModeEnum.dating)) == tuple(p.user_id for p in rows)
    rows[0].is_visible = False
    await db.commit()
    await crud.create_swipe(db, 1, rows[1].user_id, SwipeAction.skip)
    ids = {p.user_id for p in await page()}
    assert not ids.intersection(p.user_id for p in rows[:2])
    review = await crud.get_profile_batch(db, 1, ModeEnum.dating, skipped_only=True)
    assert [p.user_id for p in review] == [rows[1].user_id]
