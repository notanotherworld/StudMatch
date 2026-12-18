from datetime import timedelta
import pytest
from sqlalchemy import literal
from scripts.test_skip_cooldown import deck  # noqa: F401
from database import crud
from database.models import ModeEnum, User, Profile, SwipeAction


@pytest.mark.asyncio
@pytest.mark.parametrize('batch', [True, False])
async def test_rotation(deck, monkeypatch, batch):
    db, clock = deck
    monkeypatch.setattr(crud, 'random_normalized', lambda: literal(0.5))
    for i in range(3, 14):
        expiry = clock.instant + timedelta(days=1)
        db.add(User(id=i, is_active=True, boost_until=expiry if i in (4, 10) else None,
                    premium_until=expiry if i in (5, 11) else None))
        db.add(Profile(user_id=i, name=str(i), is_complete=True, avatar_file_id='photo', rating_score=10))
    await db.commit()
    for i in [3, 6, 9]:
        await crud.create_swipe(db, i, 1, SwipeAction.like)
    ids = [p.user_id for p in await crud.get_profile_batch(db, 1)] if batch else []
    for slot in range(0 if batch else 10):
        p = await crud.get_next_profile(db, 1, exclude_ids=ids, deck_offset=slot)
        ids.append(p.user_id)
    assert len(set(ids)) == 10
    assert {ids[0], ids[5]} <= {3, 6, 9}
    assert ids[2] in (4, 10) and ids[6] in (5, 11)
    assert not set(ids[1::2][:2]) & {3, 6, 9, 4, 10, 5, 11}


@pytest.mark.asyncio
async def test_reach_and_fallback(deck):
    db, _ = deck
    from database.feed_rank import record_delivery, delivery_count
    db.add(User(id=3, is_active=True))
    db.add(Profile(user_id=3, name='Third', is_complete=True, avatar_file_id='photo', rating_score=200))
    await db.commit()
    for _ in range(2):
        await record_delivery(db, 1, ModeEnum.dating, [3])
    assert await delivery_count(db, 1, ModeEnum.dating) == 1
    assert await delivery_count(db, 1, ModeEnum.career) == 0
    assert (await crud.get_next_profile(db, 1, deck_offset=3)).user_id == 2
    assert (await crud.get_next_profile(db, 1, exclude_ids={2}, deck_offset=1)).user_id == 3
