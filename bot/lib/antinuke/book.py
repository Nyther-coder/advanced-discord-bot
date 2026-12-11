"""Persistent per-guild anti-nuke settings and state."""

from __future__ import annotations

import copy
import time
from typing import Any

from bot.config import antinuke as settings
from bot.lib.antinuke import spec
from bot.lib.store import Store

NAMESPACE = "security:antinuke"


def _int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _ids(value: object) -> list[int]:
    if not isinstance(value, list):
        return []
    return [int(item) for item in value if str(item).isdigit()]


def _text(value: object, default: str = "") -> str:
    return value if isinstance(value, str) else default


def _bool(value: object, default: bool) -> bool:
    return value if isinstance(value, bool) else default


def default_triggers() -> dict[str, dict[str, object]]:
    found: dict[str, dict[str, object]] = {}
    for key, raw in settings.trigger_specs().items():
        found[key] = {
            "enabled": bool(raw.get("enabled", True)),
            "limit": int(raw.get("limit", 1)),
            "punishment": str(raw.get("punishment", "clear_roles")),
            "exempt_users": [],
            "exempt_roles": [],
        }
    return found


def default_guild() -> dict[str, Any]:
    base_beast = {
        "enabled": bool(settings.BEAST.get("enabled", False)),
        "threshold": int(settings.BEAST.get("threshold", 100)),
        "punishment": str(settings.BEAST.get("punishment", "clear_roles")),
        "duration_seconds": int(settings.BEAST.get("duration_seconds", 5400)),
        "decay_per_hour": int(settings.BEAST.get("decay_per_hour", 25)),
        "points": dict(settings.BEAST.get("points", {})),
    }
    return {
        "enabled": settings.DEFAULT_GUILD_ENABLED,
        "log_channel_id": settings.SECURITY_LOG_CHANNEL_ID,
        "exempt_users": [],
        "exempt_roles": [],
        "trusted_bots": [],
        "triggers": default_triggers(),
        "beast": {
            **base_beast,
            "score": 0.0,
            "active_until": 0.0,
            "last_decay": 0.0,
            "events": [],
        },
        "recovery": {
            "enabled": False,
            "auto_restore": False,
            "retention_days": settings.DELETED_RETENTION_DAYS,
        },
        "lockdown": {
            "active": False,
            "started_at": 0.0,
            "actor_id": 0,
            "roles": {},
            "skipped": [],
        },
    }


def _merge_trigger(base: dict[str, object], stored: object) -> None:
    if not isinstance(stored, dict):
        return
    if isinstance(stored.get("enabled"), bool):
        base["enabled"] = stored["enabled"]
    if isinstance(stored.get("limit"), int):
        base["limit"] = max(1, stored["limit"])
    if isinstance(stored.get("punishment"), str):
        base["punishment"] = stored["punishment"]
    if isinstance(stored.get("exempt_users"), list):
        base["exempt_users"] = _ids(stored["exempt_users"])
    if isinstance(stored.get("exempt_roles"), list):
        base["exempt_roles"] = _ids(stored["exempt_roles"])


def _merge(base: dict[str, Any], stored: object) -> None:
    if not isinstance(stored, dict):
        return
    if isinstance(stored.get("enabled"), bool):
        base["enabled"] = stored["enabled"]
    if isinstance(stored.get("log_channel_id"), int):
        base["log_channel_id"] = stored["log_channel_id"]
    if isinstance(stored.get("exempt_users"), list):
        base["exempt_users"] = _ids(stored["exempt_users"])
    if isinstance(stored.get("exempt_roles"), list):
        base["exempt_roles"] = _ids(stored["exempt_roles"])
    if isinstance(stored.get("trusted_bots"), list):
        base["trusted_bots"] = _ids(stored["trusted_bots"])

    triggers = stored.get("triggers")
    if isinstance(triggers, dict):
        for key, value in triggers.items():
            if key in base["triggers"]:
                _merge_trigger(base["triggers"][key], value)

    beast = stored.get("beast")
    if isinstance(beast, dict):
        for key in ("enabled", "punishment"):
            if isinstance(beast.get(key), (bool, str)):
                base["beast"][key] = beast[key]
        for key in ("threshold", "duration_seconds", "decay_per_hour"):
            if isinstance(beast.get(key), int):
                base["beast"][key] = beast[key]
        points = beast.get("points")
        if isinstance(points, dict):
            merged_points = dict(base["beast"].get("points", {}))
            for key, value in points.items():
                if key in settings.trigger_specs() and isinstance(value, int):
                    merged_points[key] = value
            base["beast"]["points"] = merged_points
        for key in ("score", "active_until", "last_decay"):
            if isinstance(beast.get(key), (int, float)):
                base["beast"][key] = float(beast[key])
        if isinstance(beast.get("events"), list):
            base["beast"]["events"] = [
                item for item in beast["events"] if isinstance(item, dict)
            ][-300:]

    recovery = stored.get("recovery")
    if isinstance(recovery, dict):
        for key in ("enabled", "auto_restore"):
            if isinstance(recovery.get(key), bool):
                base["recovery"][key] = recovery[key]
        if isinstance(recovery.get("retention_days"), int):
            base["recovery"]["retention_days"] = recovery["retention_days"]

    lockdown = stored.get("lockdown")
    if isinstance(lockdown, dict):
        base["lockdown"]["active"] = bool(lockdown.get("active", False))
        for key in ("started_at",):
            if isinstance(lockdown.get(key), (int, float)):
                base["lockdown"][key] = float(lockdown[key])
        if isinstance(lockdown.get("actor_id"), int):
            base["lockdown"]["actor_id"] = lockdown["actor_id"]
        if isinstance(lockdown.get("roles"), dict):
            base["lockdown"]["roles"] = {
                str(key): value
                for key, value in lockdown["roles"].items()
                if isinstance(value, dict)
            }
        if isinstance(lockdown.get("skipped"), list):
            base["lockdown"]["skipped"] = [
                item for item in lockdown["skipped"] if isinstance(item, dict)
            ]


class AntiNukeBook:
    """JSON-backed settings and small state documents."""

    def __init__(self, store: Store) -> None:
        self.store = store

    # --- raw documents -----------------------------------------------------

    def _raw(self) -> dict[str, Any]:
        data = self.store.read(NAMESPACE, {"guilds": {}})
        guilds = data.get("guilds")
        return {"guilds": guilds if isinstance(guilds, dict) else {}}

    def _write(self, data: dict[str, Any]) -> None:
        self.store.write(NAMESPACE, data)

    @staticmethod
    def _node(data: dict[str, Any], guild_id: int) -> dict[str, Any]:
        guilds = data["guilds"]
        node = guilds.get(str(guild_id))
        if not isinstance(node, dict):
            node = {}
            guilds[str(guild_id)] = node
        return node

    # --- configuration ----------------------------------------------------

    def config(self, guild_id: int) -> dict[str, Any]:
        base = default_guild()
        node = self._raw()["guilds"].get(str(guild_id))
        _merge(base, node)
        return base

    def stored_node(self, guild_id: int) -> dict[str, Any]:
        node = self._raw()["guilds"].get(str(guild_id))
        return copy.deepcopy(node) if isinstance(node, dict) else {}

    def enabled(self, guild_id: int) -> bool:
        return bool(self.config(guild_id)["enabled"])

    def set_enabled(self, guild_id: int, enabled: bool) -> None:
        data = self._raw()
        self._node(data, guild_id)["enabled"] = bool(enabled)
        self._write(data)

    def log_channel(self, guild_id: int) -> int:
        return int(self.config(guild_id)["log_channel_id"])

    def set_log_channel(self, guild_id: int, channel_id: int) -> None:
        data = self._raw()
        self._node(data, guild_id)["log_channel_id"] = int(channel_id)
        self._write(data)

    def trigger(self, guild_id: int, key: str) -> dict[str, object]:
        return dict(self.config(guild_id)["triggers"][key])

    def set_trigger(self, guild_id: int, key: str, **fields: object) -> None:
        if key not in settings.trigger_specs():
            raise ValueError(f"unknown trigger {key!r}")
        data = self._raw()
        node = self._node(data, guild_id)
        triggers = node.setdefault("triggers", {})
        if not isinstance(triggers, dict):
            triggers = {}
            node["triggers"] = triggers
        raw = triggers.setdefault(key, {})
        if not isinstance(raw, dict):
            raw = {}
            triggers[key] = raw
        for field in ("enabled", "limit", "punishment", "exempt_users", "exempt_roles"):
            if field in fields:
                raw[field] = fields[field]
        self._write(data)

    # --- exemptions -------------------------------------------------------

    def add_exemption(
        self,
        guild_id: int,
        kind: str,
        target_id: int,
        *,
        trigger: str | None = None,
    ) -> str | None:
        if kind not in {"user", "role"}:
            return "Pick a user or a role."
        if trigger is not None and trigger not in settings.trigger_specs():
            return "Unknown trigger."
        data = self._raw()
        node = self._node(data, guild_id)
        if trigger is None:
            field = "exempt_users" if kind == "user" else "exempt_roles"
            values = _ids(node.get(field))
            if target_id in values:
                return "That exemption already exists."
            values.append(target_id)
            node[field] = values
        else:
            triggers = node.setdefault("triggers", {})
            if not isinstance(triggers, dict):
                triggers = {}
                node["triggers"] = triggers
            raw = triggers.setdefault(trigger, {})
            if not isinstance(raw, dict):
                raw = {}
                triggers[trigger] = raw
            field = "exempt_users" if kind == "user" else "exempt_roles"
            values = _ids(raw.get(field))
            if target_id in values:
                return "That exemption already exists."
            values.append(target_id)
            raw[field] = values
        self._write(data)
        return None

    def remove_exemption(
        self,
        guild_id: int,
        kind: str,
        target_id: int,
        *,
        trigger: str | None = None,
    ) -> str | None:
        if kind not in {"user", "role"}:
            return "Pick a user or a role."
        data = self._raw()
        node = self._node(data, guild_id)
        if trigger is None:
            field = "exempt_users" if kind == "user" else "exempt_roles"
            values = _ids(node.get(field))
            if target_id not in values:
                return "That exemption does not exist."
            node[field] = [value for value in values if value != target_id]
        else:
            triggers = node.get("triggers")
            raw = triggers.get(trigger) if isinstance(triggers, dict) else None
            if not isinstance(raw, dict):
                return "That exemption does not exist."
            field = "exempt_users" if kind == "user" else "exempt_roles"
            values = _ids(raw.get(field))
            if target_id not in values:
                return "That exemption does not exist."
            raw[field] = [value for value in values if value != target_id]
        self._write(data)
        return None

    def exemptions(self, guild_id: int) -> dict[str, list[int]]:
        config = self.config(guild_id)
        return {
            "users": list(config["exempt_users"]),
            "roles": list(config["exempt_roles"]),
        }

    # --- trusted bots -----------------------------------------------------

    def trusted_bots(self, guild_id: int) -> list[int]:
        return list(self.config(guild_id)["trusted_bots"])

    def trust_bot(self, guild_id: int, bot_id: int) -> None:
        data = self._raw()
        node = self._node(data, guild_id)
        values = _ids(node.get("trusted_bots"))
        if bot_id not in values:
            values.append(bot_id)
            node["trusted_bots"] = values
            self._write(data)

    # --- beast mode -------------------------------------------------------

    def set_beast(self, guild_id: int, **fields: object) -> None:
        allowed = {
            "enabled",
            "threshold",
            "punishment",
            "duration_seconds",
            "decay_per_hour",
            "points",
        }
        data = self._raw()
        node = self._node(data, guild_id)
        beast = node.setdefault("beast", {})
        if not isinstance(beast, dict):
            beast = {}
            node["beast"] = beast
        for key, value in fields.items():
            if key in allowed:
                beast[key] = value
        self._write(data)

    def save_beast_state(
        self,
        guild_id: int,
        *,
        score: float,
        active_until: float,
        last_decay: float,
        events: list[dict[str, object]],
    ) -> None:
        data = self._raw()
        node = self._node(data, guild_id)
        beast = node.setdefault("beast", {})
        if not isinstance(beast, dict):
            beast = {}
            node["beast"] = beast
        beast["score"] = max(0.0, float(score))
        beast["active_until"] = max(0.0, float(active_until))
        beast["last_decay"] = max(0.0, float(last_decay))
        beast["events"] = events[-300:]
        self._write(data)

    # --- recovery ---------------------------------------------------------

    def recovery(self, guild_id: int) -> dict[str, object]:
        return dict(self.config(guild_id)["recovery"])

    def set_recovery(self, guild_id: int, **fields: object) -> None:
        allowed = {"enabled", "auto_restore", "retention_days"}
        data = self._raw()
        node = self._node(data, guild_id)
        recovery = node.setdefault("recovery", {})
        if not isinstance(recovery, dict):
            recovery = {}
            node["recovery"] = recovery
        for key, value in fields.items():
            if key in allowed:
                recovery[key] = value
        self._write(data)

    # --- lockdown ---------------------------------------------------------

    def lockdown(self, guild_id: int) -> dict[str, Any]:
        return dict(self.config(guild_id)["lockdown"])

    def save_lockdown(self, guild_id: int, state: dict[str, Any]) -> None:
        data = self._raw()
        node = self._node(data, guild_id)
        node["lockdown"] = state
        self._write(data)

    def clear_lockdown(self, guild_id: int) -> None:
        data = self._raw()
        node = self._node(data, guild_id)
        node["lockdown"] = default_guild()["lockdown"]
        self._write(data)

    # --- health -----------------------------------------------------------

    def status_counts(self, guild_id: int) -> dict[str, int]:
        config = self.config(guild_id)
        enabled = sum(1 for item in config["triggers"].values() if item["enabled"])
        return {
            "triggers": len(config["triggers"]),
            "enabled": enabled,
            "exempt_users": len(config["exempt_users"]),
            "exempt_roles": len(config["exempt_roles"]),
        }


def book(bot: Any) -> AntiNukeBook:
    existing = getattr(bot, "_antinuke_book", None)
    if existing is None:
        existing = AntiNukeBook(bot.store)
        bot._antinuke_book = existing
    return existing


def now() -> float:
    return time.time()
