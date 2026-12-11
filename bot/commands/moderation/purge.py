from __future__ import annotations

import asyncio
import logging
from collections.abc import MutableSet

import discord
from discord.ext import commands

from bot.config import theme
from bot.core.command import Command, Param
from bot.lib import emoji, ui
from bot.lib.ctx import bot_of, user_of

E = emoji.E
log = logging.getLogger("bot.purge")

MAX_PURGE = 100
RESULT_TTL_SECONDS = 8

# Keep references to auto-delete tasks so they cannot be garbage collected
# while sleeping.
_expiring: MutableSet[asyncio.Task[None]] = set()

COMMAND = Command(
    name="purge",
    category="moderation",
    icon="broom",
    description="Delete the latest messages in this channel.",
    usage="purge <amount>",
    examples=["?purge 25", "/purge amount:25"],
    params=(
        Param(
            name="amount",
            description="How many recent messages to delete (1-100).",
            type="integer",
            required=True,
            min_value=1,
            max_value=MAX_PURGE,
        ),
    ),
    cooldown=3,
    guild_only=True,
    permissions=("manage_messages",),
)


async def _expire(message: discord.Message, seconds: float) -> None:
    if seconds > 0:
        await asyncio.sleep(seconds)
    try:
        await message.delete()
    except discord.HTTPException:
        pass


def _expire_later(message: discord.Message, seconds: float) -> None:
    task = asyncio.create_task(_expire(message, seconds))
    _expiring.add(task)
    task.add_done_callback(_expiring.discard)


def _resolve_channel(
    target: discord.Interaction | commands.Context,
) -> discord.abc.GuildChannel | None:
    channel = getattr(target, "channel", None)
    if channel is not None:
        return channel
    channel_id = getattr(target, "channel_id", None)
    if channel_id is None:
        return None
    return bot_of(target).get_channel(channel_id)


def _resolve_guild(
    target: discord.Interaction | commands.Context,
) -> discord.Guild | None:
    guild = getattr(target, "guild", None)
    if guild is not None:
        return guild
    guild_id = getattr(target, "guild_id", None)
    if guild_id is None:
        return None
    return bot_of(target).get_guild(guild_id)


async def _send(
    target: discord.Interaction | commands.Context,
    widget: discord.ui.LayoutView,
    *,
    ephemeral: bool = False,
) -> None:
    if isinstance(target, discord.Interaction):
        await ui.deliver(target, widget, ephemeral=ephemeral)
        return

    try:
        message = await target.channel.send(
            view=widget,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.exception("purge: could not send the result card")
        return
    _expire_later(message, RESULT_TTL_SECONDS)


async def _error(
    target: discord.Interaction | commands.Context,
    body: str,
    *,
    title: str,
) -> None:
    await _send(target, ui.error(body, title=title))


async def execute(
    target: discord.Interaction | commands.Context,
    amount: int,
) -> None:
    actor = user_of(target)
    channel = _resolve_channel(target)

    if amount < 1 or amount > MAX_PURGE:
        await _error(
            target,
            f"Use a number between **1** and **{MAX_PURGE}**.",
            title="Bad amount",
        )
        return

    if channel is None or not callable(getattr(channel, "purge", None)):
        await _error(
            target,
            "Purge only works in text channels and threads.",
            title="Unsupported channel",
        )
        return

    guild = _resolve_guild(target)
    me = getattr(guild, "me", None)
    if me is None:
        await _error(target, "I cannot read my permissions right now.", title="Purge failed")
        return

    permissions = channel.permissions_for(me)
    missing = []
    if not permissions.manage_messages:
        missing.append("**Manage Messages**")
    if not permissions.read_message_history:
        missing.append("**Read Message History**")
    if missing:
        await _error(
            target,
            f"I need {' and '.join(missing)} in {channel.mention}.",
            title="Missing permission",
        )
        return

    if isinstance(target, discord.Interaction):
        await target.response.defer(ephemeral=True)

    try:
        deleted = await channel.purge(
            limit=amount,
            bulk=True,
            reason=f"Purge by {actor} ({actor.id})",
        )
    except discord.Forbidden:
        await _error(
            target,
            "Discord refused to delete those messages. Check my permissions.",
            title="Purge failed",
        )
        return
    except discord.HTTPException:
        await _error(
            target,
            "Discord could not finish the purge. Try a smaller amount.",
            title="Purge failed",
        )
        return

    count = len(deleted)
    if count == 0:
        await _send(
            target,
            ui.notice(
                "No messages were deleted. The channel may already be empty.",
                title="Nothing deleted",
            ),
        )
        return

    body = "\n".join(
        (
            ui.row("trash", "Deleted", f"**{count}** {'message' if count == 1 else 'messages'}"),
            ui.row("message", "Channel", channel.mention),
        )
    )
    footer = f"Requested by {actor} · Limit {amount}"
    if count < amount:
        footer = f"Requested by {actor} · Deleted {count} of {amount}"

    widget = ui.card(
        title=f"{E.broom} Messages purged",
        body=body,
        footer=footer,
        accent=theme.SUCCESS,
    )
    await _send(target, widget)
    log.info(
        "purge: %s deleted %d message(s) in %s",
        actor.id,
        count,
        channel.id,
    )
