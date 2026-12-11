from __future__ import annotations

import logging

import discord
from discord.ext import tasks

from bot.config import giveaways as settings
from bot.lib import giveaways

log = logging.getLogger("bot.giveaways.events")

_bot: discord.Client | None = None


@tasks.loop(seconds=30)
async def _sweep(bot: discord.Client) -> None:
    if not settings.ENABLED:
        return

    book = giveaways.book(bot)
    for item in book.missing_panels():
        try:
            await giveaways.repair_panel(bot, item)
        except Exception:  # noqa: BLE001 - one panel must not stop the rest
            log.exception("giveaway: panel repair failed for %s", item.message_id)

    for item in book.due():
        try:
            await giveaways.end_due(bot, item)
        except Exception:  # noqa: BLE001 - one giveaway must not stop the rest
            log.exception("giveaway: ending failed for %s", item.message_id)


@_sweep.before_loop
async def _before_sweep() -> None:
    if _bot is not None:
        await _bot.wait_until_ready()


async def on_ready() -> None:
    if _bot is None or not settings.ENABLED:
        return

    recovered = giveaways.book(_bot).recover_ending()
    if recovered:
        log.info("giveaway: recovered %d interrupted close(s)", recovered)

    if not _sweep.is_running():
        _sweep.start(_bot)


def setup(bot: discord.Client) -> None:
    global _bot
    _bot = bot
    bot.add_listener(on_ready, "on_ready")
