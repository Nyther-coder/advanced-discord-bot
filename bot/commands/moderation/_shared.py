from __future__ import annotations

import datetime
import time

import discord
from discord.ext import commands

from bot.config import moderation, theme
from bot.core.timers import TimerJob
from bot.lib import emoji, quotas, ui
from bot.lib.ctx import bot_of, user_of
from bot.lib.duration import DurationError, humanize, parse
from bot.lib.modlog import log_action
from bot.lib.notify import notify

E = emoji.E

Target = discord.Interaction | commands.Context

NO_REASON = "no reason given"


async def _deny(target: Target, message: str) -> None:
    await ui.deliver(target, ui.error(message), ephemeral=True)


def _member_or_problem(user: discord.abc.User) -> tuple[discord.Member | None, str | None]:
    if isinstance(user, discord.Member):
        return user, None
    return None, "Mention a member of this server, or paste their user ID."


def _hierarchy_problem(
    guild: discord.Guild, member: discord.Member, moderator: discord.abc.User
) -> str | None:
    if member.id == moderator.id:
        return "You cannot target yourself."
    if member.id == guild.me.id:
        return "I cannot target myself."
    if member.id == guild.owner_id:
        return "The server owner cannot be targeted."
    if member.top_role >= guild.me.top_role:
        return "My role needs to sit above the target's top role."
    if moderator.id != guild.owner_id and member.top_role >= getattr(
        moderator, "top_role", guild.me.top_role
    ):
        return "You cannot target someone with an equal or higher role."
    return None


def _role_or_problem(
    guild: discord.Guild, role_id: int, label: str
) -> tuple[discord.Role | None, str | None]:
    if not role_id:
        return None, f"{label} role is not configured in bot/config/moderation.py."
    role = guild.get_role(role_id)
    if role is None:
        return None, f"{label} role ({role_id}) does not exist in this server."
    return role, None


def _split_time(
    reason: str, time_text: str | None
) -> tuple[str, str | None, str | None]:
    """Find a duration token anywhere in the argument text.

    Accepts ``reason time``, ``time reason``, and mixed-word reasons, so all of
    these land the same way::

        ?jail @user spam 30m
        ?jail @user 30m spam
        ?jail @user being a fool 30m

    Returns ``(reason_text, duration_text, problem)``.
    """
    words = (reason or "").split()
    if time_text:
        words.extend(time_text.split())

    if not words:
        return "", None, None

    for start in range(len(words)):
        for span in (3, 2, 1):
            chunk = words[start : start + span]
            if len(chunk) < span:
                continue
            candidate = " ".join(chunk)
            try:
                parse(candidate)
            except DurationError:
                continue
            rest = " ".join(words[:start] + words[start + span :])
            return rest, candidate, None

    if time_text:
        return reason, None, (
            f"Could not read a duration in `{time_text}`. "
            "Use forms like 30m, 12h, 7d."
        )

    return reason, None, None


def _resolve_seconds(
    reason: str,
    time_text: str | None,
    *,
    default_seconds: int | None,
    limit: int,
    limit_note: str | None = None,
) -> tuple[str, int | None, str | None]:
    reason_text, duration_text, problem = _split_time(reason, time_text)
    if problem:
        return reason_text, None, problem

    seconds = default_seconds
    if duration_text:
        try:
            seconds = parse(duration_text)
        except DurationError as error:
            return reason_text, None, str(error)

    if seconds is not None and seconds > limit:
        message = limit_note or f"Maximum duration is {humanize(limit)}."
        return reason_text, None, message
    if seconds is not None and seconds <= 0:
        return reason_text, None, "Duration must be greater than zero."

    return reason_text.strip() or NO_REASON, seconds, None


async def punish(
    target: Target,
    user: discord.abc.User,
    reason: str,
    time_text: str | None,
    *,
    kind: str,
    label: str,
    role_id: int,
    default_seconds: int | None = None,
    count_quota: bool = True,
) -> None:
    """Add the jail role and schedule its removal."""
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

    role, problem = _role_or_problem(guild, role_id, label)
    if role is None:
        await _deny(target, problem or "Role missing.")
        return

    reason_text, seconds, problem = _resolve_seconds(
        reason,
        time_text,
        default_seconds=default_seconds,
        limit=moderation.MAX_DURATION_SECONDS,
    )
    if problem:
        await _deny(target, problem)
        return

    if role in member.roles:
        await _deny(target, f"{member.mention} already holds the {label.lower()} role.")
        return

    try:
        await member.add_roles(role, reason=f"{label} by {moderator.id}: {reason_text}")
    except discord.Forbidden:
        await _deny(target, f"I lack permission to add {role.mention}.")
        return

    if count_quota:
        quotas.record_moderation(bot, guild, moderator, kind)

    expires_at = time.time() + seconds if seconds else None
    if expires_at is not None:
        bot.timers.schedule(  # type: ignore[attr-defined]
            TimerJob(
                kind=kind,
                guild_id=guild.id,
                user_id=member.id,
                role_id=role.id,
                expires_at=expires_at,
                reason=reason_text,
            )
        )

    expiry = humanize(seconds) if seconds else "no expiry"
    if expires_at is not None:
        expiry += f" · releases <t:{int(expires_at)}:R>"
    widget = ui.card(
        title=f"{E.chains} {label} applied",
        body="\n".join(
            [
                ui.row("user", "Member", member.mention),
                ui.row("tag", "Role", role.mention),
                ui.row("timer", "Duration", expiry),
                ui.row("note", "Reason", reason_text),
            ]
        ),
        accent=theme.WARNING,
        thumbnail=member.display_avatar.url,
    )
    await ui.deliver(target, widget)
    await log_action(
        bot,
        action=f"{label} applied",
        guild=guild,
        target=member,
        moderator=moderator,
        reason=reason_text,
        duration=seconds,
    )
    await notify(
        member,
        action=f"{label} applied",
        guild=guild,
        reason=reason_text,
        duration=seconds,
        expires_at=expires_at,
    )


async def release(
    target: Target,
    user: discord.abc.User,
    reason: str,
    *,
    kind: str,
    label: str,
    role_id: int,
) -> None:
    """Remove the jail role and drop its timer."""
    guild = target.guild
    bot = bot_of(target)
    moderator = user_of(target)

    member, problem = _member_or_problem(user)
    if member is None:
        await _deny(target, problem or "Mention a member of this server.")
        return

    role, problem = _role_or_problem(guild, role_id, label)
    if role is None:
        await _deny(target, problem or "Role missing.")
        return

    if role not in member.roles:
        await _deny(target, f"{member.mention} does not hold the {label.lower()} role.")
        return

    reason_text = (reason or "").strip() or NO_REASON

    try:
        await member.remove_roles(role, reason=f"{label} lifted by {moderator.id}: {reason_text}")
    except discord.Forbidden:
        await _deny(target, f"I lack permission to remove {role.mention}.")
        return

    bot.timers.cancel(kind=kind, guild_id=guild.id, user_id=member.id)  # type: ignore[attr-defined]

    widget = ui.card(
        title=f"{E.dove} {label} lifted",
        body="\n".join(
            [
                ui.row("user", "Member", member.mention),
                ui.row("tag", "Role", role.mention),
                ui.row("note", "Reason", reason_text),
            ]
        ),
        accent=theme.SUCCESS,
        thumbnail=member.display_avatar.url,
    )
    await ui.deliver(target, widget)
    await log_action(
        bot,
        action=f"{label} lifted",
        guild=guild,
        target=member,
        moderator=moderator,
        reason=reason_text,
    )
    await notify(member, action=f"{label} lifted", guild=guild, reason=reason_text)


async def mute(
    target: Target,
    user: discord.abc.User,
    reason: str,
    time_text: str | None,
    *,
    default_seconds: int,
    count_quota: bool = True,
) -> None:
    """Apply Discord's native timeout."""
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

    reason_text, seconds, problem = _resolve_seconds(
        reason,
        time_text,
        default_seconds=default_seconds,
        limit=moderation.MAX_TIMEOUT_SECONDS,
        limit_note="Discord timeouts max out at 28 days. Give a shorter time.",
    )
    if problem:
        await _deny(target, problem)
        return

    if member.is_timed_out():
        await _deny(target, f"{member.mention} is already timed out.")
        return

    assert seconds is not None
    until = discord.utils.utcnow() + datetime.timedelta(seconds=seconds)

    try:
        await member.timeout(until, reason=f"Mute by {moderator.id}: {reason_text}")
    except discord.Forbidden:
        await _deny(
            target,
            "I cannot time that member out. Check that my role sits above theirs "
            "and that I have **Moderate Members**.",
        )
        return

    if count_quota:
        quotas.record_moderation(bot, guild, moderator, "mute")

    expires_at = time.time() + seconds
    widget = ui.card(
        title=f"{E.mute} Timeout applied",
        body="\n".join(
            [
                ui.row("user", "Member", member.mention),
                ui.row(
                    "timer",
                    "Duration",
                    f"{humanize(seconds)} · ends <t:{int(expires_at)}:R>",
                ),
                ui.row("note", "Reason", reason_text),
            ]
        ),
        accent=theme.WARNING,
        thumbnail=member.display_avatar.url,
    )
    await ui.deliver(target, widget)
    await log_action(
        bot,
        action="Mute applied",
        guild=guild,
        target=member,
        moderator=moderator,
        reason=reason_text,
        duration=seconds,
    )
    await notify(
        member,
        action="Mute applied",
        guild=guild,
        reason=reason_text,
        duration=seconds,
        expires_at=expires_at,
    )


async def unmute(target: Target, user: discord.abc.User, reason: str) -> None:
    """Clear a timeout."""
    guild = target.guild
    bot = bot_of(target)
    moderator = user_of(target)

    member, problem = _member_or_problem(user)
    if member is None:
        await _deny(target, problem or "Mention a member of this server.")
        return

    if not member.is_timed_out():
        await _deny(target, f"{member.mention} is not timed out.")
        return

    reason_text = (reason or "").strip() or NO_REASON

    try:
        await member.timeout(None, reason=f"Unmute by {moderator.id}: {reason_text}")
    except discord.Forbidden:
        await _deny(
            target,
            "I cannot clear that timeout. Check that my role sits above theirs "
            "and that I have **Moderate Members**.",
        )
        return

    widget = ui.card(
        title=f"{E.speaker} Timeout lifted",
        body="\n".join(
            [
                ui.row("user", "Member", member.mention),
                ui.row("note", "Reason", reason_text),
            ]
        ),
        accent=theme.SUCCESS,
        thumbnail=member.display_avatar.url,
    )
    await ui.deliver(target, widget)
    await log_action(
        bot,
        action="Mute lifted",
        guild=guild,
        target=member,
        moderator=moderator,
        reason=reason_text,
    )
    await notify(member, action="Mute lifted", guild=guild, reason=reason_text)


__all__ = ["punish", "release", "mute", "unmute"]
