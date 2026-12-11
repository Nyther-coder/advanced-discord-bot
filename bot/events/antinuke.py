"""Discord event bridge for the anti-nuke engine."""

from __future__ import annotations

import discord

from bot.lib.antinuke import AntiNuke, service

_engine: AntiNuke | None = None


async def on_ready() -> None:
    if _engine is not None:
        await _engine.on_ready()


async def on_message(message: discord.Message) -> None:
    if _engine is not None:
        await _engine.on_message(message)


async def on_member_ban(guild: discord.Guild, user: discord.User) -> None:
    if _engine is not None:
        await _engine.on_member_ban(guild, user)


async def on_member_remove(member: discord.Member) -> None:
    if _engine is not None:
        await _engine.on_member_remove(member)


async def on_guild_channel_create(channel: discord.abc.GuildChannel) -> None:
    if _engine is not None:
        await _engine.on_guild_channel_create(channel)


async def on_guild_channel_delete(channel: discord.abc.GuildChannel) -> None:
    if _engine is not None:
        await _engine.on_guild_channel_delete(channel)


async def on_guild_channel_update(
    before: discord.abc.GuildChannel,
    after: discord.abc.GuildChannel,
) -> None:
    if _engine is not None:
        await _engine.on_guild_channel_update(before, after)


async def on_guild_role_create(role: discord.Role) -> None:
    if _engine is not None:
        await _engine.on_guild_role_create(role)


async def on_guild_role_delete(role: discord.Role) -> None:
    if _engine is not None:
        await _engine.on_guild_role_delete(role)


async def on_guild_role_update(before: discord.Role, after: discord.Role) -> None:
    if _engine is not None:
        await _engine.on_guild_role_update(before, after)


async def on_guild_update(before: discord.Guild, after: discord.Guild) -> None:
    if _engine is not None:
        await _engine.on_guild_update(before, after)


async def on_guild_emojis_update(
    guild: discord.Guild,
    before: list[discord.Emoji],
    after: list[discord.Emoji],
) -> None:
    if _engine is not None:
        await _engine.on_guild_emojis_update(guild, before, after)


async def on_invite_delete(invite: discord.Invite) -> None:
    if _engine is not None:
        await _engine.on_invite_delete(invite)


async def on_member_update(before: discord.Member, after: discord.Member) -> None:
    if _engine is not None:
        await _engine.on_member_update(before, after)


async def on_member_join(member: discord.Member) -> None:
    if _engine is not None:
        await _engine.on_member_join(member)


async def on_audit_log_entry_create(entry: discord.AuditLogEntry) -> None:
    if _engine is not None:
        await _engine.on_audit_log_entry_create(entry)


def setup(bot: discord.Client) -> None:
    global _engine
    _engine = service(bot)
    bot.add_listener(on_ready, "on_ready")
    bot.add_listener(on_message, "on_message")
    bot.add_listener(on_member_ban, "on_member_ban")
    bot.add_listener(on_member_remove, "on_member_remove")
    bot.add_listener(on_guild_channel_create, "on_guild_channel_create")
    bot.add_listener(on_guild_channel_delete, "on_guild_channel_delete")
    bot.add_listener(on_guild_channel_update, "on_guild_channel_update")
    bot.add_listener(on_guild_role_create, "on_guild_role_create")
    bot.add_listener(on_guild_role_delete, "on_guild_role_delete")
    bot.add_listener(on_guild_role_update, "on_guild_role_update")
    bot.add_listener(on_guild_update, "on_guild_update")
    bot.add_listener(on_guild_emojis_update, "on_guild_emojis_update")
    bot.add_listener(on_invite_delete, "on_invite_delete")
    bot.add_listener(on_member_update, "on_member_update")
    bot.add_listener(on_member_join, "on_member_join")
    bot.add_listener(on_audit_log_entry_create, "on_audit_log_entry_create")
