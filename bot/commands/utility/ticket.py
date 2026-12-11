from __future__ import annotations

import discord
from discord.ext import commands

from bot.config import service as service_settings
from bot.core.command import Choice, Command, Param
from bot.lib import service, tickets, ui
from bot.lib.ctx import bot_of, channel_id_of, user_of

COMMAND = Command(
    name="ticket",
    category="utility",
    icon="inbox",
    description="Set up the ticket panel, post it, close this ticket, or force-close it.",
    usage="ticket <setup|panel|close|forceclose>",
    examples=[
        "?ticket setup",
        "?ticket panel",
        "?ticket close",
        "?ticket forceclose",
        "/ticket action:forceclose",
    ],
    params=(
        Param(
            name="action",
            description="Set up the panel, post it, close this ticket, or force-close it.",
            type="string",
            required=True,
            choices=(
                Choice(name="Setup", value="setup"),
                Choice(name="Post panel", value="panel"),
                Choice(name="Close ticket", value="close"),
                Choice(name="Force close", value="forceclose"),
            ),
        ),
    ),
    cooldown=3,
    guild_only=True,
    aliases=("tickets",),
)


def _can_manage(user: object) -> bool:
    permissions = getattr(user, "guild_permissions", None)
    if permissions is None:
        return False
    return bool(
        getattr(permissions, "administrator", False)
        or getattr(permissions, "manage_guild", False)
    )


def _is_admin(guild: discord.Guild, user: object) -> bool:
    if getattr(user, "id", 0) == getattr(guild, "owner_id", 0):
        return True
    permissions = getattr(user, "guild_permissions", None)
    return bool(
        permissions is not None
        and getattr(permissions, "administrator", False)
    )


def _as_member(
    guild: discord.Guild,
    user: object,
) -> discord.Member | None:
    if isinstance(user, discord.Member):
        return user
    user_id = getattr(user, "id", 0)
    return guild.get_member(user_id) if user_id else None


async def _deny(target: discord.Interaction | commands.Context, body: str, title: str) -> None:
    await ui.deliver(target, ui.error(body, title=title), ephemeral=True)


async def execute(
    target: discord.Interaction | commands.Context,
    action: str,
) -> None:
    guild = target.guild
    if guild is None:
        await _deny(target, "Use this inside a server.", "Server only")
        return

    user = user_of(target)
    if action in {"setup", "panel"} and not _can_manage(user):
        await _deny(
            target,
            "Only staff with **Manage Server** can change ticket setup.",
            "Not allowed",
        )
        return

    book = tickets.book(bot_of(target))

    if action == "setup":
        config = book.config(guild.id)
        widget = tickets.setup_card(
            guild,
            config,
            open_count=book.open_count(guild.id),
        )
        await ui.deliver(target, widget, ephemeral=True)
        return

    if action == "panel":
        if isinstance(target, discord.Interaction):
            await target.response.defer(ephemeral=True)

        message, problem = await tickets.post_panel(bot_of(target), guild)
        if problem:
            widget = ui.error(problem, title="Panel not posted")
        else:
            config = book.config(guild.id)
            panel = guild.get_channel(config.panel_channel_id)
            category = guild.get_channel(config.category_id)
            if message is None or panel is None:
                widget = ui.error(
                    "The panel was posted, but its channel is no longer available.",
                    title="Panel posted",
                )
            else:
                widget = tickets.panel_posted_card(panel, message, category)

        if isinstance(target, discord.Interaction):
            await target.followup.send(view=widget, ephemeral=True)
        else:
            await ui.deliver(target, widget)
        return

    if action in {"close", "forceclose"}:
        channel_id = channel_id_of(target)
        channel = getattr(target, "channel", None)
        if channel is None and channel_id is not None:
            channel = guild.get_channel(channel_id)
        if channel is None or channel_id is None:
            await _deny(
                target,
                "Use this inside an open ticket channel.",
                "Not a ticket channel",
            )
            return

        ticket = book.open_at_channel(guild.id, channel_id)
        if ticket is None:
            await _deny(
                target,
                "Use this inside an open ticket channel.",
                "Not a ticket channel",
            )
            return

        opener = guild.get_member(ticket.user_id)

        if action == "forceclose":
            if not _is_admin(guild, user):
                await _deny(
                    target,
                    "Only an administrator can force-close a ticket.",
                    "Not allowed",
                )
                return

            if isinstance(target, discord.Interaction):
                await target.response.defer(ephemeral=True)
            closed, problem, note = await service.force_close(
                bot_of(target),
                guild,
                ticket,
                user,
            )
            if problem:
                widget = ui.error(problem, title="Ticket not closed")
            elif closed is None:
                widget = ui.error(
                    "The ticket could not be closed. Try again.",
                    title="Ticket not closed",
                )
            elif note == "already closed":
                widget = ui.notice(
                    f"Ticket **#{closed.id}** is already closed.",
                    title="Ticket closed",
                )
            else:
                widget = ui.success(
                    f"Ticket **#{closed.id}** was force-closed."
                    + (
                        "\nThe customer received the rating prompt."
                        if closed.kind == tickets.SERVICE.key
                        else ""
                    ),
                    title="Force-closed",
                    footer="Only use forceclose when the normal flow is stuck.",
                )

            if guild.get_channel(channel_id) is None:
                # The command succeeded and the ticket channel is gone, so
                # reply by DM instead of failing on a deleted channel.
                user_target = (
                    target.user
                    if isinstance(target, discord.Interaction)
                    else target.author
                )
                try:
                    await user_target.send(view=widget)
                except discord.HTTPException:
                    pass
            elif isinstance(target, discord.Interaction):
                await target.followup.send(view=widget, ephemeral=True)
            else:
                await ui.deliver(target, widget)
            return

        member = _as_member(guild, user)
        allowed = member is not None and tickets.can_close(
            member,
            guild,
            book.config(guild.id),
        )
        if ticket.kind == tickets.SERVICE.key and user.id == ticket.user_id:
            allowed = True
        if not allowed:
            await _deny(
                target,
                "Only staff can close tickets. The ticket opener cannot close it.",
                "Not allowed",
            )
            return

        if ticket.kind == tickets.SERVICE.key:
            if ticket.awaiting_vouch:
                vouch_channel, _ = service.vouch_channel_for(bot_of(target), guild)
                where = (
                    vouch_channel.mention
                    if vouch_channel is not None
                    else "the configured vouch channel"
                )
                await ui.deliver(
                    target,
                    ui.notice(
                        f"Ticket **#{ticket.id}** is already waiting for a vouch.\n"
                        f"<@{ticket.user_id}> must say "
                        f"**{service_settings.VOUCH_PHRASE}** in {where}.\n"
                        "An administrator can use `?ticket forceclose`.",
                        title="Waiting for vouch",
                    ),
                    ephemeral=True,
                )
                return

            if ticket.vouched_at <= 0:
                vouch_channel, _ = service.vouch_channel_for(bot_of(target), guild)
                await ui.deliver(
                    target,
                    service.service_close_confirm_card(
                        ticket,
                        channel,
                        opener,
                        vouch_channel,
                    ),
                    ephemeral=True,
                )
                return

        await ui.deliver(
            target,
            tickets.close_confirm_card(ticket, channel, opener),
            ephemeral=True,
        )
        return

    await _deny(
        target,
        f"`{action}` is not a ticket action. "
        "Use `setup`, `panel`, `close`, or `forceclose`.",
        "Unknown action",
    )
