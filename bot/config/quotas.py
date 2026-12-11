"""Staff activity quotas.

Two quotas are tracked per configured staff role:

* messages — normal messages a staff member sends in the server.
* moderation — warn, mute, jail, and kick actions against members.

Both use one shared period. At each period boundary the previous period is
checked, failures are optionally sent by DM, and counts reset.

``STAFF_ROLE_ID`` is the quick single-role option; ``STAFF_ROLE_IDS`` adds more.
Any configured role counts as staff. ``0`` means unset.

The period is anchored at Monday 2024-01-01 00:00 UTC. ``PERIOD_HOURS = 24``
checks daily at ``CHECK_HOUR_UTC``; ``168`` checks weekly on Monday at that hour.

Message quota ignores bot/webhook/DM messages and, by default, prefix commands.
Attachments and stickers still count when the text is short.

Moderation quota counts one action per command. A warning that automatically
mutes or jails still counts as one warning, not three actions.
"""

from __future__ import annotations

ENABLED = True

# Quick single role, then extra roles. 0 means unset.
STAFF_ROLE_ID = 1555279806910828735
STAFF_ROLE_IDS: tuple[int, ...] = ()


def configured_staff_roles() -> tuple[int, ...]:
    ids = (STAFF_ROLE_ID, *STAFF_ROLE_IDS)
    return tuple(dict.fromkeys(int(role_id) for role_id in ids if role_id))


# --- shared period ---------------------------------------------------------
# Boundaries are UTC. Keep PERIOD_HOURS at or above 1.
PERIOD_HOURS = 24
CHECK_HOUR_UTC = 0  # 0-23; 2024-01-01 was a Monday, so 168 hours = weekly Monday

# --- message quota ---------------------------------------------------------
MESSAGE_QUOTA_ENABLED = True
MESSAGE_QUOTA_REQUIRED = 25
MESSAGE_QUOTA_IGNORE_PREFIX = True
MESSAGE_QUOTA_IGNORE_CHANNEL_IDS: tuple[int, ...] = ()
MESSAGE_QUOTA_MIN_LENGTH = 1

# --- moderation quota ------------------------------------------------------
# Counted commands: warn, mute, jail, kick.
MODERATION_QUOTA_ENABLED = False
MODERATION_QUOTA_REQUIRED = 3

# --- delivery --------------------------------------------------------------
DM_ON_FAILURE = True
