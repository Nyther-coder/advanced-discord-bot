"""Delete messages that are not emoji-only in configured channels."""

from __future__ import annotations

import logging
import time

import discord

from bot.config import emoji_only as settings
from bot.config import theme
from bot.lib import emoji, emoji_only, ui

E = emoji.E
log = logging.getLogger("bot.emoji_only.events")

_bot: discord.Client | None = None
_warned: dict[tuple[int, int, int], float] = {}

MESSAGE_TYPES = frozenset(
    {
        discord.MessageType.default,
        discord.MessageType.reply,
    }
)


def _configured(channel: object) -> bool:
    ids = {getattr(channel, "id", None), getattr(channel, "parent_id", None)}
    return not ids.isdisjoint(settings.configured_channels())


def _warning(message: discord.Message) -> ui.Widget:
    return ui.card(
        title=f"{E.warn} Emoji only",
        body=(
            f"Your message in {message.channel.mention} was removed.\n"
            "This channel only accepts emoji."
        ),
        footer="Reactions are still available.",
        accent=theme.WARNING,
    )


def _has_media(message: discord.Message) -> bool:
    if getattr(message, "attachments", ()):
        return True
    if getattr(message, "stickers", ()):
        return True
    if getattr(message, "embeds", ()):
        return True
    return bool(getattr(message, "poll", None))


async def _warn(message: discord.Message) -> None:
    if not settings.WARN_IN_DM or message.author.bot:
        return

    now = time.monotonic()
    key = (message.guild.id, message.channel.id, message.author.id)
    if _warned.get(key, 0) > now:
        return

    cooldown = max(0.0, float(settings.WARN_COOLDOWN_SECONDS))
    _warned[key] = now + cooldown
    if len(_warned) > 500:
        for stale in [item for item, expiry in _warned.items() if expiry <= now]:
            _warned.pop(stale, None)

    try:
        await message.author.send(view=_warning(message))
    except discord.HTTPException:
        log.info("emoji-only: could not DM %s", message.author.id)


async def _enforce(message: discord.Message) -> None:
    if _bot is None or not settings.ENABLED:
        return
    if message.guild is None or not _configured(message.channel):
        return
    webhook = getattr(message, "webhook_id", None) is not None
    if webhook:
        if settings.IGNORE_WEBHOOKS:
            return
    elif message.author.bot and settings.IGNORE_BOTS:
        return
    if message.type not in MESSAGE_TYPES:
        return
    if emoji_only.is_emoji_only(message.content or "") and not _has_media(message):
        return

    try:
        await message.delete(reason="Emoji-only channel")
    except discord.NotFound:
        pass
    except discord.Forbidden:
        log.warning(
            "emoji-only: missing Manage Messages in channel %s",
            message.channel.id,
        )
        return
    except discord.HTTPException:
        log.warning(
            "emoji-only: could not delete message %s in channel %s",
            message.id,
            message.channel.id,
            exc_info=True,
        )
        return

    log.info(
        "emoji-only: removed message %s from %s in channel %s",
        message.id,
        message.author.id,
        message.channel.id,
    )
    await _warn(message)


async def on_message(message: discord.Message) -> None:
    await _enforce(message)


async def on_message_edit(before: discord.Message, after: discord.Message) -> None:
    if before.content == after.content and before.attachments == after.attachments:
        return
    await _enforce(after)


async def on_ready() -> None:
    bot = _bot
    if bot is None or not settings.ENABLED:
        return

    channels = settings.configured_channels()
    if not channels:
        log.info("emoji-only: no channels configured; the filter is idle")
        return

    ready = 0
    for channel_id in channels:
        channel = bot.get_channel(channel_id)
        if channel is None:
            log.warning("emoji-only: channel %s is not visible to me", channel_id)
            continue

        guild = getattr(channel, "guild", None)
        me = getattr(guild, "me", None) if guild is not None else None
        permissions = (
            channel.permissions_for(me) if me is not None else None
        )
        if permissions is None or not permissions.manage_messages:
            log.warning(
                "emoji-only: I need Manage Messages in channel %s",
                channel_id,
            )
            continue
        ready += 1

    log.info("emoji-only: enforcing %d channel(s)", ready)


def setup(bot: discord.Client) -> None:
    global _bot
    _bot = bot
    bot.add_listener(on_message, "on_message")
    bot.add_listener(on_message_edit, "on_message_edit")
    bot.add_listener(on_ready, "on_ready")
