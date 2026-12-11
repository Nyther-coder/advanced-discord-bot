"""Shared authorization and argument helpers for anti-nuke commands."""

from __future__ import annotations

import re

import discord
from discord.ext import commands

from bot.lib.antinuke import policy

_ID_RE = re.compile(r"\d{15,25}")


def member_of(target: discord.Interaction | commands.Context) -> discord.Member | None:
    user = target.user if isinstance(target, discord.Interaction) else target.author
    guild = target.guild
    if guild is None:
        return None
    if isinstance(user, discord.Member):
        return user
    return guild.get_member(user.id)


def authorized(target: discord.Interaction | commands.Context) -> bool:
    guild = target.guild
    member = member_of(target)
    if guild is None or member is None:
        return False
    return policy.is_authorized(member, guild)


def raw_arguments(
    target: discord.Interaction | commands.Context,
    arguments: str,
) -> str:
    """Recover the full argument tail for prefix commands.

    A single ``str`` option only receives one word from the prefix parser, so
    the original message is the reliable source. Slash commands already supply
    the complete string.
    """
    if not isinstance(target, commands.Context):
        return (arguments or "").strip()
    content = target.message.content or ""
    prefix = target.prefix or ""
    if prefix and content.startswith(prefix):
        content = content[len(prefix) :]
    invoked = target.invoked_with or ""
    if invoked and content.lower().startswith(invoked.lower()):
        content = content[len(invoked) :]
    return content.strip()


def tokens_after_action(
    target: discord.Interaction | commands.Context,
    action: str,
    arguments: str,
) -> list[str]:
    """Return the words after the action, for either command surface."""
    tokens = raw_arguments(target, arguments).split()
    chosen = (action or "").strip().lower()
    if tokens and tokens[0].lower() == chosen:
        tokens = tokens[1:]
    return tokens


def digits(token: str) -> int:
    match = _ID_RE.search(token or "")
    return int(match.group(0)) if match else 0


async def defer(target: discord.Interaction | commands.Context) -> None:
    """Acknowledge a slow interaction before Discord's three-second window."""
    if isinstance(target, discord.Interaction) and not target.response.is_done():
        await target.response.defer(ephemeral=True, thinking=True)
