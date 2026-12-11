from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

import discord
from discord import app_commands

log = logging.getLogger("bot.syncer")

# Volatile fields Discord owns; never part of a change decision.
_VOLATILE = {
    "id",
    "application_id",
    "guild_id",
    "version",
    "name_localizations",
    "description_localizations",
    "contexts",
    "integration_types",
}

# Discord omits fields that match these defaults in its responses.
_DEFAULTS: dict[str, Any] = {
    "dm_permission": True,
    "nsfw": False,
    "autocomplete": False,
}


@dataclass(slots=True)
class SyncPlan:
    create: list[str] = field(default_factory=list)
    update: list[str] = field(default_factory=list)
    delete: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)

    @property
    def changes(self) -> bool:
        return bool(self.create or self.update or self.delete)

    def summary(self) -> str:
        return (
            f"create={len(self.create)} update={len(self.update)} "
            f"delete={len(self.delete)} unchanged={len(self.unchanged)}"
        )


@dataclass(slots=True)
class SyncResult:
    plan: SyncPlan
    applied: bool
    guild_id: int | None
    synced: int


def normalize(payload: Any) -> Any:
    if isinstance(payload, dict):
        result: dict[str, Any] = {}
        for key, value in payload.items():
            if key in _VOLATILE or value is None:
                continue
            if key in _DEFAULTS and value == _DEFAULTS[key]:
                continue
            normalized = normalize(value)
            if isinstance(normalized, list) and not normalized:
                continue
            result[key] = normalized
        return result
    if isinstance(payload, list):
        return [normalize(item) for item in payload]
    return payload


def plan(local: dict[str, dict[str, Any]], remote: dict[str, dict[str, Any]]) -> SyncPlan:
    result = SyncPlan()
    local_names = set(local)
    remote_names = set(remote)

    result.create = sorted(local_names - remote_names)
    result.delete = sorted(remote_names - local_names)

    for name in sorted(local_names & remote_names):
        if normalize(local[name]) == normalize(remote[name]):
            result.unchanged.append(name)
        else:
            result.update.append(name)

    return result


def _local_payloads(bot: discord.Client) -> dict[str, dict[str, Any]]:
    return {command.name: command.to_dict(bot.tree) for command in bot.tree.get_commands()}


async def _remote_payloads(
    bot: discord.Client, guild: discord.abc.Snowflake | None
) -> dict[str, dict[str, Any]]:
    remote = await bot.tree.fetch_commands(guild=guild)
    return {command.name: command.to_dict() for command in remote}


def log_plan(sync_plan: SyncPlan, *, guild_id: int | None) -> None:
    scope = f"guild {guild_id}" if guild_id else "global"
    log.info("sync plan (%s): %s", scope, sync_plan.summary())
    for name in sync_plan.create:
        log.info("  + create %s", name)
    for name in sync_plan.update:
        log.info("  ~ update %s", name)
    for name in sync_plan.delete:
        log.info("  - delete %s", name)


async def sync(
    bot: discord.Client,
    *,
    guild_id: int | None = None,
    dry_run: bool = False,
    force: bool = False,
) -> SyncResult:
    """Diff local app commands against Discord, then push when needed."""
    guild: discord.abc.Snowflake | None = (
        discord.Object(id=guild_id) if guild_id is not None else None
    )

    local = _local_payloads(bot)
    remote = await _remote_payloads(bot, guild)
    sync_plan = plan(local, remote)
    log_plan(sync_plan, guild_id=guild_id)

    if dry_run or (not sync_plan.changes and not force):
        return SyncResult(sync_plan, applied=False, guild_id=guild_id, synced=0)

    try:
        if guild is not None:
            # ``tree.sync(guild=...)`` only sends commands registered to that
            # guild. Hybrid commands are global by default, so copy them into
            # the guild's bucket first or Discord receives an empty payload.
            bot.tree.copy_global_to(guild=guild)
        synced = await bot.tree.sync(guild=guild)
    except (discord.HTTPException, app_commands.CommandSyncFailure) as error:
        log.error("sync failed (%s): %s", "guild %s" % guild_id if guild_id else "global", error)
        raise

    log.info(
        "sync applied (%s): %d command(s) registered",
        f"guild {guild_id}" if guild_id else "global",
        len(synced),
    )
    return SyncResult(sync_plan, applied=True, guild_id=guild_id, synced=len(synced))
