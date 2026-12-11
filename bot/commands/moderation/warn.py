from __future__ import annotations

import discord
from discord.ext import commands

from bot.commands.moderation._shared import (
    NO_REASON,
    _deny,
    _hierarchy_problem,
    _member_or_problem,
    mute,
    punish,
)
from bot.config import moderation, theme
from bot.core.command import Command, Param
from bot.lib import emoji, quotas, ui
from bot.lib.ctx import bot_of, user_of
from bot.lib.duration import humanize
from bot.lib.modlog import log_action
from bot.lib.notify import notify
from bot.lib.warns import WarnBook, next_step, plural

E = emoji.E

COMMAND = Command(
    name="warn",
    category="moderation",
    icon="warn",
    description="Warn a member; 3 active warnings mute, 5 jail.",
    usage="warn <user> [reason]",
    examples=["?warn @member spam", "?warn @member", "/warn user:@member reason:spam"],
    params=(
        Param(name="user", description="Member to warn.", type="user", required=True),
        Param(name="reason", description="Why they are warned.", type="string", required=False),
    ),
    cooldown=2,
    guild_only=True,
    permissions=("moderate_members",),
)


async def _ping_fallback(
    bot: discord.Client, member: discord.Member, reason: str, count: int
) -> bool:
    channel_id = moderation.WARN_CHANNEL_ID
    if not channel_id:
        return False
    channel = bot.get_channel(channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(channel_id)
        except discord.HTTPException:
            return False
    if not isinstance(channel, discord.abc.Messageable):
        return False

    widget = ui.card(
        title=f"{E.warn} Warning #{count}",
        body="\n".join(
            [
                f"{member.mention} has been warned.",
                ui.row("note", "Reason", reason),
                ui.row("dm", "DM", "could not be delivered"),
            ]
        ),
        footer=member.guild.name,
        accent=theme.WARNING,
        thumbnail=member.display_avatar.url,
    )
    try:
        await channel.send(view=widget)
        return True
    except discord.HTTPException:
        return False


async def execute(
    target: discord.Interaction | commands.Context,
    user: discord.Member,
    *,
    reason: str = "",
) -> None:
    guild = target.guild
    bot = bot_of(target)
    moderator = user_of(target)

    member, problem = _member_or_problem(user)
    if member is None:
        await _deny(target, problem or "Mention a member of this server.")
        return

    problem = _hierarchy_problem(guild, member, moderator)
    if problem:
        await _deny(target, problem)
        return

    reason_text = (reason or "").strip() or NO_REASON
    book = WarnBook(bot.store)  # type: ignore[attr-defined]
    active = book.add(
        guild_id=guild.id,
        user_id=member.id,
        reason=reason_text,
        moderator_id=moderator.id,
    )
    count = len(active)
    warn_id = int(active[-1].get("id", 0)) if active else 0
    expiry = humanize(moderation.WARN_EXPIRY_SECONDS)

    quotas.record_moderation(bot, guild, moderator, "warn")

    delivered = await notify(
        member,
        action="Warning received",
        guild=guild,
        reason=reason_text,
        note=f"{count} active warning(s) · clears after {expiry}",
    )
    if not delivered:
        await _ping_fallback(bot, member, reason_text, count)

    case_id = await log_action(
        bot,
        action=f"Warning #{count}",
        guild=guild,
        target=member,
        moderator=moderator,
        reason=reason_text,
        fields=[
            ("Warning ID", f"#{warn_id}"),
            ("Warnings", f"{count} active"),
            ("Expires", f"in {expiry}"),
        ],
        note=None if delivered else "delivered in channel, DMs closed",
    )

    rows = [
        f"{member.mention} now has **{count} active {plural(count)}**.",
        ui.row("pin", "Warning ID", f"#{warn_id}"),
        ui.row("note", "Reason", reason_text),
        ui.row("hourglass", "Expires", f"in {expiry}"),
        ui.row("arrow", "Next", next_step(count)),
    ]
    if case_id:
        rows.insert(2, ui.row("book", "Case", f"#{case_id}"))
    card = ui.card(
        title=f"{E.warn} Warning #{count}",
        body="\n".join(rows),
        accent=theme.WARNING,
        thumbnail=member.display_avatar.url,
    )
    await ui.deliver(target, card)

    if count >= moderation.WARN_JAIL_AT:
        jail_role = guild.get_role(moderation.JAIL_ROLE_ID) if moderation.JAIL_ROLE_ID else None
        if jail_role is not None and jail_role not in member.roles:
            await punish(
                target,
                member,
                f"{count} active warnings",
                humanize(moderation.WARN_JAIL_SECONDS),
                kind="jail",
                label="Jail",
                role_id=moderation.JAIL_ROLE_ID,
                count_quota=False,
            )
    elif count >= moderation.WARN_MUTE_AT and not member.is_timed_out():
        await mute(
            target,
            member,
            f"{count} active warnings",
            humanize(moderation.WARN_MUTE_SECONDS),
            default_seconds=moderation.WARN_MUTE_SECONDS,
            count_quota=False,
        )
