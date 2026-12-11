from __future__ import annotations

import discord
from discord.ext import commands

from bot.config import giveaways as settings
from bot.core.command import Command
from bot.lib import giveaways, ui
from bot.lib.ctx import bot_of, user_of

COMMAND = Command(
    name="giveaway",
    category="utility",
    icon="gift",
    description="Open the giveaway builder and post an entry panel.",
    usage="giveaway",
    examples=["?giveaway", "/giveaway"],
    cooldown=5,
    guild_only=True,
    permissions=("manage_messages",),
)


async def execute(target: discord.Interaction | commands.Context) -> None:
    if not settings.ENABLED:
        await ui.deliver(
            target,
            ui.notice("Giveaways are disabled in the config.", title="Giveaways off"),
            ephemeral=True,
        )
        return

    guild = target.guild
    bot = bot_of(target)
    actor = user_of(target)
    channel = getattr(target, "channel", None)
    channel_id = 0
    if channel is not None and not giveaways.channel_problem(guild, channel):
        channel_id = channel.id

    builder = giveaways.new_builder(
        bot,
        owner_id=actor.id,
        guild_id=guild.id,
        channel_id=channel_id,
        host_id=actor.id,
    )
    view = giveaways.builder_view(builder, guild)
    await ui.deliver(target, view, ephemeral=True)
