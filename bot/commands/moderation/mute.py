from __future__ import annotations

import discord
from discord.ext import commands

from bot.commands.moderation._shared import mute
from bot.config import moderation
from bot.core.command import Command, Param

COMMAND = Command(
    name="mute",
    category="moderation",
    icon="mute",
    description="Time a member out so they cannot talk.",
    usage="mute <user> [time] [reason]",
    examples=[
        "?mute @member 1h flood",
        "?mute @member flood 1h",
        "?mute @member spam",
        "?mute @member",
        "/mute user:@member time:1h reason:flood",
    ],
    params=(
        Param(name="user", description="Member to time out.", type="user", required=True),
        Param(
            name="reason",
            description="Why they are muted.",
            type="string",
            required=False,
        ),
        Param(
            name="time",
            description="How long, e.g. 30m, 12h. Max 28d. Default 7d.",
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
    reason: str = "",
    *,
    time: str = "",
) -> None:
    await mute(
        target,
        user,
        reason,
        time or None,
        default_seconds=moderation.DEFAULT_MUTE_SECONDS,
    )
