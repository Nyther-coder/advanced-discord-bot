"""Panel, DM, setup, and review buttons for staff applications."""

from __future__ import annotations

import logging

import discord

from bot.config import staff_apps as settings
from bot.lib import staff_apps, ui

log = logging.getLogger("bot.staff_apps.components")


def _custom_id(interaction: discord.Interaction) -> str:
    data = interaction.data or {}
    return data.get("custom_id", "") if hasattr(data, "get") else ""


def _values(interaction: discord.Interaction) -> list[str]:
    data = interaction.data or {}
    raw = data.get("values", []) if hasattr(data, "get") else []
    return [value for value in raw if isinstance(value, str)]


def _selected_channel(interaction: discord.Interaction) -> discord.abc.GuildChannel | None:
    values = _values(interaction)
    if not values or interaction.guild is None:
        return None
    try:
        channel_id = int(values[0])
    except ValueError:
        return None
    return interaction.guild.get_channel(channel_id)


def _selected_roles(interaction: discord.Interaction) -> list[discord.Role]:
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
    return bool(
        getattr(permissions, "administrator", False)
        or getattr(permissions, "manage_guild", False)
    )


def _can_review(interaction: discord.Interaction) -> bool:
    guild = interaction.guild
    if guild is None:
        return False
    if getattr(interaction.user, "id", 0) == getattr(guild, "owner_id", 0):
        return True
    permissions = getattr(interaction.user, "guild_permissions", None)
    if permissions is None:
        return False
    return bool(
        getattr(permissions, "administrator", False)
        or getattr(permissions, "manage_guild", False)
        or getattr(permissions, "manage_roles", False)
    )


async def _reply(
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
        log.warning("staff apps: could not reply to %s", interaction.user.id)


async def _error(
    interaction: discord.Interaction,
    body: str,
    *,
    title: str = "Applications",
    ephemeral: bool = True,
) -> None:
    await _reply(interaction, ui.error(body, title=title), ephemeral=ephemeral)


async def _notice(
    interaction: discord.Interaction,
    body: str,
    *,
    title: str,
    ephemeral: bool = True,
) -> None:
    await _reply(interaction, ui.notice(body, title=title), ephemeral=ephemeral)


async def _edit_setup(interaction: discord.Interaction, track: staff_apps.Track) -> None:
    guild = interaction.guild
    if guild is None:
        return
    book = staff_apps.book(interaction.client)
    view = staff_apps.setup_card(
        track,
        guild,
        book.config(guild.id, track.key),
        pending_count=book.pending_count(guild.id, track.key),
    )
    try:
        if interaction.response.is_done():
            await interaction.edit_original_response(view=view)
        else:
            await interaction.response.edit_message(view=view)
    except discord.HTTPException:
        log.warning("staff apps: setup card update failed")


def _application_id(custom_id: str) -> int | None:
    parts = custom_id.split(":")
    if len(parts) < 3:
        return None
    try:
        application_id = int(parts[2])
    except ValueError:
        return None
    return application_id if application_id > 0 else None


async def _fetch_member(guild: discord.Guild, user_id: int) -> discord.Member | None:
    member = guild.get_member(user_id)
    if member is not None:
        return member
    try:
        return await guild.fetch_member(user_id)
    except discord.NotFound:
        return None
    except discord.HTTPException:
        log.warning("staff apps: could not fetch member %s", user_id)
        return None


async def _fetch_user(bot: discord.Client, user_id: int) -> discord.abc.User | None:
    try:
        return await bot.fetch_user(user_id)
    except discord.HTTPException:
        return None


async def _send_question(
    interaction: discord.Interaction,
    track: staff_apps.Track,
    application: staff_apps.Application,
) -> bool:
    try:
        await interaction.followup.send(
            view=staff_apps.question_card(track, application)
        )
        return True
    except discord.HTTPException:
        log.warning(
            "staff apps: question DM failed for application #%s", application.id
        )
        return False


async def _apply(interaction: discord.Interaction, track: staff_apps.Track) -> None:
    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")
    if interaction.user.bot:
        return await _error(interaction, "Bots cannot apply.", title="Not available")
    if not settings.ENABLED:
        return await _notice(
            interaction,
            "Applications are turned off right now.",
            title="Applications closed",
        )

    await interaction.response.defer(ephemeral=True)
    book = staff_apps.book(interaction.client)
    config = book.config(guild.id, track.key)
    problem = staff_apps.config_problem(guild, track, config)
    if problem:
        return await interaction.followup.send(
            view=ui.notice(problem, title="Applications are not ready"),
            ephemeral=True,
        )

    async with book.lock:
        existing = book.blocking_for_user(interaction.user.id)
        application = (
            book.create(guild.id, interaction.user.id, track.key)
            if existing is None
            else None
        )

    if existing is not None:
        existing_track = staff_apps.track_for_key(existing.kind) or track
        if existing.status == staff_apps.PENDING:
            sent = await staff_apps.send_dm(
                interaction.user,
                staff_apps.start_card(existing_track, existing),
                fallback=(
                    f"Your {existing_track.title} application is waiting. "
                    "Open this DM and press Start application."
                ),
            )
            if sent:
                return await interaction.followup.send(
                    view=ui.notice(
                        f"I sent your **{existing_track.title}** start prompt "
                        "again. Check your DMs.",
                        title="Check your DMs",
                    ),
                    ephemeral=True,
                )
            book.delete(existing.id)
            return await interaction.followup.send(
                view=ui.error(
                    "I could not DM you. Open **Privacy & Safety → Allow direct "
                    "messages from server members**, then press Apply again.",
                    title="Open your DMs",
                ),
                ephemeral=True,
            )

        if existing.status == staff_apps.IN_PROGRESS:
            sent = await staff_apps.send_dm(
                interaction.user,
                staff_apps.question_card(existing_track, existing),
                fallback=(
                    f"Your {existing_track.title} application is in progress. "
                    "Open this DM and continue answering the questions."
                ),
            )
            if sent:
                return await interaction.followup.send(
                    view=ui.notice(
                        f"I sent your current **{existing_track.title}** "
                        "question again. Check your DMs.",
                        title="Check your DMs",
                    ),
                    ephemeral=True,
                )
            return await interaction.followup.send(
                view=ui.error(
                    "I could not DM you. Open **Privacy & Safety → Allow direct "
                    "messages from server members**, then press Apply again.",
                    title="Open your DMs",
                ),
                ephemeral=True,
            )

        if existing.status == staff_apps.COMPLETE:
            delivered, problem = await staff_apps.deliver_application(
                interaction.client, existing
            )
            if delivered is None:
                return await interaction.followup.send(
                    view=ui.error(
                        problem or "I could not send your application to staff.",
                        title="Application not sent",
                    ),
                    ephemeral=True,
                )
            if delivered.status == staff_apps.SUBMITTED:
                await staff_apps.send_dm(
                    interaction.user,
                    staff_apps.submitted_card(existing_track, delivered),
                    fallback=(
                        f"Your {existing_track.title} application was sent to staff."
                    ),
                )
            return await interaction.followup.send(
                view=ui.success(
                    "Your completed application was sent to staff for review.",
                    title="Application submitted",
                ),
                ephemeral=True,
            )

        return await interaction.followup.send(
            view=ui.notice(
                "You already have an application waiting for staff review.\n"
                f"{existing_track.title} · application **#{existing.id}**",
                title="Already under review",
            ),
            ephemeral=True,
        )

    if application is None:
        return await interaction.followup.send(
            view=ui.error(
                "I could not create an application right now. Try again.",
                title="Application not started",
            ),
            ephemeral=True,
        )
    sent = await staff_apps.send_dm(
        interaction.user,
        staff_apps.start_card(track, application),
        fallback=(
            f"You requested to apply for {track.title}. "
            "Open this DM and press Start application."
        ),
    )
    if not sent:
        book.delete(application.id)
        return await interaction.followup.send(
            view=ui.error(
                "I could not DM you. Open **Privacy & Safety → Allow direct "
                "messages from server members**, then press Apply again.",
                title="Open your DMs",
            ),
            ephemeral=True,
        )

    await interaction.followup.send(
        view=ui.success(
            (
                f"I sent you a DM for **{track.title}**. Open it and press "
                "**Start application** to begin."
            ),
            title="Check your DMs",
            footer="If the DM is not there, check your privacy settings and press Apply again.",
        ),
        ephemeral=True,
    )
    log.info("staff apps: %s started %s application #%s", interaction.user.id, track.key, application.id)


async def _start(interaction: discord.Interaction, track: staff_apps.Track) -> None:
    application_id = _application_id(_custom_id(interaction))
    if application_id is None:
        return await _error(interaction, "That button is malformed.", ephemeral=False)
    book = staff_apps.book(interaction.client)
    application = book.by_id(application_id)
    if application is None or application.kind != track.key:
        return await _notice(
            interaction,
            "This application no longer exists.",
            title="Application missing",
            ephemeral=False,
        )
    if application.user_id != interaction.user.id:
        return await _error(
            interaction,
            "Only the applicant can start this application.",
            ephemeral=False,
        )
    if application.status != staff_apps.PENDING:
        return await _notice(
            interaction,
            "This application has already been started or closed.",
            title="Already handled",
            ephemeral=False,
        )

    await interaction.response.defer()
    started = book.start(application.id)
    if started is None:
        return await _error(
            interaction,
            "This application has already been started or closed.",
            ephemeral=False,
        )

    try:
        await interaction.edit_original_response(view=staff_apps.started_card(track))
    except discord.HTTPException:
        log.warning("staff apps: could not edit start prompt for #%s", application.id)

    if not await _send_question(interaction, track, started):
        log.warning(
            "staff apps: could not send the first question for #%s", application.id
        )
    log.info(
        "staff apps: %s started application #%s (%s)",
        interaction.user.id,
        application.id,
        track.key,
    )


async def _cancel(interaction: discord.Interaction, track: staff_apps.Track) -> None:
    application_id = _application_id(_custom_id(interaction))
    if application_id is None:
        return await _error(interaction, "That button is malformed.", ephemeral=False)
    book = staff_apps.book(interaction.client)
    application = book.by_id(application_id)
    if application is None or application.kind != track.key:
        return await _notice(
            interaction,
            "This application no longer exists.",
            title="Application missing",
            ephemeral=False,
        )
    if application.user_id != interaction.user.id:
        return await _error(
            interaction,
            "Only the applicant can cancel this application.",
            ephemeral=False,
        )

    await interaction.response.defer()
    cancelled = book.cancel(application.id)
    if cancelled is None:
        return await _notice(
            interaction,
            "This application has already been submitted or closed.",
            title="Already handled",
            ephemeral=False,
        )
    try:
        await interaction.edit_original_response(view=staff_apps.cancelled_card(track))
    except discord.HTTPException:
        await _reply(
            interaction,
            staff_apps.cancelled_card(track),
            ephemeral=False,
        )
    log.info(
        "staff apps: %s cancelled application #%s (%s)",
        interaction.user.id,
        application.id,
        track.key,
    )


async def _edit_report(
    interaction: discord.Interaction,
    application: staff_apps.Application,
    member: discord.Member | None,
) -> None:
    guild = interaction.guild
    message = interaction.message
    if guild is None or message is None:
        return
    try:
        await message.edit(
            view=staff_apps.review_card(application, guild, member),
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.warning(
            "staff apps: could not edit review card for #%s", application.id
        )


async def _review(
    interaction: discord.Interaction,
    track: staff_apps.Track,
    decision: str,
) -> None:
    application_id = _application_id(_custom_id(interaction))
    if application_id is None:
        return await _error(interaction, "That review button is malformed.")
    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")
    if not _can_review(interaction):
        return await _error(
            interaction,
            "Only administrators or staff with **Manage Roles** or "
            "**Manage Server** can review applications.",
            title="Not allowed",
        )

    await interaction.response.defer(ephemeral=True)
    book = staff_apps.book(interaction.client)
    application = book.by_id(application_id)
    if application is None or application.guild_id != guild.id or application.kind != track.key:
        return await interaction.followup.send(
            view=ui.error(
                "This application no longer exists.",
                title="Application missing",
            ),
            ephemeral=True,
        )

    if application.status != staff_apps.SUBMITTED:
        member = await _fetch_member(guild, application.user_id)
        await _edit_report(interaction, application, member)
        return await interaction.followup.send(
            view=ui.notice(
                "This application was already reviewed or closed.",
                title="Already handled",
            ),
            ephemeral=True,
        )

    member = await _fetch_member(guild, application.user_id)
    note = ""
    if decision == "accept":
        if member is None:
            return await interaction.followup.send(
                view=ui.error(
                    "The applicant is no longer in the server, so the roles "
                    "cannot be given.",
                    title="Applicant missing",
                ),
                ephemeral=True,
            )
        config = book.config(guild.id, track.key)
        roles, problem = await staff_apps.assign_accept_roles(
            guild,
            member,
            track,
            config,
            reviewer_id=interaction.user.id,
        )
        if problem:
            return await interaction.followup.send(
                view=ui.error(problem, title="Roles not given"),
                ephemeral=True,
            )
        note = f"Accepted with {staff_apps.format_roles(roles)}."
        reviewed = book.mark_reviewed(
            application.id,
            status=staff_apps.ACCEPTED,
            reviewer_id=interaction.user.id,
            note=note,
        )
        if reviewed is None:
            current = book.by_id(application.id)
            if current is not None:
                await _edit_report(interaction, current, member)
            return await interaction.followup.send(
                view=ui.notice(
                    "This application was already reviewed by someone else.",
                    title="Already handled",
                ),
                ephemeral=True,
            )
        await _edit_report(interaction, reviewed, member)
        dm_ok = await staff_apps.send_dm(
            member,
            staff_apps.accepted_dm(track, roles),
            fallback=(
                f"Your {track.title} application was accepted. "
                f"You were given: {staff_apps.format_roles(roles)}."
            ),
        )
        await interaction.followup.send(
            view=ui.success(
                f"Application **#{application.id}** accepted.\n"
                f"Roles given: {staff_apps.format_roles(roles)}."
                + ("" if dm_ok else "\nI could not DM the applicant."),
                title="Application accepted",
            ),
            ephemeral=True,
        )
        log.info(
            "staff apps: %s accepted application #%s (%s)",
            interaction.user.id,
            application.id,
            track.key,
        )
        return

    reviewed = book.mark_reviewed(
        application.id,
        status=staff_apps.REJECTED,
        reviewer_id=interaction.user.id,
        note="Rejected by staff.",
    )
    if reviewed is None:
        current = book.by_id(application.id)
        if current is not None:
            await _edit_report(interaction, current, member)
        return await interaction.followup.send(
            view=ui.notice(
                "This application was already reviewed by someone else.",
                title="Already handled",
            ),
            ephemeral=True,
        )
    await _edit_report(interaction, reviewed, member)

    user = member
    if user is None:
        user = await _fetch_user(interaction.client, application.user_id)
    dm_ok = False
    if user is not None:
        dm_ok = await staff_apps.send_dm(
            user,
            staff_apps.rejected_dm(track),
            fallback=(
                f"Your {track.title} application was reviewed. "
                "The team decided not to move forward this time. "
                "You are welcome to apply again later."
            ),
        )
    await interaction.followup.send(
        view=ui.notice(
            f"Application **#{application.id}** rejected."
            + ("" if dm_ok else "\nI could not DM the applicant."),
            title="Application rejected",
        ),
        ephemeral=True,
    )
    log.info(
        "staff apps: %s rejected application #%s (%s)",
        interaction.user.id,
        application.id,
        track.key,
    )


async def _setup_select(
    interaction: discord.Interaction,
    track: staff_apps.Track,
    field: str,
) -> None:
    if not _can_setup(interaction):
        return await _error(
            interaction,
            "Only staff with **Manage Server** can change application setup.",
            title="Not allowed",
        )
    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")

    book = staff_apps.book(interaction.client)
    if field in {"panel", "review"}:
        channel = _selected_channel(interaction)
        if channel is None:
            return await _error(
                interaction,
                "Choose a normal text channel.",
                title="Unsupported channel",
            )
        problem = staff_apps.channel_problem(guild, channel)
        if problem:
            return await _error(interaction, problem, title="Channel not usable")
        if field == "panel":
            book.set_panel_channel(guild.id, track.key, channel.id)
        else:
            book.set_review_channel(guild.id, track.key, channel.id)
        return await _edit_setup(interaction, track)

    roles = _selected_roles(interaction)
    if len(roles) != 2:
        return await _error(
            interaction,
            "Choose exactly **2** acceptance roles.",
            title="Pick two roles",
        )
    problems = [staff_apps.role_problem(guild, role) for role in roles]
    for problem in problems:
        if problem:
            return await _error(interaction, problem, title="Role not usable")
    book.set_accept_roles(
        guild.id,
        track.key,
        tuple(role.id for role in roles),
    )
    await _edit_setup(interaction, track)


async def _setup_post(
    interaction: discord.Interaction,
    track: staff_apps.Track,
) -> None:
    if not _can_setup(interaction):
        return await _error(
            interaction,
            "Only staff with **Manage Server** can change application setup.",
            title="Not allowed",
        )
    guild = interaction.guild
    if guild is None:
        return await _error(interaction, "Use this inside a server.", title="Server only")
    await interaction.response.defer(ephemeral=True)
    message, problem = await staff_apps.post_panel(
        interaction.client, guild, track
    )
    if problem:
        return await interaction.edit_original_response(
            view=ui.error(problem, title="Panel not posted")
        )
    book = staff_apps.book(interaction.client)
    config = book.config(guild.id, track.key)
    panel = guild.get_channel(config.panel_channel_id)
    review = guild.get_channel(config.review_channel_id)
    if message is None or panel is None or review is None:
        return await interaction.edit_original_response(
            view=ui.error(
                "The panel was posted, but its channel is no longer available.",
                title="Panel posted",
            )
        )
    await interaction.edit_original_response(
        view=staff_apps.panel_posted_card(track, panel, message, review)
    )
    log.info(
        "staff apps: %s posted the %s panel in %s",
        interaction.user.id,
        track.key,
        panel.id,
    )


async def _setup_close(
    interaction: discord.Interaction,
    track: staff_apps.Track,
) -> None:
    if not _can_setup(interaction):
        return await _error(
            interaction,
            "Only staff with **Manage Server** can change application setup.",
            title="Not allowed",
        )
    try:
        await interaction.response.edit_message(
            view=ui.notice(
                f"Setup closed. Run `?{track.command} setup` again to reopen it.",
                title="Setup closed",
            )
        )
    except discord.HTTPException:
        log.warning("staff apps: setup close failed")


async def on_component(interaction: discord.Interaction) -> None:
    custom_id = _custom_id(interaction)
    parts = custom_id.split(":")
    if len(parts) < 2:
        return
    track = staff_apps.track_for_command(parts[0])
    if track is None:
        return
    action = parts[1]

    if action == "apply":
        return await _apply(interaction, track)
    if action == "start":
        return await _start(interaction, track)
    if action == "cancel":
        return await _cancel(interaction, track)
    if action in {"accept", "reject"}:
        return await _review(interaction, track, action)
    if action == "setup":
        if len(parts) < 3:
            return await _error(interaction, "That setup button is malformed.")
        field = parts[2]
        if field in {"panel", "review", "roles"}:
            return await _setup_select(interaction, track, field)
        if field == "post":
            return await _setup_post(interaction, track)
        if field == "refresh":
            if not _can_setup(interaction):
                return await _error(
                    interaction,
                    "Only staff with **Manage Server** can change application setup.",
                    title="Not allowed",
                )
            return await _edit_setup(interaction, track)
        if field == "close":
            return await _setup_close(interaction, track)
        return await _error(interaction, "That setup button is malformed.")

    return await _error(interaction, "That application button is malformed.")


def setup(bot: discord.Client) -> None:
    router = bot.components  # type: ignore[attr-defined]
    router.register("staffapp:*", on_component)
    router.register("serviceapp:*", on_component)
