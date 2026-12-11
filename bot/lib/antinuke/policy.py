"""Exemptions, authorization, and role-hierarchy checks."""

from __future__ import annotations

from dataclasses import dataclass

import discord

from bot.config import antinuke as settings


@dataclass(frozen=True, slots=True)
class Exemption:
    exempt: bool
    reason: str = ""
    manageable: bool = True


def _member(guild: discord.Guild, user_id: int) -> discord.Member | None:
    return guild.get_member(user_id)


def _held_role_ids(member: discord.Member) -> set[int]:
    return {role.id for role in getattr(member, "roles", ())}


def is_exempt(
    guild: discord.Guild,
    bot: discord.Client,
    config: dict,
    trigger: str,
    user_id: int,
    *,
    mention_admin: bool = False,
) -> Exemption:
    if user_id <= 0:
        return Exemption(True, "Unknown executor.")

    bot_id = getattr(getattr(bot, "user", None), "id", 0)
    if user_id == bot_id:
        return Exemption(True, "This is my own account.")
    if user_id == guild.owner_id:
        return Exemption(True, "The server owner is always exempt.")

    member = _member(guild, user_id)
    if member is None:
        return Exemption(
            True,
            "Executor is not in the member cache, so I cannot verify role hierarchy.",
            manageable=False,
        )

    if settings.EXEMPT_USER_IDS and user_id in settings.EXEMPT_USER_IDS:
        return Exemption(True, "User is in the config exemption list.")
    if config.get("exempt_users") and user_id in config["exempt_users"]:
        return Exemption(True, "User is on the server exemption list.")

    role_ids = _held_role_ids(member)
    if settings.EXEMPT_ROLE_IDS and role_ids.intersection(settings.EXEMPT_ROLE_IDS):
        return Exemption(True, "Member holds a config-exempt role.")
    if config.get("exempt_roles") and role_ids.intersection(config["exempt_roles"]):
        return Exemption(True, "Member holds a server-exempt role.")

    trigger_config = config.get("triggers", {}).get(trigger, {})
    if isinstance(trigger_config, dict):
        if user_id in trigger_config.get("exempt_users", ()):
            return Exemption(True, "User is exempt for this trigger.")
        if role_ids.intersection(trigger_config.get("exempt_roles", ())):
            return Exemption(True, "Member holds a role exempt for this trigger.")

    if mention_admin and settings.MENTION_SPAM_EXEMPT_ADMINS:
        if getattr(member.guild_permissions, "administrator", False):
            return Exemption(True, "Administrators are exempt from mention spam.")

    me = guild.me
    if me is None:
        return Exemption(True, "I cannot verify my role hierarchy.", manageable=False)
    if member.top_role >= me.top_role:
        return Exemption(
            True,
            "Member's highest role is above mine, so I cannot manage them.",
            manageable=False,
        )

    return Exemption(False, "", manageable=True)


def is_authorized(member: discord.Member, guild: discord.Guild) -> bool:
    if member.id == guild.owner_id:
        return True
    if getattr(member.guild_permissions, "administrator", False):
        return True
    if settings.SECURITY_ADMIN_USER_IDS and member.id in settings.SECURITY_ADMIN_USER_IDS:
        return True
    role_ids = _held_role_ids(member)
    return bool(
        settings.SECURITY_ADMIN_ROLE_IDS
        and role_ids.intersection(settings.SECURITY_ADMIN_ROLE_IDS)
    )


def manageable_role(guild: discord.Guild, role: discord.Role) -> bool:
    me = guild.me
    if me is None:
        return False
    return not role.is_default() and not role.managed and role < me.top_role


def can_manage_member(guild: discord.Guild, member: discord.Member) -> bool:
    me = guild.me
    if me is None:
        return False
    return member.id != guild.owner_id and member.top_role < me.top_role


def health(guild: discord.Guild, bot: discord.Client) -> dict[str, object]:
    me = guild.me
    permissions = me.guild_permissions if me is not None else discord.Permissions.none()
    required = {
        "view_audit_log": "View Audit Log",
        "manage_roles": "Manage Roles",
        "kick_members": "Kick Members",
        "ban_members": "Ban Members",
        "manage_channels": "Manage Channels",
        "manage_webhooks": "Manage Webhooks",
        "manage_messages": "Manage Messages",
        "manage_expressions": "Manage Expressions",
    }
    missing = [
        label
        for name, label in required.items()
        if not getattr(permissions, name, False)
    ]
    return {
        "missing": missing,
        "top_role": me.top_role.position if me is not None else -1,
        "roles": len(guild.roles),
        "can_manage": bool(me is not None and me.top_role.position > 0),
    }


def protected_permissions(permissions: discord.Permissions) -> list[str]:
    return [
        name
        for name in settings.DANGEROUS_PERMISSIONS
        if getattr(permissions, name, False)
    ]
