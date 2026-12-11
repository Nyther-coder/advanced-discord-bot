from __future__ import annotations

import logging

import discord

from bot.config import tickets as settings
from bot.lib import service, tickets, ui
from bot.lib.modlog import log_action

log = logging.getLogger("bot.tickets.components")


def _custom_id(interaction: discord.Interaction) -> str:
    data = interaction.data or {}
    return data.get("custom_id", "") if hasattr(data, "get") else ""


def _values(interaction: discord.Interaction) -> list[str]:
    data = interaction.data or {}
    raw = data.get("values", []) if hasattr(data, "get") else []
    return [value for value in raw if isinstance(value, str)]


def _modal_values(interaction: discord.Interaction) -> dict[str, str]:
    data = interaction.data or {}
    found: dict[str, str] = {}

    def walk(node: object) -> None:
        if isinstance(node, dict):
            custom_id = node.get("custom_id")
            value = node.get("value")
            if isinstance(custom_id, str) and isinstance(value, str):
                found[custom_id] = value
            for key in ("components", "component"):
                walk(node.get(key))
            return
        if isinstance(node, list):
            for child in node:
                walk(child)

    walk(data)
    return found


def _selected_channel(interaction: discord.Interaction) -> discord.abc.GuildChannel | None:
    values = _values(interaction)
    if not values or interaction.guild is None:
        return None
    try:
        channel_id = int(values[0])
    except ValueError:
        return None
    channel = interaction.guild.get_channel(channel_id)
    return channel


def _selected_roles(
    interaction: discord.Interaction,
) -> list[discord.Role]:
    guild = interaction.guild
    if guild is None:
        return []
    roles: list[discord.Role] = []
    for raw in _values(interaction):
        try:
            role_id = int(raw)
        except ValueError:
            continue
        role = guild.get_role(role_id)
        if role is not None:
            roles.append(role)
    return roles


def _can_setup(interaction: discord.Interaction) -> bool:
    permissions = getattr(interaction.user, "guild_permissions", None)
    if permissions is None:
        return False
    return bool(permissions.administrator or permissions.manage_guild)


def _can_close(interaction: discord.Interaction, config: tickets.GuildConfig) -> bool:
    guild = interaction.guild
    if guild is None:
        return False
    return tickets.can_close(interaction.user, guild, config)


async def _member(guild: discord.Guild, user_id: int) -> discord.Member | None:
    member = guild.get_member(user_id)
    if member is not None:
        return member
    try:
        return await guild.fetch_member(user_id)
    except discord.NotFound:
        return None
    except discord.HTTPException:
        return None


async def _send(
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
        log.warning("tickets: could not respond to %s", interaction.user.id)


async def _error(
    interaction: discord.Interaction,
    body: str,
    *,
    title: str = "Tickets",
) -> None:
    await _send(interaction, ui.error(body, title=title))


async def _notice(
    interaction: discord.Interaction,
    body: str,
    *,
    title: str | None = None,
) -> None:
    await _send(interaction, ui.notice(body, title=title))


async def _edit_setup(interaction: discord.Interaction) -> None:
    guild = interaction.guild
    if guild is None:
        return
    book = tickets.book(interaction.client)
    view = tickets.setup_card(
        guild,
        book.config(guild.id),
        open_count=book.open_count(guild.id),
    )
    try:
        if interaction.response.is_done():
            await interaction.edit_original_response(view=view)
        else:
            await interaction.response.edit_message(view=view)
    except discord.HTTPException:
        log.warning("tickets: setup card update failed")


def _ticket_id(custom_id: str, prefix: str) -> int | None:
    if not custom_id.startswith(prefix):
        return None
    try:
        ticket_id = int(custom_id[len(prefix) :])
    except ValueError:
        return None
    return ticket_id if ticket_id > 0 else None


async def _finish_open(
    interaction: discord.Interaction,
    guild: discord.Guild,
    member: discord.Member,
    kind: str,
    *,
    service_name: str = "",
    service_payment: str = "",
    service_details: str = "",
) -> None:
    try:
        result = await tickets.open_ticket(
            interaction.client,
            guild,
            member,
            kind,
            service_name=service_name,
            service_payment=service_payment,
            service_details=service_details,
        )
    except Exception:  # noqa: BLE001 - keep a deferred interaction recoverable
        log.exception("tickets: open handler failed for %s", member.id)
        return await interaction.followup.send(
            view=ui.error(
                "The ticket could not be opened. Try again in a moment.",
                title="Ticket not opened",
            ),
            ephemeral=True,
        )

    if result.limited:
        lines = [
            ui.bullet(
                f"{tickets.type_label(ticket.kind)} · <#{ticket.channel_id}>"
            )
            for ticket in result.open_tickets
        ]
        joined = "\n".join(lines)
        body = (
            f"You already have **{settings.MAX_OPEN_PER_USER}** open tickets:\n"
            f"{joined}\n\n"
            "A staff member needs to close one before you can open another."
        )
        return await interaction.followup.send(
            view=ui.notice(body, title="Ticket limit reached"),
            ephemeral=True,
        )

    if result.problem:
        return await interaction.followup.send(
            view=ui.error(result.problem, title="Ticket not opened"),
            ephemeral=True,
        )

    if result.ticket is None or result.channel is None:
        return await interaction.followup.send(
            view=ui.error(
                "The ticket could not be opened. Try again.",
                title="Ticket not opened",
            ),
            ephemeral=True,
        )

    ticket_type = tickets.type_for(kind) or tickets.SUPPORT
    await interaction.followup.send(
        view=tickets.ticket_opened_card(result.channel, ticket_type),
        ephemeral=True,
    )
    log.info(
        "tickets: %s opened %s ticket #%s in %s",
        member.id,
        kind,
        result.ticket.id,
        result.channel.id,
    )


async def on_open(interaction: discord.Interaction) -> None:
    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")

    kind = _custom_id(interaction)[len(tickets.PANEL_OPEN_PREFIX) :]
    ticket_type = tickets.type_for(kind)
    if ticket_type is None:
        return await _error(
            interaction,
            "That ticket type is not available right now.",
            title="Ticket unavailable",
        )

    if kind == tickets.SERVICE.key:
        problem = service.purchase_problem()
        if problem:
            return await _error(interaction, problem, title="Service tickets unavailable")
        try:
            await interaction.response.send_modal(service.purchase_modal())
        except discord.HTTPException:
            log.warning("tickets: service modal failed for %s", interaction.user.id)
            await _error(
                interaction,
                "I could not open the purchase form. Try again.",
                title="Purchase form unavailable",
            )
        return

    await interaction.response.defer(ephemeral=True)
    member = await _member(guild, interaction.user.id)
    if member is None:
        return await interaction.followup.send(
            view=ui.error(
                "I cannot find your member record in this server.",
                title="Member missing",
            ),
            ephemeral=True,
        )
    await _finish_open(interaction, guild, member, kind)


async def on_service_modal(interaction: discord.Interaction) -> None:
    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")

    problem = service.purchase_problem()
    if problem:
        return await _error(interaction, problem, title="Service tickets unavailable")

    values = _modal_values(interaction)
    name = values.get("service", "").strip()
    payment = values.get("payment", "").strip()
    details = values.get("details", "").strip()
    if len(name) < 2:
        return await _error(interaction, "Name the service you want to buy.")
    if len(payment) < 2:
        return await _error(interaction, "Say how you will pay for the service.")
    if len(details) > 500:
        return await _error(interaction, "Keep the details under **500** characters.")

    await interaction.response.defer(ephemeral=True)
    member = await _member(guild, interaction.user.id)
    if member is None:
        return await interaction.followup.send(
            view=ui.error(
                "I cannot find your member record in this server.",
                title="Member missing",
            ),
            ephemeral=True,
        )
    await _finish_open(
        interaction,
        guild,
        member,
        tickets.SERVICE.key,
        service_name=name,
        service_payment=payment,
        service_details=details,
    )


async def on_setup_select(interaction: discord.Interaction) -> None:
    if not _can_setup(interaction):
        return await _error(
            interaction,
            "Only staff with **Manage Server** can change ticket setup.",
            title="Not allowed",
        )

    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")

    custom_id = _custom_id(interaction)
    book = tickets.book(interaction.client)

    if custom_id == tickets.SETUP_PANEL_ID:
        channel = _selected_channel(interaction)
        if channel is None or getattr(channel, "type", None) not in {
            discord.ChannelType.text,
            discord.ChannelType.news,
        }:
            return await _error(
                interaction,
                "Choose a normal text channel.",
                title="Channel not usable",
            )
        problem = tickets.channel_problem(guild, channel)
        if problem:
            return await _error(interaction, problem, title="Channel not usable")
        book.set_panel_channel(guild.id, channel.id)
        return await _edit_setup(interaction)

    if custom_id == tickets.SETUP_CATEGORY_ID:
        if not _values(interaction):
            book.set_category(guild.id, 0)
            return await _edit_setup(interaction)
        channel = _selected_channel(interaction)
        if channel is None or getattr(channel, "type", None) != discord.ChannelType.category:
            return await _error(
                interaction,
                "Choose a category, or leave this empty to make one.",
                title="Category not usable",
            )
        book.set_category(guild.id, channel.id)
        return await _edit_setup(interaction)

    if custom_id == tickets.SETUP_STAFF_ID:
        roles = _selected_roles(interaction)
        if _values(interaction) and not roles:
            return await _error(
                interaction,
                "Those roles no longer exist. Pick again.",
                title="Roles not usable",
            )
        book.set_staff_roles(guild.id, [role.id for role in roles])
        return await _edit_setup(interaction)

    return await _error(interaction, "That setup control is not recognized.")


async def on_setup_refresh(interaction: discord.Interaction) -> None:
    if not _can_setup(interaction):
        return await _error(
            interaction,
            "Only staff with **Manage Server** can change ticket setup.",
            title="Not allowed",
        )
    await _edit_setup(interaction)


async def on_setup_close(interaction: discord.Interaction) -> None:
    if not _can_setup(interaction):
        return await _error(
            interaction,
            "Only staff with **Manage Server** can change ticket setup.",
            title="Not allowed",
        )
    try:
        await interaction.response.edit_message(
            view=ui.notice(
                "Setup closed. Run `?ticket setup` again to reopen it.",
                title="Setup closed",
            )
        )
    except discord.HTTPException:
        log.warning("tickets: setup close failed")


async def on_setup_post(interaction: discord.Interaction) -> None:
    if not _can_setup(interaction):
        return await _error(
            interaction,
            "Only staff with **Manage Server** can change ticket setup.",
            title="Not allowed",
        )

    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")

    await interaction.response.defer(ephemeral=True)
    message, problem = await tickets.post_panel(interaction.client, guild)
    if problem:
        return await interaction.edit_original_response(
            view=ui.error(problem, title="Panel not posted")
        )

    book = tickets.book(interaction.client)
    config = book.config(guild.id)
    panel = guild.get_channel(config.panel_channel_id)
    category = guild.get_channel(config.category_id)
    if message is None or panel is None:
        return await interaction.edit_original_response(
            view=ui.error(
                "The panel was posted, but its channel is no longer available.",
                title="Panel posted",
            )
        )

    await interaction.edit_original_response(
        view=tickets.panel_posted_card(panel, message, category)
    )
    log.info("tickets: %s posted the panel in %s", interaction.user.id, panel.id)


async def _staff_ticket(
    interaction: discord.Interaction,
    prefix: str = tickets.CLOSE_PREFIX,
) -> tuple[tickets.Ticket | None, tickets.GuildConfig | None, str | None]:
    """Resolve a close control and verify who may use it.

    Service tickets let the customer request the vouch too. Regular tickets
    stay staff-only, so the opener cannot close their own ticket.
    """
    guild = interaction.guild
    if guild is None:
        return None, None, "Use this inside a server."

    ticket_id = _ticket_id(_custom_id(interaction), prefix)
    if ticket_id is None:
        return None, None, "That close button is malformed."

    book = tickets.book(interaction.client)
    config = book.config(guild.id)
    ticket = book.by_id(ticket_id)
    if ticket is None or ticket.guild_id != guild.id:
        return None, config, "This ticket no longer exists."
    if interaction.channel_id != ticket.channel_id:
        return None, config, "This close button belongs to another ticket."

    allowed = _can_close(interaction, config)
    if ticket.kind == tickets.SERVICE.key and interaction.user.id == ticket.user_id:
        allowed = True
    if not allowed:
        return None, config, "Only staff can close tickets. The ticket opener cannot close it."
    return ticket, config, None


async def on_close(interaction: discord.Interaction) -> None:
    ticket, config, problem = await _staff_ticket(interaction)
    if problem:
        return await _error(interaction, problem, title="Ticket not closed")
    if ticket is None:
        return await _error(interaction, "This ticket no longer exists.")

    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")

    if ticket.status != tickets.OPEN:
        return await _notice(
            interaction,
            f"Ticket **#{ticket.id}** is already closed.",
            title="Ticket closed",
        )

    channel = guild.get_channel(ticket.channel_id)
    if channel is None:
        book = tickets.book(interaction.client)
        member = guild.get_member(ticket.user_id)
        if ticket.kind == tickets.SERVICE.key:
            if member is not None:
                other_pending = [
                    item
                    for item in book.pending_vouch_for(guild.id, ticket.user_id)
                    if item.id != ticket.id
                ]
                if not other_pending:
                    await service.remove_pending_role(member)
            if ticket.service_staff_id <= 0 and _can_close(interaction, config):
                book.set_rating_staff(ticket.id, interaction.user.id)
        closed = book.close(
            ticket.id,
            closer_id=interaction.user.id,
            note="Channel missing.",
        )
        if closed is not None and closed.kind == tickets.SERVICE.key:
            await service.send_rating_prompt(interaction.client, guild, closed)
        return await _notice(
            interaction,
            "The channel was already gone; the ticket is now closed.",
            title="Ticket closed",
        )

    member = guild.get_member(ticket.user_id)
    if ticket.kind == tickets.SERVICE.key:
        if ticket.awaiting_vouch:
            vouch_channel, _ = service.vouch_channel_for(interaction.client, guild)
            where = (
                vouch_channel.mention
                if vouch_channel is not None
                else "the configured vouch channel"
            )
            return await _notice(
                interaction,
                f"Ticket **#{ticket.id}** is already waiting for a vouch.\n"
                f"<@{ticket.user_id}> must say **{service.settings.VOUCH_PHRASE}** "
                f"in {where}. An administrator can use `?ticket forceclose`.",
                title="Waiting for vouch",
            )
        if ticket.vouched_at <= 0:
            vouch_channel, _ = service.vouch_channel_for(interaction.client, guild)
            try:
                await interaction.response.send_message(
                    view=service.service_close_confirm_card(
                        ticket,
                        channel,
                        member,
                        vouch_channel,
                    ),
                    ephemeral=True,
                )
            except discord.HTTPException:
                log.warning(
                    "tickets: service close confirmation failed for #%s",
                    ticket.id,
                )
            return

    try:
        await interaction.response.send_message(
            view=tickets.close_confirm_card(ticket, channel, member),
            ephemeral=True,
        )
    except discord.HTTPException:
        log.warning("tickets: close confirmation failed for #%s", ticket.id)


async def on_close_confirm(interaction: discord.Interaction) -> None:
    ticket, config, problem = await _staff_ticket(
        interaction,
        tickets.CLOSE_CONFIRM_PREFIX,
    )
    if problem:
        return await _error(interaction, problem, title="Ticket not closed")
    if ticket is None or config is None:
        return await _error(interaction, "This ticket no longer exists.")

    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")

    await interaction.response.defer(ephemeral=True)

    book = tickets.book(interaction.client)
    current = book.by_id(ticket.id)
    if current is None or current.guild_id != guild.id:
        return await interaction.followup.send(
            view=ui.error("This ticket no longer exists.", title="Ticket not closed"),
            ephemeral=True,
        )
    if current.status != tickets.OPEN:
        return await interaction.followup.send(
            view=ui.notice(
                f"Ticket **#{current.id}** is already closed.",
                title="Ticket closed",
            ),
            ephemeral=True,
        )
    if interaction.channel_id != current.channel_id:
        return await interaction.followup.send(
            view=ui.error(
                "This close button belongs to another ticket.",
                title="Ticket not closed",
            ),
            ephemeral=True,
        )

    channel = guild.get_channel(current.channel_id)
    if channel is None:
        if current.kind == tickets.SERVICE.key:
            other_pending = [
                item
                for item in book.pending_vouch_for(guild.id, current.user_id)
                if item.id != current.id
            ]
            if not other_pending:
                member = await _member(guild, current.user_id)
                if member is not None:
                    await service.remove_pending_role(member)
        rating_staff_id = current.service_staff_id
        if current.kind == tickets.SERVICE.key and rating_staff_id <= 0:
            if _can_close(interaction, config):
                rating_staff_id = interaction.user.id
        result = await tickets.finish_close(
            interaction.client,
            guild,
            current,
            closer_id=interaction.user.id,
            rating_staff_id=rating_staff_id,
        )
        if result.problem:
            return await interaction.followup.send(
                view=ui.error(result.problem, title="Ticket not closed"),
                ephemeral=True,
            )
        closed = result.ticket or current
        if closed.kind == tickets.SERVICE.key:
            await service.send_rating_prompt(interaction.client, guild, closed)
        return await interaction.followup.send(
            view=ui.notice(
                "The channel was already gone; the ticket is now closed.",
                title="Ticket closed",
            ),
            ephemeral=True,
        )

    if current.kind == tickets.SERVICE.key and current.vouched_at <= 0:
        if current.awaiting_vouch:
            return await interaction.followup.send(
                view=ui.notice(
                    f"Ticket **#{current.id}** is already waiting for a vouch. "
                    "An administrator can use `?ticket forceclose`.",
                    title="Waiting for vouch",
                ),
                ephemeral=True,
            )
        staff_id = interaction.user.id if _can_close(interaction, config) else 0
        outcome = await service.begin_vouch(
            interaction.client,
            guild,
            current,
            interaction.user,
            channel,
            staff_id=staff_id,
        )
        if outcome.problem:
            return await interaction.followup.send(
                view=ui.error(outcome.problem, title="Vouch not requested"),
                ephemeral=True,
            )
        if outcome.already:
            return await interaction.followup.send(
                view=ui.notice(
                    f"Ticket **#{current.id}** is already waiting for a vouch.",
                    title="Waiting for vouch",
                ),
                ephemeral=True,
            )
        return await interaction.followup.send(
            view=ui.success(
                f"<@{current.user_id}> has been asked to vouch in the configured "
                "channel. The ticket stays open until the vouch arrives.",
                title="Vouch requested",
                footer="An administrator can use ?ticket forceclose only when necessary.",
            ),
            ephemeral=True,
        )

    rating_staff_id = current.service_staff_id
    if current.kind == tickets.SERVICE.key and rating_staff_id <= 0:
        if _can_close(interaction, config):
            rating_staff_id = interaction.user.id

    result = await tickets.finish_close(
        interaction.client,
        guild,
        current,
        closer_id=interaction.user.id,
        rating_staff_id=rating_staff_id,
    )
    if result.problem:
        return await interaction.followup.send(
            view=ui.error(result.problem, title="Ticket not closed"),
            ephemeral=True,
        )
    if result.already_closed:
        return await interaction.followup.send(
            view=ui.notice(
                f"Ticket **#{current.id}** is already closed.",
                title="Ticket closed",
            ),
            ephemeral=True,
        )

    closed = result.ticket or current
    member = await _member(guild, closed.user_id)
    ticket_type = tickets.type_for(closed.kind) or tickets.SUPPORT

    if closed.kind == tickets.SERVICE.key:
        await service.send_rating_prompt(interaction.client, guild, closed)
    elif member is not None:
        try:
            await member.send(view=tickets.ticket_closed_card(ticket_type))
        except discord.HTTPException:
            log.info("tickets: could not DM %s about ticket #%s", member.id, closed.id)

    try:
        await log_action(
            interaction.client,
            action=(
                "Service ticket closed"
                if closed.kind == tickets.SERVICE.key
                else "Ticket closed"
            ),
            guild=guild,
            target=member,
            moderator=interaction.user,
            reason=f"{ticket_type.label} ticket #{closed.id} closed",
            fields=[
                ("Ticket", f"#{closed.id}"),
                ("Type", ticket_type.label),
                *(
                    [("Service", closed.service_name or "Not recorded")]
                    if closed.kind == tickets.SERVICE.key
                    else []
                ),
            ],
            note=result.note,
        )
    except Exception:  # noqa: BLE001 - the close must not fail over logging
        log.exception("tickets: close log failed for #%s", closed.id)

    log.info(
        "tickets: %s closed ticket #%s (%s)",
        interaction.user.id,
        closed.id,
        result.note,
    )


async def on_close_cancel(interaction: discord.Interaction) -> None:
    ticket_id = _ticket_id(_custom_id(interaction), tickets.CLOSE_CANCEL_PREFIX)
    guild = interaction.guild
    if ticket_id is None or guild is None:
        return await _error(interaction, "That close button is malformed.")

    book = tickets.book(interaction.client)
    config = book.config(guild.id)
    ticket = book.by_id(ticket_id)
    if ticket is None or ticket.guild_id != guild.id:
        return await _error(interaction, "This ticket no longer exists.")
    if interaction.channel_id != ticket.channel_id:
        return await _error(interaction, "This close button belongs to another ticket.")

    allowed = _can_close(interaction, config)
    if ticket.kind == tickets.SERVICE.key and interaction.user.id == ticket.user_id:
        allowed = True
    if not allowed:
        return await _error(
            interaction,
            "Only staff can close tickets.",
            title="Not allowed",
        )

    try:
        await interaction.response.edit_message(
            view=ui.notice(
                f"Ticket **#{ticket.id}** stays open.",
                title="Kept open",
            )
        )
    except discord.HTTPException:
        log.warning("tickets: keep-open update failed for #%s", ticket.id)


def setup(bot: discord.Client) -> None:
    router = bot.components  # type: ignore[attr-defined]
    router.register(f"{tickets.PANEL_OPEN_PREFIX}*", on_open)
    router.register(tickets.SERVICE_MODAL_ID, on_service_modal)
    router.register(tickets.SETUP_PANEL_ID, on_setup_select)
    router.register(tickets.SETUP_CATEGORY_ID, on_setup_select)
    router.register(tickets.SETUP_STAFF_ID, on_setup_select)
    router.register(tickets.SETUP_POST_ID, on_setup_post)
    router.register(tickets.SETUP_REFRESH_ID, on_setup_refresh)
    router.register(tickets.SETUP_CLOSE_ID, on_setup_close)
    router.register(f"{tickets.CLOSE_PREFIX}*", on_close)
    router.register(f"{tickets.CLOSE_CONFIRM_PREFIX}*", on_close_confirm)
    router.register(f"{tickets.CLOSE_CANCEL_PREFIX}*", on_close_cancel)
