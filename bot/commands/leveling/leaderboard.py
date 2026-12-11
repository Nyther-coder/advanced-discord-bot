from __future__ import annotations

import discord
from discord.ext import commands

from bot.config import theme
from bot.core.command import Command, Param
from bot.lib import emoji, leveling, ui
from bot.lib.ctx import bot_of, user_of

E = emoji.E
MEDALS = (E.gold, E.silver, E.bronze)

COMMAND = Command(
    name="leaderboard",
    category="leveling",
    icon="trophy",
    description="Show the members with the most XP.",
    usage="leaderboard [limit]",
    examples=["?leaderboard", "?leaderboard 5", "/leaderboard"],
    aliases=("lb", "top"),
    params=(
        Param(
            name="limit",
            description="How many members to show (1-20). Defaults to 10.",
            type="integer",
            required=False,
            min_value=1,
            max_value=20,
        ),
    ),
    cooldown=5,
    guild_only=True,
)


def _name(bot: discord.Client, guild: discord.Guild, user_id: int) -> str:
    member = guild.get_member(user_id)
    if member is not None:
        return member.display_name
    user = bot.get_user(user_id)
    if user is not None:
        return str(user)
    return f"`{user_id}`"


async def execute(
    target: discord.Interaction | commands.Context,
    limit: int = 10,
) -> None:
    guild = target.guild
    bot = bot_of(target)
    viewer = user_of(target)
    book = leveling.book(bot)
    rows = book.top(guild.id, limit)
    mode = getattr(bot.settings, "ui_mode", theme.DEFAULT_UI_MODE)

    if not rows:
        await ui.deliver(
            target,
            ui.notice(
                "No XP has been earned here yet.\n"
                f"{E.arrow} **Start** send a message in any channel.",
                title="Leaderboard is empty",
            ),
            ephemeral=True,
        )
        return

    total = book.count(guild.id)
    lines = [f"Top {len(rows)} of {total} ranked members."]
    for index, row in enumerate(rows, start=1):
        medal = MEDALS[index - 1] if index <= len(MEDALS) else f"**{index}.**"
        lines.append(
            f"{medal} {_name(bot, guild, row['user_id'])} — "
            f"Level {row['level']} · {row['xp']:,} XP"
        )

    position, ranked = book.rank(guild.id, viewer.id)
    if position:
        profile = book.profile(guild.id, viewer.id)
        footer = f"You are #{position} of {ranked} · {profile['xp']:,} XP"
    else:
        footer = "You are unranked — send a message to join."

    widget = ui.panel(
        mode,
        title=f"{E.trophy} Leaderboard",
        body="\n".join(lines),
        footer=footer,
        accent=theme.ACCENT,
    )
    await ui.deliver(target, widget)
