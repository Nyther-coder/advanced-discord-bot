"""Counting channel state, parsing, and reaction helpers."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import discord

from bot.lib.store import Store

log = logging.getLogger("bot.counting")

NAMESPACE = "counting:state"


def _int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


@dataclass(slots=True)
class State:
    count: int = 0
    last_user: int = 0


def _data(store: Store) -> dict[str, Any]:
    data = store.read(NAMESPACE, {"channels": {}})
    channels = data.get("channels")
    return {"channels": channels if isinstance(channels, dict) else {}}


def _write(store: Store, data: dict[str, Any]) -> None:
    store.write(NAMESPACE, data)


def get_state(bot: Any, channel_id: int) -> State:
    raw = _data(bot.store)["channels"].get(str(channel_id))
    if not isinstance(raw, dict):
        return State()
    return State(
        count=max(0, _int(raw.get("count"))),
        last_user=max(0, _int(raw.get("last_user"))),
    )


def save_state(bot: Any, channel_id: int, state: State) -> None:
    data = _data(bot.store)
    data["channels"][str(channel_id)] = {
        "count": max(0, state.count),
        "last_user": max(0, state.last_user),
    }
    _write(bot.store, data)


def reset_state(bot: Any, channel_id: int) -> State:
    state = State()
    save_state(bot, channel_id, state)
    return state


def parse_number(content: str) -> int | None:
    """Only a bare Arabic-numeral integer counts as an attempt."""
    text = (content or "").strip()
    if not text or not text.isascii() or not text.isdigit():
        return None
    try:
        return int(text)
    except ValueError:
        return None


def expected_count(state: State) -> int:
    return max(0, state.count) + 1


def is_correct(state: State, user_id: int, number: int) -> bool:
    return state.last_user != user_id and number == expected_count(state)


def reaction(value: str) -> discord.PartialEmoji | str | None:
    text = (value or "").strip()
    if not text:
        return None
    if text.startswith("<") and text.endswith(">"):
        try:
            parsed = discord.PartialEmoji.from_str(text)
        except ValueError:
            parsed = None
        if parsed is None or not parsed.id:
            log.warning("counting: malformed custom reaction %r", text)
            return None
        return parsed
    return text
