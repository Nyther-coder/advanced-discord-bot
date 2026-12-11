from __future__ import annotations

import time

import discord
from discord.ext import commands

from bot.config import theme
from bot.core.command import Choice, Command, Param
from bot.lib import emoji, ui
from bot.lib.antinuke import access
from bot.lib.antinuke import book as book_lib
from bot.lib.antinuke import lockdown as lockdown_lib
from bot.lib.antinuke import logs
from bot.lib.ctx import bot_of

E = emoji.E

ACTIONS = (
    Choice(name="Lockdown", value="lockdown"),
    Choice(name="Restore", value="restore"),
    Choice(name="Status", value="status"),
)

COMMAND = Command(
    name="emergency",
    category="admin",
    icon="locked",
    description="Lock down dangerous permissions during an active attack.",
    usage="emergency <lockdown|restore|status> [reason]",
    examples=[
        "?emergency status",
        "?emergency lockdown active raid in progress",
        "?emergency restore",
        "/emergency action:lockdown",
    ],
    params=(
        Param(
            name="action",
            description="Lockdown, restore, or status.",
            type="string",
            required=True,
            choices=ACTIONS,
        ),
        Param(
            name="arguments",
            description="Optional reason for the security log.",
            type="string",
            required=False,
        ),
    ),
    cooldown=3,
    guild_only=True,
)


def _status_card(guild: discord.Guild, state: dict) -> ui.Widget:
    active = bool(state.get("active"))
    started = int(float(state.get("started_at", 0) or 0))
    actor = int(state.get("actor_id", 0) or 0)
    roles = state.get("roles")
    skipped = state.get("skipped")
    role_count = len(roles) if isinstance(roles, dict) else 0
    skipped_count = len(skipped) if isinstance(skipped, list) else 0
    rows = [
        ui.row("locked", "Lockdown", "ACTIVE" if active else "not active"),
        ui.row("number", "Changed roles", str(role_count)),
        ui.row("warn", "Skipped roles", str(skipped_count)),
    ]
    if active:
        rows.insert(1, ui.row("clock", "Started", f"<t:{started}:R>" if started else "unknown"))
        if actor:
            rows.insert(2, ui.row("user", "Activated by", f"<@{actor}> `{actor}`"))
    return ui.card(
        title=f"{E.locked} Emergency lockdown",
        body=(
            "Dangerous permissions are held back until you restore."
            if active
            else "No lockdown is active. The saved snapshot is cleared after a restore."
        ),
        sections=((f"{E.shield} State", "\n".join(rows)),),
        footer="?emergency lockdown · ?emergency restore",
        accent=theme.ERROR if active else theme.MUTED,
    )


async def execute(
    target: discord.Interaction | commands.Context,
    action: str,
    arguments: str = "",
) -> None:
    guild = target.guild
    if guild is None:
        await ui.deliver(
            target,
            ui.error("Use this inside a server.", title="Server only"),
            ephemeral=True,
        )
        return
    if not access.authorized(target):
        await ui.deliver(
            target,
            ui.error(
                "Only the server owner, administrators, or configured security admins can do that.",
                title="Not allowed",
            ),
            ephemeral=True,
        )
        return

    member = access.member_of(target)
    if member is None:
        await ui.deliver(target, ui.error("Could not resolve you.", title="Not allowed"), ephemeral=True)
        return
    bot = bot_of(target)
    book = book_lib.book(bot)
    chosen = (action or "status").strip().lower()

    if chosen == "status":
        await ui.deliver(target, _status_card(guild, book.lockdown(guild.id)), ephemeral=True)
        return

    reason = (
        " ".join(access.tokens_after_action(target, action, arguments)).strip()
        or "no reason given"
    )
    await access.defer(target)

    if chosen == "lockdown":
        result = await lockdown_lib.activate(book, guild, member.id)
        await logs.security(
            bot,
            guild,
            title=f"{E.locked} Emergency lockdown started",
            trigger="Emergency Lockdown",
            executor_id=member.id,
            action="lockdown",
            body=f"**Reason:** {reason}\n{result.detail}",
            fields=[
                ("Changed roles", str(len(result.changed))),
                ("Skipped roles", str(len(result.skipped))),
                ("Skipped detail", ", ".join(result.skipped[:10]) or "none"),
                (
                    "Started",
                    f"<t:{int(time.time())}:f>",
                ),
            ],
            accent=theme.ERROR if result.ok else theme.WARNING,
            channel_id=book.log_channel(guild.id),
            owner_dm=True,
        )
        await ui.deliver(
            target,
            (
                ui.success(result.detail, title="Lockdown active")
                if result.ok
                else ui.notice(result.detail, title="Lockdown not started")
            ),
            ephemeral=True,
        )
        return

    if chosen == "restore":
        result = await lockdown_lib.restore(book, guild, member.id)
        await logs.security(
            bot,
            guild,
            title=f"{E.unlocked} Emergency lockdown restored",
            trigger="Emergency Lockdown",
            executor_id=member.id,
            action="restore",
            body=f"**Reason:** {reason}\n{result.detail}",
            fields=[
                ("Changed roles", str(len(result.changed))),
                ("Skipped roles", str(len(result.skipped))),
                ("Skipped detail", ", ".join(result.skipped[:10]) or "none"),
                ("Restored", f"<t:{int(time.time())}:f>"),
            ],
            accent=theme.SUCCESS if result.ok else theme.WARNING,
            channel_id=book.log_channel(guild.id),
            owner_dm=True,
        )
        await ui.deliver(
            target,
            (
                ui.success(result.detail, title="Lockdown restored")
                if result.ok
                else ui.notice(result.detail, title="Nothing to restore")
            ),
            ephemeral=True,
        )
        return

    await ui.deliver(
        target,
        ui.error("Unknown action. Use `emergency status`.", title="Unknown action"),
        ephemeral=True,
    )
