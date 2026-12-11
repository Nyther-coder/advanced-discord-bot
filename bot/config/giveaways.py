"""Giveaway settings.

Role bonuses are extra entries. ``ROLE_ENTRIES`` maps a role ID to how many
entries that role adds. A member with several bonus roles gets all of them when
``STACK_ROLE_ENTRIES`` is on; otherwise the single highest bonus applies.
Everyone starts with ``BASE_ENTRIES``.

The panel lists every configured role that exists in the server, with its entry
count. Role bonuses are copied onto a giveaway when the panel is posted, so
changing this file never alters a giveaway that is already running. Changes
need a restart.
"""

from __future__ import annotations

ENABLED = True

# role ID -> extra entries
ROLE_ENTRIES: dict[int, int] = {
    1546929520525709373 : 10,
    1555448941036699669 : 5,
    1555448773025464360 : 2
}

BASE_ENTRIES = 1
STACK_ROLE_ENTRIES = False

# Builder limits.
DEFAULT_DURATION_SECONDS = 60 * 60
MAX_DURATION_SECONDS = 30 * 24 * 60 * 60
DEFAULT_WINNERS = 1
MAX_WINNERS = 20
MAX_PRIZE_LENGTH = 200
MAX_DESCRIPTION_LENGTH = 1000
BUILDER_TTL_SECONDS = 30 * 60


def configured_bonuses() -> dict[int, int]:
    """Positive, integer role bonuses only, keeping config order."""
    bonuses: dict[int, int] = {}
    for raw_role_id, raw_entries in ROLE_ENTRIES.items():
        try:
            role_id = int(raw_role_id)
            entries = int(raw_entries)
        except (TypeError, ValueError):
            continue
        if role_id > 0 and entries > 0:
            bonuses[role_id] = entries
    return bonuses


def base_entries() -> int:
    try:
        return max(0, int(BASE_ENTRIES))
    except (TypeError, ValueError):
        return 0
