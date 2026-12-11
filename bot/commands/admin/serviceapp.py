from __future__ import annotations

import discord
from discord.ext import commands

from bot.commands.admin import _staff_apps
from bot.lib import staff_apps

COMMAND = _staff_apps.command_for(staff_apps.SERVICE)


async def execute(
    target: discord.Interaction | commands.Context,
    action: str,
) -> None:
    await _staff_apps.execute(target, staff_apps.SERVICE, action)
