from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import asdict, dataclass

import discord

from bot.lib.store import Store

NAMESPACE = "moderation:timers"

log = logging.getLogger("bot.timers")


@dataclass(slots=True)
class TimerJob:
    kind: str
    guild_id: int
    user_id: int
    role_id: int
    expires_at: float
    reason: str = ""


class TimerService:
    """Persistent role-release schedule, swept on an interval.

    The schedule file is re-read after every sweep so a job added while a
    sweep is awaiting the network is never overwritten and lost.
    """

    def __init__(self, bot: discord.Client, store: Store, *, interval: float = 15.0) -> None:
        self.bot = bot
        self.store = store
        self.interval = interval
        self._task: asyncio.Task[None] | None = None

    def pending(self) -> list[TimerJob]:
        raw = self.store.read(NAMESPACE, {"jobs": []}).get("jobs", [])
        jobs: list[TimerJob] = []
        for item in raw:
            try:
                jobs.append(TimerJob(**item))
            except TypeError:
                continue
        return jobs

    def _write(self, jobs: list[TimerJob]) -> None:
        self.store.write(NAMESPACE, {"jobs": [asdict(job) for job in jobs]})

    def schedule(self, job: TimerJob) -> None:
        jobs = self.pending()
        jobs = [
            existing
            for existing in jobs
            if not (
                existing.kind == job.kind
                and existing.guild_id == job.guild_id
                and existing.user_id == job.user_id
                and existing.role_id == job.role_id
            )
        ]
        jobs.append(job)
        self._write(jobs)
        log.info(
            "scheduled %s for user %s in guild %s at %s",
            job.kind,
            job.user_id,
            job.guild_id,
            time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(job.expires_at)),
        )

    def cancel(self, *, kind: str, guild_id: int, user_id: int) -> int:
        jobs = self.pending()
        keep = [
            job
            for job in jobs
            if not (job.kind == kind and job.guild_id == guild_id and job.user_id == user_id)
        ]
        removed = len(jobs) - len(keep)
        if removed:
            self._write(keep)
        return removed

    async def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._loop(), name="timer-sweeper")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def sweep_once(self) -> int:
        """Run one pass. Returns how many jobs were retired."""
        jobs = self.pending()
        if not jobs:
            return 0

        now = time.time()
        due = [job for job in jobs if job.expires_at <= now]
        if not due:
            return 0

        done: list[TimerJob] = []
        for job in due:
            try:
                if await self._expire(job):
                    done.append(job)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("timer job %s/%s crashed, will retry", job.kind, job.user_id)

        if not done:
            return 0

        # Re-read: new jobs may have been scheduled while the network calls ran.
        current = self.pending()
        keep = [job for job in current if job not in done]
        self._write(keep)
        return len(done)

    async def _loop(self) -> None:
        while True:
            try:
                await self.sweep_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("timer sweep failed")
            await asyncio.sleep(self.interval)

    async def _expire(self, job: TimerJob) -> bool:
        """True means the job is finished and can be deleted."""
        from bot.lib.modlog import log_action
        from bot.lib.notify import notify

        guild = self.bot.get_guild(job.guild_id)
        if guild is None:
            log.warning("timer guild %s is gone, dropping %s job", job.guild_id, job.kind)
            return True

        role = guild.get_role(job.role_id)
        if role is None:
            log.warning(
                "timer role %s missing in guild %s, dropping %s job for %s",
                job.role_id,
                job.guild_id,
                job.kind,
                job.user_id,
            )
            return True

        member = guild.get_member(job.user_id)
        if member is None:
            try:
                member = await guild.fetch_member(job.user_id)
            except discord.NotFound:
                log.info("timer member %s left guild %s, dropping job", job.user_id, job.guild_id)
                return True
            except discord.HTTPException:
                log.warning("timer member %s fetch failed, will retry", job.user_id)
                return False

        if role.id not in {held.id for held in member.roles}:
            log.info(
                "%s role already absent from %s, clearing job", job.kind, member.id
            )
            return True

        try:
            await member.remove_roles(role, reason=f"scheduled {job.kind} release")
        except discord.Forbidden:
            log.warning(
                "cannot remove %s role from %s: role order problem, will retry",
                job.kind,
                member.id,
            )
            return False
        except discord.HTTPException:
            log.warning("timer release failed for %s, will retry", member.id, exc_info=True)
            return False

        log.info("%s expired for %s in guild %s", job.kind, member.id, guild.id)

        action = "Break ended" if job.kind == "break" else f"{job.kind} expired"
        note = (
            "You can request another break when you need one."
            if job.kind == "break"
            else "released by timer"
        )
        try:
            await log_action(
                self.bot,
                action=action,
                guild=guild,
                target=member,
                reason=job.reason or "no reason given",
                note=note,
            )
        except Exception:
            log.exception("mod log write failed for %s/%s", job.kind, member.id)

        try:
            await notify(
                member,
                action=action,
                guild=guild,
                reason=job.reason or "no reason given",
                note=note,
            )
        except Exception:
            log.exception("expiry notice failed for %s/%s", job.kind, member.id)

        return True
