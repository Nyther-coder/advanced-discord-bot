from __future__ import annotations

import discord
from discord.ext import commands

from bot.config import breaks as settings
from bot.config import theme
from bot.core.command import Choice, Command, Param
from bot.lib import breaks, emoji, quotas, ui
from bot.lib.ctx import bot_of, user_of
from bot.lib.duration import DurationError, parse

E = emoji.E

MODERATOR_PERMISSIONS = (
    "manage_guild",
    "manage_messages",
    "manage_roles",
    "kick_members",
    "ban_members",
    "moderate_members",
)

COMMAND = Command(
    name="break",
    category="moderation",
    icon="moon",
    description="Take up to seven days a month away from staff quota.",
    usage="break <request|off> [time] [reason]",
    examples=[
        "?break request 3d family trip",
        "?break request 12h appointments",
        "?break off",
        "/break action:request time:3d reason:family trip",
    ],
    params=(
        Param(
            name="action",
            description="Start a break, or end the current one early.",
            type="string",
            required=True,
            choices=(
                Choice(name="Request a break", value="request"),
                Choice(name="End break early", value="off"),
            ),
        ),
        Param(
            name="time",
            description="How long the break lasts, e.g. 12h, 3d, or 1d12h.",
            type="string",
            required=False,
        ),
        Param(
            name="reason",
            description="A short reason for the break.",
            type="string",
            required=False,
        ),
    ),
    cooldown=3,
    guild_only=True,
)


def _is_moderator(member: discord.Member, guild: discord.Guild) -> bool:
    if member.id == guild.owner_id:
        return True

    permissions = member.guild_permissions
    if permissions.administrator:
        return True
    if quotas.is_staff(member):
        return True
    return any(getattr(permissions, name, False) for name in MODERATOR_PERMISSIONS)


def _as_member(
    guild: discord.Guild,
    user: discord.abc.User,
) -> discord.Member | None:
    if isinstance(user, discord.Member):
        return user
    return guild.get_member(user.id)


def _allowance_line(allowance: breaks.Allowance) -> str:
    if allowance.remaining > 0:
        return f"**{breaks.humanize_break(allowance.remaining)}** left this month."
    return (
        "You've used the full "
        f"**{breaks.humanize_break(allowance.maximum)}** this month."
    )


def _started_card(
    member: discord.Member,
    record: breaks.BreakRecord,
    role: discord.Role | None,
    allowance: breaks.Allowance,
) -> ui.Widget:
    ends = int(record.ends_at)
    lines = [
        f"You're on break for **{breaks.humanize_break(record.ends_at - record.started_at)}**.",
        ui.row("clock", "Ends", f"<t:{ends}:f> · <t:{ends}:R>"),
        ui.row("tag", "Role", role.mention if role is not None else settings.ROLE_NAME),
        ui.row("note", "Reason", record.reason),
        "",
        _allowance_line(allowance),
    ]
    return ui.card(
        title=f"{E.moon} Break started",
        body="\n".join(lines),
        accent=theme.SUCCESS,
        thumbnail=member.display_avatar.url,
        footer=(
            "Quotas are waived for any period this break overlaps. "
            "`?break off` ends it early."
        ),
    )


def _ended_card(
    member: discord.Member,
    record: breaks.BreakRecord,
    role: discord.Role | None,
    allowance: breaks.Allowance,
) -> ui.Widget:
    removed = role.name if role is not None else "already removed"
    lines = [
        f"Your break ended after **{breaks.humanize_break(record.elapsed)}**.",
        ui.row("tag", "Role", removed),
        ui.row(
            "calendar",
            "This month",
            f"{breaks.humanize_break(allowance.used)} of "
            f"{breaks.humanize_break(allowance.maximum)} used",
        ),
        "",
        _allowance_line(allowance),
    ]
    return ui.card(
        title=f"{E.moon} Break ended",
        body="\n".join(lines),
        accent=theme.SUCCESS,
        thumbnail=member.display_avatar.url,
        footer="Quotas resume with the next quota period.",
    )


async def _request(
    target: discord.Interaction | commands.Context,
    member: discord.Member,
    guild: discord.Guild,
    time_text: str,
    reason: str,
) -> None:
    if not time_text.strip():
        await ui.deliver(
            target,
            ui.error(
                "Add how long the break should last.\n"
                "Example: `?break request 3d family trip`",
                title="Duration needed",
            ),
            ephemeral=True,
        )
        return

    try:
        seconds = parse(time_text)
    except DurationError as error:
        await ui.deliver(target, ui.error(str(error), title="Bad duration"), ephemeral=True)
        return

    if seconds > settings.MAX_BREAK_SECONDS:
        await ui.deliver(
            target,
            ui.error(
                f"A single break can last at most "
                f"**{breaks.humanize_break(settings.MAX_BREAK_SECONDS)}**.",
                title="Break too long",
            ),
            ephemeral=True,
        )
        return

    reason_text = reason.strip()
    if not reason_text:
        await ui.deliver(
            target,
            ui.error(
                "Add a short reason after the duration.\n"
                "Example: `?break request 3d family trip`",
                title="Reason needed",
            ),
            ephemeral=True,
        )
        return
    if len(reason_text) > settings.MAX_REASON_LENGTH:
        await ui.deliver(
            target,
            ui.error(
                f"Keep the reason under {settings.MAX_REASON_LENGTH} characters.",
                title="Reason too long",
            ),
            ephemeral=True,
        )
        return

    break_book = breaks.book(bot_of(target))
    current = break_book.active(guild.id, member.id)
    if current is not None:
        ends = int(current.ends_at)
        await ui.deliver(
            target,
            ui.notice(
                f"You're already on break until <t:{ends}:f> (<t:{ends}:R>).\n"
                "Use `?break off` to end it early.",
                title="Already on break",
            ),
            ephemeral=True,
        )
        return

    if isinstance(target, discord.Interaction):
        await target.response.defer(ephemeral=True)

    record, problem = await breaks.begin(
        bot_of(target),
        guild,
        member,
        seconds=seconds,
        reason=reason_text,
    )
    if record is None:
        await ui.deliver(
            target,
            ui.error(problem or "The break could not be started.", title="Break not started"),
            ephemeral=True,
        )
        return

    role = guild.get_role(record.role_id)
    allowance = break_book.allowance(guild.id, member.id)
    await ui.deliver(
        target,
        _started_card(member, record, role, allowance),
        ephemeral=True,
    )


async def _off(
    target: discord.Interaction | commands.Context,
    member: discord.Member,
    guild: discord.Guild,
) -> None:
    break_book = breaks.book(bot_of(target))
    active = break_book.active(guild.id, member.id)
    if active is None:
        await ui.deliver(
            target,
            ui.notice(
                "You're not on a break.\n"
                "Use `?break request <time> <reason>` to start one.",
                title="No active break",
            ),
            ephemeral=True,
        )
        return

    if isinstance(target, discord.Interaction):
        await target.response.defer(ephemeral=True)

    record, problem = await breaks.end_break(
        bot_of(target),
        guild,
        member,
        ended_by=member.id,
    )
    if record is None:
        await ui.deliver(
            target,
            ui.error(problem or "The break was already ending.", title="Break not ended"),
            ephemeral=True,
        )
        return

    role = guild.get_role(record.role_id)
    allowance = break_book.allowance(guild.id, member.id)
    await ui.deliver(
        target,
        _ended_card(member, record, role, allowance),
        ephemeral=True,
    )


async def execute(
    target: discord.Interaction | commands.Context,
    action: str,
    time: str = "",
    *,
    reason: str = "",
) -> None:
    guild = target.guild
    if guild is None:
        await ui.deliver(
            target,
            ui.error("Use this inside a server.", title="Server only"),
            ephemeral=True,
        )
        return

    if not settings.ENABLED:
        await ui.deliver(
            target,
            ui.notice("Staff breaks are disabled in the config.", title="Breaks off"),
            ephemeral=True,
        )
        return

    member = _as_member(guild, user_of(target))
    if member is None:
        await ui.deliver(
            target,
            ui.error("I could not find your member record in this server.", title="Not allowed"),
            ephemeral=True,
        )
        return

    chosen = action.strip().lower()
    if chosen in {"request", "start"}:
        if not _is_moderator(member, guild):
            await ui.deliver(
                target,
                ui.error("Only moderators can request a quota break.", title="Not allowed"),
                ephemeral=True,
            )
            return
        await _request(target, member, guild, time, reason)
        return

    if chosen in {"off", "end", "stop"}:
        await _off(target, member, guild)
        return

    await ui.deliver(
        target,
        ui.error(
            "Use `?break request <time> <reason>` to start a break, "
            "or `?break off` to end one.",
            title="Unknown action",
        ),
        ephemeral=True,
    )
