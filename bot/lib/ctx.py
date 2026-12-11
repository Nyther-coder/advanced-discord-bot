from __future__ import annotations

"""Surface-neutral helpers so one callback serves both prefix and slash."""

import math

import discord
from discord.ext import commands

Target = discord.Interaction | commands.Context


def latency_ms(bot: discord.Client) -> float | None:
    value = bot.latency * 1000
    return round(value, 2) if math.isfinite(value) else None


def bot_of(target: Target) -> discord.Client:
    return target.client if isinstance(target, discord.Interaction) else target.bot


def guild_id_of(target: Target) -> int | None:
    if isinstance(target, discord.Interaction):
        return target.guild_id
    return target.guild.id if target.guild else None


def user_of(target: Target) -> discord.abc.User:
    return target.user if isinstance(target, discord.Interaction) else target.author


def channel_id_of(target: Target) -> int | None:
    if isinstance(target, discord.Interaction):
        return target.channel_id
    channel = getattr(target, "channel", None)
    return channel.id if channel is not None else None


async def respond(target: Target, content: str, *, ephemeral: bool = False) -> None:
    await send(target, content, ephemeral=ephemeral)


async def send(
    target: Target,
    content: str | None = None,
    *,
    embed: discord.Embed | None = None,
    view: discord.ui.LayoutView | discord.ui.View | None = None,
    ephemeral: bool = False,
) -> discord.Message | None:
    if isinstance(target, discord.Interaction):
        if target.response.is_done():
            return await target.followup.send(
                content=content, embed=embed, view=view, ephemeral=ephemeral
            )
        await target.response.send_message(
            content=content, embed=embed, view=view, ephemeral=ephemeral
        )
        try:
            return await target.original_response()
        except discord.HTTPException:
            return None

    return await target.reply(content=content, embed=embed, view=view, mention_author=False)


async def edit(target: Target, content: str) -> None:
    if isinstance(target, discord.Interaction):
        if target.response.is_done():
            await target.edit_original_response(content=content)
        else:
            await target.response.send_message(content)
        return

    message = getattr(target, "message", None)
    if message is not None:
        await message.edit(content=content)
    else:
        await target.reply(content, mention_author=False)
