"""Staff quota and weekly-report storage, period math, and failure DMs.

Counts live in ``data/store/staff__quotas.json``::

    {"guilds": {"123": {
        "period_start": 1735689600.0,
        "messages": {"456": 12},
        "moderation": {"456": 2},
        "report_start": 1735689600.0,
        "report_messages": {"456": 40},
        "report_moderation": {"456": 5},
        "last_report_at": 1735689600.0,
        "winner_id": 456
    }}}

The report fields use a separate window so daily quota resets never erase the
weekly staff report totals.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import discord

from bot.config import PREFIX, theme
from bot.config import quotas as settings
from bot.config import staff_report as report_settings
from bot.lib import breaks, emoji, ui
from bot.lib.store import Store

E = emoji.E
log = logging.getLogger("bot.quotas")

NAMESPACE = "staff:quotas"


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


def period_seconds() -> float:
    try:
        hours = float(settings.PERIOD_HOURS)
    except (TypeError, ValueError):
        hours = 24.0
    return max(3600.0, hours * 3600.0)


def period_bounds(now: datetime | None = None) -> tuple[float, float]:
    """(start, end) of the period containing ``now``, in UTC epoch seconds."""
    moment = now or discord.utils.utcnow()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)

    hour = int(settings.CHECK_HOUR_UTC) % 24
    anchor = datetime(2024, 1, 1, hour, tzinfo=timezone.utc)
    length = period_seconds()
    index = math.floor((moment - anchor).total_seconds() / length)
    start = anchor.timestamp() + index * length
    return start, start + length


@dataclass(frozen=True, slots=True)
class Snapshot:
    period_start: float
    messages: dict[str, int]
    moderation: dict[str, int]

    def message_count(self, user_id: int) -> int:
        return max(0, _int(self.messages.get(str(user_id))))

    def moderation_count(self, user_id: int) -> int:
        return max(0, _int(self.moderation.get(str(user_id))))


@dataclass(frozen=True, slots=True)
class ReportSnapshot:
    window_start: float
    messages: dict[str, int]
    moderation: dict[str, int]
    winner_id: int

    def message_count(self, user_id: int) -> int:
        return max(0, _int(self.messages.get(str(user_id))))

    def moderation_count(self, user_id: int) -> int:
        return max(0, _int(self.moderation.get(str(user_id))))


@dataclass(frozen=True, slots=True)
class Failure:
    member: discord.Member
    messages: int
    moderation: int
    message_failed: bool
    moderation_failed: bool


class QuotaBook:
    """One activity counter set per guild and quota period, JSON-backed."""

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
        if not isinstance(node.get("messages"), dict):
            node["messages"] = {}
        if not isinstance(node.get("moderation"), dict):
            node["moderation"] = {}
        if not isinstance(node.get("report_messages"), dict):
            node["report_messages"] = {}
        if not isinstance(node.get("report_moderation"), dict):
            node["report_moderation"] = {}
        return node

    def snapshot(self, guild_id: int) -> Snapshot:
        node = self._node(self._raw(), guild_id)
        return Snapshot(
            period_start=_float(node.get("period_start")),
            messages={
                str(key): max(0, _int(value))
                for key, value in node["messages"].items()
            },
            moderation={
                str(key): max(0, _int(value))
                for key, value in node["moderation"].items()
            },
        )

    def roll_period(self, guild_id: int, start: float) -> Snapshot | None:
        """Reset into ``start`` and return the period that just ended.

        Returns ``None`` when there was no previous period to check, including
        the first run and a repeated check inside the same period.
        """
        data = self._raw()
        node = self._node(data, guild_id)
        stored = _float(node.get("period_start"))
        if stored == start:
            return None
        if stored > start:
            # The clock moved backwards; start clean instead of waiting for it.
            node["period_start"] = float(start)
            node["messages"] = {}
            node["moderation"] = {}
            self._write(data)
            return None

        snapshot = Snapshot(
            period_start=stored,
            messages={
                str(key): max(0, _int(value))
                for key, value in node["messages"].items()
            },
            moderation={
                str(key): max(0, _int(value))
                for key, value in node["moderation"].items()
            },
        )
        node["period_start"] = float(start)
        node["messages"] = {}
        node["moderation"] = {}
        self._write(data)

        if stored <= 0:
            return None
        return snapshot

    def _start_if_new(self, node: dict[str, Any], start: float) -> None:
        if _float(node.get("period_start")) <= 0:
            node["period_start"] = float(start)

    @staticmethod
    def _start_report(node: dict[str, Any]) -> None:
        if _float(node.get("report_start")) <= 0:
            node["report_start"] = time.time()

    @staticmethod
    def _bump(mapping: dict[str, Any], key: str) -> int:
        count = max(0, _int(mapping.get(key))) + 1
        mapping[key] = count
        return count

    def add_message(
        self,
        guild_id: int,
        user_id: int,
        *,
        quota: bool = True,
        report: bool = False,
    ) -> int:
        if not quota and not report:
            return 0

        start, _ = period_bounds()
        data = self._raw()
        node = self._node(data, guild_id)
        key = str(user_id)
        count = 0

        if quota:
            self._start_if_new(node, start)
            count = self._bump(node["messages"], key)
        if report:
            self._start_report(node)
            report_count = self._bump(node["report_messages"], key)
            if not quota:
                count = report_count

        self._write(data)
        return count

    def add_moderation(
        self,
        guild_id: int,
        user_id: int,
        *,
        quota: bool = True,
        report: bool = False,
    ) -> int:
        if not quota and not report:
            return 0

        start, _ = period_bounds()
        data = self._raw()
        node = self._node(data, guild_id)
        key = str(user_id)
        count = 0

        if quota:
            self._start_if_new(node, start)
            count = self._bump(node["moderation"], key)
        if report:
            self._start_report(node)
            report_count = self._bump(node["report_moderation"], key)
            if not quota:
                count = report_count

        self._write(data)
        return count

    @staticmethod
    def _report(node: dict[str, Any], fallback_start: float) -> ReportSnapshot:
        return ReportSnapshot(
            window_start=_float(node.get("report_start")) or fallback_start,
            messages={
                str(key): max(0, _int(value))
                for key, value in node["report_messages"].items()
            },
            moderation={
                str(key): max(0, _int(value))
                for key, value in node["report_moderation"].items()
            },
            winner_id=_int(node.get("winner_id")),
        )

    def report_snapshot(self, guild_id: int) -> ReportSnapshot:
        node = self._node(self._raw(), guild_id)
        return self._report(node, _float(node.get("last_report_at")))

    def begin_report(self, guild_id: int, boundary: float) -> ReportSnapshot | None:
        """Return the activity window for a due report, without clearing it.

        The first run only records the boundary. A repeated call for the same
        boundary returns ``None``. Counts stay in place until the report has
        actually been posted, so a failed send is retried instead of lost.
        """
        data = self._raw()
        node = self._node(data, guild_id)
        last = _float(node.get("last_report_at"))

        if last <= 0:
            node["last_report_at"] = float(boundary)
            if _float(node.get("report_start")) <= 0:
                node["report_start"] = float(boundary)
            self._write(data)
            return None

        if last == boundary:
            return None

        if last > boundary:
            # The clock moved backwards; start a clean window.
            node["last_report_at"] = float(boundary)
            node["report_start"] = float(boundary)
            node["report_messages"] = {}
            node["report_moderation"] = {}
            self._write(data)
            return None

        return self._report(node, last)

    def complete_report(
        self,
        guild_id: int,
        boundary: float,
        snapshot: ReportSnapshot,
    ) -> None:
        """Clear only the counts that were posted, keeping newer activity."""
        data = self._raw()
        node = self._node(data, guild_id)

        for field, counts in (
            ("report_messages", snapshot.messages),
            ("report_moderation", snapshot.moderation),
        ):
            current = node[field]
            for key, amount in counts.items():
                remaining = max(0, _int(current.get(key)) - max(0, int(amount)))
                if remaining:
                    current[key] = remaining
                else:
                    current.pop(key, None)

        node["last_report_at"] = float(boundary)
        node["report_start"] = float(boundary)
        self._write(data)

    def set_report_winner(self, guild_id: int, user_id: int) -> None:
        data = self._raw()
        node = self._node(data, guild_id)
        node["winner_id"] = int(user_id)
        self._write(data)


def book(bot: Any) -> QuotaBook:
    """One instance per client, cached on the bot object."""
    existing = getattr(bot, "_quota_book", None)
    if existing is None:
        existing = QuotaBook(bot.store)
        bot._quota_book = existing
    return existing


# --- tracking --------------------------------------------------------------


def is_staff(
    member: discord.Member | None,
    role_ids: set[int] | None = None,
) -> bool:
    if member is None or getattr(member, "bot", False):
        return False
    ids = set(role_ids) if role_ids is not None else set(settings.configured_staff_roles())
    if not ids:
        return False
    return any(getattr(role, "id", None) in ids for role in getattr(member, "roles", ()))


def _member_of(
    guild: discord.Guild, user: discord.abc.User | None
) -> discord.Member | None:
    if user is None:
        return None
    getter = getattr(guild, "get_member", None)
    if getter is not None:
        found = getter(user.id)
        if found is not None:
            return found
    return user if isinstance(user, discord.Member) else None


def record_message(bot: Any, message: discord.Message) -> bool:
    """Count one staff message. Never raises."""
    quota_on = settings.ENABLED and settings.MESSAGE_QUOTA_ENABLED
    report_on = report_settings.ENABLED
    if not quota_on and not report_on:
        return False

    guild = getattr(message, "guild", None)
    author = getattr(message, "author", None)
    if guild is None or author is None:
        return False
    if getattr(author, "bot", False) or getattr(message, "webhook_id", None) is not None:
        return False

    member = _member_of(guild, author)
    if not is_staff(member):
        return False

    content = getattr(message, "content", "") or ""
    if settings.MESSAGE_QUOTA_IGNORE_PREFIX and content.startswith(PREFIX):
        return False

    ignored = set(settings.MESSAGE_QUOTA_IGNORE_CHANNEL_IDS)
    if ignored:
        channel = getattr(message, "channel", None)
        ids = {getattr(channel, "id", None)}
        parent_id = getattr(channel, "parent_id", None)
        if parent_id is not None:
            ids.add(parent_id)
        if ids & ignored:
            return False

    minimum = max(0, _int(settings.MESSAGE_QUOTA_MIN_LENGTH))
    if len(content.strip()) < minimum:
        if not getattr(message, "attachments", ()) and not getattr(message, "stickers", ()):
            return False

    try:
        book(bot).add_message(
            guild.id,
            author.id,
            quota=quota_on,
            report=report_on,
        )
    except Exception:  # noqa: BLE001 - tracking must never break chat
        log.exception("quota: failed to record a message from %s", author.id)
        return False
    return True


def record_moderation(
    bot: Any,
    guild: discord.Guild,
    moderator: discord.abc.User | None,
    action: str,
) -> bool:
    """Count one successful moderation action. Never raises."""
    quota_on = settings.ENABLED and settings.MODERATION_QUOTA_ENABLED
    report_on = report_settings.ENABLED
    if not quota_on and not report_on:
        return False
    if guild is None or moderator is None or getattr(moderator, "bot", False):
        return False

    member = _member_of(guild, moderator) or moderator
    if not is_staff(member):  # type: ignore[arg-type]
        return False

    try:
        book(bot).add_moderation(
            guild.id,
            moderator.id,
            quota=quota_on,
            report=report_on,
        )
    except Exception:  # noqa: BLE001 - tracking must never break moderation
        log.exception("quota: failed to record %s by %s", action, moderator.id)
        return False

    log.debug("quota: counted %s by %s in %s", action, moderator.id, guild.name)
    return True


# --- checking --------------------------------------------------------------


def failures_for(
    guild: discord.Guild,
    snapshot: Snapshot,
    *,
    exempt_ids: set[int] | None = None,
) -> list[Failure]:
    role_ids = set(settings.configured_staff_roles())
    if not role_ids:
        return []
    if not settings.MESSAGE_QUOTA_ENABLED and not settings.MODERATION_QUOTA_ENABLED:
        return []

    exempt = exempt_ids or set()
    required_messages = max(0, _int(settings.MESSAGE_QUOTA_REQUIRED))
    required_moderation = max(0, _int(settings.MODERATION_QUOTA_REQUIRED))
    seen: set[int] = set()
    failures: list[Failure] = []

    for role_id in role_ids:
        role = guild.get_role(role_id)
        if role is None:
            continue
        for member in role.members:
            if member.bot or member.id in seen:
                continue
            seen.add(member.id)
            if member.id in exempt:
                continue

            messages = snapshot.message_count(member.id)
            moderation = snapshot.moderation_count(member.id)
            message_failed = (
                settings.MESSAGE_QUOTA_ENABLED and messages < required_messages
            )
            moderation_failed = (
                settings.MODERATION_QUOTA_ENABLED and moderation < required_moderation
            )
            if message_failed or moderation_failed:
                failures.append(
                    Failure(
                        member=member,
                        messages=messages,
                        moderation=moderation,
                        message_failed=message_failed,
                        moderation_failed=moderation_failed,
                    )
                )

    return failures


def _card(
    failure: Failure,
    guild: discord.Guild,
    start: float,
    end: float,
) -> discord.ui.LayoutView:
    lines = [
        f"Your staff activity in **{guild.name}** did not meet the requirement "
        f"for the period ending <t:{int(end)}:R>.",
    ]

    if settings.MESSAGE_QUOTA_ENABLED:
        required = max(0, _int(settings.MESSAGE_QUOTA_REQUIRED))
        icon = "warn" if failure.message_failed else "check"
        lines.append(ui.row(icon, "Messages", f"{failure.messages:,} / {required:,}"))
        lines.append(ui.progress(failure.messages, required))

    if settings.MODERATION_QUOTA_ENABLED:
        required = max(0, _int(settings.MODERATION_QUOTA_REQUIRED))
        icon = "warn" if failure.moderation_failed else "check"
        lines.append(ui.row(icon, "Moderation", f"{failure.moderation:,} / {required:,}"))
        lines.append(ui.progress(failure.moderation, required))

    lines.append(
        ui.row(
            "calendar",
            "Period",
            f"<t:{int(start)}:f> → <t:{int(end)}:f>",
        )
    )

    return ui.card(
        title=f"{E.warn} Staff quota missed",
        body="\n".join(lines),
        footer="Counts reset for the new period.",
        accent=theme.WARNING,
        thumbnail=failure.member.display_avatar.url,
    )


def _plain(
    failure: Failure,
    guild: discord.Guild,
    start: float,
    end: float,
) -> str:
    lines = [f"{E.warn} Staff quota missed in {guild.name}"]
    if settings.MESSAGE_QUOTA_ENABLED:
        required = max(0, _int(settings.MESSAGE_QUOTA_REQUIRED))
        lines.append(f"{E.message} Messages: {failure.messages:,} / {required:,}")
    if settings.MODERATION_QUOTA_ENABLED:
        required = max(0, _int(settings.MODERATION_QUOTA_REQUIRED))
        lines.append(f"{E.shield} Moderation: {failure.moderation:,} / {required:,}")
    lines.append(f"{E.calendar} Period ended <t:{int(end)}:R>")
    return "\n".join(lines)


async def notify_failures(
    guild: discord.Guild,
    failures: list[Failure],
    start: float,
    end: float,
) -> tuple[int, int]:
    sent = 0
    undelivered = 0

    for failure in failures:
        try:
            await failure.member.send(view=_card(failure, guild, start, end))
            sent += 1
            continue
        except discord.HTTPException:
            pass

        try:
            await failure.member.send(_plain(failure, guild, start, end))
            sent += 1
        except discord.HTTPException:
            undelivered += 1
            log.info("quota: DM to %s was not delivered", failure.member.id)

    return sent, undelivered


async def check_guild(bot: Any, guild: discord.Guild) -> tuple[int, int]:
    """Check a finished period for one guild. Returns (DMs sent, undelivered)."""
    if not settings.ENABLED:
        return 0, 0
    if not settings.MESSAGE_QUOTA_ENABLED and not settings.MODERATION_QUOTA_ENABLED:
        return 0, 0
    if not settings.configured_staff_roles():
        return 0, 0

    current_start, _ = period_bounds()
    snapshot = book(bot).roll_period(guild.id, current_start)
    if snapshot is None:
        return 0, 0

    # If the bot missed at least one whole period, the stored counts are only a
    # partial window. Reset silently instead of DMing from stale data.
    length = period_seconds()
    if current_start - (snapshot.period_start + length) >= length:
        log.info("quota: %s skipped a stale period", guild.name)
        return 0, 0

    end = snapshot.period_start + length
    on_break = breaks.book(bot).overlapping_user_ids(
        guild.id,
        snapshot.period_start,
        end,
    )
    failures = failures_for(guild, snapshot, exempt_ids=on_break)
    if not failures:
        log.info("quota: %s checked — everyone met the requirement", guild.name)
        return 0, 0

    for failure in failures:
        log.info(
            "quota: %s in %s missed — messages %d, moderation %d",
            failure.member.id,
            guild.name,
            failure.messages,
            failure.moderation,
        )

    if not settings.DM_ON_FAILURE:
        log.info(
            "quota: %s checked — %d staff missed (DMs off)",
            guild.name,
            len(failures),
        )
        return 0, 0

    sent, undelivered = await notify_failures(
        guild,
        failures,
        snapshot.period_start,
        end,
    )
    log.info(
        "quota: %s checked — %d missed, %d DM(s), %d undelivered",
        guild.name,
        len(failures),
        sent,
        undelivered,
    )
    return sent, undelivered
