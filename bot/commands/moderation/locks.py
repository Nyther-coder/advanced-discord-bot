from __future__ import annotations

import discord
from discord.ext import commands

from bot.commands.moderation._shared import NO_REASON, _deny
from bot.config import theme
from bot.core.command import Command, Param
from bot.lib import emoji, ui
from bot.lib.ctx import bot_of, channel_id_of, user_of
from bot.lib.modlog import log_action

E = emoji.E

COMMAND = Command(
    name="lock",
    category="moderation",
    icon="locked",
    description="Locks a channel to prevent sending messages.",
    usage="lock [channel] [reason]",
    examples=["?lock", "?locks #general raid", "?lock 123456789012345678 raid"],
    aliases=("locks", "lockchannel"),
    params=(
        Param(
            name="channel",
            description="Channel to lock. Empty means the current channel.",
            type="channel",
            required=False,
        ),
        Param(name="reason", description="Why it is locked.", type="string", required=False),
    ),
    cooldown=3,
    guild_only=True,
    permissions=("manage_channels",),
)


async def execute(
    target: discord.Interaction | commands.Context,
    channel: discord.TextChannel | None = None,
    *,
    reason: str = "",
) -> None:
    guild = target.guild
    bot = bot_of(target)
    moderator = user_of(target)

    if channel is None:
        current = channel_id_of(target)
        channel = guild.get_channel(current) if current else None
        if channel is None:
            channel = getattr(target, "channel", None)

    if channel is None:
        await _deny(target, "Point me at a channel: `?lock #channel reason`.")
        return

    if not isinstance(channel, discord.TextChannel):
        await _deny(target, f"{getattr(channel, 'mention', channel)} is not a text channel.")
        return

    everyone = guild.default_role
    if not channel.permissions_for(everyone).send_messages:
        await ui.deliver(
            target,
            ui.notice(f"{channel.mention} is already locked.", title="Already locked"),
        )
        return

    me = channel.permissions_for(guild.me)
    if not me.manage_roles:
        await _deny(
            target,
            f"I need **Manage Roles** in {channel.mention} to lock it.",
        )
        return

    reason_text = (reason or "").strip() or NO_REASON

    overwrite = channel.overwrites_for(everyone)
    overwrite.send_messages = False
    overwrite.send_messages_in_threads = False

    try:
        await channel.set_permissions(
            everyone,
            overwrite=overwrite,
            reason=f"Lock by {moderator.id}: {reason_text}",
        )
    except discord.Forbidden as error:
        await _deny(target, f"I could not change permissions in {channel.mention}: {error}")
        return
    except discord.HTTPException:
        await _deny(target, "Discord refused the permission change. Try again in a moment.")
        return

    widget = ui.card(
        title=f"{E.locked} Channel locked",
        body="\n".join(
            [
                ui.row("message", "Channel", channel.mention),
                ui.row("bolt", "Effect", "@everyone can't send messages"),
                ui.row("note", "Reason", reason_text),
                ui.row("arrow", "Undo", f"`?unlock` {channel.mention}"),
            ]
        ),
        accent=theme.SUCCESS,
    )
    await ui.deliver(target, widget)
    await log_action(
        bot,
        action="Channel locked",
        guild=guild,
        moderator=moderator,
        reason=reason_text,
        fields=[("Channel", f"{channel.mention} `{channel.id}`")],
    )
