"""Offline comparison only. Never apply these cumulative totals as incremental grants."""

from typing import NamedTuple


class Rewards(NamedTuple):
    inviter_credits: int
    inviter_superlikes: int
    student_credits: int
    student_superlikes: int


CURRENT_FULL = Rewards(50, 3, 30, 0)


def preview(
    *,
    profile: bool,
    verified: bool,
    active_days: int,
    already_rewarded: bool = False,
    self_invite: bool = False,
    excluded: bool = False,
) -> Rewards:
    """One direct invitation. Days are distinct qualifying dates, not launches."""
    if type(active_days) is not int or active_days < 0:
        raise ValueError("Expected nonnegative distinct day count")
    if not profile or already_rewarded or self_invite or excluded:
        return Rewards(0, 0, 0, 0)
    if not verified:
        return Rewards(10, 0, 15, 0)
    if active_days < 3:
        return Rewards(25, 0, 25, 0)
    return Rewards(50, 0, 25, 1)
