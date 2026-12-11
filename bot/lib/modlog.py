from __future__ import annotations

import logging
import time

import discord

from bot.config import moderation, theme
from bot.lib import action_icons, emoji, ui
from bot.lib.cases import Case, CaseBook
from bot.lib.duration import humanize

E = emoji.E
log = logging.getLogger("bot.modlog")


def _resolve_channel(
    bot: discord.Client, guild: discord.Guild | None
) -> discord.abc.Messageable | None:
    channel_id = moderation.MOD_LOG_CHANNEL_ID
    if not channel_id:
        log.warning(
            "MOD_LOG_CHANNEL_ID is 0 — moderation actions are not being logged. "
            "Set it in bot/config/moderation.py"
        )
        return None

    channel = bot.get_channel(channel_id)
    if channel is None and guild is not None:
        channel = guild.get_channel(channel_id)
    if channel is None:
        cached = [c for c in getattr(bot, "get_all_channels", lambda: [])() if c.id == channel_id]
        channel = cached[0] if cached else None
    if channel is None:
        log.warning(
            "mod log channel %s is not visible to me — check the ID and my View Channel permission",
            channel_id,
        )
        return None
    if not isinstance(channel, discord.abc.Messageable):
        log.warning("mod log channel %s cannot receive messages", channel_id)
        return None
    return channel


def _record_case(
    bot: discord.Client,
    *,
    guild: discord.Guild,
    action: str,
    target: discord.abc.User | None,
    moderator: discord.abc.User | None,
    reason: str,
    duration: int | None,
    note: str | None,
    fields: list[tuple[str, str]] | None,
) -> Case | None:
    """Persist the case even when the log channel is unset or unreachable."""
    store = getattr(bot, "store", None)
    if store is None:
        return None
    try:
        return CaseBook(store).record(
            guild_id=guild.id,
            action=action,
            target_id=getattr(target, "id", 0) or 0,
            target_name=str(target) if target is not None else "",
            moderator_id=getattr(moderator, "id", 0) or 0,
            moderator_name=str(moderator) if moderator is not None else "",
            reason=reason,
            duration=duration,
            note=note or "",
            fields=tuple(fields or ()),
        )
    except Exception:  # noqa: BLE001 - logging must never break a command
        log.exception("failed to store moderation case")
        return None


async def log_action(
    bot: discord.Client,
    *,
    action: str,
    guild: discord.Guild,
    target: discord.abc.User | None = None,
    reason: str,
    moderator: discord.abc.User | None = None,
    duration: int | None = None,
    note: str | None = None,
    subject: str | None = None,
    fields: list[tuple[str, str]] | None = None,
) -> int | None:
    """Write one card to MOD_LOG_CHANNEL_ID. Never raises.

    Returns the case number, which is allocated even when the channel is not
    configured. ``?case`` reads the stored record.
    """
    case = _record_case(
        bot,
        guild=guild,
        action=action,
        target=target,
        moderator=moderator,
        reason=reason,
        duration=duration,
        note=note,
        fields=fields,
    )
    channel = _resolve_channel(bot, guild)
    if channel is None:
        return case.id if case is not None else None

    lines: list[str] = []
    if subject:
        lines.append(ui.line("note", f"**{subject}**"))
    if target is not None:
        lines.append(ui.row("user", "User", f"{target.mention} `{target.id}`"))
    if moderator is not None:
        lines.append(ui.row("shield", "Moderator", moderator.mention))
    if duration:
        lines.append(ui.row("timer", "Duration", humanize(duration)))
    lines.append(ui.row("note", "Reason", reason))
    for label, value in fields or ():
        lines.append(ui.row("pin", label, value))
    if note:
        lines.append(ui.row("info", "Note", note))

    thumbnail = None
    if target is not None:
        avatar = getattr(target, "display_avatar", None)
        thumbnail = avatar.url if avatar is not None else None

    if "role" in action.lower():
        accent = theme.ACCENT
    elif action_icons.is_clear(action):
        accent = theme.SUCCESS
    else:
        accent = theme.WARNING

    footer = (
        f"{guild.name} · case #{case.id}"
        if case is not None
        else f"{guild.name} · case {int(time.time())}"
    )

    widget = ui.card(
        title=f"{E[action_icons.icon_for(action)]} {action}",
        body="\n".join(lines),
        footer=footer,
        accent=accent,
        thumbnail=thumbnail,
    )

    try:
        await channel.send(view=widget)
    except discord.Forbidden:
        log.warning(
            "mod log channel %s refused the message — I need Send Messages there",
            moderation.MOD_LOG_CHANNEL_ID,
        )
    except discord.HTTPException:
        log.warning("failed to write mod log entry", exc_info=True)

    return case.id if case is not None else None
