from __future__ import annotations

import discord
from discord.ext import commands

from bot.commands.moderation._shared import _deny, _member_or_problem
from bot.config import theme
from bot.core.command import Command, Param
from bot.lib import emoji, ui
from bot.lib.ctx import bot_of, user_of
from bot.lib.modlog import log_action

E = emoji.E

COMMAND = Command(
    name="role",
    category="moderation",
    icon="tag",
    description="Toggle a role: give it if missing, remove it if present.",
    usage="role <user> <role>",
    examples=["?role @member Regular", "/role user:@member role:@Regular"],
    params=(
        Param(
            name="user",
            description="Member whose role should be toggled.",
            type="user",
            required=True,
        ),
        Param(
            name="role",
            description="Role to give or remove.",
            type="role",
            required=True,
        ),
    ),
    cooldown=2,
    guild_only=True,
    permissions=("manage_roles",),
)


async def execute(
    target: discord.Interaction | commands.Context,
    user: discord.Member,
    role: discord.Role,
) -> None:
    guild = target.guild
    bot = bot_of(target)
    moderator = user_of(target)

    member, problem = _member_or_problem(user)
    if member is None:
        await _deny(target, problem or "Mention a member of this server.")
        return

    if role.is_default():
        return await _deny(target, "That is the @everyone role — it cannot be handed out.")

    if role.managed:
        return await _deny(
            target,
            f"{role.mention} is managed by an integration, not assignable.",
        )

    if role.position >= guild.me.top_role.position:
        return await _deny(
            target,
            f"{role.mention} sits at or above my highest role. Move my role up first.",
        )

    moderator_top = getattr(moderator, "top_role", None)
    if moderator.id != guild.owner_id and moderator_top is not None:
        if role.position >= moderator_top.position:
            return await _deny(
                target,
                f"You can only change roles below {moderator_top.mention}.",
            )

    has_role = role in member.roles
    reason = f"Role by {moderator.id}"
    try:
        if has_role:
            await member.remove_roles(role, reason=reason)
        else:
            await member.add_roles(role, reason=reason)
    except discord.Forbidden:
        verb = "remove" if has_role else "give"
        return await _deny(target, f"I lack permission to {verb} {role.mention}.")

    if has_role:
        title = f"{E.tag} Role removed"
        body = f"{member.mention} no longer has {role.mention}."
        accent = theme.MUTED
        action = "Role removed"
        detail = f"removed {role.name}"
    else:
        title = f"{E.tag} Role added"
        body = f"{member.mention} now has {role.mention}."
        accent = theme.SUCCESS
        action = "Role added"
        detail = f"gave {role.name}"

    widget = ui.card(
        title=title,
        body=body,
        accent=accent,
        thumbnail=member.display_avatar.url,
    )
    await ui.deliver(target, widget)
    await log_action(
        bot,
        action=action,
        guild=guild,
        target=member,
        moderator=moderator,
        reason=detail,
        fields=[("Role", f"{role.mention} `{role.id}`")],
    )
