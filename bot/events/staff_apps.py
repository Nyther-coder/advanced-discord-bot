"""DM question flow and startup recovery for staff applications."""

from __future__ import annotations

import asyncio
import logging

import discord

from bot.config import staff_apps as settings
from bot.lib import staff_apps, ui

log = logging.getLogger("bot.staff_apps.events")

_bot: discord.Client | None = None
_warned = False
_locks: dict[int, asyncio.Lock] = {}


def _lock(user_id: int) -> asyncio.Lock:
    lock = _locks.get(user_id)
    if lock is None:
        lock = asyncio.Lock()
        _locks[user_id] = lock
    return lock


async def _answer_reminder(user: discord.abc.User) -> None:
    await staff_apps.send_dm(
        user,
        ui.notice(
            "Please answer with text. Type `cancel` if you want to stop.",
            title="Answer needed",
        ),
        fallback="Please answer with text. Type cancel if you want to stop.",
    )


async def _too_long(user: discord.abc.User, track: staff_apps.Track) -> None:
    await staff_apps.send_dm(
        user,
        ui.error(
            f"Keep each answer under **{settings.MAX_ANSWER_LENGTH}** characters.",
            title="Answer too long",
        ),
        fallback=(
            f"Keep each answer under {settings.MAX_ANSWER_LENGTH} characters."
        ),
    )


async def _handle_pending(
    message: discord.Message,
    application: staff_apps.Application,
    track: staff_apps.Track,
) -> None:
    book = staff_apps.book(_bot)
    text = message.content.strip().casefold()
    if text in {"no", "n", "stop", "cancel"}:
        cancelled = book.cancel(application.id)
        if cancelled is not None:
            await staff_apps.send_dm(
                message.author,
                staff_apps.cancelled_card(track),
                fallback="Your application was cancelled.",
            )
        return
    if text not in {"yes", "y", "start"}:
        return

    started = book.start(application.id)
    if started is None:
        return
    fallback = (
        f"Question 1: {track.questions[0]}"
        if track.questions
        else "Answer the first question in this DM."
    )
    await staff_apps.send_dm(
        message.author,
        staff_apps.question_card(track, started),
        fallback=fallback,
    )
    log.info(
        "staff apps: %s started application #%s by typing yes",
        message.author.id,
        application.id,
    )


async def _handle_answer(
    message: discord.Message,
    application: staff_apps.Application,
    track: staff_apps.Track,
) -> None:
    book = staff_apps.book(_bot)
    content = message.content.strip()
    if content.casefold() in settings.CANCEL_WORDS:
        cancelled = book.cancel(application.id)
        if cancelled is not None:
            await staff_apps.send_dm(
                message.author,
                staff_apps.cancelled_card(track),
                fallback="Your application was cancelled.",
            )
        return
    if not content:
        return await _answer_reminder(message.author)
    if len(content) > settings.MAX_ANSWER_LENGTH:
        return await _too_long(message.author, track)

    total = len(track.questions)
    index = min(max(0, application.question_index), max(0, total - 1))
    question = track.questions[index] if track.questions else f"Question {index + 1}"
    updated = book.add_answer(
        application.id,
        question,
        content,
        question_count=total,
    )
    if updated is None:
        return

    if updated.status == staff_apps.IN_PROGRESS:
        await staff_apps.send_dm(
            message.author,
            staff_apps.question_card(track, updated),
            fallback=(
                f"Question {updated.question_index + 1}: "
                f"{track.questions[updated.question_index]}"
            ),
        )
        return

    if updated.status != staff_apps.COMPLETE:
        return

    await staff_apps.send_dm(
        message.author,
        ui.notice(
            "All questions are answered. I am sending your application to staff now.",
            title="Application complete",
        ),
        fallback="All questions are answered. I am sending your application to staff now.",
    )
    delivered, problem = await staff_apps.deliver_application(_bot, updated)
    if delivered is not None and delivered.status == staff_apps.SUBMITTED:
        await staff_apps.send_dm(
            message.author,
            staff_apps.submitted_card(track, delivered),
            fallback="Your application was sent to staff for review.",
        )
        log.info(
            "staff apps: %s submitted application #%s (%s)",
            message.author.id,
            delivered.id,
            track.key,
        )
        return

    log.warning(
        "staff apps: application #%s could not be submitted: %s",
        updated.id,
        problem or "unknown error",
    )
    await staff_apps.send_dm(
        message.author,
        ui.error(
            "Your answers are saved, but I could not send the application to "
            "the review channel. Staff have been notified in the logs.",
            title="Application not sent yet",
        ),
        fallback=(
            "Your answers are saved, but I could not send the application to "
            "staff. Please contact the staff team."
        ),
    )


async def on_message(message: discord.Message) -> None:
    bot = _bot
    if bot is None or not settings.ENABLED:
        return
    if message.guild is not None or message.author.bot:
        return

    book = staff_apps.book(bot)
    pending = book.active_for_user(
        message.author.id,
        statuses={staff_apps.PENDING},
    )
    if pending is not None:
        track = staff_apps.track_for_key(pending.kind)
        if track is not None:
            async with _lock(message.author.id):
                current = book.by_id(pending.id)
                if current is not None and current.status == staff_apps.PENDING:
                    await _handle_pending(message, current, track)
        return

    application = book.active_for_user(
        message.author.id,
        statuses={staff_apps.IN_PROGRESS},
    )
    if application is None:
        return
    track = staff_apps.track_for_key(application.kind)
    if track is None:
        log.warning(
            "staff apps: application #%s has an unknown track %r",
            application.id,
            application.kind,
        )
        return

    async with _lock(message.author.id):
        current = book.by_id(application.id)
        if current is None or current.status != staff_apps.IN_PROGRESS:
            return
        await _handle_answer(message, current, track)


async def _auto_post(bot: discord.Client) -> None:
    book = staff_apps.book(bot)
    for guild in bot.guilds:
        for track in staff_apps.TRACKS.values():
            config = book.config(guild.id, track.key)
            if not config.panel_channel_id:
                continue
            message, problem = await staff_apps.post_panel(bot, guild, track)
            if problem:
                log.warning(
                    "staff apps: could not auto-post %s panel in %s: %s",
                    track.key,
                    guild.name,
                    problem,
                )
            elif message is not None:
                log.info(
                    "staff apps: %s panel is live in %s",
                    track.key,
                    guild.name,
                )


async def _retry_submissions(bot: discord.Client) -> None:
    book = staff_apps.book(bot)
    for application in book.complete_ready():
        delivered, problem = await staff_apps.deliver_application(bot, application)
        if delivered is None:
            log.warning(
                "staff apps: retry for #%s failed: %s",
                application.id,
                problem or "unknown error",
            )
            continue
        if delivered.status != staff_apps.SUBMITTED:
            continue
        track = staff_apps.track_for_key(delivered.kind)
        if track is None:
            continue
        guild = bot.get_guild(delivered.guild_id)
        user = guild.get_member(delivered.user_id) if guild is not None else None
        if user is None:
            try:
                user = await bot.fetch_user(delivered.user_id)
            except discord.HTTPException:
                user = None
        if user is not None:
            await staff_apps.send_dm(
                user,
                staff_apps.submitted_card(track, delivered),
                fallback="Your completed application was sent to staff.",
            )


async def on_ready() -> None:
    global _warned
    if _bot is None or not settings.ENABLED:
        return

    if not _warned:
        _warned = True
        any_configured = False
        book = staff_apps.book(_bot)
        for guild in _bot.guilds:
            for track in staff_apps.TRACKS.values():
                config = book.config(guild.id, track.key)
                if config.panel_channel_id:
                    any_configured = True
                    break
        if not any_configured:
            log.info(
                "staff apps: no panel channels configured yet; "
                "run ?staffapp setup or ?serviceapp setup"
            )

    if settings.AUTO_POST:
        try:
            await _auto_post(_bot)
        except Exception:  # noqa: BLE001 - panels must not stop startup
            log.exception("staff apps: auto-post failed")
    try:
        await _retry_submissions(_bot)
    except Exception:  # noqa: BLE001 - one failed retry must not stop startup
        log.exception("staff apps: submission retry failed")


def setup(bot: discord.Client) -> None:
    global _bot
    _bot = bot
    bot.add_listener(on_message, "on_message")
    bot.add_listener(on_ready, "on_ready")
