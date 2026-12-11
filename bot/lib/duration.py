from __future__ import annotations

import re

_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400, "w": 604800}
_RE = re.compile(r"(\d{1,6})([smhdw])")
_HUMAN = (("w", 604800), ("d", 86400), ("h", 3600), ("m", 60), ("s", 1))


class DurationError(ValueError):
    pass


def parse(text: str) -> int:
    """Parse '30m', '12h', '7d', '1d12h' into seconds. Units are required."""
    compact = text.strip().lower().replace(" ", "")
    if not compact:
        raise DurationError("give a duration like 30m, 12h, or 7d")

    total = 0
    position = 0
    for match in _RE.finditer(compact):
        if match.start() != position:
            raise DurationError(f"could not read {text!r}; use forms like 30m, 12h, 7d")
        total += int(match.group(1)) * _UNITS[match.group(2)]
        position = match.end()

    if position != len(compact):
        raise DurationError(f"could not read {text!r}; use forms like 30m, 12h, 7d")
    if total <= 0:
        raise DurationError("duration must be greater than zero")
    return total


def humanize(seconds: int | float) -> str:
    remaining = int(seconds)
    if remaining <= 0:
        return "0s"
    parts: list[str] = []
    for suffix, size in _HUMAN:
        if remaining >= size:
            count, remaining = divmod(remaining, size)
            parts.append(f"{count}{suffix}")
    return " ".join(parts)
