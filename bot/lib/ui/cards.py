from __future__ import annotations

import discord

from bot.config import theme
from bot.lib import emoji
from bot.lib.ui.base import Widget, card, embed

E = emoji.E


def success(body: str, *, title: str = "Done", footer: str | None = None) -> Widget:
    return card(title=f"{E.check} {title}", body=body, footer=footer, accent=theme.SUCCESS)


def error(body: str, *, title: str = "That didn't work", footer: str | None = None) -> Widget:
    return card(title=f"{E.cross} {title}", body=body, footer=footer, accent=theme.ERROR)


def notice(body: str, *, title: str | None = None, footer: str | None = None) -> Widget:
    heading = f"{E.info} {title}" if title else None
    return card(title=heading, body=body, footer=footer, accent=theme.MUTED)


def list_card(
    title: str,
    lines: list[str],
    *,
    footer: str | None = None,
    accent: int = theme.ACCENT,
) -> Widget:
    body = "\n".join(f"{E.dot} {line}" for line in lines) if lines else theme.EMPTY_FIELD
    return card(title=title, body=body, footer=footer, accent=accent)


def list_embed(
    title: str,
    lines: list[str],
    *,
    footer: str | None = None,
    accent: int = theme.ACCENT,
) -> discord.Embed:
    body = "\n".join(f"{E.dot} {line}" for line in lines) if lines else theme.EMPTY_FIELD
    return embed(title=title, body=body, footer=footer, accent=accent)
