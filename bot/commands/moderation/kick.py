from __future__ import annotations

import discord
from discord.ext import commands

from bot.commands.moderation._shared import (
    NO_REASON,
    _deny,
    _hierarchy_problem,
    _member_or_problem,
)
from bot.config import theme
from bot.core.command import Command, Param
from bot.lib import emoji, quotas, ui
from bot.lib.ctx import bot_of, user_of
from bot.lib.modlog import log_action
from bot.lib.notify import notify

E = emoji.E

COMMAND = Command(
    name="kick",
    category="moderation",
    icon="boot",
    description="Remove a member from the server.",
    usage="kick <user> [reason]",
    examples=["?kick @member spam", "?kick @member", "/kick user:@member reason:spam"],
    params=(
        Param(name="user", description="Member to kick.", type="user", required=True),
        Param(name="reason", description="Why they are kicked.", type="string", required=False),
    ),
    cooldown=2,
    guild_only=True,
    permissions=("kick_members",),
)


async def execute(
    target: discord.Interaction | commands.Context,
    user: discord.Member,
    *,
    reason: str = "",
) -> None:
    guild = target.guild
    bot = bot_of(target)
    moderator = user_of(target)

    member, problem = _member_or_problem(user)
    if member is None:
        await _deny(target, problem or "Mention a member of this server.")
        return

    problem = _hierarchy_problem(guild, member, moderator)
    if problem:
        await _deny(target, problem)
        return

    reason_text = (reason or "").strip() or NO_REASON

    # Message first — after the kick the DM channel is gone.
    delivered = await notify(member, action="Kicked", guild=guild, reason=reason_text)

    try:
        await member.kick(reason=f"Kick by {moderator.id}: {reason_text}")
    except discord.Forbidden as error:
        await _deny(target, f"I cannot kick that member: {error}")
        return
    except discord.HTTPException:
        await _deny(target, "Discord refused the kick. Try again in a moment.")
        return

    quotas.record_moderation(bot, guild, moderator, "kick")

    await log_action(
        bot,
        action="Kicked",
        guild=guild,
        target=member,
        moderator=moderator,
        reason=reason_text,
        fields=[("Member", f"{member} `{member.id}`")],
        note=None if delivered else "DMs closed",
    )

    widget = ui.card(
        title=f"{E.boot} Member kicked",
        body="\n".join(
            [
                ui.row("user", "Member", f"{member} `{member.id}`"),
                ui.row("note", "Reason", reason_text),
                ui.row("dm", "DM", "sent" if delivered else "closed"),
            ]
        ),
        accent=theme.SUCCESS,
        thumbnail=member.display_avatar.url,
    )
    await ui.deliver(target, widget)
