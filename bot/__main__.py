from __future__ import annotations

import asyncio

from bot.client import Bot
from bot.config import ConfigError, Settings
from bot.lib.logger import get_logger, setup_logging, shutdown_logging
from bot.lib.singleton import AlreadyRunning, InstanceLock


async def main() -> None:
    try:
        settings = Settings.load()
    except ConfigError as error:
        raise SystemExit(f"config: {error}") from error

    settings.ensure_dirs()
    setup_logging(settings.log_level, settings.logs_dir)
    log = get_logger("bot")

    lock = InstanceLock(settings.data_dir / "bot.lock")
    try:
        lock.acquire()
    except AlreadyRunning as error:
        log.critical("%s", error)
        shutdown_logging()
        raise SystemExit(f"startup: {error}") from error

    bot = None
    try:
        bot = Bot(settings)
        await bot.start(settings.token)
    finally:
        log.info("shutting down")
        if bot is not None:
            await bot.close()
        shutdown_logging()
        lock.release()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
