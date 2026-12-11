from __future__ import annotations

import discord

_COMPONENT_TYPES = {
    discord.InteractionType.component,
    discord.InteractionType.modal_submit,
}


async def on_interaction(interaction: discord.Interaction) -> None:
    if interaction.type not in _COMPONENT_TYPES:
        return

    client = interaction.client
    if await client.components.dispatch(interaction):  # type: ignore[attr-defined]
        return

    data = interaction.data or {}
    custom_id = data.get("custom_id") if hasattr(data, "get") else "unknown"
    client.log.warning(  # type: ignore[attr-defined]
        "unhandled component interaction id=%s user=%s", custom_id, interaction.user.id
    )


def setup(bot: discord.Client) -> None:
    bot.add_listener(on_interaction, "on_interaction")
