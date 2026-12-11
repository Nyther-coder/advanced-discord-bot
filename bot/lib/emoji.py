from __future__ import annotations

import re

from bot.lib.emoji_index import EMOJI, FALLBACK

TOKEN_RE = re.compile(r"\{\{\s*([a-z0-9_]+)\s*\}\}")
_NAME_RE = re.compile(r"^[a-z0-9_]{2,32}$")
_CUSTOM_RE = re.compile(r"^<a?:[A-Za-z0-9_]{2,32}:\d{5,25}>$")


def resolve(name: str, default: str = "") -> str:
    value = EMOJI.get(name)
    if value:
        return value
    return FALLBACK.get(name, default)


def render(text: str) -> str:
    """Replace {{name}} tokens. Unknown names stay visible so they get noticed."""
    return TOKEN_RE.sub(lambda match: resolve(match.group(1), match.group(0)), text)


def names() -> list[str]:
    return sorted(set(EMOJI) | set(FALLBACK))


def validate() -> list[str]:
    """Startup check: bad names, empty values, malformed custom tags."""
    issues: list[str] = []
    for name, value in EMOJI.items():
        if not _NAME_RE.match(name):
            issues.append(f"emoji name {name!r} must match {_NAME_RE.pattern}")
        if not value:
            issues.append(f"emoji {name!r} has an empty value")
        elif value.startswith("<") and not _CUSTOM_RE.match(value):
            issues.append(f"emoji {name!r} custom tag is malformed: {value!r}")
    return issues


class _Emoji:
    """Attribute access: E.check, E.laugh, E["check"]."""

    def __getattr__(self, name: str) -> str:
        if name.startswith("_"):
            raise AttributeError(name)
        return resolve(name)

    def __getitem__(self, name: str) -> str:
        return resolve(name)


E = _Emoji()
