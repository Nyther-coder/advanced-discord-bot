from __future__ import annotations

import discord
from discord.ext import commands

from bot.config import theme
from bot.config import leveling as settings
from bot.core.command import Command
from bot.lib import emoji, leveling, ui
from bot.lib.ctx import bot_of

E = emoji.E

COMMAND = Command(
    name="rewards",
    category="leveling",
    icon="gift",
    description="Show the role reward attached to each level.",
    usage="rewards",
    examples=["?rewards", "/rewards"],
    cooldown=5,
    guild_only=True,
)


async def execute(target: discord.Interaction | commands.Context) -> None:
    guild = target.guild
    bot = bot_of(target)
    mode = getattr(bot.settings, "ui_mode", theme.DEFAULT_UI_MODE)

    entries = [
        (level, role_id)
        for level, role_id in sorted(settings.LEVEL_ROLES.items())
        if role_id
    ]
    if not entries:
        await ui.deliver(
            target,
            ui.notice(
                "No level rewards are set up yet.\n"
                f"{E.arrow} **Staff** add role IDs to bot/config/leveling.py.",
                title="No rewards configured",
            ),
            ephemeral=True,
        )
        return

    rows = []
    issues = {
        (level, role_id): reason
        for level, role_id, reason in leveling.reward_issues(guild)
    }
    for level, role_id in entries:
        reason = issues.get((level, int(role_id)))
        if reason:
            rows.append(f"{E.warn} Level **{level}** — {reason}")
        else:
            role = guild.get_role(int(role_id))
            if role is None:
                rows.append(f"{E.warn} Level **{level}** — role `{role_id}` is missing")
            else:
                rows.append(f"{E.medal} Level **{level}** — {role.mention}")

    stacking = (
        "Rewards are kept as members level."
        if settings.STACK_ROLES
        else "Each reward replaces the previous one."
    )
    widget = ui.panel(
        mode,
        title=f"{E.gift} Level rewards",
        body="Roles handed out as members reach a level.\n\n" + "\n".join(rows),
        footer=f"{stacking} · Configured in bot/config/leveling.py",
        accent=theme.ACCENT,
    )
    await ui.deliver(target, widget)
