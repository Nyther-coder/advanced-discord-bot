"""Security log cards and owner notifications."""

from __future__ import annotations

import logging
import time
import typing

import discord

from bot.config import antinuke as settings
from bot.config import theme
from bot.lib import emoji, ui

E = emoji.E
log = logging.getLogger("bot.antinuke.logs")


def _channel(bot: discord.Client, guild: discord.Guild, channel_id: int):
    if not channel_id:
        return None
    channel = bot.get_channel(channel_id)
    if channel is None:
        channel = guild.get_channel(channel_id)
    if channel is None:
        channel = guild.get_thread(channel_id)
    if channel is None or not isinstance(channel, discord.abc.Messageable):
        log.warning("antinuke: security log channel %s is not usable", channel_id)
        return None
    return channel


def _widget(
    guild: discord.Guild,
    *,
    title: str,
    body: str,
    fields: list[tuple[str, str]],
    accent: int,
    footer: str,
) -> ui.Widget:
    lines = [body] if body else []
    for label, value in fields:
        lines.append(ui.row("pin", label, value))
    return ui.card(
        title=title,
        body="\n".join(lines),
        footer=footer,
        accent=accent,
    )


async def security(
    bot: discord.Client,
    guild: discord.Guild,
    *,
    title: str,
    trigger: str,
    executor_id: int,
    action: str,
    body: str,
    fields: typing.Sequence[tuple[str, str]] = (),
    accent: int = theme.WARNING,
    channel_id: int | None = None,
    owner_dm: bool = False,
) -> bool:
    """Write one security card. Returns whether it reached the log channel."""
    target_id = channel_id if channel_id is not None else settings.SECURITY_LOG_CHANNEL_ID
    log_channel = _channel(bot, guild, target_id)
    stamp = int(time.time())
    footer = f"{guild.name} · <t:{stamp}:f>"

    details = list(fields)
    details.insert(0, ("Trigger", trigger))
    details.insert(1, ("Executor", f"<@{executor_id}> `{executor_id}`" if executor_id else "unknown"))
    if action:
        details.append(("Action", action))

    widget = _widget(
        guild,
        title=title,
        body=body,
        fields=details,
        accent=accent,
        footer=footer,
    )

    delivered = False
    if log_channel is not None:
        try:
            await log_channel.send(view=widget)
            delivered = True
        except discord.Forbidden:
            log.warning(
                "antinuke: security log channel %s refused the message",
                getattr(log_channel, "id", "?"),
            )
        except discord.HTTPException:
            log.warning("antinuke: security log write failed", exc_info=True)
    else:
        log.warning(
            "antinuke: no security log channel for guild %s; %s",
            guild.id,
            title,
        )

    if owner_dm and settings.OWNER_DM:
        await owner_notice(
            bot,
            guild,
            title=title,
            body=body,
            fields=details,
            accent=accent,
        )

    return delivered


async def owner_notice(
    bot: discord.Client,
    guild: discord.Guild,
    *,
    title: str,
    body: str,
    fields: typing.Sequence[tuple[str, str]] = (),
    accent: int = theme.WARNING,
) -> bool:
    owner = guild.owner
    if owner is None:
        try:
            owner = await bot.fetch_user(guild.owner_id)
        except discord.HTTPException:
            log.warning("antinuke: could not resolve the owner of %s", guild.id)
            return False
    if owner.bot:
        return False

    widget = _widget(
        guild,
        title=title,
        body=body,
        fields=list(fields),
        accent=accent,
        footer=f"{guild.name} · owner alert",
    )
    try:
        await owner.send(view=widget)
        return True
    except discord.Forbidden:
        log.info("antinuke: owner DMs are closed for guild %s", guild.id)
        return False
    except discord.HTTPException:
        log.warning("antinuke: owner notice failed for guild %s", guild.id)
        return False


async def warning(
    bot: discord.Client,
    guild: discord.Guild,
    member: discord.Member,
    *,
    trigger: str,
    label: str,
    count: int,
    limit: int,
    remaining: int,
    window: int,
    channel_id: int,
) -> None:
    body = (
        f"You have **{count}/{limit}** {label.lower()} actions in the last "
        f"{window // 60} minutes.\n"
        f"**{remaining}** more will trigger the configured punishment."
    )
    await security(
        bot,
        guild,
        title=f"{E.warn} Anti-Nuke warning",
        trigger=label,
        executor_id=member.id,
        action="warning",
        body=body,
        fields=[("Count", f"{count}/{limit}"), ("Remaining", str(remaining))],
        accent=theme.WARNING,
        channel_id=channel_id,
    )

    try:
        await member.send(
            view=ui.card(
                title=f"{E.warn} Anti-Nuke warning",
                body=body,
                footer=f"{guild.name} · this is a warning",
                accent=theme.WARNING,
            )
        )
    except discord.HTTPException:
        log.info("antinuke: warning DM to %s was not delivered", member.id)
