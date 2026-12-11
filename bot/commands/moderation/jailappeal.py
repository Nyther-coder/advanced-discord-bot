from __future__ import annotations

import discord
from discord.ext import commands

from bot.core.command import Choice, Command, Param
from bot.lib import jail_appeals, ui
from bot.lib.ctx import bot_of


COMMAND = Command(
    name="jailappeal",
    category="moderation",
    icon="inbox",
    description="Set up and post the jail appeal panel.",
    usage="jailappeal <setup|panel>",
    examples=[
        "?jailappeal setup",
        "?jailappeal panel",
        "/jailappeal action:setup",
    ],
    params=(
        Param(
            name="action",
            description="Set up the panel and review channel, or post the panel again.",
            type="string",
            required=True,
            choices=(
                Choice(name="Setup", value="setup"),
                Choice(name="Post panel", value="panel"),
            ),
        ),
    ),
    cooldown=3,
    guild_only=True,
    permissions=("manage_guild",),
)


async def execute(
    target: discord.Interaction | commands.Context,
    action: str,
) -> None:
    guild = target.guild
    if guild is None:
        await ui.deliver(
            target,
            ui.error("Use this inside a server.", title="Server only"),
            ephemeral=True,
        )
        return

    book = jail_appeals.book(bot_of(target))

    if action == "setup":
        config = book.config(guild.id)
        widget = jail_appeals.setup_card(
            guild,
            config,
            pending_count=book.pending_count(guild.id),
        )
        await ui.deliver(target, widget, ephemeral=True)
        return

    if action == "panel":
        if isinstance(target, discord.Interaction):
            await target.response.defer(ephemeral=True)

        message, problem = await jail_appeals.post_panel(bot_of(target), guild)
        if problem:
            widget = ui.error(problem, title="Panel not posted")
        else:
            config = book.config(guild.id)
            panel = guild.get_channel(config.panel_channel_id)
            appeal = guild.get_channel(config.appeal_channel_id)
            if message is None or panel is None or appeal is None:
                widget = ui.error(
                    "The panel was posted, but its channel is no longer available.",
                    title="Panel posted",
                )
            else:
                widget = jail_appeals.panel_posted_card(panel, message, appeal)

        if isinstance(target, discord.Interaction):
            await target.followup.send(view=widget, ephemeral=True)
        else:
            await ui.deliver(target, widget)
        return

    await ui.deliver(
        target,
        ui.error(
            f"`{action}` is not a jail appeal action. Use `setup` or `panel`.",
            title="Unknown action",
        ),
        ephemeral=True,
    )
