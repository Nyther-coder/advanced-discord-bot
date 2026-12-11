"""Real moderation case numbers.

Every ``log_action`` call allocates the next case number for its guild and
keeps a small record in the store. ``?case`` therefore keeps working when the
mod log channel is unset, when the log message is deleted, or after a restart.

Case numbers are per guild and sequential. The oldest records are dropped once
``MAX_CASES_PER_GUILD`` is reached; the numbering never rewinds.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any

from bot.lib.store import Store

NAMESPACE = "moderation:cases"
MAX_CASES_PER_GUILD = 400


def _int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _text(value: object, default: str = "") -> str:
    return value if isinstance(value, str) else default


@dataclass(slots=True)
class Case:
    id: int
    guild_id: int
    action: str
    target_id: int = 0
    target_name: str = ""
    moderator_id: int = 0
    moderator_name: str = ""
    reason: str = ""
    duration: int | None = None
    note: str = ""
    fields: tuple[tuple[str, str], ...] = ()
    created_at: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "guild_id": self.guild_id,
            "action": self.action,
            "target_id": self.target_id,
            "target_name": self.target_name,
            "moderator_id": self.moderator_id,
            "moderator_name": self.moderator_name,
            "reason": self.reason,
            "duration": self.duration,
            "note": self.note,
            "fields": [list(pair) for pair in self.fields],
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, raw: object) -> Case | None:
        if not isinstance(raw, dict):
            return None
        case_id = _int(raw.get("id"))
        guild_id = _int(raw.get("guild_id"))
        if case_id <= 0 or guild_id <= 0:
            return None

        duration: int | None = None
        if raw.get("duration") is not None:
            parsed = _int(raw.get("duration"))
            duration = parsed if parsed > 0 else None

        fields: list[tuple[str, str]] = []
        for pair in raw.get("fields", ()) if isinstance(raw.get("fields"), (list, tuple)) else ():
            if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                fields.append((str(pair[0]), str(pair[1])))

        return cls(
            id=case_id,
            guild_id=guild_id,
            action=_text(raw.get("action"), "Moderation action"),
            target_id=max(0, _int(raw.get("target_id"))),
            target_name=_text(raw.get("target_name")),
            moderator_id=max(0, _int(raw.get("moderator_id"))),
            moderator_name=_text(raw.get("moderator_name")),
            reason=_text(raw.get("reason")),
            duration=duration,
            note=_text(raw.get("note")),
            fields=tuple(fields),
            created_at=max(0.0, float(raw.get("created_at") or 0)),
        )


class CaseBook:
    """JSON-backed case records, numbered per guild."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self._lock = threading.RLock()

    def _raw(self) -> dict[str, Any]:
        data = self.store.read(NAMESPACE, {})
        guilds = data.get("guilds")
        return {"guilds": guilds if isinstance(guilds, dict) else {}}

    def _write(self, data: dict[str, Any]) -> None:
        self.store.write(NAMESPACE, data)

    def _node(self, raw: dict[str, Any], guild_id: int) -> dict[str, Any]:
        node = raw["guilds"].get(str(guild_id))
        if not isinstance(node, dict):
            node = {}
        cases = node.get("cases")
        raw["guilds"][str(guild_id)] = {
            "next": max(1, _int(node.get("next"), 1)),
            "cases": cases if isinstance(cases, list) else [],
        }
        return raw["guilds"][str(guild_id)]

    def record(
        self,
        *,
        guild_id: int,
        action: str,
        target_id: int = 0,
        target_name: str = "",
        moderator_id: int = 0,
        moderator_name: str = "",
        reason: str = "",
        duration: int | None = None,
        note: str = "",
        fields: tuple[tuple[str, str], ...] = (),
    ) -> Case:
        with self._lock:
            raw = self._raw()
            node = self._node(raw, guild_id)
            case_id = max(1, _int(node.get("next"), 1))
            known = {
                _int(item.get("id"))
                for item in node["cases"]
                if isinstance(item, dict)
            }
            while case_id in known:
                case_id += 1

            case = Case(
                id=case_id,
                guild_id=guild_id,
                action=action,
                target_id=max(0, target_id),
                target_name=target_name,
                moderator_id=max(0, moderator_id),
                moderator_name=moderator_name,
                reason=reason,
                duration=duration if duration and duration > 0 else None,
                note=note,
                fields=tuple(fields),
            )
            node["cases"].append(case.to_dict())
            if len(node["cases"]) > MAX_CASES_PER_GUILD:
                node["cases"] = node["cases"][-MAX_CASES_PER_GUILD:]
            node["next"] = case_id + 1
            raw["guilds"][str(guild_id)] = node
            self._write(raw)
        return case

    def get(self, guild_id: int, case_id: int) -> Case | None:
        if case_id <= 0:
            return None
        with self._lock:
            node = self._node(self._raw(), guild_id)
        for item in node["cases"]:
            case = Case.from_dict(item)
            if case is not None and case.id == case_id:
                return case
        return None

    def recent(
        self,
        guild_id: int,
        *,
        target_id: int | None = None,
        limit: int = 10,
    ) -> list[Case]:
        with self._lock:
            node = self._node(self._raw(), guild_id)
        found = []
        for item in node["cases"]:
            case = Case.from_dict(item)
            if case is None:
                continue
            if target_id is not None and case.target_id != target_id:
                continue
            found.append(case)
        found.sort(key=lambda case: case.id, reverse=True)
        return found[: max(0, limit)]

    def bounds(self, guild_id: int) -> tuple[int, int] | None:
        with self._lock:
            node = self._node(self._raw(), guild_id)
        ids = [
            case.id
            for item in node["cases"]
            if (case := Case.from_dict(item)) is not None
        ]
        if not ids:
            return None
        return min(ids), max(ids)
