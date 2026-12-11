from __future__ import annotations

import discord
from discord.ext import commands

from bot.commands.moderation._shared import NO_REASON
from bot.config import moderation, theme
from bot.core.command import Command, Param
from bot.lib import emoji, ui
from bot.lib.ctx import bot_of
from bot.lib.duration import humanize
from bot.lib.warns import WarnBook, next_step, plural

E = emoji.E

COMMAND = Command(
    name="warns",
    category="moderation",
    icon="warn",
    description="List a member's active warnings and their IDs.",
    usage="warns <user>",
    examples=["?warns @member", "/warns user:@member"],
    params=(
        Param(
            name="user",
            description="Member to inspect.",
            type="user",
            required=True,
        ),
    ),
    cooldown=1,
    guild_only=True,
    permissions=("moderate_members",),
)

SHOWN = 10


async def execute(
    target: discord.Interaction | commands.Context,
    user: discord.User,
) -> None:
    guild = target.guild
    bot = bot_of(target)
    book = WarnBook(bot.store)  # type: ignore[attr-defined]
    active = book.active(guild.id, user.id)
    member = user if isinstance(user, discord.Member) else guild.get_member(user.id)
    thumbnail = member.display_avatar.url if member is not None else None

    if not active:
        await ui.deliver(
            target,
            ui.notice(
                f"{user.mention} has no active warnings.",
                title="No warnings",
                footer=guild.name,
            ),
        )
        return

    count = len(active)
    lines = [
        f"{user.mention} `{user.id}` has **{count} active {plural(count)}**.",
        ui.row(
            "hourglass",
            "Expiry",
            f"Each warning clears after {humanize(moderation.WARN_EXPIRY_SECONDS)}.",
        ),
        ui.row("arrow", "Next", next_step(count)),
        "",
    ]
    for item in active[:SHOWN]:
        warn_id = int(item.get("id", 0) or 0)
        moderator_id = int(item.get("moderator_id", 0) or 0)
        created_at = int(float(item.get("created_at", 0) or 0))
        expires_at = int(float(item.get("expires_at", 0) or 0))
        reason = ui.clip(str(item.get("reason") or NO_REASON), 140)
        lines.append(f"**Warning #{warn_id}** · {reason}")
        lines.append(
            f"-# by <@{moderator_id}> · <t:{created_at}:f> · "
            f"ends <t:{expires_at}:R>"
        )
        lines.append("")
    if count > SHOWN:
        lines.append(
            f"-# …and {count - SHOWN} more. Remove one with "
            f"`?unwarn {user.id} <warning id>`."
        )

    card = ui.card(
        title=f"{E.warn} Warnings · {user.display_name}",
        body="\n".join(lines),
        footer=f"{guild.name} · warning IDs stay stable until removed",
        accent=theme.WARNING,
        thumbnail=thumbnail,
    )
    await ui.deliver(target, card)
