from __future__ import annotations

import time
from dataclasses import dataclass

import discord

from bot.config import permissions
from bot.core.command import Command
from bot.lib.ctx import Target, channel_id_of, guild_id_of, user_of

_PRUNE_THRESHOLD = 5_000


def _pretty(permission: str) -> str:
    return permission.replace("_", " ").title()


@dataclass(frozen=True, slots=True)
class GuardResult:
    ok: bool
    message: str = ""


class GuardState:
    """Cooldowns, guild/owner gates, permission flags, and role allowlists."""

    def __init__(self) -> None:
        self._cooldowns: dict[tuple[str, int], float] = {}

    async def check(
        self, bot: discord.Client, command: Command, target: Target
    ) -> GuardResult:
        user = user_of(target)
        guild_id = guild_id_of(target)

        if command.guild_only and guild_id is None:
            return GuardResult(False, "Use this inside a server.")

        if command.owner_only and not await bot.is_owner(user):
            return GuardResult(False, "Only the bot owner can run this.")

        allowed_roles = permissions.roles_for(command.name)
        if allowed_roles:
            if guild_id is None:
                return GuardResult(False, "Use this inside a server.")
            if not self._role_allowed(user, allowed_roles):
                return GuardResult(False, "Your roles are not cleared for this command.")

        allowed_channels = permissions.channels_for(command.name)
        if allowed_channels:
            if guild_id is None:
                return GuardResult(False, "Use this inside a server.")
            if channel_id_of(target) not in allowed_channels:
                return GuardResult(False, "This command is not available in this channel.")

        if command.permissions:
            if guild_id is None:
                return GuardResult(False, "Use this inside a server.")
            granted = getattr(user, "guild_permissions", discord.Permissions.none())
            missing = [name for name in command.permissions if not getattr(granted, name, False)]
            if missing:
                nodes = ", ".join(f"**{_pretty(name)}**" for name in sorted(missing))
                return GuardResult(False, f"You need {nodes} here.")

        if command.cooldown > 0:
            key = (command.name, user.id)
            now = time.monotonic()
            expires = self._cooldowns.get(key, 0.0)
            if now < expires:
                return GuardResult(False, f"Slow down — {expires - now:.1f}s left.")
            self._cooldowns[key] = now + command.cooldown
            if len(self._cooldowns) > _PRUNE_THRESHOLD:
                self._prune(now)

        return GuardResult(True)

    @staticmethod
    def _role_allowed(user: discord.abc.User, allowed_roles: tuple[int, ...]) -> bool:
        if permissions.ADMIN_BYPASS:
            granted = getattr(user, "guild_permissions", discord.Permissions.none())
            if granted.administrator:
                return True

        held = {role.id for role in getattr(user, "roles", ())}
        return not held.isdisjoint(allowed_roles)

    def _prune(self, now: float) -> None:
        stale = [key for key, expires in self._cooldowns.items() if expires <= now]
        for key in stale:
            self._cooldowns.pop(key, None)
