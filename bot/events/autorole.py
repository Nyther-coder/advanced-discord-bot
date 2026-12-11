from __future__ import annotations

import asyncio
import logging

import discord
from discord.ext import tasks

from bot.config import autorole as settings
from bot.lib import autorole

log = logging.getLogger("bot.autorole.events")

_bot: discord.Client | None = None
_started = False


@tasks.loop(seconds=settings.HEARTBEAT_SECONDS)
async def _heartbeat(bot: discord.Client) -> None:
    autorole.save_heartbeat(bot.store)  # type: ignore[attr-defined]


@_heartbeat.before_loop
async def _before_heartbeat() -> None:
    if _bot is not None:
        await _bot.wait_until_ready()


async def on_member_join(member: discord.Member) -> None:
    if _bot is None:
        return
    try:
        added = await autorole.apply(member, _bot.store)
    except discord.Forbidden:
        log.warning("autorole: missing permission in %s", member.guild.name)
        return
    except discord.HTTPException:
        log.exception("autorole: failed for %s", member)
        return
    except Exception:  # noqa: BLE001
        log.exception("autorole: unexpected failure for %s", member)
        return

    if added:
        log.info(
            "autorole: gave %d role(s) to %s in %s",
            added,
            member,
            member.guild.name,
        )


async def on_ready() -> None:
    global _started
    if _started or _bot is None:
        return
    _started = True

    if not _heartbeat.is_running():
        _heartbeat.start(_bot)

    _bot.loop.create_task(_catch_up(_bot))  # type: ignore[union-attr]


async def _catch_up(bot: discord.Client) -> None:
    try:
        await bot.wait_until_ready()
    except asyncio.CancelledError:
        return

    last = autorole.last_online(bot.store)  # type: ignore[attr-defined]
    if last is None:
        log.info("autorole: no previous heartbeat, skipping catch-up")
        return

    cutoff = last - settings.CATCHUP_BUFFER_SECONDS
    total = 0
    for guild in bot.guilds:
        total += await autorole.catch_up(guild, bot.store, cutoff)  # type: ignore[attr-defined]
        await asyncio.sleep(0.5)

    log.info("autorole: catch-up finished, %d role(s) added", total)


def setup(bot: discord.Client) -> None:
    global _bot
    _bot = bot
    bot.add_listener(on_member_join, "on_member_join")
    bot.add_listener(on_ready, "on_ready")
