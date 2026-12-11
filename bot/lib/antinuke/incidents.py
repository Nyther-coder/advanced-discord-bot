"""Incident history, deleted-resource records, and recovery snapshots."""

from __future__ import annotations

import time
import uuid
from typing import Any

from bot.config import antinuke as settings
from bot.lib.store import Store

INCIDENTS_NS = "security:antinuke:incidents"
DELETED_NS = "security:antinuke:deleted"
SNAPSHOTS_NS = "security:antinuke:snapshots"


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


def _guilds(store: Store, namespace: str) -> dict[str, Any]:
    data = store.read(namespace, {"guilds": {}})
    guilds = data.get("guilds")
    return {"guilds": guilds if isinstance(guilds, dict) else {}}


def _write(store: Store, namespace: str, data: dict[str, Any]) -> None:
    store.write(namespace, data)


# --- incidents -------------------------------------------------------------


def claim(store: Store, incident_id: str, record: dict[str, Any]) -> bool:
    """Atomically claim one incident ID. False means it was already handled."""
    data = _guilds(store, INCIDENTS_NS)
    guild_id = _int(record.get("guild_id"))
    guild = data["guilds"].setdefault(str(guild_id), {})
    if not isinstance(guild, dict):
        guild = {}
        data["guilds"][str(guild_id)] = guild
    if incident_id in guild:
        return False
    guild[incident_id] = record
    cutoff = time.time() - settings.DELETED_RETENTION_DAYS * 86400
    guild = {
        key: value
        for key, value in guild.items()
        if isinstance(value, dict) and _float(value.get("created_at")) >= cutoff
    }
    data["guilds"][str(guild_id)] = guild
    _write(store, INCIDENTS_NS, data)
    return True


def update(store: Store, guild_id: int, incident_id: str, **fields: object) -> None:
    data = _guilds(store, INCIDENTS_NS)
    guild = data["guilds"].get(str(guild_id), {})
    if not isinstance(guild, dict):
        return
    record = guild.get(incident_id)
    if not isinstance(record, dict):
        return
    record.update(fields)
    _write(store, INCIDENTS_NS, data)


def recent(store: Store, guild_id: int, limit: int = 10) -> list[dict[str, Any]]:
    data = _guilds(store, INCIDENTS_NS)
    guild = data["guilds"].get(str(guild_id), {})
    if not isinstance(guild, dict):
        return []
    found = [value for value in guild.values() if isinstance(value, dict)]
    found.sort(key=lambda item: _float(item.get("created_at")), reverse=True)
    return found[: max(0, limit)]


def latest_for_user(
    store: Store,
    guild_id: int,
    user_id: int,
    *,
    within_seconds: float | None = None,
    require_roles: bool = False,
) -> dict[str, Any] | None:
    cutoff = time.time() - within_seconds if within_seconds else 0.0
    for record in recent(store, guild_id, limit=500):
        if _int(record.get("executor_id")) != user_id:
            continue
        if _float(record.get("created_at")) < cutoff:
            continue
        if require_roles and not record.get("removed_roles"):
            continue
        return record
    return None


# --- deleted resources ----------------------------------------------------


def add_deleted(
    store: Store,
    guild_id: int,
    *,
    kind: str,
    name: str,
    payload: dict[str, Any],
    executor_id: int,
    event_key: str,
    now: float | None = None,
) -> dict[str, Any]:
    data = _guilds(store, DELETED_NS)
    guild = data["guilds"].setdefault(str(guild_id), [])
    if not isinstance(guild, list):
        guild = []
        data["guilds"][str(guild_id)] = guild
    record = {
        "record_id": uuid.uuid4().hex,
        "kind": kind,
        "name": name,
        "payload": payload,
        "executor_id": executor_id,
        "event_key": event_key,
        "created_at": now if now is not None else time.time(),
        "restored": False,
        "restored_at": 0.0,
        "restored_id": 0,
        "restore_error": "",
    }
    guild.append(record)
    cutoff = time.time() - settings.DELETED_RETENTION_DAYS * 86400
    guild = [
        item
        for item in guild
        if isinstance(item, dict) and _float(item.get("created_at")) >= cutoff
    ][-settings.SNAPSHOT_LIMIT :]
    data["guilds"][str(guild_id)] = guild
    _write(store, DELETED_NS, data)
    return record


def deleted(store: Store, guild_id: int, *, include_restored: bool = True) -> list[dict[str, Any]]:
    data = _guilds(store, DELETED_NS)
    guild = data["guilds"].get(str(guild_id), [])
    if not isinstance(guild, list):
        return []
    found = [item for item in guild if isinstance(item, dict)]
    if not include_restored:
        found = [item for item in found if not item.get("restored")]
    found.sort(key=lambda item: _float(item.get("created_at")), reverse=True)
    return found


def find_deleted(store: Store, guild_id: int, record_id: str) -> dict[str, Any] | None:
    for record in deleted(store, guild_id):
        if str(record.get("record_id")) == record_id:
            return record
    return None


def deleted_for_executor(
    store: Store,
    guild_id: int,
    executor_id: int,
    *,
    since: float,
) -> list[dict[str, Any]]:
    return [
        record
        for record in deleted(store, guild_id, include_restored=False)
        if _int(record.get("executor_id")) == executor_id
        and _float(record.get("created_at")) >= since
    ]


def mark_restored(
    store: Store,
    guild_id: int,
    record_id: str,
    *,
    new_id: int = 0,
    error: str = "",
) -> None:
    data = _guilds(store, DELETED_NS)
    guild = data["guilds"].get(str(guild_id), [])
    if not isinstance(guild, list):
        return
    for record in guild:
        if isinstance(record, dict) and str(record.get("record_id")) == record_id:
            record["restored"] = not bool(error)
            record["restored_at"] = time.time()
            record["restored_id"] = int(new_id)
            record["restore_error"] = error
            break
    _write(store, DELETED_NS, data)


# --- snapshots -------------------------------------------------------------


def save_snapshot(store: Store, guild_id: int, payload: dict[str, Any]) -> None:
    data = _guilds(store, SNAPSHOTS_NS)
    data["guilds"][str(guild_id)] = payload
    _write(store, SNAPSHOTS_NS, data)


def snapshot(store: Store, guild_id: int) -> dict[str, Any] | None:
    data = _guilds(store, SNAPSHOTS_NS)
    found = data["guilds"].get(str(guild_id))
    return found if isinstance(found, dict) else None
