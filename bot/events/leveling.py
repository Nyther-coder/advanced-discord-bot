from __future__ import annotations

import logging
import random
import time

import discord
from discord.ext import tasks

from bot.config import PREFIX, theme
from bot.config import leveling as settings
from bot.lib import emoji, leveling, ui

E = emoji.E

log = logging.getLogger("bot.leveling.events")

_bot: discord.Client | None = None

# (guild_id, user_id) -> monotonic timestamp of the last XP drop.
_last_xp: dict[tuple[int, int], float] = {}
_PRUNE_AT = 10_000


def _mode(bot: discord.Client) -> str:
    return getattr(getattr(bot, "settings", None), "ui_mode", theme.DEFAULT_UI_MODE)


def _eligible(message: discord.Message) -> bool:
    if not settings.ENABLED or message.guild is None:
        return False
    if message.author.bot or message.webhook_id is not None:
        return False
    if message.channel.id in settings.IGNORE_CHANNEL_IDS:
        return False
    if settings.IGNORE_PREFIX_COMMANDS and message.content.startswith(PREFIX):
        return False
    if settings.IGNORE_ROLE_IDS and any(
        role.id in settings.IGNORE_ROLE_IDS for role in getattr(message.author, "roles", ())
    ):
        return False
    text = message.content.strip()
    return bool(message.attachments) or len(text) >= settings.MIN_MESSAGE_LENGTH


def _message_xp(message: discord.Message) -> int:
    amount = random.randint(settings.XP_MIN, max(settings.XP_MIN, settings.XP_MAX))
    if message.attachments:
        amount += settings.BONUS_ATTACHMENT_XP
    if message.reference is not None:
        amount += settings.BONUS_REPLY_XP
    return amount


def _cooling_down(guild_id: int, user_id: int) -> bool:
    now = time.monotonic()
    key = (guild_id, user_id)
    last = _last_xp.get(key, 0.0)
    if now - last < settings.MESSAGE_COOLDOWN_SECONDS:
        return True

    _last_xp[key] = now
    if len(_last_xp) > _PRUNE_AT:
        cutoff = now - max(settings.MESSAGE_COOLDOWN_SECONDS * 2, 300)
        for stale, stamp in list(_last_xp.items()):
            if stamp < cutoff:
                _last_xp.pop(stale, None)
    return False


def _announce_channel(
    bot: discord.Client,
    guild: discord.Guild,
    origin: discord.abc.Messageable | None,
) -> discord.abc.Messageable | None:
    if settings.ANNOUNCE_CHANNEL_ID:
        configured = bot.get_channel(settings.ANNOUNCE_CHANNEL_ID)
        if (
            isinstance(configured, discord.abc.Messageable)
            and getattr(configured, "guild", None) is not None
            and configured.guild.id == guild.id
        ):
            return configured
    if origin is not None:
        return origin
    return guild.system_channel


async def _announce(
    bot: discord.Client,
    guild: discord.Guild,
    origin: discord.abc.Messageable | None,
    member: discord.Member,
    award: leveling.Award,
    added: list[discord.Role],
) -> None:
    if not settings.ANNOUNCE_LEVEL_UP:
        return

    channel = _announce_channel(bot, guild, origin)
    if channel is None:
        return

    into, needed = leveling.progress(award.xp)
    lines = [f"{member.mention} reached **Level {award.level_after}**."]
    position, total = leveling.book(bot).rank(guild.id, member.id)
    if position:
        lines.append(ui.row("number", "Rank", f"#{position} of {total}"))
    if added:
        lines.append(ui.row("gift", "Reward", " ".join(role.mention for role in added)))
    if needed:
        lines.append(ui.row("up", "Next level", f"{into:,} / {needed:,} XP"))
    else:
        lines.append(f"{E.crown} **Max level reached.**")

    widget = ui.panel(
        _mode(bot),
        title=f"{E.levelup} Level up",
        body="\n".join(lines),
        footer=guild.name,
        accent=theme.SUCCESS,
        thumbnail=member.display_avatar.url,
    )
    try:
        if isinstance(widget, discord.Embed):
            await channel.send(embed=widget)
        else:
            await channel.send(view=widget)
    except discord.HTTPException:
        log.debug("leveling: could not announce in %s", guild.name)


async def _level_up(
    bot: discord.Client,
    guild: discord.Guild,
    origin: discord.abc.Messageable | None,
    member: discord.Member,
    award: leveling.Award,
) -> None:
    added, _ = await leveling.reconcile_roles(member, award.level_after)
    await _announce(bot, guild, origin, member, award, added)


async def on_message(message: discord.Message) -> None:
    if _bot is None or not _eligible(message):
        return

    guild = message.guild
    author = message.author
    assert guild is not None
    if not isinstance(author, discord.Member):
        found = guild.get_member(author.id)
        if found is None:
            return
        author = found

    if _cooling_down(guild.id, author.id):
        return

    award = leveling.book(_bot).award(
        guild.id,
        author.id,
        _message_xp(message),
        messages=1,
    )
    if not award.leveled_up:
        return

    try:
        await _level_up(_bot, guild, message.channel, author, award)
    except Exception:  # noqa: BLE001 - never break chat over a reward
        log.exception("leveling: level-up handling failed for %s", author)


@tasks.loop(minutes=1)
async def _voice_tick(bot: discord.Client) -> None:
    if not settings.ENABLED or settings.VOICE_XP_PER_MINUTE <= 0:
        return

    for guild in bot.guilds:
        afk_channel = guild.afk_channel
        for channel in guild.voice_channels:
            if (
                settings.VOICE_IGNORE_AFK_CHANNEL
                and afk_channel is not None
                and channel.id == afk_channel.id
            ):
                continue

            for member in channel.members:
                state = member.voice
                if member.bot or state is None:
                    continue
                if state.afk or state.deaf or state.self_deaf or state.mute or state.self_mute:
                    continue

                award = leveling.book(bot).award(
                    guild.id,
                    member.id,
                    settings.VOICE_XP_PER_MINUTE,
                    voice_seconds=60,
                )
                if not award.leveled_up:
                    continue
                try:
                    await _level_up(bot, guild, None, member, award)
                except Exception:  # noqa: BLE001
                    log.exception("leveling: voice level-up failed for %s", member)


@_voice_tick.before_loop
async def _before_voice_tick() -> None:
    if _bot is not None:
        await _bot.wait_until_ready()


async def on_member_join(member: discord.Member) -> None:
    """Restore earned reward roles when a member rejoins."""
    if _bot is None or not settings.ENABLED or member.bot:
        return
    profile = leveling.book(_bot).profile(member.guild.id, member.id)
    if profile["level"] <= 0:
        return
    try:
        await leveling.reconcile_roles(member, profile["level"])
    except Exception:  # noqa: BLE001
        log.exception("leveling: rejoin role sync failed for %s", member)


async def on_ready() -> None:
    if _bot is None:
        return
    if settings.ENABLED and not _voice_tick.is_running():
        _voice_tick.start(_bot)


def setup(bot: discord.Client) -> None:
    global _bot
    _bot = bot
    bot.add_listener(on_message, "on_message")
    bot.add_listener(on_member_join, "on_member_join")
    bot.add_listener(on_ready, "on_ready")
