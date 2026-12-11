"""Audit-log attribution with target matching and bounded retries."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import discord

from bot.config import antinuke as settings

log = logging.getLogger("bot.antinuke.audit")


@dataclass(frozen=True, slots=True)
class AuditMatch:
    entry: discord.AuditLogEntry | None = None
    duplicate: bool = False
    error: str = ""

    @property
    def user_id(self) -> int:
        if self.entry is None:
            return 0
        return int(self.entry.user_id or 0)


def _entry_code(entry: discord.AuditLogEntry) -> str:
    target = entry.target
    code = getattr(target, "code", None)
    if code:
        return str(code)
    for diff in (entry.before, entry.after):
        value = getattr(diff, "code", None)
        if value:
            return str(value)
    return ""


class AuditResolver:
    """Fetch recent audit entries and consume each matching entry once."""

    def __init__(self) -> None:
        self._seen: set[int] = set()

    def _mark(self, entry_id: int) -> None:
        self._seen.add(entry_id)
        if len(self._seen) > 5000:
            self._seen = set(list(self._seen)[-2000:])

    @staticmethod
    def _matches(
        entry: discord.AuditLogEntry,
        *,
        at: float,
        target_id: int | None,
        target_code: str | None,
    ) -> bool:
        created = entry.created_at.timestamp()
        if abs(created - at) > settings.AUDIT_TOLERANCE_SECONDS:
            return False
        if target_id is not None:
            target = entry.target
            if int(getattr(target, "id", 0) or 0) != int(target_id):
                return False
        if target_code is not None:
            if _entry_code(entry) != str(target_code):
                return False
        return True

    async def resolve(
        self,
        guild: discord.Guild,
        action: discord.AuditLogAction,
        *,
        target_id: int | None = None,
        target_code: str | None = None,
        at: float | None = None,
        retries: int | None = None,
    ) -> AuditMatch:
        moment = time.time() if at is None else at
        attempts = max(1, settings.AUDIT_RETRIES if retries is None else retries)
        after = datetime.fromtimestamp(
            moment - settings.AUDIT_LOOKBACK_SECONDS,
            tz=timezone.utc,
        )
        duplicate = False

        for attempt in range(attempts):
            best: discord.AuditLogEntry | None = None
            best_delta = float("inf")
            try:
                async for entry in guild.audit_logs(
                    limit=50,
                    action=action,
                    after=after,
                    oldest_first=False,
                ):
                    if not self._matches(
                        entry,
                        at=moment,
                        target_id=target_id,
                        target_code=target_code,
                    ):
                        continue
                    if entry.id in self._seen:
                        duplicate = True
                        continue
                    delta = abs(entry.created_at.timestamp() - moment)
                    if delta < best_delta:
                        best = entry
                        best_delta = delta
            except discord.Forbidden:
                return AuditMatch(error="I need View Audit Log to attribute this action.")
            except discord.HTTPException as error:
                log.warning("antinuke: audit log fetch failed: %s", error)
            except Exception:  # noqa: BLE001 - attribution must not crash the event
                log.exception("antinuke: audit log matching crashed")
                return AuditMatch(error="Audit log matching failed.")

            if best is not None:
                self._mark(best.id)
                return AuditMatch(entry=best)

            if attempt + 1 < attempts:
                await asyncio.sleep(settings.AUDIT_RETRY_DELAY * (attempt + 1))

        if duplicate:
            return AuditMatch(duplicate=True)
        return AuditMatch(error="No matching audit-log entry was found.")
