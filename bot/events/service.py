from __future__ import annotations

import logging

import discord
from discord.ext import tasks

from bot.config import service as settings
from bot.lib import service, tickets

log = logging.getLogger("bot.service.events")

_bot: discord.Client | None = None
_warned = False


def _member_of(
    guild: discord.Guild,
    user: discord.abc.User,
) -> discord.Member | None:
    member = guild.get_member(user.id)
    if member is not None:
        return member
    return user if isinstance(user, discord.Member) else None


async def _handle_vouch(
    bot: discord.Client,
    message: discord.Message,
    guild: discord.Guild,
) -> None:
    if not service.is_vouch_phrase(message.content):
        return

    member = _member_of(guild, message.author)
    if member is None:
        return

    book = tickets.book(bot)
    pending = book.pending_vouch_for(guild.id, member.id)
    if not pending:
        log.info(
            "service: vouch phrase from %s with no service waiting for a vouch",
            member.id,
        )
        return

    # One phrase vouches for the oldest waiting service. If the customer has
    # another service waiting, they can repeat the phrase after this one closes.
    ticket = pending[0]
    closed, problem = await service.complete_vouch(
        bot,
        guild,
        ticket,
        member,
    )
    if problem:
        log.info(
            "service: vouch for ticket #%s was not completed: %s",
            ticket.id,
            problem,
        )
        return

    if closed is not None:
        try:
            await message.add_reaction("✅")
        except discord.HTTPException:
            pass


async def _track_service_staff(
    bot: discord.Client,
    message: discord.Message,
    guild: discord.Guild,
) -> None:
    channel_id = getattr(message.channel, "id", 0)
    if channel_id <= 0:
        return

    # Ticket channels carry their record in the topic. This keeps ordinary
    # server messages from reading the ticket store on every line.
    topic = getattr(message.channel, "topic", "") or ""
    if "Ticket #" not in topic or tickets.SERVICE.label not in topic:
        return

    book = tickets.book(bot)
    ticket = book.open_at_channel(guild.id, channel_id)
    if ticket is None or ticket.kind != tickets.SERVICE.key:
        return
    if message.author.id == ticket.user_id:
        return

    member = _member_of(guild, message.author)
    if member is None:
        return

    config = book.config(guild.id)
    if not tickets.can_close(member, guild, config):
        return
    if ticket.service_staff_id != member.id:
        book.set_service_staff(ticket.id, member.id)


async def on_message(message: discord.Message) -> None:
    bot = _bot
    if bot is None or not settings.ENABLED:
        return
    guild = message.guild
    author = message.author
    if guild is None or author.bot or not message.content:
        return

    if message.channel.id == settings.VOUCH_CHANNEL_ID:
        await _handle_vouch(bot, message, guild)
        return

    await _track_service_staff(bot, message, guild)


@tasks.loop(minutes=1)
async def _report_tick(bot: discord.Client) -> None:
    if not settings.ENABLED:
        return

    boundary = service.report_boundary()
    for guild in bot.guilds:
        try:
            await service.publish_report(bot, guild, boundary)
        except Exception:  # noqa: BLE001 - one guild must not stop the rest
            log.exception("service report: failed for %s", guild.name)


@_report_tick.before_loop
async def _before_tick() -> None:
    if _bot is not None:
        await _bot.wait_until_ready()


async def on_ready() -> None:
    global _warned
    if _bot is None or not settings.ENABLED:
        return

    if not _warned:
        _warned = True
        if not settings.VOUCH_CHANNEL_ID or not settings.SERVICE_ROLE_ID:
            log.warning(
                "service: VOUCH_CHANNEL_ID / SERVICE_ROLE_ID are unset; "
                "service tickets cannot be opened or closed"
            )
        if not settings.RATING_CHANNEL_ID:
            log.warning("service: RATING_CHANNEL_ID is unset; ratings will not be posted")

    if not _report_tick.is_running():
        _report_tick.start(_bot)


def setup(bot: discord.Client) -> None:
    global _bot
    _bot = bot
    bot.add_listener(on_message, "on_message")
    bot.add_listener(on_ready, "on_ready")
