"""Persistent rolling counters for anti-nuke actions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from bot.lib.store import Store

NAMESPACE = "security:antinuke:counters"


def _int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _raw(store: Store) -> dict[str, Any]:
    data = store.read(NAMESPACE, {"guilds": {}})
    guilds = data.get("guilds")
    return {"guilds": guilds if isinstance(guilds, dict) else {}}


@dataclass(frozen=True, slots=True)
class CountResult:
    count: int
    limit: int
    window: int
    duplicate: bool = False
    warning: bool = False
    threshold: bool = False


def _bucket(
    data: dict[str, Any],
    guild_id: int,
    trigger: str,
    user_id: int,
) -> dict[str, Any]:
    guilds = data["guilds"]
    guild = guilds.setdefault(str(guild_id), {})
    if not isinstance(guild, dict):
        guild = {}
        guilds[str(guild_id)] = guild
    triggers = guild.setdefault(trigger, {})
    if not isinstance(triggers, dict):
        triggers = {}
        guild[trigger] = triggers
    bucket = triggers.setdefault(str(user_id), {})
    if not isinstance(bucket, dict):
        bucket = {}
        triggers[str(user_id)] = bucket
    if not isinstance(bucket.get("events"), list):
        bucket["events"] = []
    if not isinstance(bucket.get("handled"), list):
        bucket["handled"] = []
    if not isinstance(bucket.get("warned"), bool):
        bucket["warned"] = False
    return bucket


def _prune(bucket: dict[str, Any], cutoff: float) -> int:
    raw = bucket.get("events")
    events = [
        item
        for item in (raw if isinstance(raw, list) else [])
        if isinstance(item, dict) and _float(item.get("at")) >= cutoff
    ]
    bucket["events"] = events
    return len(events)


def record(
    store: Store,
    guild_id: int,
    trigger: str,
    user_id: int,
    event_key: str,
    *,
    limit: int,
    window: int,
    now: float,
) -> CountResult:
    """Add one event and return the resulting decision.

    A duplicate event key is ignored. Reaching the threshold clears the bucket
    so a punished user starts a fresh window instead of re-triggering on the
    next event.
    """
    data = _raw(store)
    bucket = _bucket(data, guild_id, trigger, user_id)
    cutoff = now - max(1, window)
    count = _prune(bucket, cutoff)
    events = bucket["events"]

    handled = [
        str(key) for key in bucket.get("handled", []) if isinstance(key, str)
    ]
    if event_key in handled or any(str(item.get("key")) == event_key for item in events):
        store.write(NAMESPACE, data)
        return CountResult(
            count=count,
            limit=limit,
            window=window,
            duplicate=True,
        )

    events.append({"at": now, "key": event_key})
    count = len(events)

    if count >= limit:
        bucket["handled"] = (handled + [str(item.get("key")) for item in events])[-500:]
        bucket["events"] = []
        bucket["warned"] = False
        store.write(NAMESPACE, data)
        return CountResult(count=count, limit=limit, window=window, threshold=True)

    if count < limit - 1:
        bucket["warned"] = False
    warning = count == limit - 1 and not bucket["warned"]
    if warning:
        bucket["warned"] = True
    store.write(NAMESPACE, data)
    return CountResult(count=count, limit=limit, window=window, warning=warning)


def current(
    store: Store,
    guild_id: int,
    trigger: str,
    user_id: int,
    *,
    window: int,
    now: float,
) -> int:
    data = _raw(store)
    guild = data["guilds"].get(str(guild_id), {})
    if not isinstance(guild, dict):
        return 0
    triggers = guild.get(trigger, {})
    if not isinstance(triggers, dict):
        return 0
    bucket = triggers.get(str(user_id), {})
    if not isinstance(bucket, dict):
        return 0
    return _prune(bucket, now - max(1, window))


def clear(store: Store, guild_id: int, trigger: str, user_id: int) -> None:
    data = _raw(store)
    guild = data["guilds"].get(str(guild_id), {})
    if not isinstance(guild, dict):
        return
    triggers = guild.get(trigger, {})
    if not isinstance(triggers, dict):
        return
    triggers.pop(str(user_id), None)
    store.write(NAMESPACE, data)
