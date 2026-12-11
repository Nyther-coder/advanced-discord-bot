from __future__ import annotations

import time

import discord

from bot.config import theme
from bot.lib import emoji, ui
from bot.lib.afk import book
from bot.lib.duration import humanize

E = emoji.E
LIFETIME = 10

_bot: discord.Client | None = None


async def on_message(message: discord.Message) -> None:
    if message.author.bot or message.guild is None or _bot is None:
        return

    bot = _bot
    book_ = book(bot)
    guild_id = message.guild.id

    await _welcome_back(message, book_, guild_id)
    await _answer_mentions(message, book_, guild_id)


async def _welcome_back(message: discord.Message, book_, guild_id: int) -> None:
    record = book_.active(message.author.id, guild_id)
    if record is None:
        return

    book_.clear(message.author.id)
    seconds = int(time.time() - float(record.get("since", time.time())))
    mentions = int(record.get("mentions", 0))
    name = getattr(message.author, "display_name", message.author.name)

    widget = ui.card(
        title=f"{E.wave} Welcome back, {name}",
        body="\n".join(
            [
                "Your AFK status is cleared.",
                ui.row("timer", "Away", humanize(seconds) if seconds > 0 else "a moment"),
                ui.row("bell", "Mentions", str(mentions)),
            ]
        ),
        accent=theme.SUCCESS,
        thumbnail=getattr(message.author, "display_avatar", None)
        and message.author.display_avatar.url,
    )
    try:
        await message.reply(view=widget, mention_author=False, delete_after=LIFETIME)
    except discord.HTTPException:
        pass


async def _answer_mentions(message: discord.Message, book_, guild_id: int) -> None:
    if not message.mentions:
        return

    seen: set[int] = set()

    for mentioned in message.mentions:
        if mentioned.bot or mentioned.id == message.author.id or mentioned.id in seen:
            continue
        seen.add(mentioned.id)

        record = book_.active(mentioned.id, guild_id)
        if record is None:
            continue

        total = book_.bump(mentioned.id)
        reason = record.get("reason", "AFK")
        name = getattr(mentioned, "display_name", mentioned.name)

        try:
            await message.reply(
                content=f"{E.moon} **{name}** is away — {reason}",
                mention_author=False,
                delete_after=LIFETIME,
            )
        except discord.HTTPException:
            pass

        await _ping_back(mentioned, message, total)


async def _ping_back(mentioned, message: discord.Message, total: int) -> None:
    widget = ui.card(
        title=f"{E.bell} You were mentioned",
        body="\n".join(
            [
                ui.row("server", "Server", message.guild.name),
                ui.row("user", "By", str(message.author)),
                ui.row("bell", "Mentions", str(total)),
                ui.row("link", "Jump", f"[Open the message]({message.jump_url})"),
            ]
        ),
        accent=theme.ACCENT,
        thumbnail=message.guild.icon.url if message.guild.icon else None,
    )
    try:
        await mentioned.send(view=widget)
        return
    except discord.HTTPException:
        pass

    try:
        await mentioned.send(
            f"{E.bell} You were mentioned in {message.guild.name} by {message.author}.\n"
            f"Mentions while away: {total}\n{message.jump_url}"
        )
    except discord.HTTPException:
        pass


def setup(bot: discord.Client) -> None:
    global _bot
    _bot = bot
    bot.add_listener(on_message, "on_message")
