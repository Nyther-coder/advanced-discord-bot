from __future__ import annotations

import logging
import time
from typing import Any

import discord

from bot.config import autorole as settings
from bot.lib.store import Store

log = logging.getLogger("bot.autorole")

NAMESPACE = "admin:autorole"
HUMAN = "human"
BOT = "bot"
KINDS = (HUMAN, BOT)


# --- storage ---------------------------------------------------------------


def _raw(store: Store) -> dict[str, Any]:
    data = store.read(NAMESPACE, {"guilds": {}, "meta": {}})
    guilds = data.get("guilds")
    meta = data.get("meta")
    return {
        "guilds": guilds if isinstance(guilds, dict) else {},
        "meta": meta if isinstance(meta, dict) else {},
    }


def _write(store: Store, data: dict[str, Any]) -> None:
    store.write(NAMESPACE, data)


def _guild_record(data: dict[str, Any], guild_id: int) -> dict[str, list[int]]:
    record = data["guilds"].get(str(guild_id))
    if not isinstance(record, dict):
        record = {}
    return {
        HUMAN: [int(i) for i in record.get(HUMAN, []) if str(i).isdigit()],
        BOT: [int(i) for i in record.get(BOT, []) if str(i).isdigit()],
    }


def stored(store: Store, guild_id: int) -> dict[str, list[int]]:
    return _guild_record(_raw(store), guild_id)


def configured(store: Store, guild_id: int) -> dict[str, list[int]]:
    """Store IDs merged with the static IDs from bot/config/autorole.py."""
    record = stored(store, guild_id)
    return {
        HUMAN: list(dict.fromkeys([*settings.configured_humans(), *record[HUMAN]])),
        BOT: list(dict.fromkeys([*settings.configured_bots(), *record[BOT]])),
    }


def role_ids(store: Store, guild_id: int, kind: str) -> list[int]:
    return configured(store, guild_id).get(kind, [])


# --- mutation --------------------------------------------------------------


def add(store: Store, guild_id: int, kind: str, role_id: int) -> str | None:
    """Add one stored role. Returns a problem sentence or None."""
    data = _raw(store)
    record = _guild_record(data, guild_id)
    if role_id in record[kind]:
        return "That role is already configured."
    if len(record[kind]) >= settings.MAX_ROLES_PER_KIND:
        return f"At most {settings.MAX_ROLES_PER_KIND} roles per kind."
    record[kind].append(role_id)
    data["guilds"][str(guild_id)] = record
    _write(store, data)
    return None


def remove(store: Store, guild_id: int, kind: str, role_id: int) -> str | None:
    data = _raw(store)
    record = _guild_record(data, guild_id)
    if role_id not in record[kind]:
        if role_id in settings.configured_humans() + settings.configured_bots():
            return "That role is set in bot/config/autorole.py — remove it there."
        return "That role is not configured."
    record[kind] = [i for i in record[kind] if i != role_id]
    data["guilds"][str(guild_id)] = record
    _write(store, data)
    return None


def reset(store: Store, guild_id: int, kind: str) -> int:
    """Clear stored roles. ``kind`` may be human, bot, or all."""
    data = _raw(store)
    record = _guild_record(data, guild_id)
    kinds = KINDS if kind == "all" else (kind,)
    cleared = sum(len(record[k]) for k in kinds)
    for k in kinds:
        record[k] = []
    data["guilds"][str(guild_id)] = record
    _write(store, data)
    return cleared


# --- assignment ------------------------------------------------------------


def assignable(guild: discord.Guild, ids: list[int]) -> list[discord.Role]:
    """Resolve IDs to roles the bot is allowed to hand out."""
    resolved: list[discord.Role] = []
    for role_id in ids:
        role = guild.get_role(role_id)
        if role is None:
            log.warning("autorole: role %s missing in %s", role_id, guild.name)
            continue
        if role.is_default() or role.managed:
            log.warning("autorole: skipping %s — not assignable", role.name)
            continue
        if role >= guild.me.top_role:
            log.warning("autorole: %s sits above my top role in %s", role.name, guild.name)
            continue
        resolved.append(role)
    return resolved


async def apply(
    member: discord.Member,
    store: Store,
    *,
    data: dict[str, list[int]] | None = None,
    reason: str = "Automatic role assignment",
) -> int:
    """Give the member every configured role they are missing."""
    if data is None:
        data = configured(store, member.guild.id)

    ids = data[BOT] if member.bot else data[HUMAN]
    if not ids:
        return 0

    roles = assignable(member.guild, ids)
    missing = [role for role in roles if role not in member.roles]
    if not missing:
        return 0

    await member.add_roles(*missing, reason=reason)
    return len(missing)


async def sync(guild: discord.Guild, store: Store, *, reason: str) -> tuple[int, int]:
    """Backfill every member. Returns (members updated, failures)."""
    data = configured(store, guild.id)
    if not data[HUMAN] and not data[BOT]:
        return 0, 0

    updated = 0
    failed = 0
    async for member in guild.fetch_members(limit=None):
        try:
            added = await apply(member, store, data=data, reason=reason)
        except discord.HTTPException:
            failed += 1
            continue
        if added:
            updated += 1
    return updated, failed


# --- heartbeat / catch-up --------------------------------------------------


def last_online(store: Store) -> float | None:
    value = _raw(store)["meta"].get("last_online")
    return float(value) if isinstance(value, (int, float)) else None


def save_heartbeat(store: Store) -> None:
    try:
        data = _raw(store)
        data["meta"]["last_online"] = time.time()
        _write(store, data)
    except Exception:  # noqa: BLE001 - heartbeat must never kill the loop
        log.exception("autorole: failed to save heartbeat")


async def catch_up(
    guild: discord.Guild,
    store: Store,
    cutoff: float,
) -> int:
    """Role members who joined while the bot was off."""
    data = configured(store, guild.id)
    if not data[HUMAN] and not data[BOT]:
        return 0

    added = 0
    try:
        async for member in guild.fetch_members(limit=None):
            joined = member.joined_at
            if joined is None or joined.timestamp() < cutoff:
                continue
            try:
                added += await apply(
                    member,
                    store,
                    data=data,
                    reason="Autorole catch-up after restart",
                )
            except discord.Forbidden:
                log.warning("autorole: missing permission in %s", guild.name)
                break
            except discord.HTTPException:
                log.exception("autorole: catch-up failed for %s", member)
    except Exception:  # noqa: BLE001
        log.exception("autorole: catch-up failed for guild %s", guild.name)
    return added
