from __future__ import annotations

import discord
from discord.ext import commands

from bot.commands.moderation._shared import unmute
from bot.core.command import Command, Param

COMMAND = Command(
    name="unmute",
    category="moderation",
    icon="speaker",
    description="Clear a member's timeout.",
    usage="unmute <user> [reason]",
    examples=["?unmute @member served", "?unmute @member", "/unmute user:@member"],
    params=(
        Param(name="user", description="Member to unmute.", type="user", required=True),
        Param(
            name="reason",
            description="Why they are unmuted.",
            type="string",
            required=False,
        ),
    ),
    cooldown=2,
    guild_only=True,
    permissions=("moderate_members",),
)


async def execute(
    target: discord.Interaction | commands.Context,
    user: discord.Member,
    *,
    reason: str = "",
) -> None:
    await unmute(target, user, reason)
