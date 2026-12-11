from __future__ import annotations

import logging
from typing import Awaitable, Callable

import discord

Handler = Callable[[discord.Interaction], Awaitable[None]]


class ComponentRouter:
    """Maps interaction custom_ids to handlers.

    Exact ids win. Trailing ``*`` registers a prefix route, longest prefix first.
    """

    def __init__(self) -> None:
        self._exact: dict[str, Handler] = {}
        self._prefix: dict[str, Handler] = {}
        self.log = logging.getLogger("bot.router")

    def register(self, custom_id: str, handler: Handler) -> None:
        if custom_id.endswith("*"):
            prefix = custom_id[:-1]
            if not prefix:
                raise ValueError("prefix route needs at least one character")
            if prefix in self._prefix:
                raise ValueError(f"duplicate prefix route: {prefix}*")
            self._prefix[prefix] = handler
            self.log.debug("prefix route registered: %s*", prefix)
            return

        if custom_id in self._exact:
            raise ValueError(f"duplicate route: {custom_id}")
        self._exact[custom_id] = handler
        self.log.debug("route registered: %s", custom_id)

    def unregister(self, custom_id: str) -> None:
        if custom_id.endswith("*"):
            self._prefix.pop(custom_id[:-1], None)
        else:
            self._exact.pop(custom_id, None)

    def resolve(self, custom_id: str) -> Handler | None:
        handler = self._exact.get(custom_id)
        if handler is not None:
            return handler
        for prefix in sorted(self._prefix, key=len, reverse=True):
            if custom_id.startswith(prefix):
                return self._prefix[prefix]
        return None

    async def dispatch(self, interaction: discord.Interaction) -> bool:
        data = interaction.data or {}
        custom_id = data.get("custom_id") if hasattr(data, "get") else None
        if not custom_id:
            return False
        handler = self.resolve(custom_id)
        if handler is None:
            return False
        await handler(interaction)
        return True
