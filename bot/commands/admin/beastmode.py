from __future__ import annotations

import time

import discord
from discord.ext import commands

from bot.config import antinuke as settings
from bot.config import theme
from bot.core.command import Choice, Command, Param
from bot.lib import emoji, ui
from bot.lib.antinuke import access
from bot.lib.antinuke import beast as beast_lib
from bot.lib.antinuke import book as book_lib
from bot.lib.antinuke import logs, spec

E = emoji.E

ACTIONS = (
    Choice(name="Status", value="status"),
    Choice(name="Configure", value="configure"),
    Choice(name="Simulate", value="simulate"),
    Choice(name="Deactivate", value="deactivate"),
)

COMMAND = Command(
    name="beastmode",
    category="admin",
    icon="fire",
    description="Inspect and tune the server-wide threat score.",
    usage="beastmode <status|configure|simulate|deactivate> [arguments]",
    examples=[
        "?beastmode status",
        "?beastmode configure enable",
        "?beastmode configure threshold 120",
        "?beastmode configure duration 90",
        "?beastmode configure points channel_delete 30",
        "?beastmode simulate channel_delete",
        "?beastmode deactivate",
        "/beastmode action:status",
    ],
    params=(
        Param(
            name="action",
            description="What to inspect or change.",
            type="string",
            required=True,
            choices=ACTIONS,
        ),
        Param(
            name="arguments",
            description="Extra words, e.g. 'threshold 120' or 'channel_delete'.",
            type="string",
            required=False,
        ),
    ),
    cooldown=3,
    guild_only=True,
)


def _points(beast: dict) -> dict[str, int]:
    raw = beast.get("points")
    if not isinstance(raw, dict):
        raw = settings.BEAST.get("points", {})
    found: dict[str, int] = {}
    for key, value in raw.items():
        if key in settings.trigger_specs() and isinstance(value, int):
            found[key] = value
    return found


def _status_card(guild: discord.Guild, config: dict) -> ui.Widget:
    beast = config["beast"]
    active_until = float(beast.get("active_until", 0) or 0)
    active = active_until > time.time()
    points = _points(beast)
    ranked = sorted(points.items(), key=lambda item: item[1], reverse=True)[:8]
    point_rows = [
        f"{E.bolt} **{spec.trigger_label(key)}** · {value} points"
        for key, value in ranked
        if value > 0
    ] or [ui.bullet("No trigger has points yet.")]

    state = (
        f"**Active** until <t:{int(active_until)}:f>"
        if active
        else "**Inactive** — the next threshold crossing arms it"
    )
    body = (
        f"Beast Mode is **{'on' if beast.get('enabled') else 'off'}**.\n"
        f"{state}"
    )
    return ui.card(
        title=f"{E.fire} Beast Mode",
        body=body,
        sections=(
            (
                f"{E.gear} Score",
                "\n".join(
                    [
                        ui.row("number", "Current", f"{float(beast.get('score', 0)):.0f}"),
                        ui.row(
                            "shield",
                            "Threshold",
                            str(beast.get("threshold", 100)),
                        ),
                        ui.row(
                            "clock",
                            "Duration",
                            f"{max(1, int(beast.get('duration_seconds', 5400))) // 60} minutes",
                        ),
                        ui.row(
                            "refresh",
                            "Decay",
                            f"{int(beast.get('decay_per_hour', 0))} points/hour",
                        ),
                        ui.row(
                            "warn",
                            "Punishment",
                            str(beast.get("punishment", "clear_roles")).replace("_", " ").title(),
                        ),
                    ]
                ),
            ),
            (f"{E.bolt} Point sources", "\n".join(point_rows)),
        ),
        footer=(
            "?beastmode configure threshold 120 · "
            "?beastmode simulate channel_delete"
        ),
        accent=theme.ERROR if active else theme.ACCENT,
    )


async def _configure(
    target,
    book,
    guild: discord.Guild,
    tokens: list[str],
) -> None:
    if not tokens:
        await ui.deliver(
            target,
            ui.error(
                "Use `configure enable`, `configure threshold 120`, "
                "`configure duration 90`, `configure decay 25`, "
                "`configure punishment ban`, or `configure points <trigger> 30`.",
                title="Configure Beast Mode",
            ),
            ephemeral=True,
        )
        return

    field = tokens[0].lower()
    beast = book.config(guild.id)["beast"]

    if field in {"enable", "on", "disable", "off"}:
        enabled = field in {"enable", "on"}
        book.set_beast(guild.id, enabled=enabled)
        await ui.deliver(
            target,
            ui.success(
                f"Beast Mode is now **{'on' if enabled else 'off'}**.",
                title="Beast Mode updated",
            ),
            ephemeral=True,
        )
        return

    if field == "reset":
        book.set_beast(
            guild.id,
            enabled=bool(settings.BEAST.get("enabled", False)),
            threshold=int(settings.BEAST.get("threshold", 100)),
            punishment=str(settings.BEAST.get("punishment", "clear_roles")),
            duration_seconds=int(settings.BEAST.get("duration_seconds", 5400)),
            decay_per_hour=int(settings.BEAST.get("decay_per_hour", 25)),
            points=dict(settings.BEAST.get("points", {})),
        )
        await ui.deliver(
            target,
            ui.success("Beast Mode settings are back to their defaults.", title="Beast Mode reset"),
            ephemeral=True,
        )
        return

    if field in {"threshold", "duration", "decay"}:
        try:
            value = int(tokens[1])
        except (IndexError, ValueError):
            value = 0
        if field == "threshold":
            if not 1 <= value <= 100000:
                await ui.deliver(
                    target,
                    ui.error("Threshold must be between 1 and 100000.", title="Invalid threshold"),
                    ephemeral=True,
                )
                return
            book.set_beast(guild.id, threshold=value)
            message = f"Beast Mode activates at **{value}** points."
        elif field == "duration":
            if not 15 <= value <= 720:
                await ui.deliver(
                    target,
                    ui.error("Duration must be between 15 and 720 minutes.", title="Invalid duration"),
                    ephemeral=True,
                )
                return
            book.set_beast(guild.id, duration_seconds=value * 60)
            message = f"Beast Mode stays active for **{value}** minutes."
        else:
            if not 0 <= value <= 10000:
                await ui.deliver(
                    target,
                    ui.error("Decay must be between 0 and 10000 points per hour.", title="Invalid decay"),
                    ephemeral=True,
                )
                return
            book.set_beast(guild.id, decay_per_hour=value)
            message = f"The score decays by **{value}** points per hour."
        await ui.deliver(target, ui.success(message, title="Beast Mode updated"), ephemeral=True)
        return

    if field == "punishment":
        selected = tokens[1].lower() if len(tokens) > 1 else ""
        if selected not in settings.PUNISHMENTS:
            await ui.deliver(
                target,
                ui.error("Choose `clear_roles`, `kick`, or `ban`.", title="Invalid punishment"),
                ephemeral=True,
            )
            return
        book.set_beast(guild.id, punishment=selected)
        await ui.deliver(
            target,
            ui.success(
                f"Beast Mode uses **{selected.replace('_', ' ')}**.",
                title="Beast Mode updated",
            ),
            ephemeral=True,
        )
        return

    if field == "points":
        if len(tokens) < 3:
            await ui.deliver(
                target,
                ui.error(
                    "Use `configure points <trigger> <points>`, e.g. "
                    "`configure points channel_delete 30`.",
                    title="Points needed",
                ),
                ephemeral=True,
            )
            return
        trigger = tokens[1].lower()
        if trigger not in settings.trigger_specs():
            await ui.deliver(
                target,
                ui.error("Unknown trigger. Use a name from `?antinuke status`.", title="Unknown trigger"),
                ephemeral=True,
            )
            return
        try:
            value = int(tokens[2])
        except ValueError:
            value = -1
        if not 0 <= value <= 10000:
            await ui.deliver(
                target,
                ui.error("Points must be between 0 and 10000.", title="Invalid points"),
                ephemeral=True,
            )
            return
        points = _points(beast)
        points[trigger] = value
        book.set_beast(guild.id, points=points)
        await ui.deliver(
            target,
            ui.success(
                f"**{spec.trigger_label(trigger)}** is worth **{value}** points.",
                title="Point value updated",
            ),
            ephemeral=True,
        )
        return

    await ui.deliver(
        target,
        ui.error("Unknown configure field. Use `?beastmode status` for the current values.", title="Unknown field"),
        ephemeral=True,
    )


async def _simulate(
    target,
    book,
    guild: discord.Guild,
    tokens: list[str],
) -> None:
    extra = 0
    label = "Manual points"
    if tokens:
        first = tokens[0].lower()
        if first in settings.trigger_specs():
            beast = book.config(guild.id)["beast"]
            extra = _points(beast).get(first, 0)
            label = spec.trigger_label(first)
            if len(tokens) > 1:
                try:
                    extra = int(tokens[1])
                except ValueError:
                    extra = -1
        else:
            try:
                extra = int(first)
            except ValueError:
                extra = -1
    if extra < 0:
        await ui.deliver(
            target,
            ui.error(
                "Use `simulate <trigger>` or `simulate <points>`.",
                title="Simulation input",
            ),
            ephemeral=True,
        )
        return

    result = beast_lib.simulate(book, guild.id, extra)
    active = bool(result["active"])
    would = bool(result["would_activate"])
    body = (
        "No punishment, counter, or guild state was written.\n"
        f"**{label}** adds **{result['points']}** points."
    )
    return ui.card(
        title=f"{E.fire} Beast Mode simulation",
        body=body,
        sections=(
            (
                f"{E.gear} Projection",
                "\n".join(
                    [
                        ui.row("number", "Current score", f"{float(result['score']) - result['points']:.0f}"),
                        ui.row("bolt", "Points added", str(result["points"])),
                        ui.row("fire", "Projected score", f"{float(result['score']):.0f}"),
                        ui.row("shield", "Threshold", str(result["threshold"])),
                        ui.row(
                            "check",
                            "Would activate",
                            "yes" if would else "no",
                        ),
                        ui.row(
                            "clock",
                            "Active now",
                            "yes" if active else "no",
                        ),
                    ]
                ),
            ),
        ),
        footer="Point values and thresholds are yours to tune; no fixed pair is universally safe.",
        accent=theme.WARNING if would else theme.ACCENT,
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

    bot = access.member_of(target)
    if bot is None:
        await ui.deliver(target, ui.error("Could not resolve you.", title="Not allowed"), ephemeral=True)
        return
    book = book_lib.book(target.client if isinstance(target, discord.Interaction) else target.bot)
    tokens = access.tokens_after_action(target, action, arguments)
    chosen = (action or "status").strip().lower()

    if chosen == "status":
        await ui.deliver(target, _status_card(guild, book.config(guild.id)), ephemeral=True)
        return

    if chosen == "configure":
        await _configure(target, book, guild, tokens)
        return

    if chosen == "simulate":
        await ui.deliver(target, await _simulate(target, book, guild, tokens), ephemeral=True)
        return

    if chosen == "deactivate":
        beast_lib.deactivate(book, guild.id)
        await logs.security(
            target.client if isinstance(target, discord.Interaction) else target.bot,
            guild,
            title=f"{E.fire} Beast Mode deactivated",
            trigger="Beast Mode",
            executor_id=bot.id,
            action="deactivate",
            body="An authorized administrator reset the threat score and ended Beast Mode.",
            accent=theme.SUCCESS,
            channel_id=book.log_channel(guild.id),
            owner_dm=True,
        )
        await ui.deliver(
            target,
            ui.success("Beast Mode is off and the score is back to zero.", title="Beast Mode deactivated"),
            ephemeral=True,
        )
        return

    await ui.deliver(
        target,
        ui.error("Unknown action. Use `beastmode status`.", title="Unknown action"),
        ephemeral=True,
    )
