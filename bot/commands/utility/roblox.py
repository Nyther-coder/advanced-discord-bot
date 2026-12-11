from __future__ import annotations

import discord
from discord.ext import commands

from bot.config import roblox as settings
from bot.core.command import Command
from bot.lib import roblox, ui
from bot.lib.ctx import bot_of, user_of

COMMAND = Command(
    name="roblox",
    category="utility",
    icon="id",
    description="Link your Roblox account and show your verified user ID.",
    usage="roblox",
    examples=["?roblox", "/roblox"],
    cooldown=3,
    guild_only=True,
)


async def execute(target: discord.Interaction | commands.Context) -> None:
    if not settings.ENABLED:
        await ui.deliver(
            target,
            ui.notice("Roblox account linking is turned off.", title="Roblox"),
            ephemeral=True,
        )
        return

    bot = bot_of(target)
    user = user_of(target)
    view = roblox.panel(roblox.book(bot), user.id)
    await ui.deliver(target, view, ephemeral=True)
