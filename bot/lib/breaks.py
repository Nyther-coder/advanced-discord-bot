"""Persistent staff breaks, monthly allowance, and break-role handling.

A break is one interval per guild member. It starts immediately, ends at
``ends_at`` through the shared timer service, or earlier through ``?break off``.
Every interval is kept so the seven-day monthly allowance can be calculated
across month boundaries.

When a quota period overlaps any part of a break, that member is exempt from
that period's failure check. The quota counters are still recorded so the
weekly staff report keeps showing real activity.
"""

from __future__ import annotations

import logging
import time
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from typing import Any

import discord

from bot.config import breaks as settings
from bot.lib.store import Store

log = logging.getLogger("bot.breaks")
NAMESPACE = "staff:breaks"
DAY = 24 * 3600


def _int(value: object) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0


def _float(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _month_bounds(moment: float) -> tuple[float, float]:
    current = datetime.fromtimestamp(moment, tz=timezone.utc)
    start = current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    year = start.year + (1 if start.month == 12 else 0)
    month = 1 if start.month == 12 else start.month + 1
    end = datetime(year, month, 1, tzinfo=timezone.utc)
    return start.timestamp(), end.timestamp()


def _month_label(month_start: float) -> str:
    return datetime.fromtimestamp(month_start, tz=timezone.utc).strftime("%B %Y")


def _month_chunks(start: float, end: float) -> list[tuple[float, float, float]]:
    """Split ``[start, end)`` into calendar months."""
    chunks: list[tuple[float, float, float]] = []
    cursor = start
    while cursor < end:
        month_start, month_end = _month_bounds(cursor)
        chunk_end = min(end, month_end)
        if chunk_end > cursor:
            chunks.append((month_start, month_end, chunk_end - cursor))
        cursor = chunk_end
    return chunks


def humanize_break(seconds: float) -> str:
    """Readable break spans; monthly values use days instead of ``humanize`` weeks."""
    remaining = int(max(0.0, seconds))
    if remaining <= 0:
        return "0s"

    parts: list[str] = []
    for suffix, size in (("d", DAY), ("h", 3600), ("m", 60), ("s", 1)):
        count, remaining = divmod(remaining, size)
        if count:
            parts.append(f"{count}{suffix}")
        if len(parts) == 2:
            break
    return " ".join(parts)


@dataclass(frozen=True, slots=True)
class BreakRecord:
    user_id: int
    started_at: float
    ends_at: float
    ended_at: float = 0.0
    reason: str = ""
    role_id: int = 0
    ended_by: int = 0
    end_note: str = ""

    def active_at(self, now: float) -> bool:
        return self.ended_at <= 0 and self.ends_at > now

    @property
    def actual_end(self) -> float:
        return self.ended_at if self.ended_at > 0 else self.ends_at

    @property
    def elapsed(self) -> float:
        return max(0.0, self.actual_end - self.started_at)


@dataclass(frozen=True, slots=True)
class Allowance:
    month_start: float
    month_end: float
    used: int
    maximum: int
    remaining: int


class BreakBook:
    """Break history per guild, JSON-backed through ``Store``."""

    def __init__(self, store: Store) -> None:
        self.store = store

    def _raw(self) -> dict[str, Any]:
        data = self.store.read(NAMESPACE, {"guilds": {}})
        guilds = data.get("guilds")
        return {"guilds": guilds if isinstance(guilds, dict) else {}}

    def _write(self, data: dict[str, Any]) -> None:
        self.store.write(NAMESPACE, data)

    @staticmethod
    def _node(data: dict[str, Any], guild_id: int) -> dict[str, Any]:
        guilds = data["guilds"]
        node = guilds.get(str(guild_id))
        if not isinstance(node, dict):
            node = {}
            guilds[str(guild_id)] = node
        if not isinstance(node.get("records"), list):
            node["records"] = []
        return node

    @staticmethod
    def _record(item: object) -> BreakRecord | None:
        if not isinstance(item, dict):
            return None
        user_id = _int(item.get("user_id"))
        started_at = _float(item.get("started_at"))
        ends_at = _float(item.get("ends_at"))
        if user_id <= 0 or started_at <= 0 or ends_at <= started_at:
            return None
        return BreakRecord(
            user_id=user_id,
            started_at=started_at,
            ends_at=ends_at,
            ended_at=_float(item.get("ended_at")),
            reason=_text(item.get("reason")),
            role_id=_int(item.get("role_id")),
            ended_by=_int(item.get("ended_by")),
            end_note=_text(item.get("end_note")),
        )

    def records(self, guild_id: int) -> list[BreakRecord]:
        node = self._node(self._raw(), guild_id)
        found: list[BreakRecord] = []
        for item in node["records"]:
            record = self._record(item)
            if record is not None:
                found.append(record)
        return found

    def active(
        self,
        guild_id: int,
        user_id: int,
        *,
        now: float | None = None,
    ) -> BreakRecord | None:
        moment = time.time() if now is None else now
        for record in reversed(self.records(guild_id)):
            if record.user_id == user_id and record.active_at(moment):
                return record
        return None

    def active_for(
        self,
        guild_id: int,
        *,
        now: float | None = None,
    ) -> list[BreakRecord]:
        moment = time.time() if now is None else now
        return [
            record
            for record in self.records(guild_id)
            if record.active_at(moment)
        ]

    def role_id(self, guild_id: int) -> int:
        node = self._node(self._raw(), guild_id)
        return _int(node.get("role_id"))

    def set_role_id(self, guild_id: int, role_id: int) -> None:
        data = self._raw()
        node = self._node(data, guild_id)
        node["role_id"] = int(role_id)
        self._write(data)

    def start(
        self,
        guild_id: int,
        user_id: int,
        *,
        now: float,
        seconds: int,
        reason: str,
        role_id: int,
    ) -> BreakRecord | None:
        data = self._raw()
        node = self._node(data, guild_id)
        existing = self._record_list(node["records"])
        if any(record.user_id == user_id and record.active_at(now) for record in existing):
            return None

        record = BreakRecord(
            user_id=user_id,
            started_at=float(now),
            ends_at=float(now + max(1, seconds)),
            reason=reason,
            role_id=role_id,
        )
        node["records"].append(asdict(record))
        self._write(data)
        return record

    def end(
        self,
        guild_id: int,
        user_id: int,
        *,
        now: float,
        ended_by: int = 0,
        note: str = "ended early",
    ) -> BreakRecord | None:
        data = self._raw()
        node = self._node(data, guild_id)
        for index in range(len(node["records"]) - 1, -1, -1):
            record = self._record(node["records"][index])
            if record is None or record.user_id != user_id or not record.active_at(now):
                continue
            updated = replace(
                record,
                ended_at=min(max(now, record.started_at), record.ends_at),
                ended_by=ended_by,
                end_note=note,
            )
            node["records"][index] = asdict(updated)
            self._write(data)
            return updated
        return None

    def usage_in_month(
        self,
        guild_id: int,
        user_id: int,
        month_start: float,
        month_end: float,
    ) -> int:
        total = 0.0
        for record in self.records(guild_id):
            if record.user_id != user_id:
                continue
            start = max(record.started_at, month_start)
            end = min(record.actual_end, month_end)
            if end > start:
                total += end - start
        return int(total)

    def allowance(
        self,
        guild_id: int,
        user_id: int,
        *,
        now: float | None = None,
    ) -> Allowance:
        moment = time.time() if now is None else now
        month_start, month_end = _month_bounds(moment)
        maximum = max(0, _int(settings.MAX_DAYS_PER_MONTH)) * DAY
        used = self.usage_in_month(guild_id, user_id, month_start, month_end)
        return Allowance(
            month_start=month_start,
            month_end=month_end,
            used=used,
            maximum=maximum,
            remaining=max(0, maximum - used),
        )

    def request_problem(
        self,
        guild_id: int,
        user_id: int,
        *,
        start: float,
        end: float,
    ) -> str | None:
        """Return a user-facing problem when the request exceeds the monthly cap."""
        if end <= start:
            return "The break must end after it starts."

        maximum = max(0, _int(settings.MAX_DAYS_PER_MONTH)) * DAY
        for month_start, month_end, requested in _month_chunks(start, end):
            used = self.usage_in_month(guild_id, user_id, month_start, month_end)
            if used + int(requested) > maximum:
                remaining = max(0, maximum - used)
                if remaining:
                    return (
                        f"That would exceed **{settings.MAX_DAYS_PER_MONTH} days** "
                        f"for {_month_label(month_start)}. "
                        f"You have **{humanize_break(remaining)}** left that month."
                    )
                return (
                    f"That would exceed the **{settings.MAX_DAYS_PER_MONTH}-day** "
                    f"limit for {_month_label(month_start)}. "
                    "That month is already full."
                )
        return None

    def overlapping_user_ids(self, guild_id: int, start: float, end: float) -> set[int]:
        """Members whose break touched ``[start, end)``."""
        found: set[int] = set()
        for record in self.records(guild_id):
            if record.started_at < end and record.actual_end > start:
                found.add(record.user_id)
        return found

    @staticmethod
    def _record_list(items: list[Any]) -> list[BreakRecord]:
        found: list[BreakRecord] = []
        for item in items:
            record = BreakBook._record(item)
            if record is not None:
                found.append(record)
        return found


def book(bot: Any) -> BreakBook:
    """One instance per client, cached on the bot object."""
    existing = getattr(bot, "_break_book", None)
    if existing is None:
        existing = BreakBook(bot.store)
        bot._break_book = existing
    return existing


# --- role handling ---------------------------------------------------------


def _role_problem(role: discord.Role, guild: discord.Guild) -> str | None:
    if role.is_default():
        return "The break role cannot be @everyone."
    if role.managed:
        return f"{role.mention} is managed by an integration."
    me = getattr(guild, "me", None)
    top = getattr(me, "top_role", None) if me is not None else None
    if top is None:
        return "I cannot check my role position."
    if role >= top:
        return f"{role.mention} sits at or above my top role."
    return None


async def resolve_role(
    bot: Any,
    guild: discord.Guild,
) -> tuple[discord.Role | None, str | None]:
    """Use the configured role, the saved role, a matching name, or make one."""
    me = getattr(guild, "me", None)
    if me is None:
        return None, "I cannot inspect this server's roles."
    if not getattr(me.guild_permissions, "manage_roles", False):
        return None, "I need **Manage Roles** to assign the break role."

    configured = _int(settings.ROLE_ID)
    if configured:
        role = guild.get_role(configured)
        if role is None:
            return None, (
                f"The configured break role `{configured}` does not exist. "
                "Update `bot/config/breaks.py`."
            )
    else:
        book_ = book(bot)
        role = guild.get_role(book_.role_id(guild.id))
        if role is None:
            wanted = settings.ROLE_NAME.strip().casefold()
            role = next(
                (
                    candidate
                    for candidate in guild.roles
                    if candidate.name.casefold() == wanted
                ),
                None,
            )
        if role is None:
            try:
                role = await guild.create_role(
                    name=settings.ROLE_NAME,
                    colour=discord.Colour(_int(settings.ROLE_COLOUR)),
                    permissions=discord.Permissions.none(),
                    hoist=False,
                    mentionable=False,
                    reason="Break leave role for staff",
                )
            except discord.Forbidden:
                return None, "I need **Manage Roles** to create the break role."
            except discord.HTTPException:
                log.warning("could not create the break role", exc_info=True)
                return None, "I could not create the break role. Try again."
            book_.set_role_id(guild.id, role.id)
            log.info("breaks: created role %s in guild %s", role.id, guild.id)

    problem = _role_problem(role, guild)
    if problem:
        return None, problem
    return role, None


# --- actions ---------------------------------------------------------------


async def begin(
    bot: Any,
    guild: discord.Guild,
    member: discord.Member,
    *,
    seconds: int,
    reason: str,
) -> tuple[BreakRecord | None, str | None]:
    """Add the role, record the break, and schedule its automatic end."""
    from bot.core.timers import TimerJob

    if seconds <= 0:
        return None, "The break must last longer than zero."
    if seconds > _int(settings.MAX_BREAK_SECONDS):
        return None, (
            f"A single break can last at most {humanize_break(settings.MAX_BREAK_SECONDS)}."
        )

    break_book = book(bot)
    now = time.time()
    if break_book.active(guild.id, member.id, now=now) is not None:
        return None, "You are already on a break."

    problem = break_book.request_problem(
        guild.id,
        member.id,
        start=now,
        end=now + seconds,
    )
    if problem:
        return None, problem

    role, problem = await resolve_role(bot, guild)
    if role is None:
        return None, problem or "The break role is unavailable."

    had_role = role in member.roles
    try:
        await member.add_roles(role, reason=f"Staff break: {reason}"[:512])
    except discord.Forbidden:
        return None, f"I lack permission to give {role.mention}."
    except discord.HTTPException:
        log.warning("breaks: could not add role to %s", member.id, exc_info=True)
        return None, "I could not give the break role. Try again."

    try:
        record = break_book.start(
            guild.id,
            member.id,
            now=now,
            seconds=seconds,
            reason=reason,
            role_id=role.id,
        )
    except Exception:  # noqa: BLE001 - do not leave a role without a record
        log.exception("breaks: could not save the break for %s", member.id)
        if not had_role:
            try:
                await member.remove_roles(role, reason="Break was not saved")
            except discord.HTTPException:
                pass
        return None, "I could not save the break. Try again."
    if record is None:
        if not had_role:
            try:
                await member.remove_roles(role, reason="Break was not recorded")
            except discord.HTTPException:
                pass
        return None, "You are already on a break."

    try:
        bot.timers.schedule(
            TimerJob(
                kind="break",
                guild_id=guild.id,
                user_id=member.id,
                role_id=role.id,
                expires_at=record.ends_at,
                reason=reason,
            )
        )
    except Exception:  # noqa: BLE001 - store failures must not strand a role
        log.exception("breaks: could not schedule the end for %s", member.id)
        break_book.end(
            guild.id,
            member.id,
            now=time.time(),
            ended_by=member.id,
            note="timer setup failed",
        )
        if not had_role:
            try:
                await member.remove_roles(role, reason="Break scheduling failed")
            except discord.HTTPException:
                pass
        return None, "I could not schedule the automatic end, so no break was started."

    return record, None


async def end_break(
    bot: Any,
    guild: discord.Guild,
    member: discord.Member,
    *,
    ended_by: int,
    note: str = "ended early",
) -> tuple[BreakRecord | None, str | None]:
    """Remove the role, cancel the timer, and close the active record."""
    break_book = book(bot)
    now = time.time()
    record = break_book.active(guild.id, member.id, now=now)
    if record is None:
        return None, None

    role = guild.get_role(record.role_id) if record.role_id else None
    if role is not None and role in member.roles:
        try:
            await member.remove_roles(role, reason=f"Staff break {note}")
        except discord.Forbidden:
            return None, f"I need **Manage Roles** to remove {role.mention}."
        except discord.HTTPException:
            log.warning("breaks: could not remove role from %s", member.id, exc_info=True)
            return None, f"I could not remove {role.mention}. Try again."

    try:
        bot.timers.cancel(kind="break", guild_id=guild.id, user_id=member.id)
    except Exception:  # noqa: BLE001 - the role is already removed
        log.exception("breaks: could not cancel timer for %s", member.id)

    updated = break_book.end(
        guild.id,
        member.id,
        now=now,
        ended_by=ended_by,
        note=note,
    )
    return updated, None
