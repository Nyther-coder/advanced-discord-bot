from __future__ import annotations

import discord
from discord import app_commands
from discord.ext import commands

FALLBACK = "The action didn't complete. Try again in a moment."


def _usage(usage: str | None) -> str:
    return f"\n**Usage** `{usage}`" if usage else ""


def _pretty(perm: str) -> str:
    return perm.replace("_", " ").title()


def headline(error: BaseException) -> str:
    """Card title for an error, kept short so the body does the explaining."""
    if isinstance(
        error,
        (
            commands.CommandOnCooldown,
            app_commands.CommandOnCooldown,
        ),
    ):
        return "Slow down"
    if isinstance(
        error,
        (
            commands.MissingPermissions,
            commands.BotMissingPermissions,
            commands.NoPrivateMessage,
            commands.CheckFailure,
            app_commands.MissingPermissions,
            app_commands.BotMissingPermissions,
            app_commands.CheckFailure,
            discord.Forbidden,
        ),
    ):
        return "Not allowed"
    if isinstance(
        error,
        (
            commands.MissingRequiredArgument,
            commands.BadArgument,
            commands.MemberNotFound,
            commands.UserNotFound,
            commands.RoleNotFound,
            commands.ChannelNotFound,
            app_commands.TransformerError,
        ),
    ):
        return "Check the input"
    return "That didn't work"


def render(error: BaseException, *, usage: str | None = None) -> str:
    """Turn a command error into one clear body for the error card."""

    if isinstance(error, commands.MissingRequiredArgument):
        return f"Missing **{error.param.name}**.{_usage(usage)}"

    if isinstance(error, commands.MemberNotFound):
        return f"No member called `{error.argument}` here. Mention them or paste their ID."

    if isinstance(error, commands.UserNotFound):
        return f"No user called `{error.argument}`. Mention them or paste their ID."

    if isinstance(error, (commands.RoleNotFound, commands.ChannelNotFound)):
        return "That role or channel does not exist here."

    if isinstance(error, commands.BadArgument):
        return f"Could not read that argument. {error}"

    if isinstance(error, commands.MissingPermissions):
        nodes = ", ".join(f"**{_pretty(perm)}**" for perm in error.missing_permissions)
        return f"You need {nodes} to run that."

    if isinstance(error, commands.BotMissingPermissions):
        nodes = ", ".join(f"**{_pretty(perm)}**" for perm in error.missing_permissions)
        return f"I need {nodes} to run that. Check my role position."

    if isinstance(error, commands.CommandOnCooldown):
        return f"Slow down — try again in {error.retry_after:.1f}s."

    if isinstance(error, commands.NoPrivateMessage):
        return "That only works inside a server."

    if isinstance(error, commands.CheckFailure):
        return str(error) or "You are not allowed to run that."

    if isinstance(error, app_commands.MissingPermissions):
        nodes = ", ".join(f"**{_pretty(perm)}**" for perm in error.missing_permissions)
        return f"You need {nodes} to run that."

    if isinstance(error, app_commands.BotMissingPermissions):
        nodes = ", ".join(f"**{_pretty(perm)}**" for perm in error.missing_permissions)
        return f"I need {nodes} to run that. Check my role position."

    if isinstance(error, app_commands.CommandOnCooldown):
        return f"Slow down — ready again in {error.retry_after:.1f}s."

    if isinstance(error, app_commands.CommandNotFound):
        return "That slash command isn't registered yet. Run `python -m scripts.deploy`."

    if isinstance(error, app_commands.TransformerError):
        return "Discord could not read one of the options. Check the values and try again."

    if isinstance(error, app_commands.CheckFailure):
        return str(error) or "You are not allowed to run that."

    if isinstance(error, discord.Forbidden):
        return (
            "I am missing permissions for that. Check my role position and the "
            "**Moderate Members** / **Manage Roles** boxes."
        )

    return FALLBACK


def is_user_error(error: BaseException) -> bool:
    """True when the user typed something wrong; no traceback needed."""
    user_errors = (
        commands.MissingRequiredArgument,
        commands.BadArgument,
        commands.CommandOnCooldown,
        commands.MissingPermissions,
        commands.BotMissingPermissions,
        commands.NoPrivateMessage,
        commands.CheckFailure,
        app_commands.MissingPermissions,
        app_commands.BotMissingPermissions,
        app_commands.CommandOnCooldown,
        app_commands.TransformerError,
        app_commands.CommandNotFound,
        app_commands.CheckFailure,
    )
    return isinstance(error, user_errors)
