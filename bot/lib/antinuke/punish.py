"""Punishment execution with partial-failure accounting."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import discord

from bot.lib.antinuke import policy

log = logging.getLogger("bot.antinuke.punish")


@dataclass(slots=True)
class PunishmentResult:
    ok: bool
    kind: str
    detail: str
    removed_roles: list[dict[str, object]] = field(default_factory=list)
    failed_roles: list[str] = field(default_factory=list)


def role_metadata(role: discord.Role) -> dict[str, object]:
    return {
        "id": role.id,
        "name": role.name,
        "position": role.position,
        "permissions": role.permissions.value,
        "colour": role.colour.value,
        "hoist": role.hoist,
        "mentionable": role.mentionable,
    }


async def _member(guild: discord.Guild, user_id: int) -> discord.Member | None:
    member = guild.get_member(user_id)
    if member is not None:
        return member
    try:
        return await guild.fetch_member(user_id)
    except discord.NotFound:
        return None
    except discord.HTTPException:
        return None


async def apply(
    guild: discord.Guild,
    bot: discord.Client,
    user_id: int,
    kind: str,
    *,
    reason: str,
) -> PunishmentResult:
    if kind not in {"clear_roles", "kick", "ban"}:
        return PunishmentResult(False, kind, "Unknown punishment.")

    bot_id = getattr(getattr(bot, "user", None), "id", 0)
    if user_id == guild.owner_id:
        return PunishmentResult(False, kind, "The server owner cannot be punished.")
    if user_id == bot_id:
        return PunishmentResult(False, kind, "I will not punish myself.")

    member = await _member(guild, user_id)
    if member is None:
        return PunishmentResult(False, kind, "The executor is no longer in the server.")
    if not policy.can_manage_member(guild, member):
        return PunishmentResult(
            False,
            kind,
            "The executor's highest role is not below mine.",
        )

    if kind == "clear_roles":
        removed: list[dict[str, object]] = []
        failed: list[str] = []
        for role in list(member.roles):
            if role.is_default():
                continue
            if not policy.manageable_role(guild, role):
                failed.append(f"{role.name} (role order or managed)")
                continue
            try:
                await member.remove_roles(role, reason=reason)
            except discord.Forbidden:
                failed.append(f"{role.name} (forbidden)")
            except discord.HTTPException as error:
                failed.append(f"{role.name} ({error.__class__.__name__})")
            else:
                removed.append(role_metadata(role))

        if not removed and not failed:
            return PunishmentResult(False, kind, "No manageable roles to remove.")
        detail = f"Removed {len(removed)} role(s)."
        if failed:
            detail += f" Could not remove: {', '.join(failed)}."
        return PunishmentResult(
            ok=bool(removed) and not failed,
            kind=kind,
            detail=detail,
            removed_roles=removed,
            failed_roles=failed,
        )

    try:
        if kind == "kick":
            await member.kick(reason=reason)
            return PunishmentResult(True, kind, "Kick accepted by Discord.")
        await member.ban(reason=reason, delete_message_days=0)
        return PunishmentResult(True, kind, "Ban accepted by Discord.")
    except discord.Forbidden:
        return PunishmentResult(
            False,
            kind,
            "Discord refused: check my role position and permissions.",
        )
    except discord.NotFound:
        return PunishmentResult(False, kind, "The executor is no longer in the server.")
    except discord.HTTPException as error:
        log.warning("antinuke: %s punishment failed for %s: %s", kind, user_id, error)
        return PunishmentResult(
            False,
            kind,
            f"Discord rejected the action ({error.__class__.__name__}).",
        )


async def restore_roles(
    guild: discord.Guild,
    bot: discord.Client,
    user_id: int,
    roles: list[dict[str, object]],
) -> tuple[list[str], list[str]]:
    bot_id = getattr(getattr(bot, "user", None), "id", 0)
    if user_id in {guild.owner_id, bot_id}:
        return [], ["Refusing to restore roles to the owner or myself."]

    member = await _member(guild, user_id)
    if member is None:
        return [], ["The member is no longer in the server."]
    if not policy.can_manage_member(guild, member):
        return [], ["The member's highest role is not below mine."]

    added: list[str] = []
    failed: list[str] = []
    for item in roles:
        try:
            role_id = int(item.get("id", 0))  # type: ignore[arg-type]
        except (TypeError, ValueError):
            continue
        role = guild.get_role(role_id)
        if role is None:
            failed.append(f"role {role_id} no longer exists")
            continue
        if role in member.roles:
            continue
        if not policy.manageable_role(guild, role):
            failed.append(f"{role.name} is not manageable")
            continue
        try:
            await member.add_roles(role, reason="Anti-Nuke role restoration")
        except discord.HTTPException:
            failed.append(f"{role.name} could not be added")
        else:
            added.append(role.name)
    return added, failed
