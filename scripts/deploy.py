from __future__ import annotations

import argparse
import asyncio
from dataclasses import replace

from bot.client import Bot
from bot.config import ConfigError, Settings
from bot.core.syncer import sync
from bot.lib.logger import get_logger, setup_logging, shutdown_logging


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Sync app commands with Discord.")
    parser.add_argument("--guild", type=int, default=None, help="Guild ID for instant sync.")
    parser.add_argument("--global", dest="global_scope", action="store_true", help="Force global sync.")
    parser.add_argument("--dry-run", action="store_true", help="Show the plan, push nothing.")
    parser.add_argument("--force", action="store_true", help="Push even when nothing changed.")
    return parser.parse_args()


async def run(args: argparse.Namespace) -> int:
    settings = Settings.load()
    settings.ensure_dirs()
    setup_logging(settings.log_level, settings.logs_dir)
    log = get_logger("deploy")

    # A deploy only needs the HTTP session; skip the health server so it can
    # run while the bot is live.
    settings = replace(settings, web_enabled=False)

    if args.global_scope:
        guild_id = None
    elif args.guild is not None:
        guild_id = args.guild
    elif settings.sync_scope == "guild":
        guild_id = settings.dev_guild_id
    else:
        guild_id = None

    bot = Bot(settings)
    try:
        # ``login`` runs setup_hook, which loads commands and gives the tree an
        # application ID. Without it fetch_commands/sync cannot talk to Discord.
        await bot.login(settings.token)
        log.info("deploying %d command(s) to %s", len(bot.registry), "global" if guild_id is None else f"guild {guild_id}")
        result = await sync(bot, guild_id=guild_id, dry_run=args.dry_run, force=args.force)
        log.info(
            "result: applied=%s synced=%d %s",
            result.applied,
            result.synced,
            result.plan.summary(),
        )
        return 0
    finally:
        await bot.close()
        shutdown_logging()


if __name__ == "__main__":
    try:
        raise SystemExit(asyncio.run(run(parse_args())))
    except ConfigError as error:
        raise SystemExit(f"config: {error}") from error
