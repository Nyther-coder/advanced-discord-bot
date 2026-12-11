from __future__ import annotations

from dataclasses import dataclass

import discord

from bot.config import antinuke as settings


def permission_value(names: tuple[str, ...] | list[str]) -> int:
    value = 0
    for name in names:
        value |= getattr(discord.Permissions, name).flag
    return value


DANGEROUS_MASK = permission_value(settings.DANGEROUS_PERMISSIONS)
LOCKDOWN_MASK = permission_value(settings.LOCKDOWN_PERMISSIONS)


def names_from_value(value: int) -> list[str]:
    return [
        name
        for name in settings.DANGEROUS_PERMISSIONS
        if value & getattr(discord.Permissions, name).flag
    ]


def added_names(before: int, after: int) -> list[str]:
    return names_from_value(after & ~before)


def has_dangerous(value: int) -> bool:
    return bool(value & DANGEROUS_MASK)


def human_permissions(names: list[str]) -> str:
    if not names:
        return "none"
    return ", ".join(name.replace("_", " ").title() for name in names)


def is_trigger(name: str | None) -> bool:
    return bool(name) and name in settings.trigger_specs()


def trigger_kind(name: str) -> str:
    return str(settings.trigger_specs()[name]["kind"])


def trigger_label(name: str) -> str:
    return str(settings.trigger_specs()[name]["label"])


@dataclass(frozen=True, slots=True)
class TriggerInfo:
    key: str
    label: str
    kind: str
    default_limit: int
    default_punishment: str


def triggers() -> tuple[TriggerInfo, ...]:
    found: list[TriggerInfo] = []
    for key, spec in settings.trigger_specs().items():
        found.append(
            TriggerInfo(
                key=key,
                label=str(spec["label"]),
                kind=str(spec["kind"]),
                default_limit=int(spec.get("limit", 1)),
                default_punishment=str(spec.get("punishment", "clear_roles")),
            )
        )
    return tuple(found)


def trigger_choices() -> tuple[tuple[str, str], ...]:
    return tuple((info.label, info.key) for info in triggers())
