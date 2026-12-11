"""Weekly staff leaderboard, report card, and Staff of the Week role."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
from typing import Any

import discord

from bot.config import quotas as quota_settings
from bot.config import staff_report as settings
from bot.config import theme
from bot.lib import emoji, quotas, ui

E = emoji.E
log = logging.getLogger("bot.staff_report")


def _int(value: object) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def report_boundary(now: datetime | None = None) -> float:
    """Epoch seconds of the most recent scheduled report time."""
    moment = now or discord.utils.utcnow()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)

    weekday = int(settings.REPORT_WEEKDAY) % 7
    hour = int(settings.REPORT_HOUR_UTC) % 24
    days = (moment.weekday() - weekday) % 7
    day = (moment - timedelta(days=days)).date()
    boundary = datetime.combine(day, time(hour)).replace(tzinfo=timezone.utc)
    if boundary > moment:
        boundary -= timedelta(days=7)
    return boundary.timestamp()


def next_report_at(now: datetime | None = None) -> float:
    return report_boundary(now) + 7 * 24 * 3600


@dataclass(frozen=True, slots=True)
class Entry:
    member: discord.Member
    messages: int
    moderation: int
    score: int


def leaderboard(guild: discord.Guild, snapshot: quotas.ReportSnapshot) -> list[Entry]:
    """Top three current staff members with activity in the window."""
    role_ids = set(quota_settings.configured_staff_roles())
    if not role_ids:
        return []

    seen: dict[int, discord.Member] = {}
    for role_id in role_ids:
        role = guild.get_role(role_id)
        if role is None:
            continue
        for member in role.members:
            if member.bot or member.id in seen:
                continue
            seen[member.id] = member

    message_points = max(0, _int(settings.MESSAGE_POINTS))
    moderation_points = max(0, _int(settings.MODERATION_POINTS))
    entries: list[Entry] = []

    for member in seen.values():
        messages = snapshot.message_count(member.id)
        moderation = snapshot.moderation_count(member.id)
        if messages <= 0 and moderation <= 0:
            continue
        entries.append(
            Entry(
                member=member,
                messages=messages,
                moderation=moderation,
                score=messages * message_points + moderation * moderation_points,
            )
        )

    entries.sort(
        key=lambda entry: (
            -entry.score,
            -entry.moderation,
            -entry.messages,
            entry.member.id,
        )
    )
    return entries[:3]


async def award_role(
    guild: discord.Guild,
    winner: discord.Member | None,
    previous_id: int,
) -> str:
    """Give the prize role to the winner and take it from the old winner.

    Returns a problem sentence for the report, or an empty string.
    """
    role_id = _int(settings.STAFF_OF_WEEK_ROLE_ID)
    if not role_id or winner is None:
        return ""

    role = guild.get_role(role_id)
    if role is None:
        return f"Prize role `{role_id}` is missing."
    if role.is_default():
        return "The prize role cannot be @everyone."
    if role.managed:
        return f"{role.mention} is managed by an integration."

    me = getattr(guild, "me", None)
    top = getattr(me, "top_role", None) if me is not None else None
    if top is None:
        return "I cannot check my role position."
    if role >= top:
        return f"{role.mention} sits at or above my top role."

    problems: list[str] = []

    if previous_id and previous_id != winner.id:
        previous = guild.get_member(previous_id)
        if previous is not None and previous.id != winner.id and role in previous.roles:
            try:
                await previous.remove_roles(role, reason=settings.ROLE_REASON)
            except discord.HTTPException:
                log.warning(
                    "staff report: could not remove %s from previous winner %s",
                    role.id,
                    previous.id,
                )
                problems.append("could not remove the role from the previous winner")

    if role not in winner.roles:
        try:
            await winner.add_roles(role, reason=settings.ROLE_REASON)
        except discord.HTTPException:
            log.warning(
                "staff report: could not give %s to winner %s",
                role.id,
                winner.id,
            )
            problems.append("could not give the role to the new winner")

    if problems:
        return f"{role.mention}: " + "; ".join(problems)
    return ""


def _card(
    mode: str,
    guild: discord.Guild,
    entries: list[Entry],
    snapshot: quotas.ReportSnapshot,
    boundary: float,
    role_note: str,
) -> ui.Widget:
    lines = [
        f"Weekly staff activity for **{guild.name}**.",
        ui.row(
            "calendar",
            "Week",
            f"<t:{int(snapshot.window_start)}:f> → <t:{int(boundary)}:f>",
        ),
    ]

    if not entries:
        lines.append("")
        lines.append(ui.line("info", "No staff activity was recorded this week."))
    else:
        medals = ("gold", "silver", "bronze")
        labels = ("1st", "2nd", "3rd")
        for index, entry in enumerate(entries):
            lines.append("")
            lines.append(
                ui.row(
                    medals[index],
                    labels[index],
                    f"{entry.member.mention} — **{entry.score:,}** pts",
                )
            )
            lines.append(
                ui.bullet(
                    f"{E.message} {entry.messages:,} messages · "
                    f"{E.shield} {entry.moderation:,} moderation"
                )
            )

        if settings.STAFF_OF_WEEK_ROLE_ID:
            role = guild.get_role(_int(settings.STAFF_OF_WEEK_ROLE_ID))
            if role is not None:
                lines.append("")
                lines.append(
                    ui.row(
                        "gift",
                        "Prize",
                        f"{role.mention} → {entries[0].member.mention}",
                    )
                )

    if role_note:
        lines.append("")
        lines.append(ui.line("warn", role_note))

    return ui.panel(
        mode,
        title=f"{E.trophy} Staff of the week",
        body="\n".join(lines),
        footer="Posted automatically every week.",
        accent=theme.SUCCESS if entries else theme.MUTED,
        thumbnail=entries[0].member.display_avatar.url if entries else None,
    )


async def publish_report(
    bot: Any,
    guild: discord.Guild,
    boundary: float,
) -> bool:
    """Post one guild's due report. Returns True when a report was sent."""
    if not settings.ENABLED:
        return False

    channel_id = _int(settings.CHANNEL_ID)
    if channel_id <= 0:
        return False

    channel = bot.get_channel(channel_id)
    channel_guild = getattr(channel, "guild", None)
    if (
        channel is None
        or getattr(channel, "send", None) is None
        or channel_guild is None
        or channel_guild.id != guild.id
    ):
        return False

    if not quota_settings.configured_staff_roles():
        return False

    book = quotas.book(bot)
    snapshot = book.begin_report(guild.id, boundary)
    if snapshot is None:
        return False

    entries = leaderboard(guild, snapshot)
    winner = entries[0].member if entries else None
    role_note = ""
    if winner is not None:
        role_note = await award_role(guild, winner, snapshot.winner_id)
        book.set_report_winner(guild.id, winner.id)

    mode = getattr(
        getattr(bot, "settings", None),
        "ui_mode",
        theme.DEFAULT_UI_MODE,
    )
    card = _card(mode, guild, entries, snapshot, boundary, role_note)

    try:
        if isinstance(card, discord.Embed):
            await channel.send(embed=card)
        else:
            await channel.send(view=card)
    except discord.HTTPException:
        log.warning("staff report: could not post in %s", guild.name)
        return False

    book.complete_report(guild.id, boundary, snapshot)
    log.info(
        "staff report: posted in %s with %d ranked staff",
        guild.name,
        len(entries),
    )
    return True
