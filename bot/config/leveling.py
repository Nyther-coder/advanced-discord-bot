"""Leveling: XP curve, chat/voice rewards, and per-level role IDs.

``LEVEL_ROLES`` is the map you edit. The key is the level, the value is the
role ID handed out when a member reaches it. A ``0`` value means "not set" and
is skipped, so you only fill in the rewards you actually want::

    LEVEL_ROLES = {
        5:  1398123456789012345,
        10: 1398123456789012346,
    }

IDs apply in every server, like the autorole config. Add one line per level if
you want a reward at every single level.

When ``STACK_ROLES`` is True a member keeps every reward they have earned. When
False they only keep the newest one and older level roles are removed.

The bot needs **Manage Roles**, and its own top role must sit above every reward
role, or the role is skipped instead of crashing leveling.

The XP needed to go from level N to N+1 is ``BASE_XP + N * XP_STEP``.
"""

from __future__ import annotations

ENABLED = True

# --- XP curve --------------------------------------------------------------
BASE_XP = 250
XP_STEP = 100
MAX_LEVEL = 100

# --- chat rewards ----------------------------------------------------------
XP_MIN = 15
XP_MAX = 25
MESSAGE_COOLDOWN_SECONDS = 60  # one XP drop per member per minute
MIN_MESSAGE_LENGTH = 3         # shorter messages earn nothing
BONUS_ATTACHMENT_XP = 10       # messages with a file or image
BONUS_REPLY_XP = 5             # replies to another message

# --- voice rewards ---------------------------------------------------------
# Deafened or muted members earn nothing so voice idling does not farm XP.
VOICE_XP_PER_MINUTE = 10
VOICE_IGNORE_AFK_CHANNEL = True

# --- level rewards ---------------------------------------------------------
# level -> role ID. 0 means the level has no role yet.
LEVEL_ROLES: dict[int, int] = {
    5: 0,
    10: 1555448773025464360,
    20: 1560808710253576403,
    30: 1555448827002101790,
    40: 1560808780013240320,
    50: 1560808773558341714,
    60: 1560808936402198668,
    70: 1560808984477180024,
    80: 1555448889581113414,
    90: 1560809045827256460,
    100: 1555448941036699669,
}
STACK_ROLES = True
ROLE_REASON = "Level reward"

# --- announcements ---------------------------------------------------------
ANNOUNCE_LEVEL_UP = True
# 0 posts the level-up in the channel where it happened (voice falls back to
# the server's system channel).
ANNOUNCE_CHANNEL_ID = 1546965344638210048

# --- exclusions ------------------------------------------------------------
IGNORE_CHANNEL_IDS: tuple[int, ...] = ()
IGNORE_ROLE_IDS: tuple[int, ...] = ()
IGNORE_PREFIX_COMMANDS = True


def xp_to_next(level: int) -> int:
    """XP required to move from ``level`` to the next one."""
    if level >= MAX_LEVEL:
        return 0
    return BASE_XP + max(0, level) * XP_STEP


def total_xp_for_level(level: int) -> int:
    """Cumulative XP needed to reach ``level`` from zero."""
    level = max(0, min(int(level), MAX_LEVEL))
    return level * BASE_XP + XP_STEP * (level * (level - 1)) // 2


def level_for_xp(xp: int) -> int:
    """Highest level fully covered by ``xp``."""
    xp = max(0, int(xp))
    level = 0
    while level < MAX_LEVEL and xp >= total_xp_for_level(level + 1):
        level += 1
    return level


def xp_into_level(xp: int) -> int:
    """XP earned since the last level-up."""
    level = level_for_xp(xp)
    return max(0, int(xp)) - total_xp_for_level(level)


def reward_for_level(level: int) -> tuple[int, int]:
    """Newest configured reward at or below ``level`` as (threshold, role_id)."""
    best_level = 0
    best_role = 0
    for threshold, role_id in sorted(LEVEL_ROLES.items()):
        if threshold <= level and role_id:
            best_level = int(threshold)
            best_role = int(role_id)
    return best_level, best_role


def role_for_level(level: int) -> int:
    """Role ID earned at ``level``, or 0 when nothing is configured yet."""
    return reward_for_level(level)[1]


def next_reward(level: int) -> tuple[int, int]:
    """First configured reward above ``level`` as (threshold, role_id)."""
    for threshold, role_id in sorted(LEVEL_ROLES.items()):
        if threshold > level and role_id:
            return int(threshold), int(role_id)
    return 0, 0


def configured_rewards() -> tuple[tuple[int, int], ...]:
    """Every level that has a real role ID, sorted by level."""
    return tuple(
        (int(level), int(role_id))
        for level, role_id in sorted(LEVEL_ROLES.items())
        if role_id
    )


def managed_role_ids() -> set[int]:
    """All role IDs this system may add or remove."""
    return {int(role_id) for role_id in LEVEL_ROLES.values() if role_id}
