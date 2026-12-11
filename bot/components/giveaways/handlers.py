from __future__ import annotations

import logging

import discord

from bot.config import giveaways as settings
from bot.config import theme
from bot.lib import duration, emoji, giveaways, ui

E = emoji.E
log = logging.getLogger("bot.giveaways.components")


def _custom_id(interaction: discord.Interaction) -> str:
    data = interaction.data or {}
    return data.get("custom_id", "") if hasattr(data, "get") else ""


def _modal_value(interaction: discord.Interaction) -> str:
    data = interaction.data or {}
    for row in data.get("components", []):
        for component in row.get("components", []):
            value = component.get("value")
            if isinstance(value, str):
                return value
    return ""


async def _error(
    interaction: discord.Interaction,
    message: str,
    *,
    title: str = "Giveaway error",
) -> None:
    widget = ui.error(message, title=title)
    try:
        if interaction.response.is_done():
            await interaction.followup.send(view=widget, ephemeral=True)
        else:
            await interaction.response.send_message(view=widget, ephemeral=True)
    except discord.HTTPException:
        log.warning("giveaway: could not send an error to %s", interaction.user.id)


async def _load_builder(
    interaction: discord.Interaction,
    token: str,
) -> giveaways.Builder | None:
    builder = giveaways.get_builder(interaction.client, token)
    if builder is None:
        await _error(
            interaction,
            "This builder expired. Run `?giveaway` again.",
            title="Builder expired",
        )
        return None
    if builder.owner_id != interaction.user.id:
        await _error(
            interaction,
            f"Only <@{builder.owner_id}> can use this builder.",
            title="Not your builder",
        )
        return None
    if interaction.guild is None or interaction.guild.id != builder.guild_id:
        await _error(
            interaction,
            "This builder belongs to another server.",
            title="Wrong server",
        )
        return None
    return builder


async def _edit_builder(
    interaction: discord.Interaction,
    builder: giveaways.Builder,
) -> None:
    guild = interaction.guild
    if guild is None:
        return
    giveaways.save_builder(interaction.client, builder)
    view = giveaways.builder_view(builder, guild)
    try:
        await interaction.response.edit_message(view=view)
    except discord.HTTPException:
        try:
            await interaction.followup.send(view=view, ephemeral=True)
        except discord.HTTPException:
            log.warning("giveaway: builder update failed for %s", builder.token)


async def _send_builder(
    interaction: discord.Interaction,
    builder: giveaways.Builder,
) -> None:
    guild = interaction.guild
    if guild is None:
        return

    prize = builder.prize.strip()
    if not prize:
        await _error(interaction, "Set a prize before sending the panel.", title="Prize missing")
        return
    if len(prize) > settings.MAX_PRIZE_LENGTH:
        await _error(interaction, "That prize is too long.", title="Prize too long")
        return

    channel = guild.get_channel(builder.channel_id)
    problem = giveaways.channel_problem(guild, channel)
    if problem:
        await _error(interaction, problem, title="Channel not usable")
        return
    if guild.get_member(builder.host_id) is None:
        await _error(
            interaction,
            "The host is no longer in this server. Pick another host.",
            title="Host missing",
        )
        return
    if builder.winners < 1 or builder.winners > settings.MAX_WINNERS:
        await _error(
            interaction,
            f"Winners must be between 1 and {settings.MAX_WINNERS}.",
            title="Bad winner count",
        )
        return
    if builder.duration_seconds <= 0:
        await _error(interaction, "Set a duration before sending.", title="Duration missing")
        return

    ephemeral = bool(
        getattr(getattr(interaction.message, "flags", None), "ephemeral", False)
    )
    await interaction.response.defer(ephemeral=ephemeral)

    try:
        item, message = await giveaways.post_giveaway(
            interaction.client, guild, channel, builder
        )
    except discord.HTTPException:
        log.exception("giveaway: panel send failed")
        await interaction.followup.send(
            view=ui.error(
                f"I could not post in {channel.mention}. Check my permissions.",
                title="Panel not sent",
            ),
            ephemeral=True,
        )
        return
    except Exception:
        log.exception("giveaway: panel creation failed")
        await interaction.followup.send(
            view=ui.error(
                "Something went wrong while creating the giveaway. Try again.",
                title="Panel not sent",
            ),
            ephemeral=True,
        )
        return

    giveaways.drop_builder(interaction.client, builder.token)
    card = ui.card(
        title=f"{E.gift} Giveaway posted",
        body=(
            f"{channel.mention} · **{builder.winners}** "
            f"{'winner' if builder.winners == 1 else 'winners'}\n"
            f"[Open the giveaway]({message.jump_url})"
        ),
        footer=f"Ends <t:{int(item.ends_at)}:R>.",
        accent=theme.SUCCESS,
    )
    try:
        await interaction.edit_original_response(view=card)
    except discord.HTTPException:
        try:
            await interaction.followup.send(view=card, ephemeral=True)
        except discord.HTTPException:
            log.warning("giveaway: success card could not be shown")


async def on_build(interaction: discord.Interaction) -> None:
    try:
        parts = _custom_id(interaction).split(":")
        if len(parts) != 4:
            return await _error(interaction, "That button is malformed.")
        _, _, token, action = parts
        builder = await _load_builder(interaction, token)
        if builder is None:
            return

        if action in {"prize", "description", "duration", "winners"}:
            await interaction.response.send_modal(
                giveaways.builder_modal(builder, action)
            )
            return

        if action == "host":
            data = interaction.data or {}
            values = data.get("values", []) if hasattr(data, "get") else []
            member = (
                interaction.guild.get_member(int(values[0]))
                if values and interaction.guild is not None
                else None
            )
            if member is None or member.bot:
                await _error(interaction, "Pick a human member as the host.", title="Bad host")
                return
            builder.host_id = member.id
            await _edit_builder(interaction, builder)
            return

        if action == "channel":
            data = interaction.data or {}
            values = data.get("values", []) if hasattr(data, "get") else []
            channel = (
                interaction.guild.get_channel(int(values[0]))
                if values and interaction.guild is not None
                else None
            )
            problem = giveaways.channel_problem(interaction.guild, channel)
            if problem:
                await _error(interaction, problem, title="Channel not usable")
                return
            builder.channel_id = channel.id
            await _edit_builder(interaction, builder)
            return

        if action == "send":
            await _send_builder(interaction, builder)
            return

        if action == "cancel":
            giveaways.drop_builder(interaction.client, token)
            try:
                await interaction.response.edit_message(
                    view=ui.notice("Nothing was posted.", title="Builder closed")
                )
            except discord.HTTPException:
                pass
            return

        await _error(interaction, "Unknown builder action.")
    except Exception:
        log.exception("giveaway: builder interaction failed")
        await _error(interaction, "Something went wrong. Try again.")


async def on_modal(interaction: discord.Interaction) -> None:
    try:
        parts = _custom_id(interaction).split(":")
        if len(parts) != 4:
            return await _error(interaction, "That modal is malformed.")
        _, _, token, field_name = parts
        builder = await _load_builder(interaction, token)
        if builder is None:
            return

        value = _modal_value(interaction)
        if field_name == "prize":
            text = value.strip()
            if not text:
                return await _error(interaction, "The prize cannot be empty.", title="Prize missing")
            if len(text) > settings.MAX_PRIZE_LENGTH:
                return await _error(interaction, "That prize is too long.", title="Prize too long")
            builder.prize = text
        elif field_name == "description":
            text = value.strip()
            if len(text) > settings.MAX_DESCRIPTION_LENGTH:
                return await _error(
                    interaction,
                    "That description is too long.",
                    title="Description too long",
                )
            builder.description = text
        elif field_name == "duration":
            try:
                seconds = duration.parse(value)
            except duration.DurationError as error:
                return await _error(interaction, str(error), title="Bad duration")
            if seconds > settings.MAX_DURATION_SECONDS:
                return await _error(
                    interaction,
                    f"Duration cannot exceed {duration.humanize(settings.MAX_DURATION_SECONDS)}.",
                    title="Duration too long",
                )
            builder.duration_seconds = seconds
        elif field_name == "winners":
            try:
                winners = int(value.strip())
            except (TypeError, ValueError):
                return await _error(interaction, "Winners must be a number.", title="Bad winner count")
            if winners < 1 or winners > settings.MAX_WINNERS:
                return await _error(
                    interaction,
                    f"Winners must be between 1 and {settings.MAX_WINNERS}.",
                    title="Bad winner count",
                )
            builder.winners = winners
        else:
            return await _error(interaction, "Unknown builder field.")

        await _edit_builder(interaction, builder)
    except Exception:
        log.exception("giveaway: modal submit failed")
        await _error(interaction, "Something went wrong. Try again.")


async def on_enter(interaction: discord.Interaction) -> None:
    try:
        if not settings.ENABLED:
            return await _error(
                interaction,
                "Giveaways are disabled in the config.",
                title="Giveaways off",
            )
        guild = interaction.guild
        if guild is None:
            return await _error(interaction, "Use this inside a server.", title="Server only")

        parts = _custom_id(interaction).split(":")
        if len(parts) != 3:
            return await _error(interaction, "That button is malformed.")
        giveaway_id = parts[2]
        book = giveaways.book(interaction.client)
        item = book.by_giveaway_id(giveaway_id)
        if item is None or item.guild_id != guild.id:
            return await _error(
                interaction,
                "This giveaway is not available.",
                title="Not found",
            )
        if item.status != giveaways.ACTIVE:
            return await _error(
                interaction,
                "Entries are closed for this giveaway.",
                title="Entries closed",
            )

        member = guild.get_member(interaction.user.id)
        if member is None:
            return await _error(interaction, "Only server members can enter.", title="Not a member")
        if member.bot:
            return await _error(interaction, "Bots cannot enter giveaways.", title="Pick a person")

        total, lines = giveaways.entry_breakdown(
            member, item.base_entries, item.bonus_roles
        )
        if total <= 0:
            return await _error(
                interaction,
                "You do not have a role that grants entries in this giveaway.",
                title="No entries",
            )

        was_in = member.id in item.entries
        updated, accepted, changed = book.add_entry(giveaway_id, member.id, total)
        if updated is None or not accepted:
            return await _error(
                interaction,
                "Entries just closed for this giveaway.",
                title="Entries closed",
            )

        await ui.deliver(
            interaction,
            giveaways.entry_card(
                updated,
                total,
                lines,
                updated=changed,
                already=was_in,
            ),
            ephemeral=True,
        )
    except Exception:
        log.exception("giveaway: entry interaction failed")
        await _error(interaction, "Something went wrong. Try again.")


def setup(bot: discord.Client) -> None:
    router = bot.components  # type: ignore[attr-defined]
    router.register("giveaway:build:*", on_build)
    router.register("giveaway:modal:*", on_modal)
    router.register("giveaway:enter:*", on_enter)
