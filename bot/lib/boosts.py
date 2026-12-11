"""Booster reward data and role reconciliation.

Discord reports whether a member currently boosts through ``premium_since`` but
does not expose how many boosts that member has. Boost starts are therefore
counted per member in ``data/store/boosts__counts.json``::

    {"guilds": {"123": {"users": {"456": 2}}}}

A count is kept when a member stops boosting, so their next boost can award the
next configured role.
"""

from __future__ import annotations

import logging
from typing import Any

import discord

from bot.config import boosts as config
from bot.lib.store import Store

log = logging.getLogger("bot.boosts")

NAMESPACE = "boosts:counts"


def _int(value: object) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


class BoostBook:
    """One boost-start counter per member per guild, JSON-backed."""

    def __init__(self, store: Store) -> None:
        self.store = store

    def _raw(self) -> dict[str, Any]:
        data = self.store.read(NAMESPACE, {"guilds": {}})
        guilds = data.get("guilds")
        return {"guilds": guilds if isinstance(guilds, dict) else {}}

    def _write(self, data: dict[str, Any]) -> None:
        self.store.write(NAMESPACE, data)

    @staticmethod
    def _users(data: dict[str, Any], guild_id: int) -> dict[str, Any]:
        guilds = data["guilds"]
        node = guilds.get(str(guild_id))
        if not isinstance(node, dict):
            node = {}
            guilds[str(guild_id)] = node
        users = node.get("users")
        if not isinstance(users, dict):
            users = {}
            node["users"] = users
        return users

    def count(self, guild_id: int, user_id: int) -> int:
        return max(0, _int(self._users(self._raw(), guild_id).get(str(user_id))))

    def set_count(self, guild_id: int, user_id: int, count: int) -> int:
        data = self._raw()
        users = self._users(data, guild_id)
        value = max(0, int(count))
        if value:
            users[str(user_id)] = value
        else:
            users.pop(str(user_id), None)
        self._write(data)
        return value

    def increment(self, guild_id: int, user_id: int, amount: int = 1) -> int:
        current = self.count(guild_id, user_id)
        return self.set_count(guild_id, user_id, current + max(0, int(amount)))

    def reset_user(self, guild_id: int, user_id: int) -> bool:
        data = self._raw()
        removed = self._users(data, guild_id).pop(str(user_id), None) is not None
        if removed:
            self._write(data)
        return removed

    def reset_guild(self, guild_id: int) -> int:
        data = self._raw()
        users = self._users(data, guild_id)
        cleared = len(users)
        if cleared:
            users.clear()
            self._write(data)
        return cleared


def book(bot: Any) -> BoostBook:
    """One instance per client, cached on the bot object."""
    existing = getattr(bot, "_boost_book", None)
    if existing is None:
        existing = BoostBook(bot.store)
        bot._boost_book = existing
    return existing


# --- boost roles -----------------------------------------------------------


def reward_issues(guild: discord.Guild) -> list[tuple[int, int, str]]:
    """Configured rewards the bot cannot hand out, as (boost, role ID, reason)."""
    issues: list[tuple[int, int, str]] = []
    me = guild.me
    for level, role_id in config.configured_rewards():
        role = guild.get_role(role_id)
        if role is None:
            reason = f"role `{role_id}` is missing"
        elif role.is_default():
            reason = "@everyone cannot be a reward"
        elif role.managed:
            reason = f"{role.mention} is managed by an integration"
        elif me is None or me.top_role is None:
            reason = "I cannot check my role position"
        elif role >= me.top_role:
            reason = f"{role.mention} sits at or above my top role"
        else:
            continue
        issues.append((level, role_id, reason))
    return issues


def _usable(guild: discord.Guild, role: discord.Role | None) -> bool:
    if role is None or role.is_default() or role.managed:
        return False
    me = guild.me
    if me is None or me.top_role is None:
        return False
    return role < me.top_role


async def reconcile_roles(
    member: discord.Member,
    count: int,
    *,
    reason: str | None = None,
) -> tuple[list[discord.Role], list[discord.Role]]:
    """Bring a member's boost roles in line with ``count`` boost starts.

    Returns the roles added and removed. Missing, managed, or too-high roles are
    skipped so one bad ID in config never breaks boost handling.
    """
    guild = member.guild
    if guild is None:
        return [], []

    desired = config.desired_role_ids(count)
    managed = config.managed_role_ids()
    held = {role.id: role for role in member.roles}

    add: list[discord.Role] = []
    for role_id in desired:
        if role_id in held:
            continue
        role = guild.get_role(role_id)
        if _usable(guild, role):
            assert role is not None
            add.append(role)

    remove = [
        role
        for role_id, role in held.items()
        if role_id in managed and role_id not in desired and _usable(guild, role)
    ]

    if not add and not remove:
        return [], []

    text = reason or f"{config.ROLE_REASON} · boost {count}"
    try:
        if add:
            await member.add_roles(*add, reason=text)
        if remove:
            await member.remove_roles(*remove, reason=text)
    except discord.Forbidden:
        log.warning(
            "boosts: missing permission to update roles for %s in %s",
            member,
            guild.name,
        )
        return [], []
    except discord.HTTPException:
        log.exception("boosts: role update failed for %s in %s", member, guild.name)
        return [], []

    return add, remove
