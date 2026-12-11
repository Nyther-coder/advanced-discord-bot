"""Shared command flow for the staff and service staff application panels."""

from __future__ import annotations

import discord
from discord.ext import commands

from bot.core.command import Choice, Command, Param
from bot.lib import staff_apps, ui
from bot.lib.ctx import bot_of

ACTIONS = (
    Choice(name="Setup", value="setup"),
    Choice(name="Post panel", value="panel"),
    Choice(name="Status", value="status"),
)


def command_for(track: staff_apps.Track) -> Command:
    return Command(
        name=track.command,
        category="admin",
        icon=track.icon,
        description=f"Set up, post, or inspect the {track.title.lower()} panel.",
        usage=f"{track.command} <setup|panel|status>",
        examples=[
            f"?{track.command} setup",
            f"?{track.command} panel",
            f"?{track.command} status",
            f"/{track.command} action:setup",
        ],
        params=(
            Param(
                name="action",
                description="Open setup, post the panel, or show status.",
                type="string",
                required=True,
                choices=ACTIONS,
            ),
        ),
        cooldown=3,
        guild_only=True,
        permissions=("manage_guild",),
        aliases=(
            ("staffapps", "staffapplication")
            if track.key == "staff"
            else ("serviceapps", "servicestaffapp")
        ),
    )


async def execute(
    target: discord.Interaction | commands.Context,
    track: staff_apps.Track,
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

    book = staff_apps.book(bot_of(target))
    chosen = (action or "status").strip().lower()

    if chosen == "setup":
        widget = staff_apps.setup_card(
            track,
            guild,
            book.config(guild.id, track.key),
            pending_count=book.pending_count(guild.id, track.key),
        )
        await ui.deliver(target, widget, ephemeral=True)
        return

    if chosen == "status":
        widget = staff_apps.status_card(
            track,
            guild,
            book.config(guild.id, track.key),
            pending_count=book.pending_count(guild.id, track.key),
        )
        await ui.deliver(target, widget, ephemeral=True)
        return

    if chosen != "panel":
        await ui.deliver(
            target,
            ui.error(
                f"`{action}` is not a {track.title.lower()} action. "
                "Use `setup`, `panel`, or `status`.",
                title="Unknown action",
            ),
            ephemeral=True,
        )
        return

    if isinstance(target, discord.Interaction):
        await target.response.defer(ephemeral=True)

    message, problem = await staff_apps.post_panel(bot_of(target), guild, track)
    if problem:
        widget = ui.error(problem, title="Panel not posted")
    else:
        config = book.config(guild.id, track.key)
        panel = guild.get_channel(config.panel_channel_id)
        review = guild.get_channel(config.review_channel_id)
        if message is None or panel is None or review is None:
            widget = ui.error(
                "The panel was posted, but its channel is no longer available.",
                title="Panel posted",
            )
        else:
            widget = staff_apps.panel_posted_card(track, panel, message, review)

    await ui.deliver(target, widget, ephemeral=True)
