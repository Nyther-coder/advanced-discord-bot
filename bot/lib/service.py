"""Service ticket flow: vouch gate, ratings, and the weekly staff report.

The ticket record itself lives in :mod:`bot.lib.tickets`. This module handles
the parts that only service tickets use:

* the purchase modal and close confirmation cards,
* the pending-vouch role and phrase check,
* the 1-10 rating prompt and rating card,
* the weekly rating summary.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import datetime, time as dt_time, timedelta, timezone
from typing import Any

import discord

from bot.config import service as settings
from bot.config import theme
from bot.lib import emoji, tickets, ui
from bot.lib.modlog import log_action

E = emoji.E
log = logging.getLogger("bot.service")

RATE_PREFIX = "service:rate:"
RATING_MODAL_PREFIX = "service:rating:"
REPORT_NAMESPACE = "service:data"

_PHRASE_RE = re.compile(r"[^a-z0-9]+")


def _int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _score_range() -> list[int]:
    low = max(1, min(10, _int(settings.RATING_MIN, 1)))
    high = max(low, min(10, _int(settings.RATING_MAX, 10)))
    return list(range(low, high + 1))


def _missing_ids() -> list[str]:
    missing: list[str] = []
    if _int(settings.VOUCH_CHANNEL_ID) <= 0:
        missing.append("**vouch channel**")
    if _int(settings.SERVICE_ROLE_ID) <= 0:
        missing.append("**pending-vouch role**")
    if _int(settings.RATING_CHANNEL_ID) <= 0:
        missing.append("**ratings channel**")
    return missing


def purchase_problem() -> str | None:
    """Why a service ticket cannot be opened, or ``None`` when ready."""
    if not settings.ENABLED:
        return "Service tickets are turned off in the config."
    missing = _missing_ids()
    if missing:
        return (
            "Service tickets are not configured yet. Ask an administrator to set "
            f"{', '.join(missing)} in `bot/config/service.py`."
        )
    return None


def vouch_problem() -> str | None:
    if not settings.ENABLED:
        return "Service tickets are turned off in the config."
    missing: list[str] = []
    if _int(settings.VOUCH_CHANNEL_ID) <= 0:
        missing.append("**vouch channel**")
    if _int(settings.SERVICE_ROLE_ID) <= 0:
        missing.append("**pending-vouch role**")
    if missing:
        return (
            "The vouch gate is not configured. Ask an administrator to set "
            f"{', '.join(missing)} in `bot/config/service.py`."
        )
    return None


def _resolve_channel(
    bot: Any,
    guild: discord.Guild,
    channel_id: int,
) -> discord.abc.GuildChannel | None:
    channel = bot.get_channel(channel_id)
    if channel is None:
        channel = guild.get_channel(channel_id)
    if channel is None or not hasattr(channel, "send"):
        return None
    if getattr(channel, "guild", None) is None or channel.guild.id != guild.id:
        return None
    return channel


def vouch_channel_for(
    bot: Any,
    guild: discord.Guild,
) -> tuple[discord.abc.GuildChannel | None, str | None]:
    channel_id = _int(settings.VOUCH_CHANNEL_ID)
    if channel_id <= 0:
        return None, "The vouch channel is not configured yet."
    channel = _resolve_channel(bot, guild, channel_id)
    if channel is None:
        return None, f"The vouch channel `{channel_id}` is missing or not visible to me."
    problem = tickets.channel_problem(guild, channel)
    if problem:
        return None, f"{problem} (vouch channel)"
    return channel, None


def rating_channel_for(
    bot: Any,
    guild: discord.Guild,
) -> tuple[discord.abc.GuildChannel | None, str | None]:
    channel_id = _int(settings.RATING_CHANNEL_ID)
    if channel_id <= 0:
        return None, "The ratings channel is not configured yet."
    channel = _resolve_channel(bot, guild, channel_id)
    if channel is None:
        return None, f"The ratings channel `{channel_id}` is missing or not visible to me."
    problem = tickets.channel_problem(guild, channel)
    if problem:
        return None, f"{problem} (ratings channel)"
    return channel, None


def report_channel_for(
    bot: Any,
    guild: discord.Guild,
) -> tuple[discord.abc.GuildChannel | None, str | None]:
    channel_id = _int(settings.REPORT_CHANNEL_ID) or _int(settings.RATING_CHANNEL_ID)
    if channel_id <= 0:
        return None, "The service report channel is not configured yet."
    channel = _resolve_channel(bot, guild, channel_id)
    if channel is None:
        return None, f"The service report channel `{channel_id}` is missing or not visible to me."
    problem = tickets.channel_problem(guild, channel)
    if problem:
        return None, f"{problem} (service report channel)"
    return channel, None


def _role_problem(guild: discord.Guild, role: discord.Role) -> str | None:
    if role.is_default():
        return "The pending-vouch role cannot be @everyone."
    if role.managed:
        return f"{role.mention} is managed by an integration."
    me = getattr(guild, "me", None)
    top = getattr(me, "top_role", None) if me is not None else None
    if top is not None and role >= top:
        return f"{role.mention} sits at or above my top role."
    return None


def pending_role(
    guild: discord.Guild,
) -> tuple[discord.Role | None, str | None]:
    role_id = _int(settings.SERVICE_ROLE_ID)
    if role_id <= 0:
        return None, "The pending-vouch role is not configured yet."
    role = guild.get_role(role_id)
    if role is None:
        return None, f"The pending-vouch role `{role_id}` is missing."
    problem = _role_problem(guild, role)
    if problem:
        return None, problem
    return role, None


async def add_pending_role(member: discord.Member) -> str | None:
    role, problem = pending_role(member.guild)
    if problem or role is None:
        return problem or "The pending-vouch role is not available."
    if role in getattr(member, "roles", ()):
        return None
    try:
        await member.add_roles(role, reason="Service ticket is waiting for a vouch")
    except discord.Forbidden:
        return f"I cannot give {role.mention}; check my role position and Manage Roles."
    except discord.HTTPException:
        log.warning("service: could not add vouch role to %s", member.id, exc_info=True)
        return "I could not add the pending-vouch role. Try again."
    return None


async def remove_pending_role(member: discord.Member) -> str | None:
    role, problem = pending_role(member.guild)
    if problem or role is None:
        return problem or "The pending-vouch role is not available."
    if role not in getattr(member, "roles", ()):
        return None
    try:
        await member.remove_roles(role, reason="Service ticket voucher received")
    except discord.Forbidden:
        return f"I cannot remove {role.mention}; check my role position and Manage Roles."
    except discord.HTTPException:
        log.warning("service: could not remove vouch role from %s", member.id, exc_info=True)
        return "I could not remove the pending-vouch role."
    return None


def normalize_phrase(text: str) -> str:
    return _PHRASE_RE.sub(" ", text.casefold()).strip()


def is_vouch_phrase(text: str) -> bool:
    return normalize_phrase(text) == normalize_phrase(settings.VOUCH_PHRASE)


async def _fetch_member(
    guild: discord.Guild,
    user_id: int,
) -> discord.Member | None:
    member = guild.get_member(user_id)
    if member is not None:
        return member
    try:
        return await guild.fetch_member(user_id)
    except discord.NotFound:
        return None
    except discord.HTTPException:
        log.warning("service: could not fetch member %s", user_id)
        return None


def _staff_label(
    guild: discord.Guild,
    staff_id: int,
    *,
    fallback: str = "the service team",
) -> str:
    if staff_id <= 0:
        return fallback
    member = guild.get_member(staff_id)
    return member.mention if member is not None else fallback


def _score_style(score: int) -> discord.ButtonStyle:
    if score >= 10:
        return discord.ButtonStyle.success
    if score >= 8:
        return discord.ButtonStyle.primary
    if score >= 5:
        return discord.ButtonStyle.secondary
    return discord.ButtonStyle.danger


def _score_button(ticket_id: int, score: int) -> discord.ui.Button:
    return discord.ui.Button(
        style=_score_style(score),
        label=str(score),
        custom_id=f"{RATE_PREFIX}{ticket_id}:{score}",
    )


def rating_prompt_card(
    ticket: tickets.Ticket,
    guild: discord.Guild,
) -> discord.ui.LayoutView:
    scores = _score_range()
    rows: list[discord.ui.ActionRow] = []
    for start in range(0, len(scores), 5):
        chunk = scores[start : start + 5]
        if chunk:
            rows.append(
                discord.ui.ActionRow(
                    *(_score_button(ticket.id, score) for score in chunk)
                )
            )

    staff = _staff_label(
        guild,
        ticket.rating_staff_id or ticket.service_staff_id,
        fallback="our service team",
    )
    return ui.card(
        title=f"{E.star} How was your service?",
        body=(
            f"Your service ticket **#{ticket.id}** is closed.\n"
            f"Rate the service from {staff} out of **10**."
        ),
        sections=(
            (
                "How it works",
                f"Press a score from {scores[0]} to {scores[-1]}, then tell us why.\n"
                "Your rating goes to the service team and helps the weekly report.",
            ),
        ),
        footer="Only the customer who opened this ticket can rate it.",
        accent=theme.ACCENT,
        actions=tuple(rows),
    )


def purchase_modal() -> discord.ui.Modal:
    modal = discord.ui.Modal(
        title="Buy a service",
        custom_id=tickets.SERVICE_MODAL_ID,
        timeout=None,
    )
    modal.add_item(
        discord.ui.Label(
            text="Service",
            description="What should staff do for you?",
            component=discord.ui.TextInput(
                custom_id="service",
                placeholder="raids, v4 trials, sea hunt",
                style=discord.TextStyle.short,
                required=True,
                min_length=2,
                max_length=100,
            ),
        )
    )
    modal.add_item(
        discord.ui.Label(
            text="Payment",
            description="What will you pay?",
            component=discord.ui.TextInput(
                custom_id="payment",
                placeholder="buddha trex gravity",
                style=discord.TextStyle.short,
                required=True,
                min_length=2,
                max_length=100,
            ),
        )
    )
    modal.add_item(
        discord.ui.Label(
            text="Details",
            description="Anything staff needs before accepting (optional).",
            component=discord.ui.TextInput(
                custom_id="details",
                placeholder="Deadline, references, account details…",
                style=discord.TextStyle.paragraph,
                required=False,
                max_length=500,
            ),
        )
    )
    return modal


def rating_modal(ticket_id: int, score: int) -> discord.ui.Modal:
    modal = discord.ui.Modal(
        title=f"Rate this service · {score}/10",
        custom_id=f"{RATING_MODAL_PREFIX}{ticket_id}:{score}",
        timeout=None,
    )
    modal.add_item(
        discord.ui.Label(
            text="Why did you give this rating?",
            description="What went well, or what should improve next time?",
            component=discord.ui.TextInput(
                custom_id="note",
                placeholder="Tell the service team what you think…",
                style=discord.TextStyle.paragraph,
                required=True,
                min_length=1,
                max_length=max(1, _int(settings.RATING_NOTE_MAX, 500)),
            ),
        )
    )
    return modal


def rated_card(ticket: tickets.Ticket, score: int) -> discord.ui.LayoutView:
    return ui.success(
        f"Thanks — you rated service ticket **#{ticket.id}** **{score}/10**.",
        title="Rating submitted",
        footer="This service can only be rated once.",
    )


def rating_card(
    ticket: tickets.Ticket,
    guild: discord.Guild,
    customer: discord.Member | discord.User | None,
    staff: discord.Member | None,
) -> discord.ui.LayoutView:
    score = ticket.rating
    if score >= 8:
        accent = theme.SUCCESS
    elif score >= 5:
        accent = theme.ACCENT
    elif score >= 3:
        accent = theme.WARNING
    else:
        accent = theme.ERROR

    customer_text = (
        f"{customer.mention} `{customer.id}`"
        if customer is not None
        else f"<@{ticket.user_id}> `{ticket.user_id}`"
    )
    staff_text = (
        f"{staff.mention} `{staff.id}`"
        if staff is not None
        else (
            f"<@{ticket.rating_staff_id}> `{ticket.rating_staff_id}`"
            if ticket.rating_staff_id
            else "Service team (not linked to one staff member)"
        )
    )
    lines = [
        ui.row("user", "Customer", customer_text),
        ui.row("shield", "Service staff", staff_text),
        ui.row("star", "Rating", f"**{score}/10**"),
        ui.row("inbox", "Ticket", f"#{ticket.id}"),
        ui.row("clock", "Rated", f"<t:{int(ticket.rated_at)}:f>"),
    ]
    if ticket.service_name:
        lines.append(ui.row("cart", "Service", ticket.service_name))
    if ticket.service_payment:
        lines.append(ui.row("cash", "Payment", ticket.service_payment))

    return ui.card(
        title=f"{E.star} New service rating · {score}/10",
        body="\n".join(lines),
        sections=(("Reason", ticket.rating_note or "No reason given."),),
        footer=f"{guild.name} · service ratings",
        accent=accent,
        thumbnail=staff.display_avatar.url if staff is not None else None,
    )


def service_close_confirm_card(
    ticket: tickets.Ticket,
    channel: discord.abc.GuildChannel,
    member: discord.Member | None,
    vouch_channel: discord.abc.GuildChannel | None,
) -> discord.ui.LayoutView:
    who = member.mention if member is not None else f"<@{ticket.user_id}>"
    where = (
        vouch_channel.mention
        if vouch_channel is not None
        else "the configured vouch channel"
    )
    return ui.card(
        title=f"{E.cart} Request a vouch for ticket #{ticket.id}?",
        body=(
            f"This marks the service for {who} as complete.\n"
            f"I will add the pending-vouch role and ping them in {channel.mention} "
            f"to say **{settings.VOUCH_PHRASE}** in {where}."
        ),
        footer=(
            "The channel stays open until the vouch arrives. "
            "An administrator can run ?ticket forceclose."
        ),
        accent=theme.WARNING,
        actions=(
            discord.ui.ActionRow(
                discord.ui.Button(
                    style=discord.ButtonStyle.primary,
                    label="Ask for vouch",
                    emoji=ui.partial("check"),
                    custom_id=f"{tickets.CLOSE_CONFIRM_PREFIX}{ticket.id}",
                ),
                discord.ui.Button(
                    style=discord.ButtonStyle.secondary,
                    label="Keep open",
                    emoji=ui.partial("back"),
                    custom_id=f"{tickets.CLOSE_CANCEL_PREFIX}{ticket.id}",
                ),
            ),
        ),
    )


def vouch_request_card(
    ticket: tickets.Ticket,
    member: discord.Member,
    vouch_channel: discord.abc.GuildChannel,
) -> discord.ui.LayoutView:
    staff = _staff_label(
        guild=member.guild,
        staff_id=ticket.service_staff_id,
        fallback="the service team",
    )
    return ui.card(
        title=f"{E.warn} Vouch needed · Ticket #{ticket.id}",
        body=(
            f"{member.mention}, the service on this ticket is complete.\n\n"
            f"Go to {vouch_channel.mention} and say:\n"
            f"> **{settings.VOUCH_PHRASE}**\n\n"
            "The ticket stays open until that vouch arrives. "
            "If something is wrong, tell staff before you vouch."
        ),
        sections=(("Served by", staff),),
        footer="An administrator can use ?ticket forceclose only when necessary.",
        accent=theme.WARNING,
        actions=(),
    )


@dataclass(slots=True)
class VouchResult:
    ticket: tickets.Ticket | None = None
    problem: str | None = None
    already: bool = False


async def begin_vouch(
    bot: Any,
    guild: discord.Guild,
    ticket: tickets.Ticket,
    requester: discord.abc.User,
    channel: discord.abc.GuildChannel,
    *,
    staff_id: int = 0,
) -> VouchResult:
    """Mark a service ticket complete and wait for the customer's vouch."""
    if not settings.ENABLED:
        return VouchResult(problem="Service tickets are turned off in the config.")
    problem = vouch_problem()
    if problem:
        return VouchResult(problem=problem)

    vouch_channel, problem = vouch_channel_for(bot, guild)
    if problem or vouch_channel is None:
        return VouchResult(problem=problem or "The vouch channel is not available.")

    book_ = tickets.book(bot)
    async with book_.lock:
        current = book_.by_id(ticket.id)
        if current is None or current.guild_id != guild.id:
            return VouchResult(problem="This ticket no longer exists.")
        if current.status != tickets.OPEN:
            return VouchResult(current, already=True)
        if current.kind != tickets.SERVICE.key:
            return VouchResult(problem="This is not a service ticket.")
        if current.vouched_at > 0 or current.vouch_requested_at > 0:
            return VouchResult(current, already=True)

        member = await _fetch_member(guild, current.user_id)
        if member is None:
            return VouchResult(
                problem="The customer is no longer in this server. Use forceclose."
            )

        role_problem = await add_pending_role(member)
        if role_problem:
            return VouchResult(problem=role_problem)

        if staff_id > 0:
            current = book_.set_service_staff(current.id, staff_id) or current

        try:
            message = await channel.send(
                view=vouch_request_card(current, member, vouch_channel),
                allowed_mentions=discord.AllowedMentions(
                    users=[member],
                    roles=False,
                    everyone=False,
                ),
            )
        except discord.HTTPException:
            log.warning("service: could not post vouch request for #%s", current.id)
            await remove_pending_role(member)
            return VouchResult(
                problem="I could not post the vouch notice. Check my permissions."
            )

        saved = book_.request_vouch(
            current.id,
            requester.id,
            message_id=message.id,
        )
        if saved is None:
            await remove_pending_role(member)
            return VouchResult(problem="The ticket changed before the vouch was saved.")
        return VouchResult(saved)


async def complete_vouch(
    bot: Any,
    guild: discord.Guild,
    ticket: tickets.Ticket,
    voucher: discord.Member,
) -> tuple[tickets.Ticket | None, str | None]:
    """Remove the holding role, close the ticket, and send the rating prompt."""
    book_ = tickets.book(bot)
    role_note = ""
    async with book_.lock:
        current = book_.by_id(ticket.id)
        if current is None or current.guild_id != guild.id:
            return None, "This ticket no longer exists."
        if not current.awaiting_vouch:
            return None, "This ticket is not waiting for a vouch."
        if current.user_id != voucher.id:
            return None, "Only the customer on this ticket can vouch for it."

        marked = book_.mark_vouched(current.id, voucher.id)
        if marked is None:
            return None, "The ticket changed before the vouch was saved."

        # The role covers every service waiting for this customer. Only remove
        # it when this was their last pending vouch.
        if not book_.pending_vouch_for(guild.id, voucher.id):
            member = await _fetch_member(guild, current.user_id)
            if member is not None:
                role_problem = await remove_pending_role(member)
                if role_problem:
                    role_note = role_problem
                    log.warning(
                        "service: vouch role remove failed for %s: %s",
                        member.id,
                        role_problem,
                    )

    note = "Vouch received."
    if role_note:
        note = f"{note} Role note: {role_note}"
    result = await tickets.finish_close(
        bot,
        guild,
        marked,
        closer_id=marked.vouch_requested_by or marked.user_id,
        note=note,
        rating_staff_id=marked.service_staff_id,
    )
    if result.problem:
        channel = guild.get_channel(marked.channel_id)
        if channel is not None:
            try:
                await channel.send(
                    view=ui.error(
                        f"The vouch is recorded, but the channel could not be closed:\n"
                        f"{result.problem}\nAn administrator can run `?ticket forceclose`.",
                        title="Ticket still open",
                    )
                )
            except discord.HTTPException:
                log.warning("service: could not report close failure for #%s", marked.id)
        return None, result.problem

    if result.already_closed:
        # Another closer (usually forceclose) already sent the rating prompt.
        return result.ticket or marked, None

    closed = result.ticket or marked
    await send_rating_prompt(bot, guild, closed)

    try:
        await log_action(
            bot,
            action="Service ticket closed",
            guild=guild,
            target=guild.get_member(closed.user_id),
            moderator=guild.get_member(closed.vouch_requested_by),
            reason=f"Service ticket #{closed.id} vouched and closed",
            fields=[
                ("Ticket", f"#{closed.id}"),
                ("Service", closed.service_name or "Not recorded"),
                (
                    "Service staff",
                    (
                        f"<@{closed.rating_staff_id}>"
                        if closed.rating_staff_id
                        else "Not linked"
                    ),
                ),
            ],
            note=note,
        )
    except Exception:  # noqa: BLE001 - closing must not fail over logging
        log.exception("service: close log failed for #%s", closed.id)

    log.info(
        "service: %s vouched for ticket #%s; channel closed",
        voucher.id,
        closed.id,
    )
    return closed, None


async def force_close(
    bot: Any,
    guild: discord.Guild,
    ticket: tickets.Ticket,
    actor: discord.abc.User,
) -> tuple[tickets.Ticket | None, str | None, str]:
    """Close any ticket without waiting for a vouch. Administrator-gated by caller."""
    book_ = tickets.book(bot)
    current = book_.by_id(ticket.id)
    if current is None or current.guild_id != guild.id:
        return None, "This ticket no longer exists.", ""
    if current.status != tickets.OPEN:
        return current, None, "already closed"

    role_note = ""
    if current.kind == tickets.SERVICE.key:
        other_pending = [
            item
            for item in book_.pending_vouch_for(guild.id, current.user_id)
            if item.id != current.id
        ]
        if not other_pending:
            member = await _fetch_member(guild, current.user_id)
            if member is not None:
                role_problem = await remove_pending_role(member)
                if role_problem:
                    role_note = role_problem
                    log.warning(
                        "service: forceclose role remove failed for %s: %s",
                        member.id,
                        role_problem,
                    )

    staff_id = current.service_staff_id
    if current.kind == tickets.SERVICE.key and staff_id <= 0:
        staff_id = actor.id
    result = await tickets.finish_close(
        bot,
        guild,
        current,
        closer_id=actor.id,
        note="Force-closed by an administrator." + (
            f" Role note: {role_note}" if role_note else ""
        ),
        rating_staff_id=staff_id,
    )
    if result.problem:
        return None, result.problem, ""

    closed = result.ticket or current
    if closed.kind == tickets.SERVICE.key:
        await send_rating_prompt(bot, guild, closed)
        try:
            await log_action(
                bot,
                action="Service ticket force-closed",
                guild=guild,
                target=guild.get_member(closed.user_id),
                moderator=actor,
                reason=f"Service ticket #{closed.id} force-closed",
                fields=[
                    ("Ticket", f"#{closed.id}"),
                    ("Service", closed.service_name or "Not recorded"),
                ],
                note=role_note or None,
            )
        except Exception:  # noqa: BLE001 - close must not fail over logging
            log.exception("service: forceclose log failed for #%s", closed.id)

    log.info(
        "service: %s force-closed ticket #%s",
        actor.id,
        closed.id,
    )
    return closed, None, result.note


async def send_rating_prompt(
    bot: Any,
    guild: discord.Guild,
    ticket: tickets.Ticket,
) -> bool:
    if not settings.ENABLED or ticket.kind != tickets.SERVICE.key:
        return False
    if ticket.rating > 0:
        return False

    user: discord.abc.User | None = guild.get_member(ticket.user_id)
    if user is None:
        user = bot.get_user(ticket.user_id)
    if user is None:
        try:
            user = await bot.fetch_user(ticket.user_id)
        except discord.HTTPException:
            user = None
    if user is None:
        log.warning("service: cannot DM rating prompt to %s", ticket.user_id)
        return False

    try:
        await user.send(view=rating_prompt_card(ticket, guild))
    except discord.Forbidden:
        log.info("service: DMs closed for %s; rating prompt not sent", ticket.user_id)
        return False
    except discord.HTTPException:
        log.warning("service: rating prompt failed for %s", ticket.user_id, exc_info=True)
        return False
    return True


# --- weekly report ---------------------------------------------------------


def report_boundary(now: datetime | None = None) -> float:
    moment = now or discord.utils.utcnow()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)

    weekday = int(settings.REPORT_WEEKDAY) % 7
    hour = int(settings.REPORT_HOUR_UTC) % 24
    days = (moment.weekday() - weekday) % 7
    day = (moment - timedelta(days=days)).date()
    boundary = datetime.combine(day, dt_time(hour)).replace(tzinfo=timezone.utc)
    if boundary > moment:
        boundary -= timedelta(days=7)
    return boundary.timestamp()


def next_report_at(now: datetime | None = None) -> float:
    return report_boundary(now) + 7 * 24 * 3600


class ReportBook:
    """Last published weekly boundary per guild."""

    def __init__(self, store: Any) -> None:
        self.store = store

    def _raw(self) -> dict[str, Any]:
        data = self.store.read(REPORT_NAMESPACE, {})
        guilds = data.get("guilds")
        return {"guilds": guilds if isinstance(guilds, dict) else {}}

    def _write(self, data: dict[str, Any]) -> None:
        self.store.write(REPORT_NAMESPACE, data)

    def _node(self, data: dict[str, Any], guild_id: int) -> dict[str, Any]:
        node = data["guilds"].get(str(guild_id))
        if not isinstance(node, dict):
            node = {}
            data["guilds"][str(guild_id)] = node
        return node

    def begin_report(
        self,
        guild_id: int,
        boundary: float,
    ) -> tuple[float, float] | None:
        """Return the window that has not been published yet."""
        data = self._raw()
        node = self._node(data, guild_id)
        last = float(node.get("last_report_at", 0.0) or 0.0)
        if last <= 0:
            node["last_report_at"] = float(boundary)
            self._write(data)
            return None
        if last == boundary:
            return None
        if last > boundary:
            node["last_report_at"] = float(boundary)
            self._write(data)
            return None
        return last, boundary

    def complete_report(self, guild_id: int, boundary: float) -> None:
        data = self._raw()
        self._node(data, guild_id)["last_report_at"] = float(boundary)
        self._write(data)


def book(bot: Any) -> ReportBook:
    existing = getattr(bot, "_service_report_book", None)
    if existing is None:
        existing = ReportBook(bot.store)
        bot._service_report_book = existing
    return existing


@dataclass(slots=True)
class ReportEntry:
    staff_id: int
    ratings: int
    total: int

    @property
    def average(self) -> float:
        return self.total / self.ratings if self.ratings else 0.0


def report_entries(
    tickets_book: tickets.TicketBook,
    guild_id: int,
    start: float,
    end: float,
) -> tuple[list[ReportEntry], int, int]:
    grouped: dict[int, list[int]] = {}
    unassigned = 0
    for ticket in tickets_book.rated_between(guild_id, start, end):
        staff_id = ticket.rating_staff_id or ticket.service_staff_id
        score = max(0, min(10, ticket.rating))
        if staff_id <= 0:
            unassigned += 1
            continue
        grouped.setdefault(staff_id, []).append(score)

    entries = [
        ReportEntry(staff_id=staff_id, ratings=len(scores), total=sum(scores))
        for staff_id, scores in grouped.items()
    ]
    entries.sort(
        key=lambda entry: (
            -entry.average,
            -entry.ratings,
            -entry.total,
            entry.staff_id,
        )
    )
    closed = len(tickets_book.closed_service_between(guild_id, start, end))
    return entries[:3], unassigned, closed


def report_card(
    guild: discord.Guild,
    entries: list[ReportEntry],
    unassigned: int,
    closed: int,
    start: float,
    end: float,
) -> discord.ui.LayoutView:
    lines = [
        f"Weekly service ratings for **{guild.name}**.",
        ui.row("calendar", "Week", f"<t:{int(start)}:f> → <t:{int(end)}:f>"),
        ui.row("cart", "Services closed", str(closed)),
    ]
    if entries:
        medals = ("gold", "silver", "bronze")
        labels = ("1st", "2nd", "3rd")
        for index, entry in enumerate(entries):
            lines.append("")
            staff = guild.get_member(entry.staff_id)
            who = staff.mention if staff is not None else f"<@{entry.staff_id}>"
            lines.append(
                ui.row(
                    medals[index],
                    labels[index],
                    f"{who} — **{entry.average:.1f}/10**",
                )
            )
            lines.append(
                ui.bullet(
                    f"{E.star} {entry.ratings} rating"
                    f"{'s' if entry.ratings != 1 else ''} · "
                    f"{entry.total} total points"
                )
            )
    else:
        lines.append("")
        lines.append(ui.line("info", "No service ratings were submitted this week."))

    if unassigned:
        lines.append("")
        lines.append(
            ui.line(
                "warn",
                f"{unassigned} rating{'s' if unassigned != 1 else ''} "
                "could not be linked to one staff member.",
            )
        )

    return ui.card(
        title=f"{E.trophy} Service staff report",
        body="\n".join(lines),
        footer="Based on customer ratings after service tickets close. Posted weekly.",
        accent=theme.SUCCESS if entries else theme.MUTED,
        thumbnail=(
            guild.get_member(entries[0].staff_id).display_avatar.url
            if entries and guild.get_member(entries[0].staff_id) is not None
            else None
        ),
    )


async def publish_report(
    bot: Any,
    guild: discord.Guild,
    boundary: float,
) -> bool:
    if not settings.ENABLED:
        return False

    channel, problem = report_channel_for(bot, guild)
    if problem or channel is None:
        return False

    report_book = book(bot)
    window = report_book.begin_report(guild.id, boundary)
    if window is None:
        return False
    start, end = window

    tickets_book = tickets.book(bot)
    entries, unassigned, closed = report_entries(
        tickets_book,
        guild.id,
        start,
        end,
    )
    card = report_card(guild, entries, unassigned, closed, start, end)

    try:
        await channel.send(
            view=card,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.warning("service: could not post weekly report in %s", guild.name)
        return False

    report_book.complete_report(guild.id, boundary)
    log.info(
        "service: posted weekly report in %s with %d ranked staff",
        guild.name,
        len(entries),
    )
    return True



