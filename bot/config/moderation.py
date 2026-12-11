"""Moderation wiring: role IDs, log channel, thresholds, timeout limits.

JAIL_ROLE_ID / MOD_LOG_CHANNEL_ID / WARN_CHANNEL_ID are the only values edited
here. Set any of them to 0 to leave that feature unconfigured.

Mutes use Discord's native timeout — no role involved.
"""

from __future__ import annotations

JAIL_ROLE_ID = 1564178519125270609
MOD_LOG_CHANNEL_ID = 1555278357694775307

# Where the bot pings a user when their DMs are closed.
WARN_CHANNEL_ID = 1546965344638210048

DEFAULT_MUTE_SECONDS = 7 * 24 * 3600

# Discord refuses timeouts longer than 28 days.
MAX_TIMEOUT_SECONDS = 28 * 24 * 3600
MAX_DURATION_SECONDS = 365 * 24 * 3600

# --- warnings -------------------------------------------------------------
WARN_EXPIRY_SECONDS = 2 * 24 * 3600      # a warning falls off after 2 days
WARN_MUTE_AT = 3                         # more than 2 active warnings
WARN_MUTE_SECONDS = 24 * 3600            # -> 1 day timeout
WARN_JAIL_AT = 5                         # 5 active warnings
WARN_JAIL_SECONDS = 3 * 24 * 3600        # -> 3 day jail

# Private message the target explaining what happened. Moderator name is never sent.
DM_ON_ACTION = True
