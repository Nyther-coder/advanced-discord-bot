"""Invite attribution cache, join/leave history, and log cards.

Discord does not tell a bot which invite a member used. The tracker snapshots
every guild invite, then compares the ``uses`` counter when a member joins. The
winner is stored with the member so a leave can still name the inviter after a
restart or an invite deletion.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import discord

from bot.config import invites as settings
from bot.config import theme
from bot.lib import emoji, ui
from bot.lib.duration import humanize

E = emoji.E
log = logging.getLogger("bot.invites")

NAMESPACE = "invites:data"

_warned: set[str] = set()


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


def _warn_once(key: str, message: str) -> None:
    if key in _warned:
        return
    _warned.add(key)
    log.warning(message)


@dataclass(slots=True)
class JoinRecord:
    user_id: int
    invite_code: str = ""
    inviter_id: int = 0
    joined_at: float = 0.0
    left_at: float = 0.0

    @classmethod
    def from_dict(cls, raw: object) -> JoinRecord | None:
        if not isinstance(raw, dict):
            return None
        user_id = _int(raw.get("user_id"))
        if user_id <= 0:
            return None
        return cls(
            user_id=user_id,
            invite_code=_text(raw.get("invite_code")),
            inviter_id=max(0, _int(raw.get("inviter_id"))),
            joined_at=max(0.0, _float(raw.get("joined_at"))),
            left_at=max(0.0, _float(raw.get("left_at"))),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "user_id": self.user_id,
            "invite_code": self.invite_code,
            "inviter_id": self.inviter_id,
            "joined_at": self.joined_at,
            "left_at": self.left_at,
        }


@dataclass(slots=True)
class InviteStats:
    joins: int = 0
    leaves: int = 0

    @classmethod
    def from_dict(cls, raw: object) -> InviteStats:
        if not isinstance(raw, dict):
            return cls()
        return cls(
            joins=max(0, _int(raw.get("joins"))),
            leaves=max(0, _int(raw.get("leaves"))),
        )

    def to_dict(self) -> dict[str, int]:
        return {"joins": self.joins, "leaves": self.leaves}


class InviteBook:
    """JSON-backed membership history and per-inviter totals."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self.lock = threading.RLock()

    def _raw(self) -> dict[str, Any]:
        data = self.store.read(NAMESPACE, {})
        guilds = data.get("guilds")
        return {"guilds": guilds if isinstance(guilds, dict) else {}}

    def _write(self, data: dict[str, Any]) -> None:
        self.store.write(NAMESPACE, data)

    def _guild(self, raw: dict[str, Any], guild_id: int) -> dict[str, Any]:
        key = str(guild_id)
        guild = raw["guilds"].get(key)
        if not isinstance(guild, dict):
            guild = {}
            raw["guilds"][key] = guild
        members = guild.get("members")
        if not isinstance(members, dict):
            members = {}
            guild["members"] = members
        inviters = guild.get("inviters")
        if not isinstance(inviters, dict):
            inviters = {}
            guild["inviters"] = inviters
        return guild

    @staticmethod
    def _stats(inviters: dict[str, Any], inviter_id: int) -> InviteStats:
        if inviter_id <= 0:
            return InviteStats()
        return InviteStats.from_dict(inviters.get(str(inviter_id)))

    def member(self, guild_id: int, user_id: int) -> JoinRecord | None:
        with self.lock:
            raw = self._raw()
            guild = self._guild(raw, guild_id)
            return JoinRecord.from_dict(guild["members"].get(str(user_id)))

    def stats(self, guild_id: int, inviter_id: int) -> InviteStats:
        with self.lock:
            raw = self._raw()
            guild = self._guild(raw, guild_id)
            return self._stats(guild["inviters"], inviter_id)

    def record_join(
        self,
        guild_id: int,
        user_id: int,
        *,
        invite_code: str = "",
        inviter_id: int = 0,
        joined_at: float | None = None,
    ) -> tuple[JoinRecord, InviteStats]:
        with self.lock:
            raw = self._raw()
            guild = self._guild(raw, guild_id)
            members = guild["members"]
            inviters = guild["inviters"]

            existing = JoinRecord.from_dict(members.get(str(user_id)))
            if (
                existing is not None
                and existing.left_at <= 0
                and existing.joined_at > 0
            ):
                return existing, self._stats(inviters, existing.inviter_id)

            record = JoinRecord(
                user_id=user_id,
                invite_code=_text(invite_code).strip(),
                inviter_id=max(0, _int(inviter_id)),
                joined_at=max(0.0, joined_at or time.time()),
            )
            members[str(user_id)] = record.to_dict()

            stats = self._stats(inviters, record.inviter_id)
            if record.inviter_id > 0:
                stats.joins += 1
                inviters[str(record.inviter_id)] = stats.to_dict()

            self._write(raw)
            return record, stats

    def record_leave(
        self,
        guild_id: int,
        user_id: int,
        *,
        left_at: float | None = None,
    ) -> tuple[JoinRecord | None, InviteStats]:
        with self.lock:
            raw = self._raw()
            guild = self._guild(raw, guild_id)
            members = guild["members"]
            inviters = guild["inviters"]

            record = JoinRecord.from_dict(members.get(str(user_id)))
            if record is None:
                return None, InviteStats()

            stats = self._stats(inviters, record.inviter_id)
            if record.left_at > 0:
                return record, stats

            record.left_at = max(0.0, left_at or time.time())
            members[str(user_id)] = record.to_dict()
            if record.inviter_id > 0:
                stats.leaves += 1
                inviters[str(record.inviter_id)] = stats.to_dict()

            self._write(raw)
            return record, stats


def book(bot: Any) -> InviteBook:
    existing = getattr(bot, "_invite_book", None)
    if existing is None:
        existing = InviteBook(bot.store)
        bot._invite_book = existing
    return existing


@dataclass(frozen=True, slots=True)
class InviteSnapshot:
    code: str
    uses: int
    inviter_id: int = 0
    channel_id: int = 0
    max_uses: int = 0
    max_age: int = 0
    temporary: bool = False
    created_at: float = 0.0
    vanity: bool = False


def _created_at(invite: object) -> float:
    value = getattr(invite, "created_at", None)
    if not isinstance(value, datetime):
        return 0.0
    try:
        return value.timestamp()
    except (OSError, ValueError):
        return 0.0


def snapshot_of(invite: object, *, vanity: bool = False) -> InviteSnapshot:
    inviter = getattr(invite, "inviter", None)
    channel = getattr(invite, "channel", None)
    return InviteSnapshot(
        code=_text(getattr(invite, "code", "")),
        uses=max(0, _int(getattr(invite, "uses", 0))),
        inviter_id=max(0, _int(getattr(inviter, "id", 0))),
        channel_id=max(0, _int(getattr(channel, "id", 0))),
        max_uses=max(0, _int(getattr(invite, "max_uses", 0))),
        max_age=max(0, _int(getattr(invite, "max_age", 0))),
        temporary=bool(getattr(invite, "temporary", False)),
        created_at=_created_at(invite),
        vanity=vanity,
    )


class InviteTracker:
    """Per-guild invite snapshots and used-invite detection."""

    def __init__(self) -> None:
        self._cache: dict[int, dict[str, InviteSnapshot]] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self._warned: set[int] = set()

    def _lock(self, guild_id: int) -> asyncio.Lock:
        lock = self._locks.get(guild_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[guild_id] = lock
        return lock

    def _warn_read(self, guild: discord.Guild) -> None:
        guild_id = getattr(guild, "id", 0)
        if guild_id in self._warned:
            return
        self._warned.add(guild_id)
        log.warning(
            "invites: cannot read invites in %s — I need Manage Server; "
            "join attribution is off there",
            getattr(guild, "name", "?"),
        )

    async def _fetch(
        self,
        guild: discord.Guild,
    ) -> dict[str, InviteSnapshot] | None:
        snapshots: dict[str, InviteSnapshot] = {}

        method = getattr(guild, "invites", None)
        if method is None:
            return None
        try:
            invites = await method()
        except discord.Forbidden:
            self._warn_read(guild)
            return None
        except discord.HTTPException:
            log.exception(
                "invites: could not read invites in %s",
                getattr(guild, "name", "?"),
            )
            return None

        for invite in invites:
            snapshot = snapshot_of(invite)
            if snapshot.code:
                snapshots[snapshot.code] = snapshot

        vanity_method = getattr(guild, "vanity_invite", None)
        if vanity_method is not None:
            try:
                vanity = await vanity_method()
            except (discord.Forbidden, discord.HTTPException):
                vanity = None
            if vanity is not None:
                snapshot = snapshot_of(vanity, vanity=True)
                if snapshot.code:
                    snapshots[snapshot.code] = snapshot

        return snapshots

    async def refresh(self, guild: discord.Guild) -> None:
        async with self._lock(guild.id):
            current = await self._fetch(guild)
            if current is not None:
                self._cache[guild.id] = current

    async def used(self, guild: discord.Guild) -> InviteSnapshot | None:
        async with self._lock(guild.id):
            previous = self._cache.get(guild.id)
            current = await self._fetch(guild)
            if current is None:
                return None
            if previous is None:
                self._cache[guild.id] = current
                return None

            best: InviteSnapshot | None = None
            best_delta = 0
            for code, snapshot in current.items():
                old = previous.get(code)
                delta = snapshot.uses - (old.uses if old is not None else 0)
                if delta <= 0:
                    continue
                if delta > best_delta or (
                    delta == best_delta
                    and best is not None
                    and snapshot.created_at > best.created_at
                ):
                    best = snapshot
                    best_delta = delta

            self._cache[guild.id] = current
            return best

    def note_create(self, invite: object) -> None:
        guild = getattr(invite, "guild", None)
        guild_id = _int(getattr(guild, "id", 0))
        if guild_id <= 0 or guild_id not in self._cache:
            return
        snapshot = snapshot_of(invite)
        if snapshot.code:
            self._cache[guild_id][snapshot.code] = snapshot

    def note_delete(self, invite: object) -> None:
        guild = getattr(invite, "guild", None)
        guild_id = _int(getattr(guild, "id", 0))
        cache = self._cache.get(guild_id)
        if cache is None:
            return
        cache.pop(_text(getattr(invite, "code", "")), None)

    def clear(self) -> None:
        self._cache.clear()
        self._warned.clear()


def _who(user: object) -> str:
    user_id = _int(getattr(user, "id", 0))
    mention = _text(getattr(user, "mention", "")) or f"<@{user_id}>"
    return f"{mention} `{user_id}`"


def _inviter(inviter_id: int) -> str:
    if inviter_id <= 0:
        return "Unknown"
    return f"<@{inviter_id}> `{inviter_id}`"


def _join_at(value: object) -> float:
    if isinstance(value, datetime):
        try:
            return value.timestamp()
        except (OSError, ValueError):
            return 0.0
    return 0.0


def join_card(
    member: discord.Member,
    invite: InviteSnapshot | None,
    record: JoinRecord,
    stats: InviteStats,
) -> discord.ui.LayoutView:
    joined_at = record.joined_at or time.time()
    created_at = _created_at(member)
    member_lines = [
        ui.row("user", "User", _who(member)),
        ui.row("members", "Member count", str(getattr(member.guild, "member_count", 0) or "?")),
        ui.row("clock", "Account created", f"<t:{int(created_at)}:R>"),
    ]
    if member.bot:
        member_lines.append(ui.row("robot", "Type", "Bot"))

    invitation_lines: list[str] = []
    if not member.bot:
        code = invite.code if invite is not None else record.invite_code
        inviter_id = invite.inviter_id if invite is not None else record.inviter_id
        if code:
            label = "Vanity URL" if invite is not None and invite.vanity else f"`{code}`"
            invitation_lines.append(ui.row("link", "Invite", label))
            invitation_lines.append(ui.row("user", "Inviter", _inviter(inviter_id)))
            if invite is not None:
                invitation_lines.append(ui.row("chart", "Invite uses", str(invite.uses)))
                invitation_lines.append(
                    ui.row("chart", "Inviter joins", str(stats.joins))
                )
        else:
            invitation_lines.append(ui.row("link", "Invite", "Unknown"))
            invitation_lines.append(
                ui.line(
                    "info",
                    "No matching invite was found. I may have missed the join "
                    "or need **Manage Server**.",
                )
            )

    sections = [("Member", "\n".join(member_lines))]
    if invitation_lines:
        sections.append(("Invitation", "\n".join(invitation_lines)))

    return ui.card(
        title=f"{E.user} Member joined",
        body=(
            f"A {'bot' if member.bot else 'new member'} joined the server."
        ),
        sections=tuple(sections),
        footer=f"{member.guild.name} · <t:{int(joined_at)}:R>",
        accent=theme.SUCCESS,
        thumbnail=member.display_avatar.url,
    )


def leave_card(
    member: discord.Member,
    record: JoinRecord | None,
    stats: InviteStats,
    *,
    now: float | None = None,
) -> discord.ui.LayoutView:
    left_at = now or time.time()
    joined_at = (
        record.joined_at
        if record is not None and record.joined_at > 0
        else _join_at(getattr(member, "joined_at", None))
    )
    stayed = max(0.0, left_at - joined_at) if joined_at > 0 else 0.0

    member_lines = [
        ui.row("user", "User", _who(member)),
        ui.row("members", "Member count", str(getattr(member.guild, "member_count", 0) or "?")),
        ui.row(
            "clock",
            "Joined",
            f"<t:{int(joined_at)}:f> · <t:{int(joined_at)}:R>"
            if joined_at > 0
            else "Unknown",
        ),
        ui.row("timer", "Stayed", humanize(stayed) if joined_at > 0 else "Unknown"),
    ]
    if member.bot:
        member_lines.append(ui.row("robot", "Type", "Bot"))

    invitation_lines: list[str] = []
    if not member.bot:
        code = record.invite_code if record is not None else ""
        inviter_id = record.inviter_id if record is not None else 0
        if code:
            invitation_lines.append(ui.row("link", "Invite", f"`{code}`"))
            invitation_lines.append(ui.row("user", "Inviter", _inviter(inviter_id)))
            invitation_lines.append(ui.row("chart", "Inviter joins", str(stats.joins)))
            invitation_lines.append(ui.row("chart", "Inviter leaves", str(stats.leaves)))
        else:
            invitation_lines.append(ui.row("link", "Invite", "Unknown"))
            invitation_lines.append(
                ui.line("info", "This member joined before tracking recorded them.")
            )

    sections = [("Member", "\n".join(member_lines))]
    if invitation_lines:
        sections.append(("Invitation", "\n".join(invitation_lines)))

    return ui.card(
        title=f"{E.arrow} Member left",
        body=(
            f"A {'bot' if member.bot else 'member'} left the server."
        ),
        sections=tuple(sections),
        footer=f"{member.guild.name} · <t:{int(left_at)}:R>",
        accent=theme.WARNING,
        thumbnail=member.display_avatar.url,
    )


def log_channel(
    bot: Any,
    guild: discord.Guild,
) -> discord.abc.Messageable | None:
    channel_id = _int(settings.LOG_CHANNEL_ID)
    if channel_id <= 0:
        return None

    channel = bot.get_channel(channel_id)
    if channel is None:
        channel = guild.get_channel(channel_id)
    if channel is None:
        _warn_once(
            f"missing:{guild.id}:{channel_id}",
            f"invites: log channel {channel_id} is not visible; join/leave "
            "cards cannot be posted",
        )
        return None
    if not hasattr(channel, "send"):
        _warn_once(
            f"sendable:{guild.id}:{channel_id}",
            f"invites: log channel {channel_id} cannot receive messages",
        )
        return None

    channel_guild = getattr(channel, "guild", None)
    me = getattr(channel_guild, "me", None)
    permissions_for = getattr(channel, "permissions_for", None)
    if me is not None and permissions_for is not None:
        permissions = permissions_for(me)
        missing: list[str] = []
        if not getattr(permissions, "view_channel", False):
            missing.append("View Channel")
        if not getattr(permissions, "send_messages", False):
            missing.append("Send Messages")
        if missing:
            _warn_once(
                f"perm:{guild.id}:{channel_id}",
                f"invites: I need {' and '.join(missing)} in the log channel "
                f"{channel_id}",
            )
            return None

    return channel


async def send_log(
    bot: Any,
    guild: discord.Guild,
    widget: discord.ui.LayoutView,
) -> bool:
    channel = log_channel(bot, guild)
    if channel is None:
        return False
    try:
        await channel.send(
            view=widget,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.Forbidden:
        _warn_once(
            f"forbidden:{guild.id}",
            f"invites: could not post in the log channel for {guild.name}",
        )
        return False
    except discord.HTTPException:
        log.exception("invites: could not post a log card in %s", guild.name)
        return False
    return True


def check_channel(bot: Any, guild: discord.Guild) -> None:
    """Resolve the configured channel once so startup logs show problems."""
    if _int(settings.LOG_CHANNEL_ID) > 0:
        log_channel(bot, guild)
