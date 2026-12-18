from datetime import timedelta
import pytest
from sqlalchemy import literal
from scripts.test_skip_cooldown import deck  # noqa: F401
from database import crud
from database.models import Profile, User, SwipeAction


@pytest.mark.asyncio
@pytest.mark.parametrize('factor', ['tags', 'activity', 'school', 'major', 'year', 'new'])
async def test_personal_order(deck, monkeypatch, factor):
    db, clock = deck
    monkeypatch.setattr(crud, 'random_normalized', lambda: literal(0.5))
    viewer = await crud.get_profile(db, 1)
    candidate = await crud.get_profile(db, 2)
    user = await db.get(User, 2)
    db.add(User(id=3, is_active=True))
    db.add(Profile(user_id=3, name='Other', is_complete=True, avatar_file_id='photo', rating_score=1))
    await db.commit()
    clock.instant = candidate.first_completed_at + timedelta(days=14)
    if factor == 'tags':
        viewer.interest_ids, candidate.interest_ids = [2, 4], [4, 5]
    if factor == 'activity':
        user.last_active_at = clock.instant
    if factor == 'school':
        (await db.get(User, 1)).university_id = user.university_id = 17
    if factor == 'major':
        viewer.major, candidate.major = 'Физика', 'физика'
    if factor == 'year':
        viewer.year = candidate.year = 3
    if factor == 'new':
        candidate.first_completed_at = clock.instant
    await db.commit()
    assert (await crud.get_next_profile(db, 1, prepared=[3])).user_id == 2
    await crud.create_swipe(db, 3, 1, SwipeAction.like)
    assert (await crud.get_next_profile(db, 1)).user_id == 3


@pytest.mark.asyncio
async def test_first_completion_only(deck):
    db, _ = deck
    p = await crud.get_profile(db, 2)
    assert p.first_completed_at is not None
    old = p.first_completed_at - timedelta(days=12)
    p.first_completed_at = old
    p.is_complete = False
    await db.commit()
    p.is_complete = True
    p.name = 'Edited'
    await db.commit()
    assert p.first_completed_at == old


@pytest.mark.asyncio
async def test_jaccard_duplicate_tags_and_null(deck):
    from database.feed_rank import _interest_score
    from sqlalchemy import select
    db, _ = deck
    p = await crud.get_profile(db, 2)
    stmt = select(_interest_score([2, 4], True)).select_from(Profile).where(Profile.user_id == 2)
    for tags, score in [(None, 0), ([], 0), ([2, 2, 4], 25), ([2, 5], 25 / 3)]:
        p.interest_ids = tags
        await db.flush()
        assert await db.scalar(stmt) == pytest.approx(score)
