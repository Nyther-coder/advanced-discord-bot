"""Persistent ticket panel, private channels, and close flow.

The public panel, every ticket panel, and every close button use stable
``custom_id`` routes plus store-backed state, so a restart loses no control.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Sequence

import discord

from bot.config import theme, tickets as settings
from bot.lib import emoji, transcripts, ui

E = emoji.E
log = logging.getLogger("bot.tickets")

NAMESPACE = "tickets:data"

PANEL_OPEN_PREFIX = "ticket:open:"
SERVICE_MODAL_ID = "ticket:service:modal"

SETUP_PANEL_ID = "ticket:setup:panel"
SETUP_CATEGORY_ID = "ticket:setup:category"
SETUP_STAFF_ID = "ticket:setup:staff"
SETUP_POST_ID = "ticket:setup:post"
SETUP_REFRESH_ID = "ticket:setup:refresh"
SETUP_CLOSE_ID = "ticket:setup:close"

CLOSE_PREFIX = "ticket:close:"
CLOSE_CONFIRM_PREFIX = "ticket:close-confirm:"
CLOSE_CANCEL_PREFIX = "ticket:close-cancel:"

OPEN = "open"
CLOSED = "closed"
_STATUSES = {OPEN, CLOSED}

_NAME_RE = re.compile(r"[^a-z0-9-]+")


def _int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _text(value: object, default: str = "") -> str:
    return value if isinstance(value, str) else default


@dataclass(frozen=True, slots=True)
class TicketType:
    key: str
    label: str
    slug: str
    icon: str
    prompt: str
    accent: int


SCAM = TicketType(
    key="scam",
    label="Report a scammer",
    slug="scam-report",
    icon="shield",
    prompt="Send the scammer's user ID, what happened, and any proof.",
    accent=theme.WARNING,
)
SUPPORT = TicketType(
    key="support",
    label="Server support",
    slug="support",
    icon="wrench",
    prompt="Describe what you need help with. Include channel or role names.",
    accent=theme.ACCENT,
)
SERVICE = TicketType(
    key="service",
    label="Buy a Service Ticket",
    slug="service",
    icon="cart",
    prompt="Confirm the scope and payment here before staff start. Keep proof in this channel.",
    accent=theme.SUCCESS,
)
GIVEAWAY = TicketType(
    key="giveaway",
    label="Claim Giveaway Prize",
    slug="giveaway-claim",
    icon="gift",
    prompt="Send the giveaway link or prize name so staff can verify the win.",
    accent=theme.SUCCESS,
)

TICKET_TYPES = {
    ticket_type.key: ticket_type
    for ticket_type in (SCAM, SUPPORT, SERVICE, GIVEAWAY)
}
TYPE_ORDER = (SCAM, SUPPORT, SERVICE, GIVEAWAY)


def type_for(key: str) -> TicketType | None:
    return TICKET_TYPES.get(key)


def type_label(key: str) -> str:
    ticket_type = type_for(key)
    return ticket_type.label if ticket_type is not None else "Ticket"


def _role_ids(value: object) -> tuple[int, ...]:
    raw = value if isinstance(value, (list, tuple)) else ()
    found = (max(0, _int(item)) for item in raw)
    unique = dict.fromkeys(role_id for role_id in found if role_id > 0)
    return tuple(unique)[: settings.MAX_STAFF_ROLES]


@dataclass(slots=True)
class GuildConfig:
    panel_channel_id: int = 0
    panel_message_id: int = 0
    panel_message_channel_id: int = 0
    category_id: int = 0
    staff_role_ids: tuple[int, ...] = ()
    panel_posted_at: float = 0.0

    @classmethod
    def from_dict(cls, raw: object) -> GuildConfig:
        if not isinstance(raw, dict):
            return cls()
        return cls(
            panel_channel_id=max(0, _int(raw.get("panel_channel_id"))),
            panel_message_id=max(0, _int(raw.get("panel_message_id"))),
            panel_message_channel_id=max(0, _int(raw.get("panel_message_channel_id"))),
            category_id=max(0, _int(raw.get("category_id"))),
            staff_role_ids=_role_ids(raw.get("staff_role_ids")),
            panel_posted_at=max(0.0, _float(raw.get("panel_posted_at"))),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "panel_channel_id": self.panel_channel_id,
            "panel_message_id": self.panel_message_id,
            "panel_message_channel_id": self.panel_message_channel_id,
            "category_id": self.category_id,
            "staff_role_ids": list(self.staff_role_ids),
            "panel_posted_at": self.panel_posted_at,
        }


@dataclass(slots=True)
class Ticket:
    id: int
    guild_id: int
    user_id: int
    kind: str
    status: str = OPEN
    created_at: float = field(default_factory=time.time)
    channel_id: int = 0
    message_id: int = 0
    closer_id: int = 0
    closed_at: float = 0.0
    note: str = ""

    # Service ticket details collected by the purchase modal.
    service_name: str = ""
    service_payment: str = ""
    service_details: str = ""

    # Vouch gate. The channel remains open while ``vouch_requested_at`` is
    # set and ``vouched_at`` is empty.
    vouch_requested_at: float = 0.0
    vouch_requested_by: int = 0
    vouch_message_id: int = 0
    vouched_at: float = 0.0
    vouched_by: int = 0

    # Rating and the staff member the customer is rating.
    service_staff_id: int = 0
    rating_staff_id: int = 0
    rating: int = 0
    rating_note: str = ""
    rated_at: float = 0.0

    @property
    def awaiting_vouch(self) -> bool:
        return (
            self.kind == SERVICE.key
            and self.status == OPEN
            and self.vouch_requested_at > 0
            and self.vouched_at <= 0
        )

    @classmethod
    def from_dict(cls, raw: object) -> Ticket | None:
        if not isinstance(raw, dict):
            return None
        ticket_id = _int(raw.get("id"))
        guild_id = _int(raw.get("guild_id"))
        user_id = _int(raw.get("user_id"))
        kind = _text(raw.get("kind"))
        if ticket_id <= 0 or guild_id <= 0 or user_id <= 0:
            return None
        if kind not in TICKET_TYPES:
            return None
        status = _text(raw.get("status"), OPEN)
        if status not in _STATUSES:
            status = CLOSED
        return cls(
            id=ticket_id,
            guild_id=guild_id,
            user_id=user_id,
            kind=kind,
            status=status,
            created_at=max(0.0, _float(raw.get("created_at"))),
            channel_id=max(0, _int(raw.get("channel_id"))),
            message_id=max(0, _int(raw.get("message_id"))),
            closer_id=max(0, _int(raw.get("closer_id"))),
            closed_at=max(0.0, _float(raw.get("closed_at"))),
            note=_text(raw.get("note")),
            service_name=_text(raw.get("service_name")),
            service_payment=_text(raw.get("service_payment")),
            service_details=_text(raw.get("service_details")),
            vouch_requested_at=max(0.0, _float(raw.get("vouch_requested_at"))),
            vouch_requested_by=max(0, _int(raw.get("vouch_requested_by"))),
            vouch_message_id=max(0, _int(raw.get("vouch_message_id"))),
            vouched_at=max(0.0, _float(raw.get("vouched_at"))),
            vouched_by=max(0, _int(raw.get("vouched_by"))),
            service_staff_id=max(0, _int(raw.get("service_staff_id"))),
            rating_staff_id=max(0, _int(raw.get("rating_staff_id"))),
            rating=max(0, _int(raw.get("rating"))),
            rating_note=_text(raw.get("rating_note")),
            rated_at=max(0.0, _float(raw.get("rated_at"))),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "guild_id": self.guild_id,
            "user_id": self.user_id,
            "kind": self.kind,
            "status": self.status,
            "created_at": self.created_at,
            "channel_id": self.channel_id,
            "message_id": self.message_id,
            "closer_id": self.closer_id,
            "closed_at": self.closed_at,
            "note": self.note,
            "service_name": self.service_name,
            "service_payment": self.service_payment,
            "service_details": self.service_details,
            "vouch_requested_at": self.vouch_requested_at,
            "vouch_requested_by": self.vouch_requested_by,
            "vouch_message_id": self.vouch_message_id,
            "vouched_at": self.vouched_at,
            "vouched_by": self.vouched_by,
            "service_staff_id": self.service_staff_id,
            "rating_staff_id": self.rating_staff_id,
            "rating": self.rating,
            "rating_note": self.rating_note,
            "rated_at": self.rated_at,
        }


class TicketBook:
    """JSON-backed panel configuration and ticket records."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self.lock = asyncio.Lock()
        self._io_lock = threading.RLock()

    def _raw(self) -> dict[str, Any]:
        data = self.store.read(NAMESPACE, {})
        guilds = data.get("guilds")
        tickets = data.get("tickets")
        return {
            "guilds": guilds if isinstance(guilds, dict) else {},
            "tickets": tickets if isinstance(tickets, dict) else {},
            "next_id": max(1, _int(data.get("next_id"), 1)),
        }

    def _write(self, data: dict[str, Any]) -> None:
        self.store.write(NAMESPACE, data)

    def config(self, guild_id: int) -> GuildConfig:
        with self._io_lock:
            raw = self._raw()
            return GuildConfig.from_dict(raw["guilds"].get(str(guild_id)))

    def _save_config(self, guild_id: int, config: GuildConfig) -> GuildConfig:
        with self._io_lock:
            raw = self._raw()
            raw["guilds"][str(guild_id)] = config.to_dict()
            self._write(raw)
        return config

    def set_panel_channel(self, guild_id: int, channel_id: int) -> GuildConfig:
        config = self.config(guild_id)
        config.panel_channel_id = max(0, channel_id)
        return self._save_config(guild_id, config)

    def set_category(self, guild_id: int, category_id: int) -> GuildConfig:
        config = self.config(guild_id)
        config.category_id = max(0, category_id)
        return self._save_config(guild_id, config)

    def set_staff_roles(
        self,
        guild_id: int,
        role_ids: Sequence[int],
    ) -> GuildConfig:
        config = self.config(guild_id)
        config.staff_role_ids = _role_ids(list(role_ids))
        return self._save_config(guild_id, config)

    def set_panel_message(
        self,
        guild_id: int,
        channel_id: int,
        message_id: int,
    ) -> GuildConfig:
        config = self.config(guild_id)
        config.panel_channel_id = max(0, channel_id)
        config.panel_message_id = max(0, message_id)
        config.panel_message_channel_id = max(0, channel_id)
        config.panel_posted_at = time.time()
        return self._save_config(guild_id, config)

    def clear_panel_message(self, guild_id: int) -> GuildConfig:
        config = self.config(guild_id)
        config.panel_message_id = 0
        config.panel_message_channel_id = 0
        config.panel_posted_at = 0.0
        return self._save_config(guild_id, config)

    def create(
        self,
        guild_id: int,
        user_id: int,
        kind: str,
        *,
        service_name: str = "",
        service_payment: str = "",
        service_details: str = "",
    ) -> Ticket:
        if kind not in TICKET_TYPES:
            raise ValueError(f"unknown ticket kind {kind!r}")
        with self._io_lock:
            raw = self._raw()
            next_id = max(1, _int(raw["next_id"], 1))
            while str(next_id) in raw["tickets"]:
                next_id += 1
            ticket = Ticket(
                id=next_id,
                guild_id=guild_id,
                user_id=user_id,
                kind=kind,
                service_name=service_name.strip(),
                service_payment=service_payment.strip(),
                service_details=service_details.strip(),
            )
            raw["tickets"][str(next_id)] = ticket.to_dict()
            raw["next_id"] = next_id + 1
            self._write(raw)
        return ticket

    def by_id(self, ticket_id: int) -> Ticket | None:
        with self._io_lock:
            raw = self._raw()["tickets"].get(str(ticket_id))
        return Ticket.from_dict(raw)

    def open_for(self, guild_id: int, user_id: int) -> list[Ticket]:
        with self._io_lock:
            records = self._raw()["tickets"]
        found = [
            ticket
            for raw in records.values()
            if (ticket := Ticket.from_dict(raw)) is not None
            and ticket.guild_id == guild_id
            and ticket.user_id == user_id
            and ticket.status == OPEN
        ]
        return sorted(found, key=lambda ticket: (ticket.created_at, ticket.id))

    def for_user(
        self,
        guild_id: int,
        user_id: int,
        *,
        limit: int = 5,
    ) -> list[Ticket]:
        """Every ticket this user opened in the guild, newest first."""
        with self._io_lock:
            records = self._raw()["tickets"]
        found = [
            ticket
            for raw in records.values()
            if (ticket := Ticket.from_dict(raw)) is not None
            and ticket.guild_id == guild_id
            and ticket.user_id == user_id
        ]
        found.sort(key=lambda ticket: (ticket.created_at, ticket.id), reverse=True)
        return found[: max(0, limit)]

    def open_at_channel(self, guild_id: int, channel_id: int) -> Ticket | None:
        if channel_id <= 0:
            return None
        with self._io_lock:
            records = self._raw()["tickets"]
        for raw in records.values():
            ticket = Ticket.from_dict(raw)
            if (
                ticket is not None
                and ticket.guild_id == guild_id
                and ticket.channel_id == channel_id
                and ticket.status == OPEN
            ):
                return ticket
        return None

    def open_count(self, guild_id: int) -> int:
        with self._io_lock:
            records = self._raw()["tickets"]
        return sum(
            1
            for raw in records.values()
            if (ticket := Ticket.from_dict(raw)) is not None
            and ticket.guild_id == guild_id
            and ticket.status == OPEN
        )

    def attach_message(
        self,
        ticket_id: int,
        channel_id: int,
        message_id: int,
    ) -> Ticket | None:
        with self._io_lock:
            raw = self._raw()
            ticket = Ticket.from_dict(raw["tickets"].get(str(ticket_id)))
            if ticket is None:
                return None
            ticket.channel_id = max(0, channel_id)
            ticket.message_id = max(0, message_id)
            raw["tickets"][str(ticket_id)] = ticket.to_dict()
            self._write(raw)
        return ticket

    def set_service_staff(self, ticket_id: int, staff_id: int) -> Ticket | None:
        with self._io_lock:
            raw = self._raw()
            ticket = Ticket.from_dict(raw["tickets"].get(str(ticket_id)))
            if ticket is None:
                return None
            ticket.service_staff_id = max(0, staff_id)
            raw["tickets"][str(ticket_id)] = ticket.to_dict()
            self._write(raw)
        return ticket

    def set_rating_staff(self, ticket_id: int, staff_id: int) -> Ticket | None:
        with self._io_lock:
            raw = self._raw()
            ticket = Ticket.from_dict(raw["tickets"].get(str(ticket_id)))
            if ticket is None:
                return None
            ticket.rating_staff_id = max(0, staff_id)
            raw["tickets"][str(ticket_id)] = ticket.to_dict()
            self._write(raw)
        return ticket

    def request_vouch(
        self,
        ticket_id: int,
        requester_id: int,
        *,
        message_id: int = 0,
    ) -> Ticket | None:
        with self._io_lock:
            raw = self._raw()
            ticket = Ticket.from_dict(raw["tickets"].get(str(ticket_id)))
            if ticket is None or ticket.status != OPEN or ticket.kind != SERVICE.key:
                return None
            if ticket.vouched_at > 0:
                return None
            ticket.vouch_requested_at = time.time()
            ticket.vouch_requested_by = max(0, requester_id)
            ticket.vouch_message_id = max(0, message_id)
            raw["tickets"][str(ticket_id)] = ticket.to_dict()
            self._write(raw)
        return ticket

    def mark_vouched(self, ticket_id: int, user_id: int) -> Ticket | None:
        with self._io_lock:
            raw = self._raw()
            ticket = Ticket.from_dict(raw["tickets"].get(str(ticket_id)))
            if ticket is None or ticket.status != OPEN or ticket.kind != SERVICE.key:
                return None
            if ticket.vouch_requested_at <= 0:
                return None
            ticket.vouched_at = time.time()
            ticket.vouched_by = max(0, user_id)
            raw["tickets"][str(ticket_id)] = ticket.to_dict()
            self._write(raw)
        return ticket

    def set_rating(
        self,
        ticket_id: int,
        score: int,
        note: str,
        *,
        staff_id: int = 0,
    ) -> Ticket | None:
        with self._io_lock:
            raw = self._raw()
            ticket = Ticket.from_dict(raw["tickets"].get(str(ticket_id)))
            if (
                ticket is None
                or ticket.kind != SERVICE.key
                or ticket.status != CLOSED
                or ticket.rating > 0
            ):
                return None
            ticket.rating = max(0, score)
            ticket.rating_note = note.strip()
            ticket.rated_at = time.time()
            ticket.rating_staff_id = max(0, staff_id or ticket.rating_staff_id)
            raw["tickets"][str(ticket_id)] = ticket.to_dict()
            self._write(raw)
        return ticket

    def pending_vouch_for(self, guild_id: int, user_id: int) -> list[Ticket]:
        with self._io_lock:
            records = self._raw()["tickets"]
        found = [
            ticket
            for raw in records.values()
            if (ticket := Ticket.from_dict(raw)) is not None
            and ticket.guild_id == guild_id
            and ticket.user_id == user_id
            and ticket.awaiting_vouch
        ]
        return sorted(
            found,
            key=lambda ticket: (ticket.vouch_requested_at, ticket.id),
        )

    def rated_between(
        self,
        guild_id: int,
        start: float,
        end: float,
    ) -> list[Ticket]:
        with self._io_lock:
            records = self._raw()["tickets"]
        found = [
            ticket
            for raw in records.values()
            if (ticket := Ticket.from_dict(raw)) is not None
            and ticket.guild_id == guild_id
            and ticket.kind == SERVICE.key
            and ticket.status == CLOSED
            and ticket.rating > 0
            and start < ticket.rated_at <= end
        ]
        return found

    def closed_service_between(
        self,
        guild_id: int,
        start: float,
        end: float,
    ) -> list[Ticket]:
        with self._io_lock:
            records = self._raw()["tickets"]
        return [
            ticket
            for raw in records.values()
            if (ticket := Ticket.from_dict(raw)) is not None
            and ticket.guild_id == guild_id
            and ticket.kind == SERVICE.key
            and ticket.status == CLOSED
            and start < ticket.closed_at <= end
        ]

    def close(
        self,
        ticket_id: int,
        *,
        closer_id: int,
        note: str = "",
    ) -> Ticket | None:
        with self._io_lock:
            raw = self._raw()
            ticket = Ticket.from_dict(raw["tickets"].get(str(ticket_id)))
            if ticket is None or ticket.status != OPEN:
                return None
            ticket.status = CLOSED
            ticket.closer_id = max(0, closer_id)
            ticket.closed_at = time.time()
            ticket.note = note.strip()
            raw["tickets"][str(ticket_id)] = ticket.to_dict()
            self._write(raw)
        return ticket

    def delete(self, ticket_id: int) -> bool:
        with self._io_lock:
            raw = self._raw()
            if str(ticket_id) not in raw["tickets"]:
                return False
            del raw["tickets"][str(ticket_id)]
            self._write(raw)
        return True


def book(bot: Any) -> TicketBook:
    existing = getattr(bot, "_ticket_book", None)
    if existing is None:
        existing = TicketBook(bot.store)
        bot._ticket_book = existing
    return existing


@dataclass(slots=True)
class FinishResult:
    ticket: Ticket | None
    problem: str | None = None
    note: str = ""
    already_closed: bool = False


async def finish_close(
    bot: Any,
    guild: discord.Guild,
    ticket: Ticket,
    *,
    closer_id: int,
    note: str = "",
    rating_staff_id: int = 0,
) -> FinishResult:
    """Transcript, delete one ticket channel, and mark its record closed.

    The HTML transcript is written and posted first. The record only closes
    after the channel is gone (or already missing), so a permission failure
    leaves the ticket open and retryable.
    """
    book_ = book(bot)
    async with book_.lock:
        current = book_.by_id(ticket.id)
        if current is None or current.guild_id != guild.id:
            return FinishResult(None, "This ticket no longer exists.")
        if current.status != OPEN:
            return FinishResult(current, already_closed=True)
        if current.channel_id != ticket.channel_id:
            return FinishResult(None, "This close button belongs to another ticket.")

        if rating_staff_id > 0 and current.kind == SERVICE.key:
            current = book_.set_rating_staff(current.id, rating_staff_id) or current

        channel = guild.get_channel(current.channel_id) if current.channel_id else None
        if channel is None:
            closed = book_.close(
                current.id,
                closer_id=closer_id,
                note=note or "Channel already removed.",
            )
            return FinishResult(
                closed,
                None,
                note or "Channel already removed.",
            )

        try:
            await transcripts.archive(
                bot,
                guild,
                channel,
                current,
                closer_id=closer_id,
                note=note or "Ticket closed.",
            )
        except Exception:  # noqa: BLE001 - a transcript must never block a close
            log.exception("tickets: transcript failed for #%s", current.id)

        try:
            await channel.delete(
                reason=f"Ticket #{current.id} closed by {closer_id}"
            )
        except discord.NotFound:
            closed = book_.close(
                current.id,
                closer_id=closer_id,
                note="Channel already removed.",
            )
            return FinishResult(
                closed,
                None,
                "Channel already removed.",
            )
        except discord.Forbidden:
            return FinishResult(
                None,
                "I need **Manage Channels** to delete this ticket channel.",
            )
        except discord.HTTPException:
            log.warning("tickets: channel delete failed for #%s", current.id, exc_info=True)
            return FinishResult(
                None,
                "Discord refused to delete this ticket channel. Try again.",
            )

        closed = book_.close(
            current.id,
            closer_id=closer_id,
            note=note or "Channel deleted.",
        )
        return FinishResult(closed, None, note or "Channel deleted.")


@dataclass(slots=True)
class OpenResult:
    ticket: Ticket | None
    channel: discord.TextChannel | None
    open_tickets: list[Ticket]
    problem: str | None = None
    limited: bool = False


def _button(
    label: str,
    icon: str,
    custom_id: str,
    *,
    style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    disabled: bool = False,
) -> discord.ui.Button:
    return discord.ui.Button(
        style=style,
        label=label,
        emoji=ui.partial(icon),
        custom_id=custom_id,
        disabled=disabled,
    )


def channel_problem(guild: discord.Guild, channel: Any) -> str | None:
    if channel is None or not hasattr(channel, "permissions_for"):
        return "Pick a text channel."
    me = getattr(guild, "me", None)
    if me is None:
        return "I cannot read my permissions right now."
    permissions = channel.permissions_for(me)
    missing: list[str] = []
    if not getattr(permissions, "view_channel", False):
        missing.append("**View Channel**")
    if not getattr(permissions, "send_messages", False):
        missing.append("**Send Messages**")
    if not getattr(permissions, "read_message_history", False):
        missing.append("**Read Message History**")
    if missing:
        return f"I need {' and '.join(missing)} in {channel.mention}."
    return None


def _has_mod_permissions(role: discord.Role) -> bool:
    permissions = getattr(role, "permissions", None)
    if permissions is None:
        return False
    return any(
        getattr(permissions, name, False) for name in settings.STAFF_PERMISSIONS
    )


def configured_staff_roles(
    guild: discord.Guild,
    config: GuildConfig,
) -> list[discord.Role]:
    roles: list[discord.Role] = []
    default_id = getattr(getattr(guild, "default_role", None), "id", 0)
    for role_id in config.staff_role_ids:
        role = guild.get_role(role_id)
        if role is not None and role.id != default_id:
            roles.append(role)
    return roles[: settings.MAX_STAFF_ROLES]


def auto_staff_roles(guild: discord.Guild) -> list[discord.Role]:
    default_id = getattr(getattr(guild, "default_role", None), "id", 0)
    raw_roles = getattr(guild, "roles", ())
    roles_iter = raw_roles.values() if isinstance(raw_roles, dict) else raw_roles
    roles = [
        role
        for role in roles_iter
        if role.id != default_id
        and not getattr(role, "managed", False)
        and _has_mod_permissions(role)
    ]
    roles.sort(key=lambda role: getattr(role, "position", 0), reverse=True)
    return roles[:10]


def staff_roles(guild: discord.Guild, config: GuildConfig) -> list[discord.Role]:
    configured = configured_staff_roles(guild, config)
    return configured or auto_staff_roles(guild)


def staff_label(guild: discord.Guild, config: GuildConfig) -> str:
    configured = configured_staff_roles(guild, config)
    if configured:
        return " ".join(role.mention for role in configured)
    return "Roles with moderation permissions"


def can_close(
    member: discord.Member,
    guild: discord.Guild,
    config: GuildConfig,
) -> bool:
    if member.id == getattr(guild, "owner_id", 0):
        return True
    permissions = getattr(member, "guild_permissions", None)
    if permissions is not None:
        if getattr(permissions, "administrator", False):
            return True
        if any(
            getattr(permissions, name, False) for name in settings.STAFF_PERMISSIONS
        ):
            return True
    configured = configured_staff_roles(guild, config)
    held = {getattr(role, "id", 0) for role in getattr(member, "roles", ())}
    return any(role.id in held for role in configured)


def setup_status(
    guild: discord.Guild,
    config: GuildConfig,
) -> tuple[bool, list[str], list[str]]:
    """Return ``(ready, problems, warnings)`` for the setup card."""
    problems: list[str] = []
    warnings: list[str] = []

    panel = guild.get_channel(config.panel_channel_id) if config.panel_channel_id else None
    category = guild.get_channel(config.category_id) if config.category_id else None

    if panel is None:
        problems.append("Choose a panel channel.")
    else:
        problem = channel_problem(guild, panel)
        if problem:
            problems.append(problem)

    if category is not None and getattr(category, "type", None) != discord.ChannelType.category:
        warnings.append("The selected category is no longer a category; a new one will be made.")
    elif config.category_id and category is None:
        warnings.append("The selected category no longer exists; a new one will be made.")

    me = getattr(guild, "me", None)
    if me is None:
        problems.append("I cannot read my permissions right now.")
    else:
        permissions = getattr(me, "guild_permissions", None)
        if permissions is None:
            problems.append("I cannot read my permissions right now.")
        else:
            missing: list[str] = []
            if not getattr(permissions, "manage_channels", False):
                missing.append("**Manage Channels**")
            if not getattr(permissions, "manage_roles", False):
                missing.append("**Manage Roles**")
            if missing:
                problems.append(f"I need {' and '.join(missing)} to make private tickets.")

    configured = configured_staff_roles(guild, config)
    if config.staff_role_ids and not configured:
        warnings.append(
            "The selected staff roles no longer exist; moderator permissions will be used."
        )
    elif not config.staff_role_ids:
        if auto_staff_roles(guild):
            warnings.append(
                "No staff roles selected; roles with moderation permissions can see tickets."
            )
        else:
            warnings.append(
                "No staff roles selected and no roles have moderation permissions; "
                "only administrators will see tickets."
            )

    return not problems, problems, warnings


def _panel_state(guild: discord.Guild, config: GuildConfig) -> str:
    if not config.panel_channel_id:
        return "Setup incomplete"
    if not config.panel_message_id:
        return "Ready to post"
    live = guild.get_channel(config.panel_message_channel_id)
    if live is None:
        return "Ready to post"
    if live.id != config.panel_channel_id:
        return f"Panel is live in {live.mention}"
    return "Panel is live"


def setup_card(
    guild: discord.Guild,
    config: GuildConfig,
    *,
    open_count: int = 0,
) -> discord.ui.LayoutView:
    ready, problems, warnings = setup_status(guild, config)
    panel = guild.get_channel(config.panel_channel_id) if config.panel_channel_id else None
    category = guild.get_channel(config.category_id) if config.category_id else None
    valid_category = (
        category
        if getattr(category, "type", None) == discord.ChannelType.category
        else None
    )

    lines = [
        ui.row("info", "Status", _panel_state(guild, config)),
        ui.row("message", "Panel channel", panel.mention if panel else "Not set"),
        ui.row(
            "folder",
            "Ticket category",
            valid_category.mention
            if valid_category is not None
            else f"{settings.AUTO_CATEGORY_NAME} (created when posted)",
        ),
        ui.row("shield", "Staff roles", staff_label(guild, config)),
        ui.row("inbox", "Open tickets", str(max(0, open_count))),
    ]
    for problem in problems:
        lines.append("")
        lines.append(ui.line("warn", problem))
    for warning in warnings:
        lines.append("")
        lines.append(ui.line("info", warning))

    rows: list[discord.ui.ActionRow] = [
        discord.ui.ActionRow(
            discord.ui.ChannelSelect(
                custom_id=SETUP_PANEL_ID,
                placeholder="Choose the panel channel",
                min_values=1,
                max_values=1,
                channel_types=[discord.ChannelType.text, discord.ChannelType.news],
                default_values=[panel]
                if isinstance(panel, discord.TextChannel)
                else [],
            )
        )
    ]
    if getattr(guild, "categories", ()) or valid_category is not None:
        rows.append(
            discord.ui.ActionRow(
                discord.ui.ChannelSelect(
                    custom_id=SETUP_CATEGORY_ID,
                    placeholder="Ticket category (optional)",
                    min_values=0,
                    max_values=1,
                    channel_types=[discord.ChannelType.category],
                    default_values=[valid_category]
                    if isinstance(valid_category, discord.CategoryChannel)
                    else [],
                )
            )
        )
    rows.append(
        discord.ui.ActionRow(
            discord.ui.RoleSelect(
                custom_id=SETUP_STAFF_ID,
                placeholder="Staff roles (optional)",
                min_values=0,
                max_values=settings.MAX_STAFF_ROLES,
                default_values=[
                    role
                    for role in configured_staff_roles(guild, config)
                    if isinstance(role, discord.Role)
                ],
            )
        )
    )
    rows.append(
        discord.ui.ActionRow(
            _button(
                "Post panel",
                "check",
                SETUP_POST_ID,
                style=discord.ButtonStyle.success,
                disabled=not ready,
            ),
            _button("Refresh", "refresh", SETUP_REFRESH_ID),
            _button("Close", "cross", SETUP_CLOSE_ID),
        )
    )

    return ui.card(
        title=f"{E.gear} Ticket setup",
        body=(
            "Choose where the panel lives, where ticket channels are grouped, "
            "and which roles handle tickets."
        ),
        sections=(("Configuration", "\n".join(lines)),),
        footer="Manage Server required · Tickets stay available after restarts.",
        accent=theme.ACCENT,
        actions=rows,
    )


def panel_card(guild: discord.Guild | None = None) -> discord.ui.LayoutView:
    thumbnail = None
    if guild is not None and guild.icon is not None:
        thumbnail = guild.icon.url
    lines = [
        ui.row("shield", "Report a scammer", "Share what happened, their user ID, and proof."),
        ui.row("wrench", "Server support", "Get help with roles, access, or anything broken."),
        ui.row("cart", "Buy a Service Ticket", "Request a paid service and agree on payment."),
        ui.row("gift", "Claim Giveaway Prize", "Claim a prize you won and staff will verify it."),
    ]
    buttons = [
        _button(
            ticket_type.label,
            ticket_type.icon,
            f"{PANEL_OPEN_PREFIX}{ticket_type.key}",
        )
        for ticket_type in TYPE_ORDER
    ]
    return ui.card(
        title=f"{E.inbox} Tickets",
        body=(
            "Need a private hand from the staff team?\n"
            "Pick what this is about and we will open a channel for you."
        ),
        sections=(("What can I open?", "\n".join(lines)),),
        footer=(
            "Private channels · Up to 2 open tickets · "
            "Service tickets close after a vouch"
        ),
        accent=theme.ACCENT,
        thumbnail=thumbnail,
        actions=(discord.ui.ActionRow(*buttons),),
    )


def _member_text(ticket: Ticket, member: discord.Member | None) -> str:
    if member is not None:
        return f"{member.mention} `{member.id}`"
    return f"<@{ticket.user_id}> `{ticket.user_id}`"


def ticket_card(
    ticket: Ticket,
    guild: discord.Guild,
    member: discord.Member | None,
    ping: Sequence[discord.Role] = (),
) -> discord.ui.LayoutView:
    ticket_type = type_for(ticket.kind) or SUPPORT
    created = int(ticket.created_at)
    lines = [
        ui.row("user", "Opened by", _member_text(ticket, member)),
        ui.row("tag", "Type", ticket_type.label),
        ui.row("clock", "Opened", f"<t:{created}:f> · <t:{created}:R>"),
        ui.row("pin", "Status", "Awaiting vouch" if ticket.awaiting_vouch else "Open"),
    ]
    if ticket.kind == SERVICE.key:
        if ticket.service_name:
            lines.append(ui.row("cart", "Service", ticket.service_name))
        if ticket.service_payment:
            lines.append(ui.row("cash", "Payment", ticket.service_payment))
    if ping:
        lines.append(ui.row("bell", "Staff", " ".join(role.mention for role in ping)))

    sections: list[tuple[str, str]] = []
    if ticket.kind == SERVICE.key and ticket.service_details:
        sections.append(("Details", ticket.service_details))
    sections.append(("What to send", ticket_type.prompt))

    return ui.card(
        title=f"{E[ticket_type.icon]} {ticket_type.label} · Ticket #{ticket.id}",
        body="\n".join(lines),
        sections=sections,
        footer=(
            "Service closes after the customer vouches."
            if ticket.kind == SERVICE.key
            else "Only staff can close this ticket."
        ),
        accent=ticket_type.accent,
        thumbnail=member.display_avatar.url if member is not None else None,
        actions=(
            discord.ui.ActionRow(
                _button(
                    "Close ticket",
                    "trash",
                    f"{CLOSE_PREFIX}{ticket.id}",
                    style=discord.ButtonStyle.danger,
                )
            ),
        ),
    )


def close_confirm_card(
    ticket: Ticket,
    channel: discord.abc.GuildChannel,
    member: discord.Member | None,
) -> discord.ui.LayoutView:
    who = member.mention if member is not None else f"<@{ticket.user_id}>"
    return ui.card(
        title=f"{E.warn} Close ticket #{ticket.id}?",
        body=(
            f"This deletes {channel.mention} for {who}.\n"
            "The conversation will not be saved."
        ),
        footer="Closing cannot be undone.",
        accent=theme.ERROR,
        actions=(
            discord.ui.ActionRow(
                _button(
                    "Close ticket",
                    "trash",
                    f"{CLOSE_CONFIRM_PREFIX}{ticket.id}",
                    style=discord.ButtonStyle.danger,
                ),
                _button(
                    "Keep open",
                    "back",
                    f"{CLOSE_CANCEL_PREFIX}{ticket.id}",
                ),
            ),
        ),
    )


def ticket_opened_card(
    channel: discord.abc.GuildChannel,
    ticket_type: TicketType,
) -> discord.ui.LayoutView:
    footer = (
        "Close it when the service is done; a vouch is required."
        if ticket_type.key == SERVICE.key
        else "Only staff can close it."
    )
    return ui.success(
        f"**{ticket_type.label}** · {channel.mention}\nStaff will reply there.",
        title="Ticket opened",
        footer=footer,
    )


def ticket_closed_card(ticket_type: TicketType) -> discord.ui.LayoutView:
    return ui.card(
        title=f"{E.check} Ticket closed",
        body=(
            f"Your **{ticket_type.label}** ticket was closed by staff.\n"
            "You can open another one from the panel if you still need help."
        ),
        footer="Thanks for keeping it clear and respectful.",
        accent=theme.MUTED,
    )


def panel_posted_card(
    panel_channel: discord.abc.GuildChannel,
    message: discord.Message,
    category: discord.abc.GuildChannel | None,
) -> discord.ui.LayoutView:
    where = category.mention if category is not None else "a Tickets category"
    return ui.success(
        f"{panel_channel.mention} · [Open the panel]({message.jump_url})\n"
        f"Ticket channels go to {where}.",
        title="Ticket panel is live",
        footer="The panel stays available after restarts.",
    )


def _category_overwrites(
    guild: discord.Guild,
    config: GuildConfig,
) -> dict[Any, discord.PermissionOverwrite]:
    overwrites: dict[Any, discord.PermissionOverwrite] = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
    }
    me = getattr(guild, "me", None)
    if me is not None:
        overwrites[me] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            manage_channels=True,
            manage_messages=True,
        )
    for role in staff_roles(guild, config):
        overwrites[role] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
        )
    return overwrites


def _channel_overwrites(
    guild: discord.Guild,
    member: discord.Member,
    config: GuildConfig,
) -> dict[Any, discord.PermissionOverwrite]:
    overwrites: dict[Any, discord.PermissionOverwrite] = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
    }
    me = getattr(guild, "me", None)
    if me is not None:
        overwrites[me] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            manage_channels=True,
            manage_messages=True,
            embed_links=True,
            attach_files=True,
        )
    overwrites[member] = discord.PermissionOverwrite(
        view_channel=True,
        send_messages=True,
        read_message_history=True,
        embed_links=True,
        attach_files=True,
        add_reactions=True,
        mention_everyone=False,
    )
    for role in staff_roles(guild, config):
        overwrites[role] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            manage_messages=True,
            embed_links=True,
            attach_files=True,
            add_reactions=True,
            mention_everyone=False,
        )
    return overwrites


def _channel_name(member: discord.Member, ticket_type: TicketType) -> str:
    cleaned = _NAME_RE.sub("-", member.name.lower()).strip("-")
    cleaned = cleaned[:32].strip("-") or "user"
    return f"{ticket_type.slug}-{cleaned}"[:95]


def _ticket_mentions(guild: discord.Guild, config: GuildConfig) -> discord.AllowedMentions:
    roles = configured_staff_roles(guild, config)
    return discord.AllowedMentions(
        roles=bool(roles),
        users=False,
        everyone=False,
    )


async def ensure_category(
    guild: discord.Guild,
    book: TicketBook,
    config: GuildConfig,
) -> tuple[discord.CategoryChannel | None, str | None]:
    if config.category_id:
        current = guild.get_channel(config.category_id)
        if getattr(current, "type", None) == discord.ChannelType.category:
            return current, None

    existing = next(
        (
            channel
            for channel in getattr(guild, "categories", ())
            if getattr(channel, "name", "").casefold()
            == settings.AUTO_CATEGORY_NAME.casefold()
        ),
        None,
    )
    if existing is not None:
        book.set_category(guild.id, existing.id)
        return existing, None

    try:
        category = await guild.create_category(
            settings.AUTO_CATEGORY_NAME,
            overwrites=_category_overwrites(guild, config),
            reason="Ticket system: create the ticket category",
        )
    except discord.Forbidden:
        return None, "I need **Manage Channels** and **Manage Roles** to make tickets."
    except discord.HTTPException:
        log.exception("tickets: category creation failed")
        return None, "I could not create the ticket category. Try again in a moment."
    book.set_category(guild.id, category.id)
    return category, None


def live_open_tickets(
    guild: discord.Guild,
    book: TicketBook,
    user_id: int,
) -> list[Ticket]:
    live: list[Ticket] = []
    for ticket in book.open_for(guild.id, user_id):
        channel = guild.get_channel(ticket.channel_id) if ticket.channel_id else None
        if channel is None:
            book.close(ticket.id, closer_id=0, note="Channel missing.")
            continue
        live.append(ticket)
    return live


async def open_ticket(
    bot: Any,
    guild: discord.Guild,
    member: discord.Member,
    kind: str,
    *,
    service_name: str = "",
    service_payment: str = "",
    service_details: str = "",
) -> OpenResult:
    ticket_type = type_for(kind)
    if ticket_type is None:
        return OpenResult(None, None, [], problem="That ticket type is not available.")

    book_ = book(bot)
    async with book_.lock:
        config = book_.config(guild.id)
        live = live_open_tickets(guild, book_, member.id)
        if len(live) >= settings.MAX_OPEN_PER_USER:
            return OpenResult(None, None, live, limited=True)

        category, problem = await ensure_category(guild, book_, config)
        if problem:
            return OpenResult(None, None, live, problem=problem)

        ticket = book_.create(
            guild.id,
            member.id,
            kind,
            service_name=service_name,
            service_payment=service_payment,
            service_details=service_details,
        )
        channel: discord.TextChannel | None = None
        try:
            channel = await guild.create_text_channel(
                _channel_name(member, ticket_type),
                category=category,
                topic=(
                    f"Ticket #{ticket.id} · {ticket_type.label} · "
                    f"Opened by {member} ({member.id})"
                ),
                overwrites=_channel_overwrites(guild, member, config),
                reason=f"Ticket #{ticket.id}: {ticket_type.label}",
            )
            message = await channel.send(
                view=ticket_card(
                    ticket,
                    guild,
                    member,
                    configured_staff_roles(guild, config),
                ),
                allowed_mentions=_ticket_mentions(guild, config),
            )
            book_.attach_message(ticket.id, channel.id, message.id)
        except Exception:  # noqa: BLE001 - clean up a half-created ticket
            log.exception("tickets: could not open a ticket for %s", member.id)
            book_.delete(ticket.id)
            if channel is not None:
                try:
                    await channel.delete(reason="Ticket setup failed")
                except discord.HTTPException:
                    log.warning("tickets: could not remove a failed ticket channel")
            return OpenResult(
                None,
                None,
                live,
                problem=(
                    "I could not create the ticket channel. "
                    "Ask staff to check my Manage Channels permission."
                ),
            )

        saved = book_.by_id(ticket.id) or ticket
        return OpenResult(saved, channel, live)


async def post_panel(
    bot: Any,
    guild: discord.Guild,
) -> tuple[discord.Message | None, str | None]:
    book_ = book(bot)
    config = book_.config(guild.id)
    if not config.panel_channel_id:
        return None, "Choose a panel channel first. Run `?ticket setup`."

    panel = guild.get_channel(config.panel_channel_id)
    if panel is None or not hasattr(panel, "send"):
        return None, "The panel channel no longer exists. Choose another one."

    problem = channel_problem(guild, panel)
    if problem:
        return None, problem

    category, problem = await ensure_category(guild, book_, config)
    if problem:
        return None, problem

    if config.panel_message_id:
        old_channel = guild.get_channel(config.panel_message_channel_id)
        if old_channel is not None:
            old = old_channel.get_partial_message(config.panel_message_id)
            if old_channel.id == panel.id:
                message: discord.Message | None = None
                try:
                    message = await old.edit(
                        view=panel_card(guild),
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                except discord.NotFound:
                    message = None
                except discord.HTTPException:
                    log.exception("tickets: could not edit the existing panel")
                    return None, f"I could not update the panel in {panel.mention}."
                if message is not None:
                    book_.set_panel_message(guild.id, panel.id, message.id)
                    return message, None
            else:
                try:
                    await old.delete()
                except discord.NotFound:
                    pass
                except discord.HTTPException:
                    log.exception("tickets: could not remove the old panel")
                    return None, f"I could not remove the old panel in {old_channel.mention}."

    try:
        message = await panel.send(
            view=panel_card(guild),
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.exception("tickets: panel send failed")
        return None, f"I could not post the panel in {panel.mention}. Check my permissions."

    book_.set_panel_message(guild.id, panel.id, message.id)
    return message, None
