from __future__ import annotations

import discord
from discord.ext import commands

from bot.config import theme
from bot.config import leveling as settings
from bot.core.command import Command, Param
from bot.lib import emoji, leveling, ui
from bot.lib.ctx import bot_of, user_of
from bot.lib.duration import humanize

E = emoji.E

COMMAND = Command(
    name="rank",
    category="leveling",
    icon="chart",
    description="Show your level, XP, and server rank.",
    usage="rank [member]",
    examples=["?rank", "?rank @friend", "/rank", "/rank member:@friend"],
    params=(
        Param(
            name="member",
            description="Whose card to show. Defaults to you.",
            type="user",
            required=False,
        ),
    ),
    cooldown=3,
    guild_only=True,
)


def _member_of(guild: discord.Guild, user: discord.abc.User) -> discord.Member | None:
    if isinstance(user, discord.Member):
        return user
    return guild.get_member(user.id)


async def execute(
    target: discord.Interaction | commands.Context,
    member: discord.User | None = None,
) -> None:
    guild = target.guild
    bot = bot_of(target)
    viewer = user_of(target)
    book = leveling.book(bot)

    subject = _member_of(guild, member or viewer)
    if subject is None:
        await ui.deliver(
            target,
            ui.error(
                "That user is not a member of this server.",
                title="Member not found",
            ),
            ephemeral=True,
        )
        return

    profile = book.profile(guild.id, subject.id)
    level = profile["level"]
    into, needed = leveling.progress(profile["xp"])
    position, total = book.rank(guild.id, subject.id)
    mode = getattr(bot.settings, "ui_mode", theme.DEFAULT_UI_MODE)

    rank_line = f"#{position} of {total}" if position else "unranked"

    lines = [
        ui.row("chart", "Level", str(level)),
        ui.row("number", "Rank", rank_line),
    ]
    if needed:
        lines.append(f"`{ui.progress(into, needed)}` {into:,} / {needed:,} XP")
    else:
        lines.append(f"`{ui.progress(1, 1)}` max level")
    lines.append(ui.row("xp", "Total XP", f"{profile['xp']:,}"))
    if not position:
        lines.append(ui.subtext("Send a message here to join the board."))

    next_level, next_role = settings.next_reward(level)
    if next_role:
        lines.append("")
        lines.append(
            ui.row("gift", "Next reward", f"Level {next_level} · <@&{next_role}>")
        )

    widget = ui.panel(
        mode,
        title=f"{E.medal} {subject.display_name}",
        body="\n".join(lines),
        footer=(
            f"{profile['messages']:,} messages · "
            f"{humanize(profile['voice_seconds'])} in voice"
        ),
        accent=theme.ACCENT,
        thumbnail=subject.display_avatar.url,
    )
    await ui.deliver(target, widget)
