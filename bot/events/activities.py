"""Rotating custom status for the bot."""

from __future__ import annotations

import logging

import discord
from discord.ext import tasks

from bot.config import activities as settings

log = logging.getLogger("bot.activities.events")

_bot: discord.Client | None = None
_index = 0
_announced = False


@tasks.loop(seconds=settings.interval_seconds())
async def _rotate(bot: discord.Client) -> None:
    global _index, _announced

    if not settings.ENABLED:
        return

    items = settings.configured()
    if not items:
        return

    text = items[_index % len(items)]
    _index = (_index + 1) % len(items)

    if not _announced:
        _announced = True
        log.info("activities: showing %s", text)
    else:
        log.debug("activities: showing %s", text)

    try:
        await bot.change_presence(
            activity=discord.CustomActivity(name=settings.clip(text))
        )
    except Exception:  # noqa: BLE001 - one failed update must not stop rotation
        log.warning("activities: could not update presence", exc_info=True)


@_rotate.before_loop
async def _before_rotate() -> None:
    if _bot is not None:
        await _bot.wait_until_ready()


async def on_ready() -> None:
    if _bot is None or not settings.ENABLED:
        return
    if not _rotate.is_running():
        _rotate.start(_bot)


def setup(bot: discord.Client) -> None:
    global _bot
    _bot = bot
    bot.add_listener(on_ready, "on_ready")
