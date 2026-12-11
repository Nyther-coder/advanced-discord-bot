"""Automatic roles for server boosters.

Set the role IDs below. ``0`` means "not set" and is skipped, so you only fill
in the rewards you actually want::

    BOOST_ROLE_IDS = {
        1: 1398123456789012345,  # first boost
        2: 1398123456789012346,  # second boost
    }

IDs apply in every server, like the autorole and leveling configs.

Discord only reports whether a member is currently boosting
(``premium_since``); it does not expose how many boosts a member has. The bot
therefore counts boost starts per member. The ``2`` role is for the member's
second boost start (normally after they stopped and boosted again), not for
two boosts held at the same time.

``STACK_BOOST_ROLES`` keeps the lower role when a member reaches a higher one.
With ``False`` the newer role replaces the older one.

``REMOVE_ON_UNBOOST`` removes the configured roles when the member stops
boosting. The boost count is kept, so boosting again restores the right role.
"""

from __future__ import annotations

ENABLED = True

# boost number -> role ID. 0 means unset.
BOOST_ROLE_IDS: dict[int, int] = {
    1: 1546929520525709373,
    2: 0,
}

STACK_BOOST_ROLES = True
REMOVE_ON_UNBOOST = True
ROLE_REASON = "Server boost reward"


def configured_rewards() -> tuple[tuple[int, int], ...]:
    """Every configured boost level as (boost number, role ID), sorted."""
    return tuple(
        (int(level), int(role_id))
        for level, role_id in sorted(BOOST_ROLE_IDS.items())
        if role_id
    )


def managed_role_ids() -> set[int]:
    """All role IDs this system may add or remove."""
    return {role_id for _, role_id in configured_rewards()}


def reward_for_count(count: int) -> tuple[int, int]:
    """Newest configured reward at or below ``count`` as (boost, role ID)."""
    best_level = 0
    best_role = 0
    for level, role_id in configured_rewards():
        if level <= count:
            best_level = level
            best_role = role_id
    return best_level, best_role


def desired_role_ids(count: int) -> set[int]:
    """Roles a member should hold after ``count`` boost starts."""
    if not BOOST_ROLE_IDS:
        return set()
    if STACK_BOOST_ROLES:
        return {
            role_id
            for level, role_id in configured_rewards()
            if level <= count
        }
    _, role_id = reward_for_count(count)
    return {role_id} if role_id else set()
