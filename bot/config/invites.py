"""Join and leave tracking with invite attribution.

Set ``LOG_CHANNEL_ID`` to the channel that should receive the join and leave
cards. ``0`` means unset, which keeps the tracker idle. The bot needs
**Manage Server** to read guild invites and **Send Messages** in the log
channel. Changing any value requires a restart.
"""

from __future__ import annotations

ENABLED = True

# Where join and leave cards are posted.
LOG_CHANNEL_ID =1555278669130367066
# Bots usually join through OAuth, not an invite. Keep this off to avoid noise.
TRACK_BOTS = False
