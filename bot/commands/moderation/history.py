from __future__ import annotations

import discord
from discord.ext import commands

from bot.config import theme
from bot.core.command import Command, Param
from bot.lib import action_icons, emoji, staff_apps, tickets, ui
from bot.lib.cases import CaseBook
from bot.lib.ctx import bot_of
from bot.lib.warns import WarnBook, next_step, plural

E = emoji.E

COMMAND = Command(
    name="history",
    category="moderation",
    icon="book",
    description="Show a member's warnings, cases, applications, and tickets.",
    usage="history <user>",
    examples=["?history @member", "/history user:@member"],
    params=(
        Param(
            name="user",
            description="Member to look up.",
            type="user",
            required=True,
        ),
    ),
    cooldown=2,
    guild_only=True,
    permissions=("moderate_members",),
)

CASE_LIMIT = 8
WARN_LIMIT = 5
ACTIVITY_LIMIT = 3

APP_STATUS = {
    staff_apps.PENDING: "Pending",
    staff_apps.IN_PROGRESS: "In progress",
    staff_apps.COMPLETE: "Complete",
    staff_apps.SUBMITTED: "Under review",
    staff_apps.ACCEPTED: "Accepted",
    staff_apps.REJECTED: "Rejected",
    staff_apps.CANCELLED: "Cancelled",
}


def _moderation_section(case_book: CaseBook, guild_id: int, user_id: int) -> str:
    cases = case_book.recent(guild_id, target_id=user_id, limit=CASE_LIMIT)
    if not cases:
        return "No moderation cases."
    lines: list[str] = []
    for case in cases:
        stamp = int(case.created_at)
        reason = ui.clip(case.reason or "no reason given", 90)
        lines.append(
            f"{E[action_icons.icon_for(case.action)]} **Case #{case.id}** · "
            f"{case.action} · <t:{stamp}:R>"
        )
        lines.append(f"-# {reason}")
    return "\n".join(lines)


def _warning_section(warn_book: WarnBook, guild_id: int, user_id: int) -> str:
    active = warn_book.active(guild_id, user_id)
    if not active:
        return "No active warnings."
    lines = [f"**{len(active)} active {plural(len(active))}** · {next_step(len(active))}"]
    for item in active[:WARN_LIMIT]:
        warn_id = int(item.get("id", 0) or 0)
        expires_at = int(float(item.get("expires_at", 0) or 0))
        reason = ui.clip(str(item.get("reason") or "no reason given"), 90)
        lines.append(
            f"{E.warn} **#{warn_id}** · {reason} · ends <t:{expires_at}:R>"
        )
    if len(active) > WARN_LIMIT:
        lines.append(f"-# …and {len(active) - WARN_LIMIT} more.")
    return "\n".join(lines)


def _activity_section(bot: discord.Client, guild_id: int, user_id: int) -> str:
    applications = staff_apps.book(bot).for_user(user_id, limit=ACTIVITY_LIMIT)
    opened = tickets.TicketBook(bot.store).for_user(  # type: ignore[attr-defined]
        guild_id,
        user_id,
        limit=ACTIVITY_LIMIT,
    )
    if not applications and not opened:
        return "No applications or tickets."

    lines: list[str] = []
    for application in applications:
        track = staff_apps.track_for_key(application.kind)
        title = track.title if track is not None else "Application"
        icon = E[track.icon] if track is not None else E.inbox
        status = APP_STATUS.get(
            application.status,
            application.status.replace("_", " ").title(),
        )
        stamp = int(application.created_at)
        lines.append(
            f"{icon} **{title} #{application.id}** · {status} · "
            f"<t:{stamp}:R>"
        )
    for ticket in opened:
        ticket_type = tickets.type_for(ticket.kind)
        label = ticket_type.label if ticket_type is not None else "Ticket"
        icon = E[ticket_type.icon] if ticket_type is not None else E.inbox
        stamp = int(ticket.created_at)
        lines.append(
            f"{icon} **Ticket #{ticket.id}** · {label} · "
            f"{ticket.status.title()} · <t:{stamp}:R>"
        )
    return "\n".join(lines)


async def execute(
    target: discord.Interaction | commands.Context,
    user: discord.User,
) -> None:
    guild = target.guild
    bot = bot_of(target)
    member = user if isinstance(user, discord.Member) else guild.get_member(user.id)

    case_book = CaseBook(bot.store)  # type: ignore[attr-defined]
    warn_book = WarnBook(bot.store)  # type: ignore[attr-defined]
    cases = case_book.recent(guild.id, target_id=user.id, limit=1)
    warnings = warn_book.active(guild.id, user.id)

    sections = (
        ("Moderation", _moderation_section(case_book, guild.id, user.id)),
        ("Warnings", _warning_section(warn_book, guild.id, user.id)),
        ("Applications and tickets", _activity_section(bot, guild.id, user.id)),
    )

    summary = f"{user.mention} `{user.id}`"
    if cases:
        summary += f" · last case **#{cases[0].id}**"
    if warnings:
        summary += f" · **{len(warnings)} active {plural(len(warnings))}**"

    thumbnail = member.display_avatar.url if member is not None else None
    await ui.deliver(
        target,
        ui.card(
            title=f"{E.book} History · {user.display_name}",
            body=summary,
            sections=sections,
            footer=f"{guild.name} · ?case <number> · ?warns <user>",
            accent=theme.ACCENT,
            thumbnail=thumbnail,
        ),
    )
