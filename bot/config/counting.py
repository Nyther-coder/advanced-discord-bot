"""Counting channel settings.

The bot watches one channel. Members count upward starting at 1. A correct
number gets a reaction; a wrong number, or the same member counting twice in a
row, resets the count to 0 and posts the expected number.

The count is stored per channel, so changing ``CHANNEL_ID`` starts a fresh
count instead of continuing an unrelated one. Changes need a restart.
"""

from __future__ import annotations

ENABLED = True

# Channel ID to watch. Set this to your counting channel.
CHANNEL_ID = 1546960275134095380

# Unicode emoji, or a custom emoji in <:name:id> form.
REACTION = "✅"
