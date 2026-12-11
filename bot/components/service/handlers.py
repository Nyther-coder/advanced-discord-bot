"""Rating buttons and reason modal for service tickets."""

from __future__ import annotations

import logging

import discord

from bot.config import service as settings
from bot.lib import service, tickets, ui

log = logging.getLogger("bot.service.components")


def _custom_id(interaction: discord.Interaction) -> str:
    data = interaction.data or {}
    return data.get("custom_id", "") if hasattr(data, "get") else ""


def _modal_value(interaction: discord.Interaction) -> str:
    data = interaction.data or {}

    def walk(node: object) -> str | None:
        if isinstance(node, dict):
            value = node.get("value")
            if isinstance(value, str):
                return value
            for key in ("components", "component"):
                found = walk(node.get(key))
                if found is not None:
                    return found
            return None
        if isinstance(node, list):
            for child in node:
                found = walk(child)
                if found is not None:
                    return found
        return None

    return walk(data) or ""


async def _reply(
    interaction: discord.Interaction,
    widget: ui.Widget,
) -> None:
    try:
        if interaction.response.is_done():
            await interaction.followup.send(view=widget, ephemeral=True)
        else:
            await interaction.response.send_message(view=widget, ephemeral=True)
    except discord.HTTPException:
        log.warning("service: could not reply to %s", interaction.user.id)


async def _error(
    interaction: discord.Interaction,
    body: str,
    *,
    title: str = "Service rating",
) -> None:
    await _reply(interaction, ui.error(body, title=title))


async def _notice(
    interaction: discord.Interaction,
    body: str,
    *,
    title: str,
) -> None:
    await _reply(interaction, ui.notice(body, title=title))


def _parse(custom_id: str, prefix: str) -> tuple[int, int] | None:
    if not custom_id.startswith(prefix):
        return None
    parts = custom_id[len(prefix) :].split(":")
    if len(parts) != 2:
        return None
    try:
        ticket_id = int(parts[0])
        score = int(parts[1])
    except ValueError:
        return None
    return ticket_id, score


def _score_ok(score: int) -> bool:
    low = max(1, min(10, int(settings.RATING_MIN)))
    high = max(low, min(10, int(settings.RATING_MAX)))
    return low <= score <= high


async def on_rate(interaction: discord.Interaction) -> None:
    parsed = _parse(_custom_id(interaction), service.RATE_PREFIX)
    if parsed is None:
        return await _error(interaction, "That rating button is malformed.")
    ticket_id, score = parsed
    if not _score_ok(score):
        return await _error(interaction, "That score is outside the rating range.")

    book = tickets.book(interaction.client)
    ticket = book.by_id(ticket_id)
    if ticket is None or ticket.kind != tickets.SERVICE.key:
        return await _error(interaction, "That service ticket no longer exists.")
    if ticket.user_id != interaction.user.id:
        return await _error(interaction, "Only the customer can rate this service.")
    if ticket.status != tickets.CLOSED:
        return await _notice(
            interaction,
            "This service ticket is still open. Rate it after it closes.",
            title="Not closed yet",
        )
    if ticket.rating > 0:
        return await _notice(
            interaction,
            f"You already rated this service **{ticket.rating}/10**.",
            title="Already rated",
        )

    try:
        await interaction.response.send_modal(service.rating_modal(ticket.id, score))
    except discord.HTTPException:
        log.warning("service: could not open rating modal for #%s", ticket.id)
        await _error(interaction, "I could not open the rating form. Try again.")


async def on_modal(interaction: discord.Interaction) -> None:
    parsed = _parse(_custom_id(interaction), service.RATING_MODAL_PREFIX)
    if parsed is None:
        return await _error(interaction, "That rating form is malformed.")
    ticket_id, score = parsed
    if not _score_ok(score):
        return await _error(interaction, "That score is outside the rating range.")

    book = tickets.book(interaction.client)
    ticket = book.by_id(ticket_id)
    if ticket is None or ticket.kind != tickets.SERVICE.key:
        return await _error(interaction, "That service ticket no longer exists.")
    if ticket.user_id != interaction.user.id:
        return await _error(interaction, "Only the customer can rate this service.")
    if ticket.status != tickets.CLOSED:
        return await _error(interaction, "That service ticket is still open.")
    if ticket.rating > 0:
        return await _notice(
            interaction,
            f"You already rated this service **{ticket.rating}/10**.",
            title="Already rated",
        )

    note = _modal_value(interaction).strip()
    if not note:
        return await _error(interaction, "Write why you gave this rating.")
    if len(note) > int(settings.RATING_NOTE_MAX):
        return await _error(
            interaction,
            f"Keep the reason under **{settings.RATING_NOTE_MAX}** characters.",
        )

    await interaction.response.defer(ephemeral=True)

    rated = book.set_rating(
        ticket.id,
        score,
        note,
        staff_id=ticket.rating_staff_id or ticket.service_staff_id,
    )
    if rated is None:
        return await _notice(
            interaction,
            "This service was already rated or is no longer available.",
            title="Rating not saved",
        )

    guild = interaction.client.get_guild(ticket.guild_id)
    channel = None
    staff = None
    customer = interaction.user
    if guild is not None:
        channel, problem = service.rating_channel_for(interaction.client, guild)
        if problem:
            log.warning("service: rating channel unavailable: %s", problem)
        staff = guild.get_member(rated.rating_staff_id or rated.service_staff_id)
        customer = guild.get_member(rated.user_id) or interaction.user

    if channel is not None and guild is not None:
        try:
            await channel.send(
                view=service.rating_card(rated, guild, customer, staff),
                allowed_mentions=discord.AllowedMentions.none(),
            )
        except discord.HTTPException:
            log.warning("service: could not post rating for #%s", rated.id)

    done = service.rated_card(rated, score)
    edited = False
    if interaction.message is not None:
        try:
            await interaction.message.edit(view=done)
            edited = True
        except discord.HTTPException:
            log.warning("service: could not update rating prompt for #%s", rated.id)
    if not edited:
        await _reply(interaction, done)

    log.info(
        "service: %s rated ticket #%s %d/10 (staff=%s)",
        interaction.user.id,
        rated.id,
        score,
        rated.rating_staff_id or rated.service_staff_id or "unknown",
    )


def setup(bot: discord.Client) -> None:
    router = bot.components  # type: ignore[attr-defined]
    router.register(f"{service.RATE_PREFIX}*", on_rate)
    router.register(f"{service.RATING_MODAL_PREFIX}*", on_modal)
