from __future__ import annotations

import discord
from discord.ext import commands

from bot.config import theme
from bot.core.command import Choice, Command, Param
from bot.lib import autorole, emoji, ui
from bot.lib.ctx import bot_of, send, user_of

E = emoji.E

COMMAND = Command(
    name="autorole",
    category="admin",
    icon="robot",
    description="Hand roles out automatically when humans or bots join.",
    usage="autorole <list|add|remove|reset|sync> [human|bot|all] [role]",
    examples=[
        "?autorole list",
        "?autorole add human @Member",
        "?autorole add bot @Bots",
        "?autorole remove human @Member",
        "?autorole reset all",
        "?autorole sync",
    ],
    params=(
        Param(
            name="action",
            description="list, add, remove, reset, or sync.",
            type="string",
            choices=(
                Choice(name="list", value="list"),
                Choice(name="add", value="add"),
                Choice(name="remove", value="remove"),
                Choice(name="reset", value="reset"),
                Choice(name="sync", value="sync"),
            ),
        ),
        Param(
            name="kind",
            description="human, bot, or all.",
            type="string",
            required=False,
            choices=(
                Choice(name="human", value="human"),
                Choice(name="bot", value="bot"),
                Choice(name="all", value="all"),
            ),
        ),
        Param(
            name="role",
            description="Role to add or remove.",
            type="role",
            required=False,
        ),
    ),
    cooldown=3,
    guild_only=True,
    permissions=("manage_guild",),
)


def _role_problem(guild: discord.Guild, role: discord.Role) -> str | None:
    if role.is_default():
        return "The @everyone role cannot be an autorole."
    if role.managed:
        return f"{role.mention} is managed by an integration and cannot be handed out."
    if role.position >= guild.me.top_role.position:
        return f"{role.mention} sits at or above my top role. Move my role higher."
    return None


def _plural(amount: int, singular: str, plural: str | None = None) -> str:
    return singular if amount == 1 else (plural or singular + "s")


def _rows(guild: discord.Guild, ids: list[int], static: tuple[int, ...]) -> list[str]:
    if not ids:
        return [ui.bullet("No roles yet.")]
    rows = []
    for role_id in ids:
        role = guild.get_role(role_id)
        if role is None:
            rows.append(f"{E.warn} `{role_id}` — role not found")
            continue
        suffix = " · from config" if role_id in static else ""
        rows.append(f"{E.check} {role.mention}{suffix}")
    return rows


async def _show(target, guild, store) -> None:
    data = autorole.configured(store, guild.id)
    static_h = set(autorole.settings.configured_humans())
    static_b = set(autorole.settings.configured_bots())

    if not data["human"] and not data["bot"]:
        widget = ui.card(
            title=f"{E.robot} Autorole",
            body=(
                "No join roles yet — new members get nothing extra.\n\n"
                "**Set one up**\n"
                "`?autorole add human @Member`\n"
                "`?autorole add bot @Bots`"
            ),
            footer="Roles from bot/config/autorole.py apply in every server.",
            accent=theme.ACCENT,
        )
        await ui.deliver(target, widget)
        return

    widget = ui.card(
        title=f"{E.robot} Autorole",
        body="Roles handed out automatically when someone joins.",
        sections=(
            (f"{E.user} Humans", "\n".join(_rows(guild, data["human"], tuple(static_h)))),
            (f"{E.robot} Bots", "\n".join(_rows(guild, data["bot"], tuple(static_b)))),
        ),
        footer=(
            "Roles from bot/config/autorole.py apply in every server · "
            "?autorole add · ?autorole sync"
        ),
        accent=theme.ACCENT,
    )
    await ui.deliver(target, widget)


async def execute(
    target: discord.Interaction | commands.Context,
    action: str,
    kind: str = "human",
    role: discord.Role | None = None,
) -> None:
    guild = target.guild
    bot = bot_of(target)
    store = bot.store  # type: ignore[attr-defined]
    actor = user_of(target)
    action = (action or "list").lower()
    kind = (kind or "human").lower()

    if action == "list":
        await _show(target, guild, store)
        return

    if action == "sync":
        data = autorole.configured(store, guild.id)
        if not data["human"] and not data["bot"]:
            await ui.deliver(
                target,
                ui.notice("No autoroles are configured.", title="Nothing to sync"),
                ephemeral=True,
            )
            return
        loading = await send(target, f"{E.loading} Backfilling roles, this takes a moment…")
        updated, failed = await autorole.sync(
            guild, store, reason=f"Autorole sync by {actor.id}"
        )
        tail = f" · **{failed}** failed — check my role position" if failed else " · no failures"
        widget = ui.success(
            f"Updated **{updated}** {_plural(updated, 'member')}{tail}.",
            title="Autorole synced",
        )
        if loading is None or not await ui.update(loading, widget):
            await ui.deliver(target, widget)
        return

    if kind not in ("human", "bot", "all"):
        await ui.deliver(
            target,
            ui.error("Pick `human`, `bot`, or `all`.", title="Pick a kind"),
            ephemeral=True,
        )
        return

    if action == "reset":
        cleared = autorole.reset(store, guild.id, kind)
        note = "Config roles stay active." if cleared else "Nothing was stored."
        await ui.deliver(
            target,
            ui.success(
                f"Cleared **{cleared}** stored {_plural(cleared, 'role')} for {kind}.\n{note}",
                title="Autorole reset",
            ),
        )
        return

    if action not in ("add", "remove"):
        await ui.deliver(
            target,
            ui.error(
                "Action must be `list`, `add`, `remove`, `reset`, or `sync`.",
                title="Unknown action",
            ),
            ephemeral=True,
        )
        return

    if role is None:
        await ui.deliver(
            target,
            ui.error(
                f"Name a role: `?autorole {action} {kind} @role`.",
                title="Role missing",
            ),
            ephemeral=True,
        )
        return

    if kind == "all":
        await ui.deliver(
            target,
            ui.error("Pick `human` or `bot`, not `all`.", title="Pick one kind"),
            ephemeral=True,
        )
        return

    problem = _role_problem(guild, role)
    if problem:
        await ui.deliver(target, ui.error(problem, title="Role not usable"), ephemeral=True)
        return

    if action == "add":
        problem = autorole.add(store, guild.id, kind, role.id)
        if problem:
            await ui.deliver(
                target, ui.notice(problem, title="Not added"), ephemeral=True
            )
            return
        await ui.deliver(
            target,
            ui.success(
                f"{role.mention} is now given to {kind}s when they join.",
                title="Autorole added",
            ),
        )
        return

    problem = autorole.remove(store, guild.id, kind, role.id)
    if problem:
        await ui.deliver(
            target, ui.notice(problem, title="Not removed"), ephemeral=True
        )
        return
    await ui.deliver(
        target,
        ui.success(
            f"{role.mention} is no longer given to {kind}s when they join.",
            title="Autorole removed",
        ),
    )
