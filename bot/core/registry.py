from __future__ import annotations

from collections import defaultdict

from bot.core.command import Command


class Registry:
    """In-memory index of every loaded command. Source of truth for /help."""

    def __init__(self) -> None:
        self._commands: dict[str, Command] = {}

    def add(self, command: Command) -> None:
        if command.name in self._commands:
            raise ValueError(f"duplicate command name: {command.name}")
        self._commands[command.name] = command

    def get(self, name: str) -> Command | None:
        return self._commands.get(name)

    def remove(self, name: str) -> Command | None:
        return self._commands.pop(name, None)

    def names(self) -> list[str]:
        return sorted(self._commands)

    def all(self) -> list[Command]:
        return [self._commands[name] for name in self.names()]

    def visible(self) -> list[Command]:
        return [command for command in self.all() if not command.hidden]

    def categories(self) -> list[str]:
        return sorted({command.category for command in self._commands.values()})

    def by_category(self) -> dict[str, list[Command]]:
        grouped: dict[str, list[Command]] = defaultdict(list)
        for command in self.all():
            grouped[command.category].append(command)
        return {category: grouped[category] for category in sorted(grouped)}

    def __len__(self) -> int:
        return len(self._commands)

    def __contains__(self, name: object) -> bool:
        return name in self._commands
