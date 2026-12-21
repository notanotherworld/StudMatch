"""Search filter contracts across old profiles and partial Mini App writes."""
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from database.models import Profile, User
from web.routers.webapp import WebAppFiltersRequest as Filters, webapp_get_filters, webapp_save_filters


def test_defaults():
    assert (Filters().min_age, Filters().max_age) == (18, 60)
    columns = Profile.__table__.c
    assert (columns.filter_min_age.default.arg, columns.filter_max_age.default.arg) == (18, 60)


@pytest.mark.parametrize("ages", [(17, 30), (18, 61), (30, 29), (18.5, 24), ("18", 25), (None, 60)])
def test_bad_age(ages):
    with pytest.raises(ValidationError):
        Filters(min_age=ages[0], max_age=ages[1])


@pytest.mark.asyncio
@pytest.mark.parametrize("low,high,expected", [(None,None,(18,60)), (17,30,(18,60)), (16,35,(18,60)),
                                               (18,30,(18,30)), (19,35,(19,35)), (17,26,(18,26))])
async def test_read_legacy_without_rewriting(low, high, expected):
    profile = Profile(filter_min_age=low, filter_max_age=high)
    result = await webapp_get_filters(User(profile=profile), AsyncMock())
    assert (result["min_age"], result["max_age"]) == expected
    assert (profile.filter_min_age, profile.filter_max_age) == (low, high)


@pytest.mark.asyncio
async def test_partial_update():
    profile = Profile(filter_min_age=21, filter_max_age=32, filter_min_year=2, filter_max_year=5,
                      target_gender="male", filter_major="IT", filter_university_id=123)
    user, db = User(profile=profile), AsyncMock()
    await webapp_save_filters(Filters(max_age=60, min_year=3), user, db)
    assert (profile.filter_min_age, profile.filter_max_age, profile.filter_max_year) == (21, 60, 5)
    assert (profile.target_gender, profile.filter_major, profile.filter_university_id) == ("male", "IT", 123)
    with pytest.raises(HTTPException) as exc:
        await webapp_save_filters(Filters(max_age=20, years=[4]), user, db)
    assert exc.value.status_code == 422 and profile.filter_min_year == 3
    await webapp_save_filters(Filters(min_age=60), user, db)
    assert profile.filter_min_age == profile.filter_max_age == 60
