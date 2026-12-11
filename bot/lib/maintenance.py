"""Weekly cleanup for disposable local data.

The bot keeps a lot of small JSON documents. Most of it is useful forever
(levels, cases, tickets), but finished giveaways, old logs, stale invite
records, and closed applications slowly add up. This module sweeps those on a
seven-day interval and leaves the essential documents untouched.
"""

from __future__ import annotations

import asyncio
import base64
import gzip
import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bot.config import antinuke as antinuke_settings
from bot.config import maintenance as settings
from bot.config import tickets as ticket_settings
from bot.lib import afk, giveaways, warns
from bot.lib import media

NAMESPACE = "meta:maintenance"
DAY = 86_400
log = logging.getLogger("bot.maintenance")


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


def _bytes(value: int) -> str:
    amount = float(max(0, value))
    for unit in ("B", "KB", "MB", "GB"):
        if amount < 1024 or unit == "GB":
            return f"{amount:.1f} {unit}" if unit != "B" else f"{amount:.0f} B"
        amount /= 1024
    return f"{amount:.1f} GB"


@dataclass(slots=True)
class CleanupReport:
    log_files: int = 0
    giveaways: int = 0
    appeals: int = 0
    applications: int = 0
    invites: int = 0
    breaks: int = 0
    warns: int = 0
    afk: int = 0
    counters: int = 0
    incidents: int = 0
    deleted: int = 0
    snapshots: int = 0
    transcripts: int = 0
    temp_files: int = 0
    bytes_freed: int = 0
    snapshot_before: int = 0
    snapshot_after: int = 0

    def summary(self) -> str:
        parts = [
            f"logs={self.log_files}",
            f"giveaways={self.giveaways}",
            f"appeals={self.appeals}",
            f"applications={self.applications}",
            f"invites={self.invites}",
            f"breaks={self.breaks}",
            f"warns={self.warns}",
            f"afk={self.afk}",
            f"counters={self.counters}",
            f"incidents={self.incidents}",
            f"deleted={self.deleted}",
            f"snapshots={self.snapshots}",
            f"transcripts={self.transcripts}",
            f"temp={self.temp_files}",
            f"freed={_bytes(self.bytes_freed)}",
        ]
        return ", ".join(parts)


class MaintenanceService:
    """Run one cleanup at startup (if due) and then every seven days."""

    def __init__(self, bot: Any, *, interval_days: int | None = None) -> None:
        self.bot = bot
        self.store = bot.store
        days = settings.INTERVAL_DAYS if interval_days is None else interval_days
        self.interval = max(3600, int(days) * DAY)
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    async def start(self) -> None:
        if not settings.ENABLED or self._task is not None:
            return
        self._task = asyncio.create_task(self._loop(), name="storage-maintenance")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    async def run_if_due(self) -> CleanupReport | None:
        last = self._last_run()
        if last and time.time() - last < self.interval:
            return None
        return await self.run_once()

    async def run_once(self) -> CleanupReport:
        async with self._lock:
            report = await asyncio.to_thread(self._sweep)
            self.store.write(
                NAMESPACE,
                {
                    "last_run": time.time(),
                    "runs": self._runs() + 1,
                    "summary": report.summary(),
                },
            )
            log.info("maintenance: %s", report.summary())
            return report

    def _state(self) -> dict[str, Any]:
        raw = self.store.read(NAMESPACE, {})
        return raw if isinstance(raw, dict) else {}

    def _last_run(self) -> float:
        return max(0.0, _float(self._state().get("last_run")))

    def _runs(self) -> int:
        return max(0, _int(self._state().get("runs")))

    async def _loop(self) -> None:
        if settings.RUN_ON_START:
            try:
                await self.run_if_due()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("maintenance: startup sweep failed")
        while True:
            await asyncio.sleep(self.interval)
            try:
                await self.run_if_due()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("maintenance: weekly sweep failed")

    # --- sweep ------------------------------------------------------------

    def _sweep(self) -> CleanupReport:
        report = CleanupReport()
        now = time.time()
        self._prune_logs(report, now)
        self._prune_giveaways(report, now)
        self._prune_appeals(report, now)
        self._prune_applications(report, now)
        self._prune_invites(report, now)
        self._prune_breaks(report, now)
        self._prune_warns(report)
        self._prune_afk(report)
        self._prune_counters(report, now)
        self._prune_incidents(report, now)
        self._compact_snapshots(report)
        self._compress_transcripts(report, now)
        self._prune_temp_files(report, now)
        return report

    def _data_dir(self) -> Path | None:
        config = getattr(self.bot, "settings", None)
        return config.data_dir if config is not None else None

    def _prune_logs(self, report: CleanupReport, now: float) -> None:
        config = getattr(self.bot, "settings", None)
        if config is None:
            return
        logs = config.logs_dir
        if not logs.exists():
            return
        for path in logs.iterdir():
            if not path.is_file():
                continue
            if not path.name.startswith(("bot-", "errors-", "audit-")):
                continue
            retention = (
                settings.AUDIT_RETENTION_DAYS
                if path.name.startswith("audit-")
                else settings.LOG_RETENTION_DAYS
            )
            if retention <= 0:
                continue
            try:
                stat = path.stat()
                if stat.st_mtime >= now - retention * DAY:
                    continue
                path.unlink()
            except OSError:
                continue
            report.log_files += 1
            report.bytes_freed += stat.st_size

    def _prune_giveaways(self, report: CleanupReport, now: float) -> None:
        try:
            giveaways.prune_builders(self.bot)
        except Exception:
            log.exception("maintenance: giveaway builder prune failed")

        if settings.GIVEAWAY_RETENTION_DAYS <= 0:
            return
        cutoff = now - settings.GIVEAWAY_RETENTION_DAYS * DAY

        def apply(data: dict[str, Any]) -> bool:
            items = data.get("items")
            if not isinstance(items, dict):
                return False
            stale: list[str] = []
            for key, item in items.items():
                if not isinstance(item, dict):
                    stale.append(key)
                    continue
                if item.get("status") != giveaways.ENDED:
                    continue
                when = (
                    _float(item.get("ended_at"))
                    or _float(item.get("ends_at"))
                    or _float(item.get("created_at"))
                )
                if when and when < cutoff:
                    stale.append(key)
            for key in stale:
                items.pop(key, None)
            report.giveaways += len(stale)
            return bool(stale)

        self.store.mutate("giveaways:items", {"items": {}}, apply)

    def _prune_appeals(self, report: CleanupReport, now: float) -> None:
        if settings.APPEAL_RETENTION_DAYS <= 0:
            return
        cutoff = now - settings.APPEAL_RETENTION_DAYS * DAY

        def apply(data: dict[str, Any]) -> bool:
            appeals = data.get("appeals")
            if not isinstance(appeals, dict):
                return False
            stale: list[str] = []
            for key, item in appeals.items():
                if not isinstance(item, dict):
                    stale.append(key)
                    continue
                if item.get("status") == "pending":
                    continue
                when = _float(item.get("reviewed_at")) or _float(item.get("created_at"))
                if when and when < cutoff:
                    stale.append(key)
            for key in stale:
                appeals.pop(key, None)
            report.appeals += len(stale)
            return bool(stale)

        self.store.mutate("jail_appeals:data", {}, apply)

    def _prune_applications(self, report: CleanupReport, now: float) -> None:
        if settings.APPLICATION_RETENTION_DAYS <= 0:
            return
        cutoff = now - settings.APPLICATION_RETENTION_DAYS * DAY
        active = {"pending", "in_progress", "complete"}

        def apply(data: dict[str, Any]) -> bool:
            applications = data.get("applications")
            if not isinstance(applications, dict):
                return False
            stale: list[str] = []
            for key, item in applications.items():
                if not isinstance(item, dict):
                    stale.append(key)
                    continue
                if item.get("status") in active:
                    continue
                when = (
                    _float(item.get("reviewed_at"))
                    or _float(item.get("submitted_at"))
                    or _float(item.get("completed_at"))
                    or _float(item.get("updated_at"))
                    or _float(item.get("created_at"))
                )
                if when and when < cutoff:
                    stale.append(key)
            for key in stale:
                applications.pop(key, None)
            report.applications += len(stale)
            return bool(stale)

        self.store.mutate("staff_apps:data", {}, apply)

    def _prune_invites(self, report: CleanupReport, now: float) -> None:
        if settings.INVITE_LEAVE_RETENTION_DAYS <= 0:
            return
        cutoff = now - settings.INVITE_LEAVE_RETENTION_DAYS * DAY

        def apply(data: dict[str, Any]) -> bool:
            guilds = data.get("guilds")
            if not isinstance(guilds, dict):
                return False
            removed = 0
            for guild in guilds.values():
                if not isinstance(guild, dict):
                    continue
                members = guild.get("members")
                if not isinstance(members, dict):
                    continue
                stale = [
                    key
                    for key, record in members.items()
                    if not isinstance(record, dict)
                    or (
                        _float(record.get("left_at")) > 0
                        and _float(record.get("left_at")) < cutoff
                    )
                ]
                for key in stale:
                    members.pop(key, None)
                removed += len(stale)
            report.invites += removed
            return bool(removed)

        self.store.mutate("invites:data", {}, apply)

    def _prune_breaks(self, report: CleanupReport, now: float) -> None:
        if settings.BREAK_RETENTION_DAYS <= 0:
            return
        cutoff = now - settings.BREAK_RETENTION_DAYS * DAY

        def apply(data: dict[str, Any]) -> bool:
            guilds = data.get("guilds")
            if not isinstance(guilds, dict):
                return False
            removed = 0
            for guild in guilds.values():
                if not isinstance(guild, dict):
                    continue
                records = guild.get("records")
                if not isinstance(records, list):
                    continue
                keep = []
                for item in records:
                    if not isinstance(item, dict):
                        continue
                    ended = _float(item.get("ended_at")) or _float(item.get("ends_at"))
                    if ended and ended < cutoff:
                        removed += 1
                        continue
                    keep.append(item)
                guild["records"] = keep
            report.breaks += removed
            return bool(removed)

        self.store.mutate("staff:breaks", {"guilds": {}}, apply)

    def _prune_warns(self, report: CleanupReport) -> None:
        try:
            report.warns += warns.WarnBook(self.bot.store).prune()
        except Exception:
            log.exception("maintenance: warning prune failed")

    def _prune_afk(self, report: CleanupReport) -> None:
        try:
            report.afk += afk.book(self.bot).prune()
        except Exception:
            log.exception("maintenance: AFK prune failed")

    def _prune_counters(self, report: CleanupReport, now: float) -> None:
        cutoff = now - max(60, antinuke_settings.WINDOW_SECONDS * 2)

        def apply(data: dict[str, Any]) -> bool:
            guilds = data.get("guilds")
            if not isinstance(guilds, dict):
                return False
            removed = 0
            for guild in guilds.values():
                if not isinstance(guild, dict):
                    continue
                for trigger in list(guild):
                    buckets = guild.get(trigger)
                    if not isinstance(buckets, dict):
                        continue
                    for user_id in list(buckets):
                        bucket = buckets.get(user_id)
                        if not isinstance(bucket, dict):
                            buckets.pop(user_id, None)
                            removed += 1
                            continue
                        events = [
                            item
                            for item in bucket.get("events", [])
                            if isinstance(item, dict)
                            and _float(item.get("at")) >= cutoff
                        ]
                        if events:
                            bucket["events"] = events
                            continue
                        buckets.pop(user_id, None)
                        removed += 1
                    if not buckets:
                        guild.pop(trigger, None)
            report.counters += removed
            return bool(removed)

        self.store.mutate("security:antinuke:counters", {"guilds": {}}, apply)

    def _prune_incidents(self, report: CleanupReport, now: float) -> None:
        retention = antinuke_settings.DELETED_RETENTION_DAYS
        if retention <= 0:
            return
        cutoff = now - retention * DAY

        def apply_incidents(data: dict[str, Any]) -> bool:
            guilds = data.get("guilds")
            if not isinstance(guilds, dict):
                return False
            removed = 0
            for guild_id, records in list(guilds.items()):
                if not isinstance(records, dict):
                    guilds.pop(guild_id, None)
                    removed += 1
                    continue
                stale = [
                    key
                    for key, value in records.items()
                    if not isinstance(value, dict)
                    or _float(value.get("created_at")) < cutoff
                ]
                for key in stale:
                    records.pop(key, None)
                removed += len(stale)
                if not records:
                    guilds.pop(guild_id, None)
            report.incidents += removed
            return bool(removed)

        self.store.mutate("security:antinuke:incidents", {"guilds": {}}, apply_incidents)

        def apply_deleted(data: dict[str, Any]) -> bool:
            guilds = data.get("guilds")
            if not isinstance(guilds, dict):
                return False
            removed = 0
            changed = 0
            for guild in guilds.values():
                if not isinstance(guild, list):
                    continue
                keep = []
                for record in guild:
                    if not isinstance(record, dict):
                        removed += 1
                        continue
                    if _float(record.get("created_at")) < cutoff:
                        removed += 1
                        continue
                    if self._compact_emoji_payload(record.get("payload")):
                        changed += 1
                    keep.append(record)
                guild[:] = keep[-antinuke_settings.SNAPSHOT_LIMIT :]
            report.deleted += removed
            report.snapshots += changed
            return bool(removed or changed)

        self.store.mutate("security:antinuke:deleted", {"guilds": {}}, apply_deleted)

    def _compact_emoji_payload(self, payload: object) -> bool:
        if not isinstance(payload, dict):
            return False
        image = payload.get("image")
        if not isinstance(image, str) or not image:
            return False
        if settings.SNAPSHOT_DROP_EMOJI_IMAGES:
            payload["image"] = ""
            payload.pop("image_format", None)
            payload.pop("image_animated", None)
            return True
        if not settings.SNAPSHOT_EMOJI_COMPRESSION:
            return False
        if payload.get("image_format") == "webp":
            return False
        try:
            raw = base64.b64decode(image)
        except (ValueError, TypeError):
            return False
        compact = media.compress(
            raw,
            max_edge=antinuke_settings.EMOJI_MAX_EDGE,
            quality=antinuke_settings.EMOJI_WEBP_QUALITY,
            animated_quality=antinuke_settings.EMOJI_ANIMATED_QUALITY,
        )
        if (
            compact is None
            or len(compact.data) >= len(raw)
            or len(compact.data) > antinuke_settings.EMOJI_MAX_BYTES
        ):
            return False
        payload["image"] = base64.b64encode(compact.data).decode("ascii")
        payload["image_format"] = "webp"
        payload["image_animated"] = compact.animated
        return True

    def _compact_snapshots(self, report: CleanupReport) -> None:
        if not settings.SNAPSHOT_EMOJI_COMPRESSION and not settings.SNAPSHOT_DROP_EMOJI_IMAGES:
            return
        def apply(data: dict[str, Any]) -> bool:
            guilds = data.get("guilds")
            if not isinstance(guilds, dict):
                return False
            before = len(json.dumps(data, ensure_ascii=False))
            changed = 0
            for snapshot in guilds.values():
                if not isinstance(snapshot, dict):
                    continue
                emojis = snapshot.get("emojis")
                if not isinstance(emojis, list):
                    continue
                for item in emojis:
                    if self._compact_emoji_payload(item):
                        changed += 1
            if not changed:
                return False
            after = len(json.dumps(data, ensure_ascii=False))
            report.snapshots += changed
            report.snapshot_before += before
            report.snapshot_after += after
            report.bytes_freed += max(0, before - after)
            return True

        self.store.mutate("security:antinuke:snapshots", {"guilds": {}}, apply)

    def _compress_transcripts(self, report: CleanupReport, now: float) -> None:
        data_dir = self._data_dir()
        if data_dir is None:
            return
        root = data_dir / "transcripts"
        if not root.exists():
            return
        retention = settings.TRANSCRIPT_RETENTION_DAYS
        cutoff = now - retention * DAY if retention > 0 else 0.0
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            try:
                stat = path.stat()
                if cutoff and stat.st_mtime < cutoff:
                    path.unlink()
                    report.transcripts += 1
                    report.bytes_freed += stat.st_size
                    continue
                if path.suffix != ".html":
                    continue
                if not ticket_settings.TRANSCRIPT_LOCAL_GZIP:
                    continue
                packed = gzip.compress(
                    path.read_bytes(),
                    compresslevel=max(1, min(9, int(ticket_settings.TRANSCRIPT_GZIP_LEVEL))),
                    mtime=0,
                )
                if len(packed) >= stat.st_size:
                    continue
                target = path.with_name(f"{path.name}.gz")
                target.write_bytes(packed)
                path.unlink()
                report.transcripts += 1
                report.bytes_freed += stat.st_size - len(packed)
            except OSError:
                continue

    def _prune_temp_files(self, report: CleanupReport, now: float) -> None:
        data_dir = self._data_dir()
        if data_dir is None:
            return
        corrupt_cutoff = now - settings.CORRUPT_RETENTION_DAYS * DAY
        temp_cutoff = now - settings.TEMP_RETENTION_HOURS * 3600
        for path in (data_dir / "store").glob("*"):
            if not path.is_file():
                continue
            try:
                stat = path.stat()
                if path.suffix == ".corrupt" and stat.st_mtime < corrupt_cutoff:
                    path.unlink()
                    report.temp_files += 1
                    report.bytes_freed += stat.st_size
                elif path.suffix == ".tmp" and stat.st_mtime < temp_cutoff:
                    path.unlink()
                    report.temp_files += 1
                    report.bytes_freed += stat.st_size
            except OSError:
                continue
