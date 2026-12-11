from __future__ import annotations

import threading
import time
from dataclasses import asdict, dataclass
from typing import Any

from bot.config import moderation
from bot.lib.duration import humanize
from bot.lib.store import Store

NAMESPACE = "moderation:warns"


@dataclass(slots=True)
class Warn:
    id: int
    user_id: int
    guild_id: int
    reason: str
    moderator_id: int
    created_at: float
    expires_at: float


def _key(guild_id: int, user_id: int) -> str:
    return f"{guild_id}:{user_id}"


def _int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def plural(amount: int) -> str:
    return "warning" if amount == 1 else "warnings"


def next_step(count: int) -> str:
    """One sentence describing what the next warning unlocks."""
    if count < moderation.WARN_MUTE_AT:
        remaining = moderation.WARN_MUTE_AT - count
        return (
            f"{remaining} {plural(remaining)} → "
            f"{humanize(moderation.WARN_MUTE_SECONDS)} timeout"
        )
    if count < moderation.WARN_JAIL_AT:
        remaining = moderation.WARN_JAIL_AT - count
        return (
            f"{remaining} {plural(remaining)} → "
            f"{humanize(moderation.WARN_JAIL_SECONDS)} jail"
        )
    return "jail threshold reached"


class WarnBook:
    """Active warnings per member. Each one expires on its own clock.

    Every warning gets a stable numeric ID. Records written before IDs existed
    are migrated on first read, so ``?unwarn`` works on old data too.
    """

    def __init__(self, store: Store) -> None:
        self.store = store
        self._lock = threading.RLock()

    def _raw(self) -> dict[str, Any]:
        data = self.store.read(NAMESPACE, {})
        stored = data.get("warns")
        warns: dict[str, list[dict]] = stored if isinstance(stored, dict) else {}
        next_id = max(1, _int(data.get("next"), 1))
        changed = False

        for key, items in list(warns.items()):
            if not isinstance(items, list):
                warns[key] = []
                changed = True
                continue
            fresh: list[dict] = []
            for item in items:
                if not isinstance(item, dict):
                    changed = True
                    continue
                record = dict(item)
                warn_id = _int(record.get("id"), 0)
                if warn_id <= 0:
                    warn_id = next_id
                    next_id += 1
                    changed = True
                else:
                    next_id = max(next_id, warn_id + 1)
                record["id"] = warn_id
                fresh.append(record)
            warns[key] = fresh

        if changed:
            self._write({"next": next_id, "warns": warns})
        return {"next": next_id, "warns": warns}

    def _write(self, warns: dict[str, Any]) -> None:
        self.store.write(NAMESPACE, warns)

    def active(self, guild_id: int, user_id: int) -> list[dict]:
        now = time.time()
        with self._lock:
            items = self._raw()["warns"].get(_key(guild_id, user_id), [])
        live = [item for item in items if float(item.get("expires_at", 0)) > now]
        return sorted(live, key=lambda item: _int(item.get("id")))

    def count(self, guild_id: int, user_id: int) -> int:
        return len(self.active(guild_id, user_id))

    def add(
        self,
        *,
        guild_id: int,
        user_id: int,
        reason: str,
        moderator_id: int,
        seconds: int | None = None,
    ) -> list[dict]:
        lifespan = seconds if seconds is not None else moderation.WARN_EXPIRY_SECONDS
        now = time.time()
        with self._lock:
            raw = self._raw()
            next_id = max(1, _int(raw.get("next"), 1))
            key = _key(guild_id, user_id)
            live = [
                item
                for item in raw["warns"].get(key, [])
                if float(item.get("expires_at", 0)) > now
            ]
            live.append(
                asdict(
                    Warn(
                        id=next_id,
                        user_id=user_id,
                        guild_id=guild_id,
                        reason=reason,
                        moderator_id=moderator_id,
                        created_at=now,
                        expires_at=now + lifespan,
                    )
                )
            )
            raw["warns"][key] = live
            raw["next"] = next_id + 1
            raw["warns"] = self._prune(raw["warns"], now)
            self._write(raw)
            return raw["warns"].get(key, [])

    def remove(self, guild_id: int, user_id: int, warn_id: int) -> dict | None:
        """Remove one active warning by its stable ID."""
        with self._lock:
            raw = self._raw()
            key = _key(guild_id, user_id)
            items = raw["warns"].get(key, [])
            removed = next(
                (item for item in items if _int(item.get("id")) == warn_id),
                None,
            )
            if removed is None:
                return None
            remaining = [item for item in items if item is not removed]
            if remaining:
                raw["warns"][key] = remaining
            else:
                raw["warns"].pop(key, None)
            raw["warns"] = self._prune(raw["warns"], time.time())
            self._write(raw)
        return removed

    def clear(self, guild_id: int, user_id: int) -> int:
        with self._lock:
            raw = self._raw()
            key = _key(guild_id, user_id)
            removed = len(raw["warns"].pop(key, []))
            if removed:
                self._write(raw)
        return removed

    def prune(self) -> int:
        with self._lock:
            raw = self._raw()
            before = sum(len(items) for items in raw["warns"].values())
            raw["warns"] = self._prune(raw["warns"], time.time())
            after = sum(len(items) for items in raw["warns"].values())
            if before != after:
                self._write(raw)
        return before - after

    @staticmethod
    def _prune(warns: dict[str, list[dict]], now: float) -> dict[str, list[dict]]:
        fresh: dict[str, list[dict]] = {}
        for key, items in warns.items():
            live = [
                item
                for item in items
                if isinstance(item, dict) and float(item.get("expires_at", 0)) > now
            ]
            if live:
                fresh[key] = live
        return fresh
