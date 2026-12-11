"""Emoji-only channels.

Messages in the channels below must contain only emoji and whitespace. Custom
emoji, flags, keycaps, skin tones, and joined emoji sequences all count. Any
other message is deleted. Bots and webhooks are exempt by default so channel
feeds and bot notices keep working.

Set ``CHANNEL_IDS`` to the channels that should be enforced. Threads under a
configured channel are enforced too. Empty means the feature is idle. Changing
any value requires a restart.
"""

from __future__ import annotations

ENABLED = True

# Parent channels, forum channels, or threads to enforce.
CHANNEL_IDS: tuple[int, ...] = (1555257756708245554,1555257909510934599,1555258162754617447)

# One DM per member/channel/cooldown window. Set false to delete silently.
WARN_IN_DM = True
WARN_COOLDOWN_SECONDS = 60

# Feeds and bot notices should not be deleted.
IGNORE_BOTS = True
IGNORE_WEBHOOKS = True


def configured_channels() -> tuple[int, ...]:
    return tuple(dict.fromkeys(int(channel_id) for channel_id in CHANNEL_IDS if channel_id))
