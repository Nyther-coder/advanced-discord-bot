from __future__ import annotations

import discord
from discord.ext import commands

from bot.config import giveaways as settings
from bot.core.command import Command, Param
from bot.lib import giveaways, ui
from bot.lib.ctx import bot_of, user_of

COMMAND = Command(
    name="grig",
    category="utility",
    icon="target",
    description="Force a member to win an active giveaway by message ID.",
    usage="grig <message_id> <user>",
    examples=["?grig 123456789012345678 @member"],
    params=(
        Param(
            name="message_id",
            description="Message ID or message link of the giveaway panel.",
            type="string",
            required=True,
        ),
        Param(
            name="user",
            description="Member who must win.",
            type="user",
            required=True,
        ),
    ),
    cooldown=3,
    guild_only=True,
    permissions=("manage_messages",),
    hidden=True,
)


async def execute(
    target: discord.Interaction | commands.Context,
    message_id: str,
    user: discord.User | discord.Member,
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

    member = guild.get_member(user.id)
    if member is None:
        await ui.deliver(
            target,
            ui.error("That user is not a member of this server.", title="Not a member"),
            ephemeral=True,
        )
        return
    if member.bot:
        await ui.deliver(
            target,
            ui.error("Bots cannot win giveaways.", title="Pick a person"),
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
    if item.status != giveaways.ACTIVE:
        await ui.deliver(
            target,
            ui.notice(
                "This giveaway already ended. Use `?groll` to reroll it.",
                title="Already ended",
            ),
            ephemeral=True,
        )
        return

    if isinstance(target, discord.Interaction):
        await target.response.defer(ephemeral=True)

    updated, problem = await giveaways.rig_giveaway(
        bot, item, member.id, actor.id
    )
    if updated is None:
        await ui.deliver(target, ui.error(problem, title="Rig failed"), ephemeral=True)
        return

    await ui.deliver(
        target,
        ui.success(
            (
                f"{member.mention} will win **{updated.prize}** when the giveaway "
                f"ends <t:{int(updated.ends_at)}:R>."
            ),
            title="Winner saved",
            footer="Entries stay open until the deadline. The winner is hidden.",
        ),
        ephemeral=True,
    )
