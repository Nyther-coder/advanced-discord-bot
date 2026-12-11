from __future__ import annotations

import discord
from discord.ext import commands

from bot.config import giveaways as settings
from bot.core.command import Command, Param
from bot.lib import giveaways, ui
from bot.lib.ctx import bot_of, user_of

COMMAND = Command(
    name="groll",
    category="utility",
    icon="refresh",
    description="Reroll the winners of an ended giveaway by message ID.",
    usage="groll <message_id>",
    examples=["?groll 123456789012345678", "?giveawayreroll 123456789012345678"],
    aliases=("giveawayreroll",),
    params=(
        Param(
            name="message_id",
            description="Message ID or message link of the giveaway panel.",
            type="string",
            required=True,
        ),
    ),
    cooldown=3,
    guild_only=True,
    permissions=("manage_messages",),
)


async def execute(
    target: discord.Interaction | commands.Context,
    message_id: str,
) -> None:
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
    parsed = giveaways.parse_message_id(message_id)
    if parsed is None:
        await ui.deliver(
            target,
            ui.error("Give a valid message ID or message link.", title="Bad message ID"),
            ephemeral=True,
        )
        return

    item = giveaways.book(bot).by_message(guild.id, parsed)
    if item is None:
        await ui.deliver(
            target,
            ui.error("No giveaway panel with that message ID in this server.", title="Not found"),
            ephemeral=True,
        )
        return
    if item.status != giveaways.ENDED:
        await ui.deliver(
            target,
            ui.notice(
                "This giveaway is still active. Use `?grig` to pick a winner now.",
                title="Still running",
            ),
            ephemeral=True,
        )
        return

    if isinstance(target, discord.Interaction):
        await target.response.defer(ephemeral=True)

    updated, problem = await giveaways.reroll_giveaway(bot, guild, item, actor.id)
    if updated is None:
        await ui.deliver(target, ui.error(problem, title="Reroll failed"), ephemeral=True)
        return

    mentions = ", ".join(f"<@{user_id}>" for user_id in updated.winners)
    await ui.deliver(
        target,
        ui.success(f"New winners: {mentions}", title="Giveaway rerolled"),
        ephemeral=True,
    )
