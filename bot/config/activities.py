"""Rotating bot status messages.

The bot shows one custom status from ``ACTIVITIES`` at a time and moves to the
next entry on an interval. Edit the tuple below; changes need a restart.

Discord limits a custom status to 128 characters. Longer entries are shortened
when they are shown, not in this file.
"""

from __future__ import annotations

ENABLED = True

# Seconds between status changes. Presence updates are rate limited, so this is
# clamped to at least 20 seconds.
INTERVAL_SECONDS = 20

ACTIVITIES = (
    "Did you know that Waffel and Nyther are the GOATS of the server",
    "Did you know that Soul's Empire is the best server out there",
    "Moderating Members",
    "Touching grass is optional btw",
    "I use Arch btw",
)

MAX_ACTIVITY_LENGTH = 128


def interval_seconds() -> int:
    try:
        seconds = int(INTERVAL_SECONDS)
    except (TypeError, ValueError):
        return 45
    return max(20, min(3600, seconds))


def configured() -> tuple[str, ...]:
    """Non-empty status texts, in the order they should rotate."""
    items: list[str] = []
    for entry in ACTIVITIES:
        if not isinstance(entry, str):
            continue
        text = entry.strip()
        if text:
            items.append(text)
    return tuple(items)


def activity_at(index: int) -> str | None:
    items = configured()
    if not items:
        return None
    return items[index % len(items)]


def clip(text: str) -> str:
    if len(text) <= MAX_ACTIVITY_LENGTH:
        return text
    return text[: MAX_ACTIVITY_LENGTH - 1].rstrip() + "…"
