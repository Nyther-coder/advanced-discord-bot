from __future__ import annotations

import difflib

import discord

from bot.config import PREFIX, permissions, theme
from bot.core.command import Command
from bot.core.registry import Registry
from bot.lib import emoji, ui

E = emoji.E
PER_PAGE = 6
ALL = "__all__"

CATEGORY_META: dict[str, tuple[str, str]] = {
    "admin": ("gear", "server setup"),
    "info": ("info", "bot information"),
    "leveling": ("chart", "XP, ranks, rewards"),
    "moderation": ("shield", "member safety"),
    "utility": ("tools", "everyday helpers"),
}

CATEGORY_ORDER = ("leveling", "moderation", "utility", "info", "admin")

PERMISSION_LABEL = {
    "manage_guild": "Manage Server",
    "manage_roles": "Manage Roles",
    "manage_channels": "Manage Channels",
    "moderate_members": "Moderate Members",
    "kick_members": "Kick Members",
    "ban_members": "Ban Members",
}

TYPE_ICON = {
    "string": "text",
    "integer": "integer",
    "number": "integer",
    "boolean": "boolean",
    "user": "user",
    "channel": "message",
    "role": "tag",
    "mentionable": "members",
    "attachment": "attachment",
}


def _meta(category: str) -> tuple[str, str]:
    return CATEGORY_META.get(category, ("dot", ""))


def _icon(name: str, category: str = "") -> str:
    return E[name or _meta(category)[0]]


def _label(value: str) -> str:
    return value.replace("_", " ").title()


def _count(amount: int, noun: str, plural: str | None = None) -> str:
    if amount == 1:
        return f"{amount} {noun}"
    return f"{amount} {plural or noun + 's'}"


def _categories(registry: Registry) -> list[str]:
    existing = sorted({command.category for command in registry.visible()})
    known = [name for name in CATEGORY_ORDER if name in existing]
    extra = [name for name in existing if name not in known]
    return known + extra


def _view(container: discord.ui.Container) -> discord.ui.LayoutView:
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(container)
    return view


def _text(content: str) -> discord.ui.TextDisplay:
    return discord.ui.TextDisplay(emoji.render(content))


def _subtle(content: str) -> discord.ui.TextDisplay:
    return discord.ui.TextDisplay(ui.subtext(content))


def _separator(container: discord.ui.Container) -> None:
    container.add_item(discord.ui.Separator(spacing=discord.SeparatorSpacing.small))


def _select(registry: Registry, current: str = ALL) -> discord.ui.ActionRow:
    options = [
        discord.SelectOption(
            label="All commands",
            value=ALL,
            emoji=ui.partial("all"),
            default=current == ALL,
        )
    ]
    for name in _categories(registry)[:24]:
        icon, _ = _meta(name)
        options.append(
            discord.SelectOption(
                label=_label(name),
                value=name,
                emoji=ui.partial(icon),
                default=current == name,
            )
        )
    select = discord.ui.Select(
        custom_id="help:sel",
        placeholder="Browse a category",
        options=options,
    )
    return discord.ui.ActionRow(select)


def _pager(category: str, page: int, pages: int) -> discord.ui.ActionRow:
    previous = discord.ui.Button(
        style=discord.ButtonStyle.secondary,
        label="Prev",
        emoji=ui.partial("back"),
        custom_id=f"help:page:{category}:{page - 1}",
        disabled=page <= 0,
    )
    nxt = discord.ui.Button(
        style=discord.ButtonStyle.secondary,
        label="Next",
        emoji=ui.partial("next"),
        custom_id=f"help:page:{category}:{page + 1}",
        disabled=page >= pages - 1,
    )
    home = discord.ui.Button(
        style=discord.ButtonStyle.primary,
        label="Home",
        emoji=ui.partial("home"),
        custom_id="help:home",
    )
    return discord.ui.ActionRow(previous, nxt, home)


def overview(registry: Registry) -> discord.ui.LayoutView:
    commands = registry.visible()
    categories = _categories(registry)
    grouped = registry.by_category()

    container = discord.ui.Container(accent_colour=theme.ACCENT)
    container.add_item(_text(f"### {E.compass} Help"))
    container.add_item(
        _text(
            "Everything this bot can do, grouped by area.\n"
            f"{_count(len(commands), 'command')} · "
            f"{_count(len(categories), 'category', 'categories')}"
        )
    )
    _separator(container)

    rows = []
    for name in categories:
        icon, blurb = _meta(name)
        suffix = f" — {blurb}" if blurb else ""
        visible = [
            command
            for command in grouped.get(name, [])
            if not command.hidden
        ]
        rows.append(
            f"{E[icon]} **{_label(name)}** — "
            f"{_count(len(visible), 'command')}{suffix}"
        )
    container.add_item(_text("\n".join(rows) or "No commands loaded."))
    _separator(container)
    container.add_item(_select(registry))

    return _view(container)


def _entries(registry: Registry, category: str) -> list[Command]:
    if category == ALL:
        return registry.visible()
    return [
        command
        for command in registry.by_category().get(category, [])
        if not command.hidden
    ]


def page(registry: Registry, category: str, index: int = 0) -> discord.ui.LayoutView:
    entries = _entries(registry, category)
    pages = max(1, (len(entries) + PER_PAGE - 1) // PER_PAGE)
    index = max(0, min(index, pages - 1))
    chunk = entries[index * PER_PAGE : (index + 1) * PER_PAGE]

    title = "All commands" if category == ALL else _label(category)
    icon = "all" if category == ALL else _meta(category)[0]
    lines = [
        f"{_icon(command.icon, command.category)} `/{command.name}` — "
        f"{command.description}"
        for command in chunk
    ] or ["Nothing here yet."]

    container = discord.ui.Container(accent_colour=theme.ACCENT)
    container.add_item(_text(f"### {E[icon]} {title}"))
    meta = _count(len(entries), "command")
    if pages > 1:
        meta += f" · page {index + 1} of {pages}"
    container.add_item(_text(meta))
    _separator(container)
    container.add_item(_text("\n".join(lines)))
    _separator(container)
    container.add_item(_pager(category, index, pages))
    container.add_item(_select(registry, category))
    return _view(container)


def detail(command: Command) -> discord.ui.LayoutView:
    icon = _icon(command.icon, command.category)
    container = discord.ui.Container(accent_colour=theme.ACCENT)
    container.add_item(_text(f"### {icon} /{command.name}"))
    container.add_item(_text(command.description))

    _separator(container)
    container.add_item(_text(f"**Usage**\n`{command.usage_line()}`"))

    _separator(container)
    if command.params:
        lines = ["**Options**"]
        for param in command.params:
            requirement = "required" if param.required else "optional"
            lines.append(
                ui.bullet(
                    f"`{param.name}` · {param.type} · {requirement} — {param.description}"
                )
            )
            if param.choices:
                values = " · ".join(f"`{choice.name}`" for choice in param.choices)
                lines.append(ui.subtext(f"values: {values}"))
        container.add_item(_text("\n".join(lines)))
    else:
        container.add_item(_text("**Options**\nTakes no options."))

    if command.examples:
        _separator(container)
        lines = ["**Try it**"]
        lines.extend(ui.line("arrow", f"`{example}`") for example in command.examples)
        container.add_item(_text("\n".join(lines)))

    footer_parts = [_label(command.category)]
    if command.cooldown:
        footer_parts.append(f"{command.cooldown:g}s cooldown")
    if command.permissions:
        footer_parts.append(
            "needs "
            + ", ".join(
                PERMISSION_LABEL.get(p, _label(p)) for p in command.permissions
            )
        )
    if command.guild_only:
        footer_parts.append("server only")
    if command.aliases:
        footer_parts.append("also " + ", ".join(f"`?{alias}`" for alias in command.aliases))
    if permissions.channels_for(command.name):
        footer_parts.append("channel restricted")
    _separator(container)
    container.add_item(_subtle(" · ".join(footer_parts)))

    back = discord.ui.Button(
        style=discord.ButtonStyle.secondary,
        label="Category",
        emoji=ui.partial("back"),
        custom_id=f"help:cat:{command.category}",
    )
    home = discord.ui.Button(
        style=discord.ButtonStyle.primary,
        label="Home",
        emoji=ui.partial("home"),
        custom_id="help:home",
    )
    container.add_item(discord.ui.ActionRow(back, home))
    return _view(container)


def unknown(name: str, registry: Registry | None = None) -> discord.ui.LayoutView:
    container = discord.ui.Container(accent_colour=theme.ERROR)
    container.add_item(_text(f"### {E.question} Unknown command"))
    container.add_item(_text(f"No command named `{name}`."))

    matches: list[str] = []
    if registry is not None:
        matches = difflib.get_close_matches(
            name.lower().lstrip("/?"),
            [command.name for command in registry.visible()],
            n=3,
            cutoff=0.5,
        )

    if matches:
        _separator(container)
        rows = []
        for match in matches:
            command = registry.get(match) if registry is not None else None
            if command is None:
                continue
            rows.append(
                f"{_icon(command.icon, command.category)} `/{command.name}` — "
                f"{command.description}"
            )
        container.add_item(_text("**Did you mean**\n" + "\n".join(rows)))

    home = discord.ui.Button(
        style=discord.ButtonStyle.primary,
        label="Home",
        emoji=ui.partial("home"),
        custom_id="help:home",
    )
    buttons = [
        discord.ui.Button(
            style=discord.ButtonStyle.secondary,
            label=f"/{match}",
            custom_id=f"help:cmd:{match}",
        )
        for match in matches[:2]
    ]
    container.add_item(discord.ui.ActionRow(*buttons, home))
    return _view(container)
