from __future__ import annotations

import logging

import discord

from bot.config import breaks as settings
from bot.core.timers import TimerJob
from bot.lib import breaks

log = logging.getLogger("bot.breaks.events")

_bot: discord.Client | None = None


async def on_ready() -> None:
    """Re-arm automatic role removal after a restart or missed schedule."""
    bot = _bot
    if bot is None or not settings.ENABLED:
        return

    timer_service = getattr(bot, "timers", None)
    if timer_service is None:
        return

    pending = {
        (job.kind, job.guild_id, job.user_id, job.role_id)
        for job in timer_service.pending()
    }
    restored = 0

    for guild in bot.guilds:
        for record in breaks.book(bot).active_for(guild.id):
            role = guild.get_role(record.role_id)
            if role is None:
                log.warning(
                    "breaks: active break for %s has missing role %s",
                    record.user_id,
                    record.role_id,
                )
                continue
            key = ("break", guild.id, record.user_id, record.role_id)
            if key in pending:
                continue
            timer_service.schedule(
                TimerJob(
                    kind="break",
                    guild_id=guild.id,
                    user_id=record.user_id,
                    role_id=record.role_id,
                    expires_at=record.ends_at,
                    reason=record.reason,
                )
            )
            restored += 1

    if restored:
        log.info("breaks: restored %d automatic end(s)", restored)


def setup(bot: discord.Client) -> None:
    global _bot
    _bot = bot
    bot.add_listener(on_ready, "on_ready")
