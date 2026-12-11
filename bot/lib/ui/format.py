"""Small text primitives shared by every screen.

Rows are deliberately parallel: icon, bold label, value. Keeping the shape in
one place stops individual commands from inventing their own formatting.
"""

from __future__ import annotations

from bot.lib import emoji

E = emoji.E

BAR_FULL = "▰"
BAR_EMPTY = "▱"
BAR_SIZE = 10


def row(icon: str, label: str, value: str) -> str:
    """`👤 **Member** @someone` — one icon, one bold label, one value."""
    prefix = E[icon]
    head = f"**{label}**" if label else ""
    return " ".join(part for part in (prefix, head, value) if part)


def line(icon: str, text: str) -> str:
    """`🌙 text` — an icon-led sentence, without a label."""
    prefix = E[icon]
    return f"{prefix} {text}".strip()


def bullet(text: str) -> str:
    """A neutral bullet row, used for parallel lists."""
    return f"{E.dot} {text}"


def progress(into: int, needed: int, size: int = BAR_SIZE) -> str:
    """A real XP bar. Never invent a percentage."""
    if needed <= 0:
        return BAR_FULL * size
    filled = max(0, min(size, int(into / needed * size)))
    return BAR_FULL * filled + BAR_EMPTY * (size - filled)


def subtext(text: str) -> str:
    """Grey hint line for V2 text blocks."""
    return "\n".join(f"-# {part}" for part in text.splitlines() if part.strip())


def clip(value: str, limit: int) -> str:
    """Shorten user text without cutting mid-word when a space is nearby."""
    text = str(value or "")
    if len(text) <= limit:
        return text
    if limit <= 1:
        return "…"
    cut = text[: limit - 1].rstrip()
    space = cut.rfind(" ")
    if space >= limit // 2:
        cut = cut[:space].rstrip()
    return f"{cut}…"
