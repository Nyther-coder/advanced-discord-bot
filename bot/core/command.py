from __future__ import annotations

import inspect
import re
import typing
from dataclasses import dataclass, field
from typing import Awaitable, Callable

import discord

NAME_RE = re.compile(r"^[a-z0-9_-]{1,32}$")

OPTION_TYPES = {
    "string": "str",
    "integer": "int",
    "number": "float",
    "boolean": "bool",
    "user": "discord.User | discord.Member",
    "channel": "discord.abc.GuildChannel",
    "role": "discord.Role",
    "mentionable": "discord.User | discord.Member | discord.Role",
    "attachment": "discord.Attachment",
}

_SCALAR_KINDS: dict[object, str] = {
    str: "string",
    bool: "boolean",
    int: "integer",
    float: "number",
    discord.User: "user",
    discord.Member: "user",
    discord.Role: "role",
    discord.Attachment: "attachment",
}

_VALUE_TYPES = {"string", "integer", "number"}
_UI_MODES = {"v2", "embed"}
MAX_PARAMS = 25

Executor = Callable[..., Awaitable[None]]


class ContractError(ValueError):
    """Raised when a command module does not satisfy the contract."""


@dataclass(frozen=True, slots=True)
class Choice:
    name: str
    value: str | int | float


@dataclass(frozen=True, slots=True)
class Param:
    name: str
    description: str
    type: str = "string"
    required: bool = True
    choices: tuple[Choice, ...] = ()
    min_value: float | None = None
    max_value: float | None = None

    def problems(self) -> list[str]:
        issues: list[str] = []
        if not NAME_RE.match(self.name):
            issues.append(f"param name {self.name!r} must match {NAME_RE.pattern}")
        if not self.description or len(self.description) > 100:
            issues.append(f"param {self.name!r} description must be 1-100 chars")
        if self.type not in OPTION_TYPES:
            issues.append(f"param {self.name!r} type {self.type!r} is not one of {sorted(OPTION_TYPES)}")

        if self.choices:
            if self.type not in _VALUE_TYPES:
                issues.append(f"param {self.name!r} cannot use choices with type {self.type!r}")
            seen: set[str] = set()
            for choice in self.choices:
                if not choice.name or len(choice.name) > 100:
                    issues.append(f"param {self.name!r} choice names must be 1-100 chars")
                if choice.name in seen:
                    issues.append(f"param {self.name!r} has duplicate choice {choice.name!r}")
                seen.add(choice.name)

        if self.min_value is not None or self.max_value is not None:
            if self.type not in {"integer", "number"}:
                issues.append(f"param {self.name!r} can only bound integer/number types")
        if self.min_value is not None and self.max_value is not None and self.min_value > self.max_value:
            issues.append(f"param {self.name!r} min_value exceeds max_value")

        return issues


@dataclass(frozen=True, slots=True)
class Command:
    """Declarative metadata. The help view and the syncer both read this."""

    name: str
    category: str
    description: str
    icon: str = ""
    params: tuple[Param, ...] = ()
    usage: str = ""
    examples: tuple[str, ...] = ()
    cooldown: float = 0.0
    guild_only: bool = False
    owner_only: bool = False
    permissions: tuple[str, ...] = ()
    aliases: tuple[str, ...] = ()
    ui: str = "v2"
    hidden: bool = False
    execute: Executor | None = field(default=None, compare=False, repr=False)

    def param(self, name: str) -> Param | None:
        for candidate in self.params:
            if candidate.name == name:
                return candidate
        return None

    def problems(self) -> list[str]:
        issues: list[str] = []

        if not NAME_RE.match(self.name):
            issues.append(f"name {self.name!r} must match {NAME_RE.pattern}")
        if not self.category or not NAME_RE.match(self.category):
            issues.append(f"category {self.category!r} must match {NAME_RE.pattern}")
        if not self.description or len(self.description) > 100:
            issues.append("description must be 1-100 chars")
        if self.icon and not NAME_RE.match(self.icon):
            issues.append(f"icon {self.icon!r} must be an emoji name like 'shield'")
        if self.ui not in _UI_MODES:
            issues.append(f"ui {self.ui!r} must be one of {sorted(_UI_MODES)}")
        if self.cooldown < 0:
            issues.append("cooldown cannot be negative")
        if len(self.params) > MAX_PARAMS:
            issues.append(f"params exceed Discord limit of {MAX_PARAMS}")

        for permission in self.permissions:
            if permission not in discord.Permissions.VALID_FLAGS:
                issues.append(f"unknown permission {permission!r}")

        for alias in self.aliases:
            if not NAME_RE.match(alias):
                issues.append(f"alias {alias!r} must match {NAME_RE.pattern}")
            if alias == self.name:
                issues.append(f"alias {alias!r} duplicates the command name")

        seen_params: set[str] = set()
        seen_optional = False
        for param in self.params:
            issues.extend(f"{param.name}: {issue}" for issue in param.problems())
            if param.name in seen_params:
                issues.append(f"duplicate param {param.name!r}")
            seen_params.add(param.name)
            if param.required and seen_optional:
                issues.append(f"required param {param.name!r} follows an optional param")
            seen_optional = seen_optional or not param.required

        if self.execute is not None:
            issues.extend(self._signature_problems())

        return issues

    def validate(self) -> None:
        issues = self.problems()
        if issues:
            raise ContractError(f"{self.name}: " + "; ".join(issues))

    def _signature_problems(self) -> list[str]:
        assert self.execute is not None

        if not inspect.iscoroutinefunction(self.execute):
            return ["execute must be an async function"]

        try:
            hints = typing.get_type_hints(self.execute)
        except Exception as error:  # noqa: BLE001 - surfaced as a contract issue
            return [f"cannot resolve execute annotations: {error}"]

        signature = inspect.signature(self.execute)
        parameters = list(signature.parameters.values())
        if not parameters:
            return ["execute must accept the interaction as its first parameter"]
        if any(
            p.kind in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD)
            for p in parameters
        ):
            return ["execute cannot use *args or **kwargs"]

        issues: list[str] = []
        declared = {p.name: p for p in self.params}
        seen: set[str] = set()

        for parameter in parameters[1:]:
            meta = declared.get(parameter.name)
            if meta is None:
                issues.append(f"execute param {parameter.name!r} is missing from COMMAND.params")
                continue
            seen.add(parameter.name)

            annotation = hints.get(parameter.name, parameter.annotation)
            if annotation is inspect.Parameter.empty:
                issues.append(f"execute param {parameter.name!r} needs a type annotation")
                continue

            kind = _annotation_kind(annotation)
            if kind is not None and kind != meta.type:
                issues.append(
                    f"execute param {parameter.name!r} is {kind}, contract says {meta.type!r}"
                )

            has_default = parameter.default is not inspect.Parameter.empty
            if has_default == meta.required:
                issues.append(
                    f"execute param {parameter.name!r} default disagrees with required={meta.required}"
                )

        for name in declared:
            if name not in seen:
                issues.append(f"COMMAND param {name!r} has no matching execute parameter")

        return issues

    def usage_line(self) -> str:
        if self.usage:
            return self.usage if self.usage.startswith("/") else f"/{self.usage}"
        parts = [f"/{self.name}"]
        parts.extend(f"{p.name}:{p.type}" for p in self.params)
        return " ".join(parts)


def _annotation_kind(annotation: object) -> str | None:
    scalar = _SCALAR_KINDS.get(annotation)
    if scalar is not None:
        return scalar

    origin = typing.get_origin(annotation)
    if origin is typing.Union or str(origin) == "<class 'types.UnionType'>":
        kinds = {_annotation_kind(arg) for arg in typing.get_args(annotation)}
        kinds.discard(None)
        if kinds == {"user", "role"}:
            return "mentionable"
        if len(kinds) == 1:
            return kinds.pop()
        return None

    if isinstance(annotation, type):
        if issubclass(annotation, discord.Member):
            return "user"
        if issubclass(annotation, discord.Role):
            return "role"
        if issubclass(annotation, discord.Attachment):
            return "attachment"
        if issubclass(annotation, discord.Thread):
            return "channel"
        if issubclass(annotation, discord.abc.GuildChannel):
            return "channel"

    return None
