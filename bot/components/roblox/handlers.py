from __future__ import annotations

import logging

import discord

from bot.config import roblox as settings
from bot.lib import roblox, ui

log = logging.getLogger("bot.roblox.components")


def _custom_id(interaction: discord.Interaction) -> str:
    data = interaction.data or {}
    return data.get("custom_id", "") if hasattr(data, "get") else ""


def _id_from(custom_id: str, prefix: str) -> int | None:
    if not custom_id.startswith(prefix):
        return None
    try:
        return int(custom_id[len(prefix) :])
    except ValueError:
        return None


def _modal_values(interaction: discord.Interaction) -> dict[str, str]:
    found: dict[str, str] = {}

    def walk(node: object) -> None:
        if isinstance(node, dict):
            custom_id = node.get("custom_id")
            value = node.get("value")
            if isinstance(custom_id, str) and isinstance(value, str):
                found[custom_id] = value
            for child in node.values():
                walk(child)
        elif isinstance(node, list):
            for child in node:
                walk(child)

    walk(interaction.data or {})
    return found


async def _respond(
    interaction: discord.Interaction,
    widget: ui.Widget,
    *,
    ephemeral: bool = True,
) -> None:
    try:
        if interaction.response.is_done():
            await interaction.followup.send(view=widget, ephemeral=ephemeral)
        else:
            await interaction.response.send_message(view=widget, ephemeral=ephemeral)
    except discord.HTTPException:
        log.warning("roblox: could not reply to %s", interaction.user.id)


async def _finish(interaction: discord.Interaction, widget: ui.Widget) -> None:
    """Replace the component message, falling back to a new reply."""
    try:
        await interaction.edit_original_response(view=widget)
        return
    except discord.HTTPException:
        log.debug("roblox: could not edit original response", exc_info=True)
    await _respond(interaction, widget)


async def _error(
    interaction: discord.Interaction,
    body: str,
    *,
    title: str = "Roblox",
) -> None:
    await _respond(interaction, ui.error(body, title=title))


async def _guard(interaction: discord.Interaction, discord_id: int | None) -> bool:
    if discord_id is None:
        await _error(interaction, "That button is missing its owner.", title="Broken panel")
        return False
    if interaction.user.id != discord_id:
        await _error(interaction, "This panel belongs to someone else.", title="Not your panel")
        return False
    return True


async def on_link(interaction: discord.Interaction) -> None:
    discord_id = _id_from(_custom_id(interaction), roblox.LINK_PREFIX)
    if not await _guard(interaction, discord_id):
        return
    assert discord_id is not None

    if not settings.ENABLED:
        await _error(interaction, "Roblox account linking is turned off.", title="Roblox")
        return

    book = roblox.book(interaction.client)
    link = book.get(discord_id)
    if link is not None:
        await _respond(interaction, roblox.linked_card(link))
        return

    pending = book.pending(discord_id)
    if pending is not None:
        await _respond(interaction, roblox.verification_card(pending))
        return

    try:
        await interaction.response.send_modal(roblox.link_modal(discord_id))
    except discord.HTTPException:
        log.warning("roblox: could not open modal for %s", discord_id)
        await _error(
            interaction,
            "I could not open the username form. Try again.",
            title="Form unavailable",
        )


async def on_modal(interaction: discord.Interaction) -> None:
    discord_id = _id_from(_custom_id(interaction), roblox.MODAL_PREFIX)
    if not await _guard(interaction, discord_id):
        return
    assert discord_id is not None

    username = _modal_values(interaction).get("username", "").strip()
    if not roblox.valid_username(username):
        await _error(
            interaction,
            "Use the username you sign in with: **3-20** letters, numbers, or underscores.",
            title="Username looks wrong",
        )
        return

    await interaction.response.defer(ephemeral=True, thinking=True)
    try:
        profile = await roblox.lookup(username)
    except roblox.RobloxError as error:
        await _error(interaction, error.message, title="Roblox lookup failed")
        return

    book = roblox.book(interaction.client)
    current = book.get(discord_id)
    if current is not None:
        if current.roblox_id == profile.id:
            await _respond(interaction, roblox.linked_card(current))
            return
        await _error(
            interaction,
            f"You already linked **{current.username}**.\n"
            "Press **Unlink** on your `?roblox` panel first, then link this one.",
            title="Already linked",
        )
        return

    owner = book.owner(profile.id)
    if owner is not None and owner != discord_id:
        await _error(
            interaction,
            f"**{profile.username}** is already linked to <@{owner}>.\n"
            "Ask them to unlink it, or use a different account.",
            title="Account already claimed",
        )
        return

    pending = book.set_pending(discord_id, profile, roblox.new_code())
    await _respond(interaction, roblox.verification_card(pending))


async def on_verify(interaction: discord.Interaction) -> None:
    discord_id = _id_from(_custom_id(interaction), roblox.VERIFY_PREFIX)
    if not await _guard(interaction, discord_id):
        return
    assert discord_id is not None

    book = roblox.book(interaction.client)
    pending = book.pending(discord_id)
    if pending is None:
        await _respond(
            interaction,
            ui.notice(
                "No verification is in progress. Run `?roblox` to start again.",
                title="Nothing to verify",
            ),
        )
        return

    current = book.get(discord_id)
    if current is not None and current.roblox_id != pending.roblox_id:
        book.clear_pending(discord_id)
        await _respond(
            interaction,
            ui.notice(
                f"You already linked **{current.username}**.\n"
                "Unlink it from `?roblox` before verifying a different account.",
                title="Already linked",
            ),
        )
        return

    await interaction.response.defer(ephemeral=True)
    try:
        profile = await roblox.fetch(pending.roblox_id)
    except roblox.RobloxNotFound:
        book.clear_pending(discord_id)
        await _finish(
            interaction,
            ui.error(
                "That Roblox account no longer exists. Run `?roblox` to start over.",
                title="Account missing",
            ),
        )
        return
    except roblox.RobloxError as error:
        await _finish(
            interaction,
            ui.error(
                f"{error.message}\nRun `?roblox` to bring the code back.",
                title="Verification failed",
            ),
        )
        return

    result = await roblox.check_code(profile, pending.code)
    if result is not True:
        await _finish(
            interaction,
            roblox.verification_card(
                pending,
                missing=True,
                display_name=profile.display_name,
                check_failed=result is None,
            ),
        )
        return

    owner = book.owner(profile.id)
    if owner is not None and owner != discord_id:
        book.clear_pending(discord_id)
        await _finish(
            interaction,
            ui.error(
                f"**{profile.username}** was linked to <@{owner}> while you were verifying.\n"
                "Run `?roblox` to try another account.",
                title="Account already claimed",
            ),
        )
        return

    link = book.link(discord_id, profile)
    await _finish(interaction, roblox.linked_card(link, success=True))


async def on_cancel(interaction: discord.Interaction) -> None:
    discord_id = _id_from(_custom_id(interaction), roblox.CANCEL_PREFIX)
    if not await _guard(interaction, discord_id):
        return
    assert discord_id is not None

    roblox.book(interaction.client).clear_pending(discord_id)
    try:
        await interaction.response.edit_message(
            view=ui.notice(
                "Verification cancelled. Run `?roblox` to start again.",
                title="Cancelled",
            )
        )
    except discord.HTTPException:
        await _respond(interaction, roblox.setup_card(discord_id))


async def on_unlink(interaction: discord.Interaction) -> None:
    discord_id = _id_from(_custom_id(interaction), roblox.UNLINK_PREFIX)
    if not await _guard(interaction, discord_id):
        return
    assert discord_id is not None

    link = roblox.book(interaction.client).get(discord_id)
    if link is None:
        await _respond(interaction, roblox.setup_card(discord_id))
        return
    try:
        await interaction.response.edit_message(view=roblox.unlink_card(link))
    except discord.HTTPException:
        await _respond(interaction, roblox.unlink_card(link))


async def on_unlink_confirm(interaction: discord.Interaction) -> None:
    discord_id = _id_from(_custom_id(interaction), roblox.UNLINK_CONFIRM_PREFIX)
    if not await _guard(interaction, discord_id):
        return
    assert discord_id is not None

    removed = roblox.book(interaction.client).unlink(discord_id)
    widget = (
        ui.success(
            "Your Roblox account is no longer linked. Run `?roblox` to link another one.",
            title="Roblox account unlinked",
        )
        if removed
        else ui.notice("There was no linked account to remove.", title="Nothing to unlink")
    )
    try:
        await interaction.response.edit_message(view=widget)
    except discord.HTTPException:
        await _respond(interaction, widget)


async def on_keep(interaction: discord.Interaction) -> None:
    discord_id = _id_from(_custom_id(interaction), roblox.KEEP_PREFIX)
    if not await _guard(interaction, discord_id):
        return
    assert discord_id is not None

    link = roblox.book(interaction.client).get(discord_id)
    widget = roblox.linked_card(link) if link is not None else roblox.setup_card(discord_id)
    try:
        await interaction.response.edit_message(view=widget)
    except discord.HTTPException:
        await _respond(interaction, widget)


def setup(bot: discord.Client) -> None:
    router = bot.components  # type: ignore[attr-defined]
    router.register(f"{roblox.LINK_PREFIX}*", on_link)
    router.register(f"{roblox.MODAL_PREFIX}*", on_modal)
    router.register(f"{roblox.VERIFY_PREFIX}*", on_verify)
    router.register(f"{roblox.CANCEL_PREFIX}*", on_cancel)
    router.register(f"{roblox.UNLINK_PREFIX}*", on_unlink)
    router.register(f"{roblox.UNLINK_CONFIRM_PREFIX}*", on_unlink_confirm)
    router.register(f"{roblox.KEEP_PREFIX}*", on_keep)
