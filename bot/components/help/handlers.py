from __future__ import annotations

import logging

import discord

from bot.components.help import builder
from bot.core.registry import Registry

log = logging.getLogger("bot.help")


async def _show(interaction: discord.Interaction, view: discord.ui.LayoutView) -> None:
    try:
        await interaction.response.edit_message(view=view)
    except discord.HTTPException:
        log.warning("help view update failed", exc_info=True)


def _registry(interaction: discord.Interaction) -> Registry:
    return interaction.client.registry  # type: ignore[attr-defined]


async def on_home(interaction: discord.Interaction) -> None:
    await _show(interaction, builder.overview(_registry(interaction)))


async def on_category(interaction: discord.Interaction) -> None:
    custom_id = _custom_id(interaction)
    category = custom_id.split(":", 2)[2]
    await _show(interaction, builder.page(_registry(interaction), category))


async def on_page(interaction: discord.Interaction) -> None:
    custom_id = _custom_id(interaction)
    _, _, category, index = custom_id.split(":", 3)
    await _show(interaction, builder.page(_registry(interaction), category, int(index)))


async def on_command(interaction: discord.Interaction) -> None:
    name = _custom_id(interaction).split(":", 2)[2]
    registry = _registry(interaction)
    command = registry.get(name)
    if command is None or command.hidden:
        view = builder.unknown(name, registry)
    else:
        view = builder.detail(command)
    await _show(interaction, view)


async def on_select(interaction: discord.Interaction) -> None:
    data = interaction.data or {}
    values = data.get("values", []) if hasattr(data, "get") else []
    if not values:
        await on_home(interaction)
        return
    await _show(interaction, builder.page(_registry(interaction), values[0]))


def _custom_id(interaction: discord.Interaction) -> str:
    data = interaction.data or {}
    return data.get("custom_id", "") if hasattr(data, "get") else ""


def setup(bot: discord.Client) -> None:
    router = bot.components  # type: ignore[attr-defined]
    router.register("help:home", on_home)
    router.register("help:sel", on_select)
    router.register("help:cat:*", on_category)
    router.register("help:page:*", on_page)
    router.register("help:cmd:*", on_command)
