from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

from aiohttp import web

from bot.lib.ctx import latency_ms


class HealthServer:
    """Async status endpoints. Runs on the same loop, no threads, no blocking."""

    def __init__(self, bot: Any, host: str, port: int) -> None:
        self.bot = bot
        self.host = host
        self.port = port
        self.started_at = time.time()
        self.log = logging.getLogger("bot.web")
        self._runner: web.AppRunner | None = None

    async def start(self, *, attempts: int = 4, delay: float = 0.5) -> None:
        app = web.Application()
        app.router.add_get("/", self._index)
        app.router.add_get("/health", self._health)
        app.router.add_get("/stats", self._stats)

        last_error: OSError | None = None
        for attempt in range(attempts):
            runner = web.AppRunner(app, access_log=None)
            try:
                await runner.setup()
                site = web.TCPSite(runner, self.host, self.port)
                await site.start()
            except OSError as error:
                last_error = error
                await runner.cleanup()
                if attempt < attempts - 1:
                    await asyncio.sleep(delay)
                continue

            self._runner = runner
            self.log.info("health server listening on http://%s:%d", self.host, self.port)
            return

        assert last_error is not None
        raise last_error

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    async def _index(self, request: web.Request) -> web.Response:
        return web.json_response(self._payload())

    async def _health(self, request: web.Request) -> web.Response:
        return web.json_response({"status": "ok"})

    async def _stats(self, request: web.Request) -> web.Response:
        return web.json_response(
            {
                "uptime_s": round(time.time() - self.started_at, 2),
                "latency_ms": latency_ms(self.bot),
                "guilds": len(self.bot.guilds),
                "commands": self.bot.registry.names(),
                "metrics": self.bot.metrics.snapshot(),
            }
        )

    def _payload(self) -> dict[str, Any]:
        user = self.bot.user
        return {
            "user": str(user) if user else None,
            "guilds": len(self.bot.guilds),
            "latency_ms": latency_ms(self.bot),
            "uptime_s": round(time.time() - self.started_at, 2),
            "commands": len(self.bot.registry),
        }
