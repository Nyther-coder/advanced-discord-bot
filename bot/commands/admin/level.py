from __future__ import annotations

import asyncio

import discord
from discord.ext import commands

from bot.config import theme
from bot.core.command import Choice, Command, Param
from bot.lib import emoji, leveling, ui
from bot.lib.ctx import bot_of, send, user_of

E = emoji.E

COMMAND = Command(
    name="level",
    category="admin",
    icon="wrench",
    description="Give, remove, or set XP and sync level roles.",
    usage="level <give|remove|set|reset|resetall|sync> [member] [amount]",
    examples=[
        "?level give @member 500",
        "?level remove @member 250",
        "?level set @member 5000",
        "?level reset @member",
        "?level resetall",
        "?level sync",
    ],
    params=(
        Param(
            name="action",
            description="give, remove, set, reset, resetall, or sync.",
            type="string",
            choices=(
                Choice(name="give", value="give"),
                Choice(name="remove", value="remove"),
                Choice(name="set", value="set"),
                Choice(name="reset", value="reset"),
                Choice(name="resetall", value="resetall"),
                Choice(name="sync", value="sync"),
            ),
        ),
        Param(
            name="member",
            description="Member to adjust. Not needed for resetall or sync.",
            type="user",
            required=False,
        ),
        Param(
            name="amount",
            description="XP amount. Used by give, remove, and set.",
            type="integer",
            required=False,
            min_value=0,
            max_value=10_000_000,
        ),
    ),
    cooldown=2,
    guild_only=True,
    permissions=("manage_guild",),
)


def _member_of(guild: discord.Guild, user: discord.abc.User) -> discord.Member | None:
    if isinstance(user, discord.Member) and user.guild.id == guild.id:
        return user
    return guild.get_member(user.id)


def _display(user: discord.abc.User) -> str:
    return getattr(user, "display_name", getattr(user, "name", str(user)))


def _members(amount: int) -> str:
    return "member" if amount == 1 else "members"


def _roles_lines(added: list[discord.Role], removed: list[discord.Role]) -> str:
    lines = []
    if added:
        lines.append(ui.row("gift", "Reward", " ".join(role.mention for role in added)))
    if removed:
        lines.append(ui.row("minus", "Removed", " ".join(role.mention for role in removed)))
    return "\n".join(lines)


async def _sync(guild: discord.Guild, book: leveling.LevelBook) -> tuple[int, int]:
    """Reconcile every member's level roles. Returns (changed, failed)."""
    changed = 0
    failed = 0
    try:
        members = [member async for member in guild.fetch_members(limit=None)]
    except (discord.Forbidden, discord.HTTPException):
        members = list(guild.members)

    for member in members:
        if member.bot:
            continue
        level = book.profile(guild.id, member.id)["level"]
        try:
            added, removed = await leveling.reconcile_roles(member, level)
        except discord.HTTPException:
            failed += 1
            continue
        if added or removed:
            changed += 1
        await asyncio.sleep(0)

    return changed, failed


async def execute(
    target: discord.Interaction | commands.Context,
    action: str,
    member: discord.User | None = None,
    amount: int | None = None,
) -> None:
    guild = target.guild
    bot = bot_of(target)
    actor = user_of(target)
    book = leveling.book(bot)
    action = (action or "sync").lower()

    if action == "sync":
        loading = await send(target, f"{E.loading} Syncing level roles…")
        changed, failed = await _sync(guild, book)
        body = f"Updated **{changed}** {_members(changed)}."
        if failed:
            body += f"\nFailed **{failed}** — check my role position."
        else:
            body += "\nNo failures."
        issues = leveling.reward_issues(guild)
        if issues:
            body += "\n\n**Reward roles to fix**\n" + "\n".join(
                f"{E.warn} Level **{level}** — {reason}"
                for level, _, reason in issues
            )
        widget = ui.success(
            body,
            title="Level roles synced",
            footer=f"Ran by {_display(actor)}",
        )
        if loading is None or not await ui.update(loading, widget):
            await ui.deliver(target, widget)
        return

    if action == "resetall":
        cleared = book.reset_guild(guild.id)
        await ui.deliver(
            target,
            ui.card(
                title=f"{E.broom} Server XP cleared",
                body=(
                    f"Cleared **{cleared}** XP "
                    f"{'profile' if cleared == 1 else 'profiles'}.\n"
                    "Level roles are still assigned.\n"
                    f"{E.arrow} **Next** `?level sync` strips them."
                ),
                footer=f"Ran by {_display(actor)}",
                accent=theme.SUCCESS,
            ),
        )
        return

    if action not in ("give", "remove", "set", "reset"):
        await ui.deliver(
            target,
            ui.error(
                "Action must be `give`, `remove`, `set`, `reset`, `resetall`, or `sync`.",
                title="Unknown action",
            ),
            ephemeral=True,
        )
        return

    if member is None:
        await ui.deliver(
            target,
            ui.error(
                f"Name a member: `?level {action} @member`.",
                title="Member missing",
            ),
            ephemeral=True,
        )
        return

    subject = _member_of(guild, member)
    if subject is None:
        await ui.deliver(
            target,
            ui.error(
                "That user is not a member of this server.",
                title="Member not found",
            ),
            ephemeral=True,
        )
        return

    reason = f"Level command by {actor.id}"

    if action == "reset":
        before = book.profile(guild.id, subject.id)
        existed = book.reset_user(guild.id, subject.id)
        added, removed = await leveling.reconcile_roles(subject, 0, reason=reason)
        body = "\n".join(
            [
                f"{subject.mention} is back to **Level 0**.",
                ui.row("chart", "Previous level", str(before["level"])),
                ui.row("xp", "XP", "cleared" if existed else "nothing on record"),
            ]
        )
        if added or removed:
            body += "\n" + _roles_lines(added, removed)
        await ui.deliver(
            target,
            ui.card(
                title=f"{E.broom} XP reset",
                body=body,
                footer=f"Ran by {_display(actor)}",
                accent=theme.SUCCESS,
            ),
        )
        return

    if amount is None:
        await ui.deliver(
            target,
            ui.error(
                f"Give an XP amount: `?level {action} @member 500`.",
                title="Amount missing",
            ),
            ephemeral=True,
        )
        return

    if action in ("give", "remove") and amount <= 0:
        await ui.deliver(
            target,
            ui.error("Amount must be greater than zero.", title="Amount too low"),
            ephemeral=True,
        )
        return

    if action == "set":
        award = book.set_xp(guild.id, subject.id, amount)
    else:
        delta = amount if action == "give" else -amount
        award = book.award(guild.id, subject.id, delta)

    added, removed = await leveling.reconcile_roles(
        subject, award.level_after, reason=reason
    )

    icons = {"give": "plus", "remove": "minus", "set": "target"}
    titles = {"give": "XP given", "remove": "XP removed", "set": "XP set"}
    accents = {"give": theme.SUCCESS, "remove": theme.WARNING, "set": theme.SUCCESS}
    change = "level up" if award.leveled_up else "unchanged"

    body = "\n".join(
        [
            ui.row("user", "Member", subject.mention),
            ui.row("chart", "Level", f"{award.level_before} → {award.level_after} · {change}"),
            ui.row("xp", "XP", f"{award.xp:,} ({award.gained:+,})"),
        ]
    )
    roles = _roles_lines(added, removed)
    if roles:
        body += "\n" + roles

    await ui.deliver(
        target,
        ui.card(
            title=f"{E[icons[action]]} {titles[action]}",
            body=body,
            footer=f"Changed by {_display(actor)}",
            accent=accents[action],
        ),
    )
