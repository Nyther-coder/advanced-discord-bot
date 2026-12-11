"""Leveling data, XP math, and level-role reconciliation.

Profiles live in ``data/store/leveling__profiles.json``::

    {"guilds": {"123": {"users": {"456": {
        "xp": 520, "level": 4, "messages": 31,
        "voice_seconds": 600, "last_xp": 1712345678.0
    }}}}}

The level is always derived from XP, so changing the curve in
``bot/config/leveling.py`` re-levels everyone on their next message without a
migration.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Any

import discord

from bot.config import leveling as config
from bot.lib.store import Store

log = logging.getLogger("bot.leveling")

NAMESPACE = "leveling:profiles"


# --- XP helpers ------------------------------------------------------------


def xp_to_next(level: int) -> int:
    return config.xp_to_next(level)


def total_xp_for_level(level: int) -> int:
    return config.total_xp_for_level(level)


def xp_into_level(xp: int) -> int:
    return config.xp_into_level(xp)


def progress(xp: int) -> tuple[int, int]:
    """(XP earned this level, XP needed for the next one)."""
    level = config.level_for_xp(xp)
    return xp_into_level(xp), config.xp_to_next(level)


@dataclass(frozen=True, slots=True)
class Award:
    guild_id: int
    user_id: int
    level_before: int
    level_after: int
    xp: int
    gained: int
    messages: int
    voice_seconds: int

    @property
    def leveled_up(self) -> bool:
        return self.level_after > self.level_before


def _int(value: object) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def _record_profile(record: dict[str, Any]) -> dict[str, Any]:
    xp = max(0, _int(record.get("xp")))
    return {
        "xp": xp,
        "level": config.level_for_xp(xp),
        "messages": max(0, _int(record.get("messages"))),
        "voice_seconds": max(0, _int(record.get("voice_seconds"))),
        "last_xp": float(record.get("last_xp", 0.0) or 0.0),
    }


# --- storage ---------------------------------------------------------------


class LevelBook:
    """One XP profile per member per guild, JSON-backed through Store."""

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

    def profile(self, guild_id: int, user_id: int) -> dict[str, Any]:
        record = self._users(self._raw(), guild_id).get(str(user_id))
        if not isinstance(record, dict):
            record = {}
        return _record_profile(record)

    def award(
        self,
        guild_id: int,
        user_id: int,
        amount: int,
        *,
        messages: int = 0,
        voice_seconds: int = 0,
    ) -> Award:
        """Add XP and return the before/after snapshot."""
        return self._change(
            guild_id,
            user_id,
            delta=int(amount),
            messages=messages,
            voice_seconds=voice_seconds,
        )

    def set_xp(self, guild_id: int, user_id: int, xp: int) -> Award:
        """Overwrite total XP (mainly for staff fixes)."""
        return self._change(guild_id, user_id, absolute=max(0, int(xp)))

    def _change(
        self,
        guild_id: int,
        user_id: int,
        *,
        delta: int = 0,
        absolute: int | None = None,
        messages: int = 0,
        voice_seconds: int = 0,
    ) -> Award:
        data = self._raw()
        users = self._users(data, guild_id)
        key = str(user_id)
        record = users.get(key)
        if not isinstance(record, dict):
            record = {}
            users[key] = record

        old_xp = max(0, _int(record.get("xp")))
        new_xp = max(0, absolute if absolute is not None else old_xp + delta)
        before = config.level_for_xp(old_xp)
        after = config.level_for_xp(new_xp)

        record["xp"] = new_xp
        record["level"] = after
        record["messages"] = max(0, _int(record.get("messages"))) + max(0, int(messages))
        record["voice_seconds"] = max(0, _int(record.get("voice_seconds"))) + max(
            0, int(voice_seconds)
        )
        record["last_xp"] = time.time()
        self._write(data)

        return Award(
            guild_id=guild_id,
            user_id=user_id,
            level_before=before,
            level_after=after,
            xp=new_xp,
            gained=new_xp - old_xp,
            messages=record["messages"],
            voice_seconds=record["voice_seconds"],
        )

    def reset_user(self, guild_id: int, user_id: int) -> bool:
        data = self._raw()
        users = self._users(data, guild_id)
        removed = users.pop(str(user_id), None) is not None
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

    def entries(self, guild_id: int) -> list[dict[str, Any]]:
        """Every ranked profile in the guild, highest XP first."""
        rows: list[dict[str, Any]] = []
        for key, record in self._users(self._raw(), guild_id).items():
            if not key.isdigit() or not isinstance(record, dict):
                continue
            profile = _record_profile(record)
            if profile["xp"] <= 0:
                continue
            rows.append({"user_id": int(key), **profile})
        rows.sort(key=lambda row: (-row["xp"], row["user_id"]))
        return rows

    def top(self, guild_id: int, limit: int = 10) -> list[dict[str, Any]]:
        return self.entries(guild_id)[: max(1, limit)]

    def count(self, guild_id: int) -> int:
        return len(self.entries(guild_id))

    def rank(self, guild_id: int, user_id: int) -> tuple[int, int]:
        """(position, total). Position 0 means the member has no XP yet."""
        rows = self.entries(guild_id)
        xp = self.profile(guild_id, user_id)["xp"]
        if xp <= 0:
            return 0, len(rows)
        position = 1 + sum(1 for row in rows if row["xp"] > xp)
        return position, len(rows)


def book(bot: Any) -> LevelBook:
    """One instance per client, cached on the bot object."""
    existing = getattr(bot, "_level_book", None)
    if existing is None:
        existing = LevelBook(bot.store)
        bot._level_book = existing
    return existing


# --- level roles -----------------------------------------------------------


def desired_role_ids(level: int) -> set[int]:
    """Roles the member should hold at ``level``."""
    if not config.LEVEL_ROLES:
        return set()
    if config.STACK_ROLES:
        return {
            int(role_id)
            for threshold, role_id in config.LEVEL_ROLES.items()
            if role_id and int(threshold) <= level
        }
    _, reward_id = config.reward_for_level(level)
    return {int(reward_id)} if reward_id else set()


def reward_issues(guild: discord.Guild) -> list[tuple[int, int, str]]:
    """Configured rewards the bot cannot hand out, as (level, role ID, reason)."""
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
    level: int,
    *,
    reason: str | None = None,
) -> tuple[list[discord.Role], list[discord.Role]]:
    """Bring a member's level roles in line with ``level``.

    Returns the roles added and removed. Missing, managed, or too-high roles are
    skipped so one bad ID in config never breaks leveling.
    """
    guild = member.guild
    if guild is None:
        return [], []

    desired = desired_role_ids(level)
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

    text = reason or f"{config.ROLE_REASON} · level {level}"
    try:
        if add:
            await member.add_roles(*add, reason=text)
        if remove:
            await member.remove_roles(*remove, reason=text)
    except discord.Forbidden:
        log.warning(
            "leveling: missing permission to update roles for %s in %s",
            member,
            guild.name,
        )
        return [], []
    except discord.HTTPException:
        log.exception("leveling: role update failed for %s in %s", member, guild.name)
        return [], []

    return add, remove
