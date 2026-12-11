from __future__ import annotations

import discord
from discord.ext import commands

from bot.commands.moderation._shared import NO_REASON, _deny
from bot.config import theme
from bot.core.command import Command, Param
from bot.lib import emoji, ui
from bot.lib.ctx import bot_of, user_of
from bot.lib.modlog import log_action
from bot.lib.notify import notify
from bot.lib.warns import WarnBook, plural

E = emoji.E

COMMAND = Command(
    name="unwarn",
    category="moderation",
    icon="dove",
    description="Remove one active warning by its ID.",
    usage="unwarn <user> <warning>",
    examples=["?unwarn @member 4", "/unwarn user:@member warning:4"],
    params=(
        Param(
            name="user",
            description="Member whose warning should be removed.",
            type="user",
            required=True,
        ),
        Param(
            name="warning",
            description="Warning ID shown by ?warns.",
            type="integer",
            required=True,
            min_value=1,
        ),
    ),
    cooldown=1,
    guild_only=True,
    permissions=("moderate_members",),
)


async def execute(
    target: discord.Interaction | commands.Context,
    user: discord.User,
    warning: int,
) -> None:
    guild = target.guild
    bot = bot_of(target)
    moderator = user_of(target)
    book = WarnBook(bot.store)  # type: ignore[attr-defined]

    removed = book.remove(guild.id, user.id, warning)
    if removed is None:
        return await _deny(
            target,
            f"{user.mention} has no active warning **#{warning}**. "
            "Check `?warns` for the current IDs.",
        )

    remaining = book.count(guild.id, user.id)
    member = user if isinstance(user, discord.Member) else guild.get_member(user.id)
    original_reason = str(removed.get("reason") or NO_REASON)

    delivered = False
    if member is not None:
        delivered = await notify(
            member,
            action="Warning removed",
            guild=guild,
            reason=original_reason,
            note=f"{remaining} active {plural(remaining)} left",
        )

    case_id = await log_action(
        bot,
        action="Warning removed",
        guild=guild,
        target=member or user,
        moderator=moderator,
        reason=f"Warning #{warning} removed · {original_reason}",
        fields=[
            ("Warning ID", f"#{warning}"),
            ("Warnings", f"{remaining} active"),
        ],
        note=None if delivered else "DM not delivered",
    )

    rows = [
        f"Warning **#{warning}** was removed from {user.mention}.",
        ui.row("note", "Original reason", original_reason),
        ui.row("warn", "Remaining", f"**{remaining}** active {plural(remaining)}"),
    ]
    if case_id:
        rows.append(ui.row("book", "Case", f"#{case_id}"))
    if member is not None and not delivered:
        rows.append(ui.row("dm", "DM", "not delivered"))

    thumbnail = member.display_avatar.url if member is not None else None
    await ui.deliver(
        target,
        ui.card(
            title=f"{E.dove} Warning removed",
            body="\n".join(rows),
            footer=guild.name,
            accent=theme.SUCCESS,
            thumbnail=thumbnail,
        ),
    )
