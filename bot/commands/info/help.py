from __future__ import annotations

import discord
from discord.ext import commands

from bot.components.help import builder
from bot.core.command import Command, Param
from bot.lib import ui
from bot.lib.ctx import bot_of

COMMAND = Command(
    name="help",
    category="info",
    icon="compass",
    description="Browse every command, its parameters, and examples.",
    usage="help [command]",
    examples=["?help", "?help ping", "/help", "/help command:ping"],
    params=(
        Param(
            name="command",
            description="Command name to open directly.",
            type="string",
            required=False,
        ),
    ),
)


async def execute(target: discord.Interaction | commands.Context, command: str | None = None) -> None:
    registry = bot_of(target).registry  # type: ignore[attr-defined]

    if command:
        found = registry.get(command.lower().lstrip("/?"))
        if found is not None and not found.hidden:
            view = builder.detail(found)
        else:
            view = builder.unknown(command, registry)
    else:
        view = builder.overview(registry)

    await ui.deliver(target, view)
