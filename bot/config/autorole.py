"""Automatic role assignment on join.

Static IDs live here and are always applied. The ``?autorole`` command stores
extra per-server IDs in the JSON store; both sources are merged.

``0`` means unset. Add more by extending the tuples.

    HUMAN_ROLE_ID = 1398123456789012345
    BOT_ROLE_ID = 1398123456789012346
"""

from __future__ import annotations

# One role each, the quick way.
HUMAN_ROLE_ID = 1546946163016470630
BOT_ROLE_ID = 1547012095579783298

# Extra roles, applied on top of the two above.
HUMAN_ROLE_IDS: tuple[int, ...] = ()
BOT_ROLE_IDS: tuple[int, ...] = ()

MAX_ROLES_PER_KIND = 10

# Look-back window past the last heartbeat, covering crashes and clock drift.
CATCHUP_BUFFER_SECONDS = 300
HEARTBEAT_SECONDS = 60


def configured_humans() -> tuple[int, ...]:
    ids = (HUMAN_ROLE_ID, *HUMAN_ROLE_IDS)
    return tuple(dict.fromkeys(role_id for role_id in ids if role_id))


def configured_bots() -> tuple[int, ...]:
    ids = (BOT_ROLE_ID, *BOT_ROLE_IDS)
    return tuple(dict.fromkeys(role_id for role_id in ids if role_id))
