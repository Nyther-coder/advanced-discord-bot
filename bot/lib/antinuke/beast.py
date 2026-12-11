"""Server-wide threat scoring and Beast Mode."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from bot.config import antinuke as settings
from bot.lib.antinuke.book import AntiNukeBook


@dataclass(frozen=True, slots=True)
class BeastUpdate:
    score: float
    threshold: int
    points: int = 0
    active: bool = False
    activated: bool = False
    expired: bool = False
    duplicate: bool = False
    active_until: float = 0.0
    events: tuple[dict[str, object], ...] = field(default_factory=tuple)


def _number(value: object) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0.0


def _tick(
    book: AntiNukeBook,
    guild_id: int,
    now: float,
    *,
    persist: bool = True,
) -> tuple[dict, bool]:
    beast = book.config(guild_id)["beast"]
    score = _number(beast.get("score"))
    last = _number(beast.get("last_decay"))
    active_until = _number(beast.get("active_until"))
    expired = False

    if last <= 0:
        last = now
    elif now > last:
        hours = (now - last) / 3600
        decay = max(0, int(beast.get("decay_per_hour", 0))) * hours
        score = max(0.0, score - decay)
        last = now

    if active_until and now >= active_until:
        active_until = 0.0
        expired = True

    if (
        score != _number(beast.get("score"))
        or last != _number(beast.get("last_decay"))
        or active_until != _number(beast.get("active_until"))
    ):
        if persist:
            book.save_beast_state(
                guild_id,
                score=score,
                active_until=active_until,
                last_decay=last,
                events=list(beast.get("events", [])),
            )
        beast["score"] = score
        beast["last_decay"] = last
        beast["active_until"] = active_until
    return beast, expired


def is_active(book: AntiNukeBook, guild_id: int, now: float | None = None) -> bool:
    moment = time.time() if now is None else now
    beast, _ = _tick(book, guild_id, moment)
    return bool(beast.get("enabled")) and _number(beast.get("active_until")) > moment


def add(
    book: AntiNukeBook,
    guild_id: int,
    trigger: str,
    event_key: str,
    *,
    now: float | None = None,
) -> BeastUpdate:
    moment = time.time() if now is None else now
    beast, expired = _tick(book, guild_id, moment)
    if not beast.get("enabled"):
        return BeastUpdate(
            score=_number(beast.get("score")),
            threshold=int(beast.get("threshold", 100)),
            active=False,
            expired=expired,
            active_until=_number(beast.get("active_until")),
        )

    events = [
        item
        for item in beast.get("events", [])
        if isinstance(item, dict) and _number(item.get("at")) >= moment - 86400
    ][-300:]
    if any(str(item.get("key")) == event_key for item in events):
        return BeastUpdate(
            score=_number(beast.get("score")),
            threshold=int(beast.get("threshold", 100)),
            active=_number(beast.get("active_until")) > moment,
            expired=expired,
            duplicate=True,
            active_until=_number(beast.get("active_until")),
        )

    points_map = beast.get("points", settings.BEAST.get("points", {}))
    points = int(points_map.get(trigger, 0)) if isinstance(points_map, dict) else 0
    score = _number(beast.get("score")) + points
    active_until = _number(beast.get("active_until"))
    activated = False
    threshold = max(1, int(beast.get("threshold", 100)))
    if score >= threshold and active_until <= moment:
        active_until = moment + max(60, int(beast.get("duration_seconds", 5400)))
        activated = True

    events.append({"at": moment, "key": event_key, "trigger": trigger, "points": points})
    book.save_beast_state(
        guild_id,
        score=score,
        active_until=active_until,
        last_decay=_number(beast.get("last_decay")),
        events=events,
    )
    return BeastUpdate(
        score=score,
        threshold=threshold,
        points=points,
        active=active_until > moment,
        activated=activated,
        expired=expired,
        active_until=active_until,
        events=tuple(events),
    )


def deactivate(book: AntiNukeBook, guild_id: int) -> None:
    beast = book.config(guild_id)["beast"]
    book.save_beast_state(
        guild_id,
        score=0.0,
        active_until=0.0,
        last_decay=time.time(),
        events=list(beast.get("events", [])),
    )


def simulate(
    book: AntiNukeBook,
    guild_id: int,
    extra_points: int = 0,
    *,
    now: float | None = None,
) -> dict[str, float | int | bool]:
    moment = time.time() if now is None else now
    beast, _ = _tick(book, guild_id, moment, persist=False)
    score = _number(beast.get("score")) + max(0, extra_points)
    threshold = max(1, int(beast.get("threshold", 100)))
    return {
        "score": score,
        "threshold": threshold,
        "active": _number(beast.get("active_until")) > moment,
        "would_activate": score >= threshold,
        "points": max(0, extra_points),
    }
