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


# Proposed rewards for verified active friends, NOT for registration badges.
_MILESTONES = (
    (1, "superlikes", 1),
    (3, "credits", 30),
    (5, "premium_days", 3),
    (10, "premium_days", 7),
    (25, "premium_days", 14),
    (50, "premium_days", 30),
    (100, "premium_days", 60),
)


def milestones(active: int, claimed: set[int]) -> tuple[tuple[int, str, int], ...]:
    """Preview unclaimed tiers without mutating accounts or the supplied claim set."""
    if type(active) is not int or active < 0:
        raise ValueError("Expected nonnegative active count")
    return tuple(
        row for row in _MILESTONES if row[0] <= active and row[0] not in claimed
    )
