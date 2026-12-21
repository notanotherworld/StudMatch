import pytest


@pytest.mark.parametrize(
    "profile,verified,days,expected",
    [
        (False, True, 5, (0, 0, 0, 0)),
        (True, False, 0, (10, 0, 15, 0)),
        (True, True, 2, (25, 0, 25, 0)),
        (True, True, 3, (50, 0, 25, 1)),
        (True, True, 30, (50, 0, 25, 1)),
    ],
)
def test_preview(profile, verified, days, expected):
    from services.referral_preview import preview

    args = {"profile": profile, "verified": verified, "active_days": days}
    assert preview(**args) == preview(**args) == expected


def test_legacy_and_invalid():
    from services.referral_preview import preview

    for flag in ("already_rewarded", "self_invite", "excluded"):
        assert preview(profile=True, verified=True, active_days=3, **{flag: True}) == (
            0,
            0,
            0,
            0,
        )
    with pytest.raises(ValueError):
        preview(profile=True, verified=True, active_days=-1)
