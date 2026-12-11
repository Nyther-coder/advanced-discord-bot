"""One icon per moderation action, shared by DMs and the mod log."""

from __future__ import annotations


def is_clear(action: str) -> bool:
    lowered = action.lower()
    return any(
        word in lowered
        for word in ("lifted", "expired", "ended", "removed", "released", "unlock", "unmute")
    )


def icon_for(action: str) -> str:
    lowered = action.lower()
    if "unmute" in lowered or "mute lifted" in lowered:
        return "speaker"
    if "jail lifted" in lowered:
        return "dove"
    if any(
        word in lowered
        for word in ("expired", "ended", "lifted", "removed", "released")
    ):
        return "dove"
    if "unlock" in lowered:
        return "unlocked"
    if "lock" in lowered:
        return "locked"
    if "kick" in lowered:
        return "boot"
    if "warn" in lowered:
        return "warn"
    if "mute" in lowered or "timeout" in lowered:
        return "mute"
    if "jail" in lowered:
        return "chains"
    if "role" in lowered:
        return "tag"
    return "shield"
