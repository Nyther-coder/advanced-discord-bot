from __future__ import annotations

import logging

import discord

from bot.config import boosts as settings
from bot.lib import boosts

log = logging.getLogger("bot.boosts.events")

_bot: discord.Client | None = None
_reported: set[int] = set()


async def _apply(member: discord.Member, count: int) -> None:
    try:
        added, removed = await boosts.reconcile_roles(member, count)
    except Exception:  # noqa: BLE001 - never break member updates over a reward
        log.exception("boosts: role update failed for %s", member)
        return

    if added or removed:
        log.info(
            "boosts: %s in %s at boost %d (+%d -%d)",
            member,
            member.guild.name if member.guild else "?",
            count,
            len(added),
            len(removed),
        )


async def on_member_update(
    before: discord.Member, after: discord.Member
) -> None:
    if _bot is None or not settings.ENABLED or after.bot:
        return

    was = before.premium_since
    now = after.premium_since

    if was is None and now is not None:
        count = boosts.book(_bot).increment(after.guild.id, after.id)
        await _apply(after, count)
    elif was is not None and now is None and settings.REMOVE_ON_UNBOOST:
        await _apply(after, 0)


async def on_member_join(member: discord.Member) -> None:
    if _bot is None or not settings.ENABLED or member.bot:
        return
    if member.premium_since is None:
        return

    book = boosts.book(_bot)
    count = max(1, book.count(member.guild.id, member.id))
    book.set_count(member.guild.id, member.id, count)
    await _apply(member, count)


async def on_ready() -> None:
    if _bot is None or not settings.ENABLED:
        return

    for guild in _bot.guilds:
        if guild.id not in _reported:
            _reported.add(guild.id)
            for level, role_id, reason in boosts.reward_issues(guild):
                log.warning(
                    "boosts: reward for boost %d is unusable — %s",
                    level,
                    reason,
                )

        book = boosts.book(_bot)
        for member in guild.premium_subscribers:
            count = max(1, book.count(guild.id, member.id))
            book.set_count(guild.id, member.id, count)
            await _apply(member, count)


def setup(bot: discord.Client) -> None:
    global _bot
    _bot = bot
    bot.add_listener(on_member_update, "on_member_update")
    bot.add_listener(on_member_join, "on_member_join")
    bot.add_listener(on_ready, "on_ready")
