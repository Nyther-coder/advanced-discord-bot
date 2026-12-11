from __future__ import annotations

import logging
import time

import discord

from bot.config import moderation, theme
from bot.lib import action_icons, emoji, ui
from bot.lib.duration import humanize

E = emoji.E
log = logging.getLogger("bot.notify")


async def notify(
    member: discord.Member,
    *,
    action: str,
    guild: discord.Guild,
    reason: str,
    duration: int | None = None,
    expires_at: float | None = None,
    note: str | None = None,
) -> bool:
    """Send the target a private summary of what happened to them.

    Never includes the moderator's identity. Returns True when the DM landed.
    """
    if not moderation.DM_ON_ACTION:
        return False

    clear = action_icons.is_clear(action)
    lines = [
        ui.row("server", "Server", guild.name),
        ui.row("note", "Reason", reason or "no reason given"),
    ]
    if duration:
        lines.append(ui.row("timer", "Duration", humanize(duration)))
    if expires_at:
        stamp = int(expires_at)
        lines.append(ui.row("hourglass", "Ends", f"<t:{stamp}:f> · <t:{stamp}:R>"))
    if note:
        lines.append(ui.row("info", "Note", note))

    lines.append("")
    if clear:
        if action.lower().startswith("break"):
            lines.append(
                "Your break is over. Quota checks will include you again "
                "from the next period."
            )
        elif "warning" in action.lower():
            lines.append("This warning no longer counts against your record.")
        else:
            lines.append("This restriction is over — you can use the server normally again.")
    else:
        lines.append(
            "If you think this was a mistake, contact the staff of that server "
            "through a normal channel."
        )

    widget = ui.card(
        title=f"{E[action_icons.icon_for(action)]} {action}",
        body="\n".join(lines),
        footer=f"{guild.name} · <t:{int(time.time())}:f>",
        accent=theme.SUCCESS if clear else theme.WARNING,
        thumbnail=guild.icon.url if guild.icon else None,
    )

    try:
        await member.send(view=widget)
        return True
    except discord.HTTPException:
        pass

    try:
        await member.send(
            f"{E[action_icons.icon_for(action)]} {action} in {guild.name}\n"
            f"Reason: {reason or 'no reason given'}\n"
            + "\n".join(lines[2:])
        )
        return True
    except discord.HTTPException:
        log.info("direct message to %s was not delivered", member.id)
        return False
