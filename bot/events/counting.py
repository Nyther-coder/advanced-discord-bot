"""Watch the configured counting channel."""

from __future__ import annotations

import logging

import discord

from bot.config import counting as settings
from bot.config import theme
from bot.lib import counting, emoji, ui

E = emoji.E

log = logging.getLogger("bot.counting.events")

_bot: discord.Client | None = None


async def _invalid(
    message: discord.Message,
    number: int,
    expected: int,
    *,
    repeated: bool,
) -> None:
    if repeated:
        body = f"{message.author.mention}, you can't count twice in a row."
    else:
        body = f"{message.author.mention}, that wasn't the next number."

    avatar = getattr(getattr(message.author, "display_avatar", None), "url", None)
    widget = ui.card(
        title=f"{E.cross} Invalid count",
        body=body,
        sections=(
            (f"{E.number} Expected", f"**{expected}**"),
            (f"{E.message} You sent", f"**{number}**"),
        ),
        footer="The count was reset to 0 · Start again with 1",
        accent=theme.ERROR,
        thumbnail=avatar,
    )
    try:
        await message.channel.send(
            view=widget,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.warning("counting: could not report a bad count in %s", message.channel.id)


async def _react(message: discord.Message) -> None:
    reaction = counting.reaction(settings.REACTION)
    if reaction is None:
        return
    try:
        await message.add_reaction(reaction)
    except discord.HTTPException:
        log.warning("counting: could not react in %s", message.channel.id)


async def on_message(message: discord.Message) -> None:
    if _bot is None or not settings.ENABLED or settings.CHANNEL_ID <= 0:
        return
    if message.guild is None or message.author.bot:
        return
    if getattr(message, "webhook_id", None) is not None:
        return
    if message.channel.id != settings.CHANNEL_ID:
        return

    number = counting.parse_number(message.content)
    if number is None:
        return  # normal chat, attachment-only messages, commands

    state = counting.get_state(_bot, settings.CHANNEL_ID)
    expected = counting.expected_count(state)

    if state.last_user == message.author.id:
        counting.reset_state(_bot, settings.CHANNEL_ID)
        await _invalid(message, number, expected, repeated=True)
        return

    if number != expected:
        counting.reset_state(_bot, settings.CHANNEL_ID)
        await _invalid(message, number, expected, repeated=False)
        return

    counting.save_state(
        _bot,
        settings.CHANNEL_ID,
        counting.State(count=number, last_user=message.author.id),
    )
    await _react(message)


def setup(bot: discord.Client) -> None:
    global _bot
    _bot = bot
    if settings.ENABLED and settings.CHANNEL_ID <= 0:
        log.warning("counting: CHANNEL_ID is 0; counting is idle")
    bot.add_listener(on_message, "on_message")
