from __future__ import annotations

import discord
from discord.ext import commands

from bot.commands.moderation._shared import NO_REASON, _deny
from bot.config import theme
from bot.core.command import Command, Param
from bot.lib import emoji, ui
from bot.lib.ctx import bot_of, user_of
from bot.lib.modlog import log_action

E = emoji.E

COMMAND = Command(
    name="unlock",
    category="moderation",
    icon="unlocked",
    description="Unlock a channel, or every locked channel when none is given.",
    usage="unlock [channel] [reason]",
    examples=["?unlock", "?unlock #general raid over", "?unlock 123456789012345678"],
    params=(
        Param(
            name="channel",
            description="Channel to unlock. Empty means every locked channel.",
            type="channel",
            required=False,
        ),
        Param(name="reason", description="Why it is unlocked.", type="string", required=False),
    ),
    cooldown=3,
    guild_only=True,
    permissions=("manage_channels",),
)


def _is_locked(channel: discord.TextChannel, everyone: discord.Role) -> bool:
    return channel.overwrites_for(everyone).send_messages is False


async def execute(
    target: discord.Interaction | commands.Context,
    channel: discord.TextChannel | None = None,
    *,
    reason: str = "",
) -> None:
    guild = target.guild
    bot = bot_of(target)
    moderator = user_of(target)
    everyone = guild.default_role
    reason_text = (reason or "").strip() or NO_REASON

    if channel is not None:
        if not isinstance(channel, discord.TextChannel):
            await _deny(target, f"{getattr(channel, 'mention', channel)} is not a text channel.")
            return
        if not _is_locked(channel, everyone):
            await ui.deliver(
                target,
                ui.notice(f"{channel.mention} is not locked.", title="Already open"),
            )
            return
        candidates = [channel]
    else:
        candidates = [
            candidate
            for candidate in guild.text_channels
            if _is_locked(candidate, everyone)
        ]
        if not candidates:
            await ui.deliver(
                target,
                ui.notice("No locked channels to unlock.", title="Nothing locked"),
            )
            return

    unlocked: list[discord.TextChannel] = []
    failed: list[str] = []

    for candidate in candidates:
        me = candidate.permissions_for(guild.me)
        if not me.manage_roles:
            failed.append(f"{candidate.mention} — I lack **Manage Roles**")
            continue

        overwrite = candidate.overwrites_for(everyone)
        overwrite.send_messages = None
        overwrite.send_messages_in_threads = None

        try:
            await candidate.set_permissions(
                everyone,
                overwrite=overwrite,
                reason=f"Unlock by {moderator.id}: {reason_text}",
            )
        except discord.Forbidden as error:
            failed.append(f"{candidate.mention} — {error}")
            continue
        except discord.HTTPException:
            failed.append(f"{candidate.mention} — Discord refused")
            continue

        if _is_locked(candidate, everyone):
            failed.append(f"{candidate.mention} — overwrite did not clear")
            continue

        unlocked.append(candidate)

    if not unlocked and not failed:
        await ui.deliver(
            target,
            ui.notice("Nothing to unlock.", title="Nothing locked"),
        )
        return

    if len(unlocked) == 1 and channel is not None:
        headline = f"{unlocked[0].mention} is open again."
    else:
        headline = f"Unlocked **{len(unlocked)}** channel(s)."

    lines = [headline]
    if unlocked and len(unlocked) > 1:
        lines.append("")
        lines.append("\n".join(ui.bullet(c.mention) for c in unlocked[:20]))
        if len(unlocked) > 20:
            lines.append(f"…and {len(unlocked) - 20} more")
    if failed:
        lines.append("")
        lines.append("**Skipped**")
        lines.append("\n".join(f"{E.cross} {line}" for line in failed[:10]))

    lines.append("")
    lines.append(ui.row("note", "Reason", reason_text))

    widget = ui.card(
        title=f"{E.unlocked} Channel unlocked",
        body="\n".join(lines),
        accent=theme.SUCCESS,
    )
    await ui.deliver(target, widget)

    await log_action(
        bot,
        action="Channel unlocked",
        guild=guild,
        moderator=moderator,
        reason=reason_text,
        fields=[
            ("Channels", ", ".join(c.mention for c in unlocked[:15]) or "none"),
            ("Count", str(len(unlocked))),
        ],
        note=("failed: " + "; ".join(failed[:5])) if failed else None,
    )
