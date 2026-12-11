from __future__ import annotations

from collections.abc import Sequence

import discord

from bot.config import theme
from bot.lib import emoji
from bot.lib.ctx import Target, send

Widget = discord.ui.LayoutView | discord.Embed
SectionSpec = tuple[str, str]


def _render_sections(sections: Sequence[SectionSpec]) -> list[str]:
    blocks: list[str] = []
    for heading, content in sections:
        block = f"**{heading}**\n{content}" if heading else content
        if block.strip():
            blocks.append(block)
    return blocks


def card(
    *,
    title: str | None = None,
    body: str = "",
    footer: str | None = None,
    accent: int = theme.ACCENT,
    thumbnail: str | None = None,
    sections: Sequence[SectionSpec] = (),
    actions: Sequence[discord.ui.ActionRow] = (),
) -> discord.ui.LayoutView:
    """One V2 container: headline, optional avatar, sections, actions, footer."""
    container = discord.ui.Container(accent_colour=accent)

    head_parts: list[str] = []
    if title:
        head_parts.append(f"### {title}")
    if body:
        head_parts.append(body)
    head = emoji.render("\n".join(head_parts))

    if head:
        display = discord.ui.TextDisplay(head)
        if thumbnail:
            container.add_item(
                discord.ui.Section(
                    display,
                    accessory=discord.ui.Thumbnail(thumbnail),
                )
            )
        else:
            container.add_item(display)

    for block in _render_sections(sections):
        container.add_item(discord.ui.Separator(spacing=discord.SeparatorSpacing.small))
        container.add_item(discord.ui.TextDisplay(emoji.render(block)))

    for row in actions:
        container.add_item(row)

    if footer:
        container.add_item(discord.ui.Separator(spacing=discord.SeparatorSpacing.small))
        rendered = emoji.render(footer)
        container.add_item(
            discord.ui.TextDisplay(
                "\n".join(f"-# {part}" for part in rendered.splitlines() if part.strip())
            )
        )

    if not container.children:
        container.add_item(discord.ui.TextDisplay(theme.EMPTY_FIELD))

    view = discord.ui.LayoutView(timeout=None)
    view.add_item(container)
    return view


def embed(
    *,
    title: str | None = None,
    body: str = "",
    footer: str | None = None,
    accent: int = theme.ACCENT,
    thumbnail: str | None = None,
    sections: Sequence[SectionSpec] = (),
) -> discord.Embed:
    description_parts: list[str] = []
    if body:
        description_parts.append(body)
    description_parts.extend(_render_sections(sections))

    built = discord.Embed(
        title=emoji.render(title) if title else None,
        description=emoji.render("\n\n".join(description_parts)) if description_parts else None,
        colour=discord.Colour(accent),
    )
    if thumbnail:
        built.set_thumbnail(url=thumbnail)
    if footer:
        built.set_footer(text=emoji.render(footer))
    return built


def panel(
    mode: str,
    *,
    title: str | None = None,
    body: str = "",
    footer: str | None = None,
    accent: int = theme.ACCENT,
    thumbnail: str | None = None,
    sections: Sequence[SectionSpec] = (),
    actions: Sequence[discord.ui.ActionRow] = (),
) -> Widget:
    if mode == "embed":
        return embed(
            title=title,
            body=body,
            footer=footer,
            accent=accent,
            thumbnail=thumbnail,
            sections=sections,
        )
    return card(
        title=title,
        body=body,
        footer=footer,
        accent=accent,
        thumbnail=thumbnail,
        sections=sections,
        actions=actions,
    )


def partial(name: str) -> discord.PartialEmoji | str | None:
    """Turn an emoji name into something a button or select accepts."""
    value = emoji.resolve(name)
    if not value:
        return None
    if value.startswith("<"):
        try:
            return discord.PartialEmoji.from_str(value)
        except ValueError:
            return None
    return value


async def deliver(
    target: Target, widget: Widget, *, ephemeral: bool = False
) -> discord.Message | None:
    if isinstance(widget, discord.Embed):
        return await send(target, embed=widget, ephemeral=ephemeral)
    return await send(target, view=widget, ephemeral=ephemeral)


async def update(message: discord.Message, widget: Widget) -> bool:
    """Swap a loading message for its result. False means send a new message."""
    try:
        if isinstance(widget, discord.Embed):
            await message.edit(content=None, embed=widget)
        else:
            await message.edit(content=None, view=widget)
        return True
    except discord.HTTPException:
        return False
