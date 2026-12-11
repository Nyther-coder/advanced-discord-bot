from __future__ import annotations

import time
from typing import Any

from bot.lib.store import Store

NAMESPACE = "utility:afk"

GLOBAL = "global"
LOCAL = "local"


class AfkBook:
    """One AFK record per user, JSON-backed through Store."""

    def __init__(self, store: Store) -> None:
        self.store = store

    def _raw(self) -> dict[str, Any]:
        data = self.store.read(NAMESPACE, {"users": {}})
        users = data.get("users")
        return users if isinstance(users, dict) else {}

    def _write(self, users: dict[str, Any]) -> None:
        self.store.write(NAMESPACE, {"users": users})

    @staticmethod
    def _key(user_id: int) -> str:
        return str(user_id)

    def get(self, user_id: int) -> dict[str, Any] | None:
        record = self._raw().get(self._key(user_id))
        return record if isinstance(record, dict) else None

    def active(self, user_id: int, guild_id: int) -> dict[str, Any] | None:
        """The record if the user is away here — global covers every server."""
        record = self.get(user_id)
        if record is None:
            return None
        if record.get("scope") == GLOBAL:
            return record
        return record if record.get("guild_id") == guild_id else None

    def set(
        self,
        *,
        user_id: int,
        scope: str,
        reason: str,
        guild_id: int | None = None,
    ) -> dict[str, Any]:
        record: dict[str, Any] = {
            "scope": scope,
            "reason": reason,
            "since": time.time(),
            "mentions": 0,
            "guild_id": guild_id if scope == LOCAL else 0,
        }
        users = self._raw()
        users[self._key(user_id)] = record
        self._write(users)
        return record

    def clear(self, user_id: int) -> dict[str, Any] | None:
        users = self._raw()
        record = users.pop(self._key(user_id), None)
        if record is not None:
            self._write(users)
        return record if isinstance(record, dict) else None

    def bump(self, user_id: int) -> int:
        """Count one mention and return the new total."""
        users = self._raw()
        record = users.get(self._key(user_id))
        if not isinstance(record, dict):
            return 0
        record["mentions"] = int(record.get("mentions", 0)) + 1
        self._write(users)
        return record["mentions"]

    def prune(self) -> int:
        """Drop records whose owner no longer exists — cheap safety valve."""
        users = self._raw()
        now = time.time()
        stale = [
            key
            for key, record in users.items()
            if not isinstance(record, dict)
            or now - float(record.get("since", 0)) > 365 * 24 * 3600
        ]
        for key in stale:
            users.pop(key, None)
        if stale:
            self._write(users)
        return len(stale)


def book(bot: Any) -> AfkBook:
    """One instance per client, cached on the bot object."""
    existing = getattr(bot, "_afk_book", None)
    if existing is None:
        existing = AfkBook(bot.store)
        bot._afk_book = existing
    return existing
