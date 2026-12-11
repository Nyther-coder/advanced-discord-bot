from __future__ import annotations

import discord
from discord.ext import commands

from bot.commands.moderation._shared import release
from bot.config import moderation
from bot.core.command import Command, Param

COMMAND = Command(
    name="unjail",
    category="moderation",
    icon="dove",
    description="Remove the jail role from a member.",
    usage="unjail <user> [reason]",
    examples=["?unjail @member appealed", "?unjail @member", "/unjail user:@member"],
    params=(
        Param(name="user", description="Member to release.", type="user", required=True),
        Param(
            name="reason",
            description="Why they are released.",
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
    *,
    reason: str = "",
) -> None:
    await release(
        target,
        user,
        reason,
        kind="jail",
        label="Jail",
        role_id=moderation.JAIL_ROLE_ID,
    )
