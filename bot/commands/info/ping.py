from __future__ import annotations

import time

import discord
from discord.ext import commands

from bot.config import theme
from bot.core.command import Command, Param
from bot.lib import emoji, ui
from bot.lib.ctx import bot_of, send

E = emoji.E

COMMAND = Command(
    name="ping",
    category="info",
    icon="ping",
    description="Check handler and gateway latency.",
    usage="ping [detailed]",
    examples=["?ping", "?ping true", "/ping", "/ping detailed:true"],
    params=(
        Param(
            name="detailed",
            description="Measure the API round trip as well.",
            type="boolean",
            required=False,
        ),
    ),
    cooldown=3,
)


def _state(latency_ms: float) -> tuple[str, int]:
    if latency_ms <= 150:
        return "Fast — Discord is answering normally.", theme.SUCCESS
    if latency_ms <= 350:
        return "Okay — a little delay on Discord's side.", theme.WARNING
    return "Slow — Discord is taking a while to answer.", theme.ERROR


async def execute(target: discord.Interaction | commands.Context, detailed: bool = False) -> None:
    started = time.perf_counter()
    bot = bot_of(target)
    gateway_ms = bot.latency * 1000
    mode = getattr(bot.settings, "ui_mode", theme.DEFAULT_UI_MODE)

    if not detailed:
        state, accent = _state(gateway_ms)
        widget = ui.panel(
            mode,
            title=f"{E.ping} Pong",
            body=f"{state}\n{ui.row('satellite', 'Gateway', f'{gateway_ms:.0f} ms')}",
            footer="Add `detailed:true` for the live API round trip.",
            accent=accent,
        )
        await ui.deliver(target, widget)
        return

    api_started = time.perf_counter()
    message = await send(target, f"{E.loading} Measuring…", ephemeral=True)
    api_ms = (time.perf_counter() - api_started) * 1000
    handler_ms = (time.perf_counter() - started) * 1000 - api_ms
    state, accent = _state(max(gateway_ms, api_ms))

    widget = ui.panel(
        mode,
        title=f"{E.ping} Pong",
        body="\n".join(
            [
                state,
                ui.row("satellite", "Gateway", f"{gateway_ms:.0f} ms"),
                ui.row("bolt", "API", f"{api_ms:.0f} ms"),
                ui.row("wrench", "Handler", f"{handler_ms:.2f} ms"),
            ]
        ),
        footer="Gateway is from the last heartbeat · API and handler are live.",
        accent=accent,
    )
    if message is None:
        await ui.deliver(target, widget, ephemeral=True)
        return
    if not await ui.update(message, widget):
        await ui.deliver(target, widget, ephemeral=True)
