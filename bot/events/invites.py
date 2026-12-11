from __future__ import annotations

import logging
import time

import discord

from bot.config import invites as settings
from bot.lib import invites

log = logging.getLogger("bot.invites.events")

_bot: discord.Client | None = None
_tracker = invites.InviteTracker()
_checked: set[str] = set()


def _enabled() -> bool:
    return bool(_bot is not None and settings.ENABLED and settings.LOG_CHANNEL_ID)


async def on_member_join(member: discord.Member) -> None:
    bot = _bot
    if bot is None or not _enabled():
        return
    if member.bot and not settings.TRACK_BOTS:
        return

    guild = member.guild
    try:
        invite = None
        if not member.bot:
            invite = await _tracker.used(guild)

        record, stats = invites.book(bot).record_join(
            guild.id,
            member.id,
            invite_code=invite.code if invite is not None else "",
            inviter_id=invite.inviter_id if invite is not None else 0,
        )
        await invites.send_log(
            bot,
            guild,
            invites.join_card(member, invite, record, stats),
        )
        log.info(
            "invites: %s joined %s via %s",
            member.id,
            guild.id,
            invite.code if invite is not None else "unknown",
        )
    except Exception:  # noqa: BLE001 - never break member events
        log.exception("invites: join log failed for %s", member.id)


async def on_member_remove(member: discord.Member) -> None:
    bot = _bot
    if bot is None or not _enabled():
        return
    if member.bot and not settings.TRACK_BOTS:
        return

    guild = member.guild
    try:
        record, stats = invites.book(bot).record_leave(guild.id, member.id)
        await invites.send_log(
            bot,
            guild,
            invites.leave_card(member, record, stats),
        )
        log.info(
            "invites: %s left %s (invite %s)",
            member.id,
            guild.id,
            record.invite_code if record is not None else "unknown",
        )
    except Exception:  # noqa: BLE001 - never break member events
        log.exception("invites: leave log failed for %s", member.id)


async def on_invite_create(invite: discord.Invite) -> None:
    if _bot is None or not settings.ENABLED:
        return
    _tracker.note_create(invite)


async def on_invite_delete(invite: discord.Invite) -> None:
    if _bot is None or not settings.ENABLED:
        return
    _tracker.note_delete(invite)


async def on_guild_join(guild: discord.Guild) -> None:
    if _bot is None or not _enabled():
        return
    await _tracker.refresh(guild)
    invites.check_channel(_bot, guild)


async def on_ready() -> None:
    bot = _bot
    if bot is None or not settings.ENABLED:
        return
    if not settings.LOG_CHANNEL_ID:
        if "idle" not in _checked:
            _checked.add("idle")
            log.info(
                "invites: LOG_CHANNEL_ID is 0; join/leave tracking is idle"
            )
        return

    for guild in bot.guilds:
        await _tracker.refresh(guild)
        invites.check_channel(bot, guild)

    if "ready" not in _checked:
        _checked.add("ready")
        log.info(
            "invites: cached invites for %d guild(s) and logging to channel %s",
            len(bot.guilds),
            settings.LOG_CHANNEL_ID,
        )


def setup(bot: discord.Client) -> None:
    global _bot
    _bot = bot
    bot.add_listener(on_member_join, "on_member_join")
    bot.add_listener(on_member_remove, "on_member_remove")
    bot.add_listener(on_invite_create, "on_invite_create")
    bot.add_listener(on_invite_delete, "on_invite_delete")
    bot.add_listener(on_guild_join, "on_guild_join")
    bot.add_listener(on_ready, "on_ready")
