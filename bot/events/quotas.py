from __future__ import annotations

import logging

import discord
from discord.ext import tasks

from bot.config import quotas as settings
from bot.lib import quotas

log = logging.getLogger("bot.quotas.events")

_bot: discord.Client | None = None
_warned = False


@tasks.loop(minutes=1)
async def _tick(bot: discord.Client) -> None:
    if not settings.ENABLED:
        return
    if not settings.configured_staff_roles():
        return

    for guild in bot.guilds:
        try:
            await quotas.check_guild(bot, guild)
        except Exception:  # noqa: BLE001 - one guild must not stop the rest
            log.exception("quota: check failed for %s", guild.name)


@_tick.before_loop
async def _before_tick() -> None:
    if _bot is not None:
        await _bot.wait_until_ready()


async def on_message(message: discord.Message) -> None:
    if _bot is None:
        return
    quotas.record_message(_bot, message)


async def on_ready() -> None:
    global _warned
    if _bot is None:
        return

    if settings.ENABLED and not settings.configured_staff_roles() and not _warned:
        _warned = True
        log.warning("quota: no staff roles configured; tracking is idle")

    if settings.ENABLED and not _tick.is_running():
        _tick.start(_bot)


def setup(bot: discord.Client) -> None:
    global _bot
    _bot = bot
    bot.add_listener(on_message, "on_message")
    bot.add_listener(on_ready, "on_ready")
