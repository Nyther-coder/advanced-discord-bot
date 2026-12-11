from __future__ import annotations

import importlib
import logging
import pkgutil
import time
import typing
from dataclasses import replace
from types import ModuleType

import discord
from discord import app_commands
from discord.ext import commands
from discord.ext.commands.parameters import Signature as CommandSignature

from bot.core.command import Command, ContractError, Executor
from bot.lib import ui
from bot.lib.ctx import guild_id_of, user_of
from bot.lib.logger import audit

log = logging.getLogger("bot.loader")


def _iter_modules(package_name: str) -> list[tuple[str, bool]]:
    package = importlib.import_module(package_name)
    found: list[tuple[str, bool]] = []
    for info in pkgutil.walk_packages(package.__path__, prefix=f"{package_name}."):
        leaf = info.name.rsplit(".", 1)[-1]
        if leaf.startswith("_"):
            continue
        found.append((info.name, info.ispkg))
    return found


def _prepare_callback(bot: discord.Client, command: Command, execute: Executor) -> Executor:
    """Wrap execute with guards; the signature is the parameter schema."""
    signature = CommandSignature.from_callable(execute)

    async def runner(*args, **kwargs) -> None:
        target = args[0]
        verdict = await bot.guards.check(bot, command, target)  # type: ignore[attr-defined]
        if not verdict.ok:
            await ui.deliver(
                target,
                ui.error(verdict.message, title="Can't run that"),
                ephemeral=True,
            )
            return

        started = time.perf_counter()
        status = "ok"
        try:
            await execute(*args, **kwargs)
        except Exception:
            status = "error"
            raise
        finally:
            elapsed = (time.perf_counter() - started) * 1000
            elapsed = (time.perf_counter() - started) * 1000
            bot.metrics.record(command.name, elapsed, status)
            audit(
                "command",
                name=command.name,
                guild_id=guild_id_of(target),
                user_id=user_of(target).id,
                ms=round(elapsed, 2),
                status=status,
            )

    runner.__name__ = f"command_{command.name}"
    runner.__qualname__ = f"command_{command.name}"
    runner.__signature__ = signature  # type: ignore[attr-defined]

    descriptions = {param.name: param.description for param in command.params}
    if descriptions:
        runner = app_commands.describe(**descriptions)(runner)

    choices = {
        param.name: [app_commands.Choice(name=c.name, value=c.value) for c in param.choices]
        for param in command.params
        if param.choices
    }
    if choices:
        runner = app_commands.choices(**choices)(runner)  # type: ignore[arg-type]

    return runner


def _apply_ranges(hybrid: commands.Command, command: Command) -> None:
    app_command = getattr(hybrid, "app_command", None)
    if app_command is None:
        raise ContractError(f"{command.name}: hybrid command has no app command")

    for meta in command.params:
        if meta.min_value is None and meta.max_value is None:
            continue
        internal = app_command._params.get(meta.name)
        if internal is None:
            continue
        # Private surface: discord.py 2.7 has no public range setter.
        internal.min_value = meta.min_value
        internal.max_value = meta.max_value


def load_commands(bot: discord.Client) -> None:
    """Import every command module, validate its contract, register hybrid."""
    for module_name, is_package in _iter_modules("bot.commands"):
        if is_package:
            continue

        module: ModuleType = importlib.import_module(module_name)
        command = getattr(module, "COMMAND", None)
        execute = getattr(module, "execute", None)

        if command is None:
            if execute is None:
                continue
            raise ContractError(f"{module_name}: defines execute but no COMMAND metadata")
        if not isinstance(command, Command):
            raise ContractError(f"{module_name}: COMMAND must be a bot.core.command.Command")
        if execute is None:
            raise ContractError(f"{module_name}: missing async execute function")

        bound = replace(command, execute=execute)
        issues = bound.problems()
        if issues:
            raise ContractError(f"{module_name}: " + "; ".join(issues))
        if bound.name in bot.registry:  # type: ignore[attr-defined]
            raise ContractError(f"{module_name}: duplicate command name {bound.name!r}")
        if bot.tree.get_command(bound.name) is not None or bot.get_command(bound.name) is not None:
            raise ContractError(f"{module_name}: {bound.name!r} is already registered")

        callback = _prepare_callback(bot, bound, execute)
        hybrid = bot.hybrid_command(  # type: ignore[union-attr]
            name=bound.name,
            description=bound.description,
            aliases=list(bound.aliases),
            with_app_command=True,
        )(callback)
        _apply_ranges(hybrid, bound)
        bot.registry.add(bound)  # type: ignore[attr-defined]
        log.debug("loaded command %s from %s", bound.name, module_name)


def load_events(bot: discord.Client) -> None:
    """Import every event module and call its ``setup(bot)`` if present."""
    for module_name, is_package in _iter_modules("bot.events"):
        if is_package:
            continue
        module = importlib.import_module(module_name)
        setup = getattr(module, "setup", None)
        if setup is None:
            continue
        setup(bot)
        log.debug("event module attached: %s", module_name)


def load_components(bot: discord.Client) -> None:
    """Import component handler modules and call their ``setup(bot)``."""
    for module_name, is_package in _iter_modules("bot.components"):
        if is_package:
            continue
        module = importlib.import_module(module_name)
        setup = getattr(module, "setup", None)
        if setup is None:
            continue
        setup(bot)
        log.debug("component module attached: %s", module_name)
