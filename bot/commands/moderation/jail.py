from __future__ import annotations

import discord
from discord.ext import commands

from bot.commands.moderation._shared import punish
from bot.config import moderation
from bot.core.command import Command, Param

COMMAND = Command(
    name="jail",
    category="moderation",
    icon="chains",
    description="Give a member the jail role.",
    usage="jail <user> [time] [reason]",
    examples=[
        "?jail @member 1d spam",
        "?jail @member spam 1d",
        "?jail @member raiding",
        "/jail user:@member reason:spam time:1d",
    ],
    params=(
        Param(name="user", description="Member to jail.", type="user", required=True),
        Param(
            name="reason",
            description="Why they are jailed.",
            type="string",
            required=False,
        ),
        Param(
            name="time",
            description="Auto-release after e.g. 30m, 12h, 7d. Anywhere in the args. Empty means forever.",
            type="string",
            required=False,
        ),
    ),
    cooldown=2,
    guild_only=True,
    permissions=("manage_roles",),
)


async def execute(
    target: discord.Interaction | commands.Context,
    user: discord.Member,
    reason: str = "",
    *,
    time: str = "",
) -> None:
    await punish(
        target,
        user,
        reason,
        time or None,
        kind="jail",
        label="Jail",
        role_id=moderation.JAIL_ROLE_ID,
    )
