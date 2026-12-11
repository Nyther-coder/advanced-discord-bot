from __future__ import annotations

import logging

import discord
from discord.ext import tasks

from bot.config import staff_report as settings
from bot.lib import staff_report

log = logging.getLogger("bot.staff_report.events")

_bot: discord.Client | None = None
_warned = False


@tasks.loop(minutes=1)
async def _tick(bot: discord.Client) -> None:
    if not settings.ENABLED:
        return

    boundary = staff_report.report_boundary()
    for guild in bot.guilds:
        try:
            await staff_report.publish_report(bot, guild, boundary)
        except Exception:  # noqa: BLE001 - one guild must not stop the rest
            log.exception("staff report: failed for %s", guild.name)


@_tick.before_loop
async def _before_tick() -> None:
    if _bot is not None:
        await _bot.wait_until_ready()


async def on_ready() -> None:
    global _warned
    if _bot is None or not settings.ENABLED:
        return

    if not _warned and not settings.CHANNEL_ID:
        _warned = True
        log.warning("staff report: CHANNEL_ID is 0; report is idle")

    if not _tick.is_running():
        _tick.start(_bot)


def setup(bot: discord.Client) -> None:
    global _bot
    _bot = bot
    bot.add_listener(on_ready, "on_ready")
