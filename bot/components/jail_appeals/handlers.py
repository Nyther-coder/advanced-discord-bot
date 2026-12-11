from __future__ import annotations

import logging

import discord

from bot.config import moderation, theme
from bot.lib import emoji, jail_appeals, ui
from bot.lib.modlog import log_action
from bot.lib.notify import notify

E = emoji.E
log = logging.getLogger("bot.jail_appeals.components")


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


def _selected_channel(interaction: discord.Interaction) -> discord.TextChannel | None:
    data = interaction.data or {}
    values = data.get("values", []) if hasattr(data, "get") else []
    if not values or interaction.guild is None:
        return None
    channel = interaction.guild.get_channel(int(values[0]))
    if channel is None or not hasattr(channel, "send"):
        return None
    return channel


def _can_setup(interaction: discord.Interaction) -> bool:
    permissions = getattr(interaction.user, "guild_permissions", None)
    if permissions is None:
        return False
    return bool(permissions.administrator or permissions.manage_guild)


def _can_review(interaction: discord.Interaction) -> bool:
    permissions = getattr(interaction.user, "guild_permissions", None)
    if permissions is None:
        return False
    return bool(permissions.administrator or permissions.manage_roles)


def _jail_role(guild: discord.Guild) -> discord.Role | None:
    return guild.get_role(moderation.JAIL_ROLE_ID)


def _holds(member: discord.Member, role: discord.Role) -> bool:
    return any(getattr(held, "id", 0) == role.id for held in getattr(member, "roles", ()))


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


def _hierarchy_problem(guild: discord.Guild, member: discord.Member) -> str | None:
    me = getattr(guild, "me", None)
    if me is None:
        return "I cannot read my permissions right now."
    top = getattr(me, "top_role", None)
    member_top = getattr(member, "top_role", None)
    if top is None or member_top is None:
        return None
    top_position = getattr(top, "position", None)
    member_position = getattr(member_top, "position", None)
    if top_position is not None and member_position is not None:
        if top_position <= member_position:
            return f"My role needs to sit above {member.mention}'s highest role."
    return None


async def _send(
    interaction: discord.Interaction,
    widget: discord.ui.LayoutView,
    *,
    ephemeral: bool = True,
) -> None:
    try:
        if interaction.response.is_done():
            await interaction.followup.send(view=widget, ephemeral=ephemeral)
        else:
            await interaction.response.send_message(view=widget, ephemeral=ephemeral)
    except discord.HTTPException:
        log.warning("jail appeals: could not respond to %s", interaction.user.id)


async def _error(
    interaction: discord.Interaction,
    body: str,
    *,
    title: str = "Jail appeal",
) -> None:
    await _send(interaction, ui.error(body, title=title))


async def _notice(
    interaction: discord.Interaction,
    body: str,
    *,
    title: str,
) -> None:
    await _send(interaction, ui.notice(body, title=title))


async def _edit_setup(interaction: discord.Interaction) -> None:
    guild = interaction.guild
    if guild is None:
        return
    book = jail_appeals.book(interaction.client)
    view = jail_appeals.setup_card(
        guild,
        book.config(guild.id),
        pending_count=book.pending_count(guild.id),
    )
    try:
        if interaction.response.is_done():
            await interaction.edit_original_response(view=view)
        else:
            await interaction.response.edit_message(view=view)
    except discord.HTTPException:
        log.warning("jail appeals: setup card update failed")


async def _edit_appeal_card(
    interaction: discord.Interaction,
    appeal: jail_appeals.Appeal,
    member: discord.Member | None,
) -> None:
    guild = interaction.guild
    message = interaction.message
    if guild is None or message is None:
        return
    try:
        await message.edit(
            view=jail_appeals.appeal_card(appeal, guild, member),
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.warning("jail appeals: appeal card update failed for #%s", appeal.id)


async def on_open(interaction: discord.Interaction) -> None:
    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")

    role = _jail_role(guild)
    if role is None:
        return await _notice(
            interaction,
            "Appeals are not available right now. Ask staff to finish setup.",
            title="Appeals unavailable",
        )

    member = await _member(guild, interaction.user.id)
    if member is None:
        return await _error(
            interaction,
            "I cannot find your member record in this server.",
            title="Member missing",
        )
    if not _holds(member, role):
        return await _notice(
            interaction,
            "You are not jailed, so there is nothing to appeal.",
            title="Not jailed",
        )

    pending = jail_appeals.book(interaction.client).pending_for(guild.id, member.id)
    if pending is not None:
        return await _notice(
            interaction,
            "Your appeal is already waiting for staff review.\n"
            f"Appeal #{pending.id} · submitted <t:{int(pending.created_at)}:R>",
            title="Appeal already open",
        )

    await interaction.response.send_modal(jail_appeals.appeal_modal())


async def on_submit(interaction: discord.Interaction) -> None:
    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")

    await interaction.response.defer(ephemeral=True)

    text = _modal_value(interaction).strip()
    if len(text) < jail_appeals.MIN_APPEAL_LENGTH:
        return await interaction.followup.send(
            view=ui.error(
                f"Write at least **{jail_appeals.MIN_APPEAL_LENGTH}** characters.",
                title="Appeal too short",
            ),
            ephemeral=True,
        )
    if len(text) > jail_appeals.MAX_APPEAL_LENGTH:
        return await interaction.followup.send(
            view=ui.error(
                f"Keep the appeal under **{jail_appeals.MAX_APPEAL_LENGTH}** characters.",
                title="Appeal too long",
            ),
            ephemeral=True,
        )

    role = _jail_role(guild)
    if role is None:
        return await interaction.followup.send(
            view=ui.error(
                "Appeals are not available right now. Ask staff to finish setup.",
                title="Appeals unavailable",
            ),
            ephemeral=True,
        )

    member = await _member(guild, interaction.user.id)
    if member is None or not _holds(member, role):
        return await interaction.followup.send(
            view=ui.notice(
                "You are not jailed, so there is nothing to appeal.",
                title="Not jailed",
            ),
            ephemeral=True,
        )

    book = jail_appeals.book(interaction.client)
    config = book.config(guild.id)
    appeal_channel = guild.get_channel(config.appeal_channel_id)
    if appeal_channel is None or not hasattr(appeal_channel, "send"):
        return await interaction.followup.send(
            view=ui.error(
                "The staff appeal channel is not configured. Ask staff to run setup.",
                title="Appeals unavailable",
            ),
            ephemeral=True,
        )
    problem = jail_appeals.channel_problem(guild, appeal_channel)
    if problem:
        return await interaction.followup.send(
            view=ui.error(problem, title="Appeals unavailable"),
            ephemeral=True,
        )

    async with book.lock:
        pending = book.pending_for(guild.id, member.id)
        if pending is not None:
            existing = pending
        else:
            appeal = book.create(guild.id, member.id, text)
            existing = None

    if existing is not None:
        return await interaction.followup.send(
            view=ui.notice(
                "Your appeal is already waiting for staff review.\n"
                f"Appeal #{existing.id} · submitted <t:{int(existing.created_at)}:R>",
                title="Appeal already open",
            ),
            ephemeral=True,
        )

    try:
        message = await appeal_channel.send(
            view=jail_appeals.appeal_card(appeal, guild, member),
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        book.delete(appeal.id)
        log.exception("jail appeals: could not post appeal #%s", appeal.id)
        return await interaction.followup.send(
            view=ui.error(
                "I could not send your appeal to staff. Try again in a moment.",
                title="Appeal not sent",
            ),
            ephemeral=True,
        )

    book.attach_message(appeal.id, appeal_channel.id, message.id)
    await interaction.followup.send(
        view=ui.card(
            title=f"{E.inbox} Appeal sent",
            body=(
                "Your appeal is waiting for staff review.\n"
                f"Appeal **#{appeal.id}** · submitted <t:{int(appeal.created_at)}:R>"
            ),
            footer="One appeal at a time · Staff review every appeal.",
            accent=theme.SUCCESS,
        ),
        ephemeral=True,
    )
    log.info(
        "jail appeals: %s submitted appeal #%s in guild %s",
        member.id,
        appeal.id,
        guild.id,
    )


async def on_review(interaction: discord.Interaction) -> None:
    custom_id = _custom_id(interaction)
    parts = custom_id.split(":")
    if len(parts) != 3:
        return await _error(interaction, "That review button is malformed.")
    decision = parts[1]
    if decision not in {"accept", "reject"}:
        return await _error(interaction, "That review button is malformed.")
    try:
        appeal_id = int(parts[2])
    except ValueError:
        return await _error(interaction, "That review button is malformed.")

    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")
    if not _can_review(interaction):
        return await _error(
            interaction,
            "Only staff with **Manage Roles** can review appeals.",
            title="Not allowed",
        )

    book = jail_appeals.book(interaction.client)
    appeal = book.by_id(appeal_id)
    if appeal is None or appeal.guild_id != guild.id:
        return await _error(
            interaction,
            "This appeal no longer exists.",
            title="Appeal missing",
        )

    await interaction.response.defer(ephemeral=True)

    role = _jail_role(guild)
    member = await _member(guild, appeal.user_id)
    problem = ""
    already: jail_appeals.Appeal | None = None
    resolved: jail_appeals.Appeal | None = None
    note = ""

    async with book.lock:
        current = book.by_id(appeal_id)
        if current is None or current.guild_id != guild.id:
            problem = "This appeal no longer exists."
        elif current.status != jail_appeals.PENDING:
            already = current
        elif decision == "accept":
            if role is None:
                problem = "The jail role is not configured. Set `JAIL_ROLE_ID` and restart."
            elif member is None:
                note = "Member left the server."
                resolved = book.resolve(
                    appeal_id,
                    status=jail_appeals.ACCEPTED,
                    reviewer_id=interaction.user.id,
                    note=note,
                )
            elif not _holds(member, role):
                note = "Jail role was already removed."
                resolved = book.resolve(
                    appeal_id,
                    status=jail_appeals.ACCEPTED,
                    reviewer_id=interaction.user.id,
                    note=note,
                )
            else:
                problem = _hierarchy_problem(guild, member) or ""
                if not problem:
                    try:
                        await member.remove_roles(
                            role,
                            reason=f"Jail appeal #{appeal_id} accepted by {interaction.user.id}",
                        )
                    except discord.Forbidden:
                        problem = f"I lack permission to remove {role.mention}."
                    except discord.HTTPException:
                        problem = "Discord refused to remove the jail role. Try again."
                    else:
                        note = "Jail role removed."
                        resolved = book.resolve(
                            appeal_id,
                            status=jail_appeals.ACCEPTED,
                            reviewer_id=interaction.user.id,
                            note=note,
                        )
        else:
            if member is None:
                note = "Member left the server."
            elif role is not None and _holds(member, role):
                note = "Member remains jailed."
            else:
                note = "Member is no longer jailed."
            resolved = book.resolve(
                appeal_id,
                status=jail_appeals.REJECTED,
                reviewer_id=interaction.user.id,
                note=note,
            )

    if already is not None:
        await _edit_appeal_card(interaction, already, member)
        reviewer = f" by <@{already.reviewer_id}>" if already.reviewer_id else ""
        return await interaction.followup.send(
            view=ui.notice(
                f"This appeal was already **{already.status}**{reviewer}.",
                title="Already reviewed",
            ),
            ephemeral=True,
        )

    if problem:
        return await interaction.followup.send(
            view=ui.error(problem, title="Appeal not changed"),
            ephemeral=True,
        )

    if resolved is None:
        return await interaction.followup.send(
            view=ui.error(
                "The appeal could not be updated. Try again.",
                title="Appeal not changed",
            ),
            ephemeral=True,
        )

    await _edit_appeal_card(interaction, resolved, member)

    if resolved.status == jail_appeals.ACCEPTED:
        timers = getattr(interaction.client, "timers", None)
        if timers is not None:
            timers.cancel(kind="jail", guild_id=guild.id, user_id=resolved.user_id)
        if member is not None:
            try:
                await notify(
                    member,
                    action="Jail lifted",
                    guild=guild,
                    reason="Your jail appeal was accepted.",
                    note="You can use the server normally again.",
                )
            except Exception:  # noqa: BLE001 - the decision must not fail over a DM
                log.exception("jail appeals: accepted DM failed for %s", appeal.user_id)
        try:
            await log_action(
                interaction.client,
                action="Jail lifted",
                guild=guild,
                target=member,
                moderator=interaction.user,
                reason=f"Jail appeal #{appeal_id} accepted",
                fields=[("Appeal", f"#{appeal_id}")],
                note=note or None,
            )
        except Exception:  # noqa: BLE001
            log.exception("jail appeals: accept mod log failed")

        if member is not None:
            body = f"{member.mention}'s appeal was accepted.\n{note}"
        else:
            body = f"<@{appeal.user_id}>'s appeal was accepted.\n{note}"
        await interaction.followup.send(
            view=ui.success(body, title="Appeal accepted"),
            ephemeral=True,
        )
        log.info(
            "jail appeals: %s accepted appeal #%s (%s)",
            interaction.user.id,
            appeal_id,
            note,
        )
        return

    if member is not None:
        try:
            await notify(
                member,
                action="Jail appeal rejected",
                guild=guild,
                reason="Your appeal was reviewed by staff.",
                note="You remain jailed. You can submit another appeal from the panel.",
            )
        except Exception:  # noqa: BLE001
            log.exception("jail appeals: rejected DM failed for %s", appeal.user_id)
    try:
        await log_action(
            interaction.client,
            action="Jail appeal rejected",
            guild=guild,
            target=member,
            moderator=interaction.user,
            reason=f"Jail appeal #{appeal_id} rejected",
            fields=[("Appeal", f"#{appeal_id}")],
            note=note or None,
        )
    except Exception:  # noqa: BLE001
        log.exception("jail appeals: reject mod log failed")

    await interaction.followup.send(
        view=ui.notice(
            f"Appeal **#{appeal_id}** was rejected.\n{note}",
            title="Appeal rejected",
        ),
        ephemeral=True,
    )
    log.info(
        "jail appeals: %s rejected appeal #%s (%s)",
        interaction.user.id,
        appeal_id,
        note,
    )


async def on_setup_select(interaction: discord.Interaction) -> None:
    if not _can_setup(interaction):
        return await _error(
            interaction,
            "Only staff with **Manage Server** can change jail appeal setup.",
            title="Not allowed",
        )
    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")

    channel = _selected_channel(interaction)
    if channel is None:
        return await _error(
            interaction,
            "Choose a normal text channel.",
            title="Unsupported channel",
        )
    problem = jail_appeals.channel_problem(guild, channel)
    if problem:
        return await _error(interaction, problem, title="Channel not usable")

    book = jail_appeals.book(interaction.client)
    if _custom_id(interaction) == jail_appeals.SETUP_PANEL_ID:
        book.set_panel_channel(guild.id, channel.id)
    else:
        book.set_appeal_channel(guild.id, channel.id)
    await _edit_setup(interaction)


async def on_setup_refresh(interaction: discord.Interaction) -> None:
    if not _can_setup(interaction):
        return await _error(
            interaction,
            "Only staff with **Manage Server** can change jail appeal setup.",
            title="Not allowed",
        )
    await _edit_setup(interaction)


async def on_setup_close(interaction: discord.Interaction) -> None:
    if not _can_setup(interaction):
        return await _error(
            interaction,
            "Only staff with **Manage Server** can change jail appeal setup.",
            title="Not allowed",
        )
    view = ui.notice(
        "Setup closed. Run `?jailappeal setup` again to reopen it.",
        title="Setup closed",
    )
    try:
        await interaction.response.edit_message(view=view)
    except discord.HTTPException:
        log.warning("jail appeals: setup close failed")


async def on_setup_post(interaction: discord.Interaction) -> None:
    if not _can_setup(interaction):
        return await _error(
            interaction,
            "Only staff with **Manage Server** can change jail appeal setup.",
            title="Not allowed",
        )
    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")

    await interaction.response.defer(ephemeral=True)
    message, problem = await jail_appeals.post_panel(interaction.client, guild)
    if problem:
        return await interaction.edit_original_response(
            view=ui.error(problem, title="Panel not posted")
        )

    book = jail_appeals.book(interaction.client)
    config = book.config(guild.id)
    panel = guild.get_channel(config.panel_channel_id)
    appeal = guild.get_channel(config.appeal_channel_id)
    if message is None or panel is None or appeal is None:
        return await interaction.edit_original_response(
            view=ui.error(
                "The panel was posted, but its channel is no longer available.",
                title="Panel posted",
            )
        )
    await interaction.edit_original_response(
        view=jail_appeals.panel_posted_card(panel, message, appeal)
    )
    log.info(
        "jail appeals: %s posted the panel in %s",
        interaction.user.id,
        panel.id,
    )


def setup(bot: discord.Client) -> None:
    router = bot.components  # type: ignore[attr-defined]
    router.register(jail_appeals.PANEL_OPEN_ID, on_open)
    router.register(jail_appeals.MODAL_ID, on_submit)
    router.register(jail_appeals.SETUP_PANEL_ID, on_setup_select)
    router.register(jail_appeals.SETUP_APPEAL_ID, on_setup_select)
    router.register(jail_appeals.SETUP_POST_ID, on_setup_post)
    router.register(jail_appeals.SETUP_REFRESH_ID, on_setup_refresh)
    router.register(jail_appeals.SETUP_CLOSE_ID, on_setup_close)
    router.register(f"{jail_appeals.ACCEPT_PREFIX}*", on_review)
    router.register(f"{jail_appeals.REJECT_PREFIX}*", on_review)
