from __future__ import annotations

import discord
from discord.ext import commands

from bot.commands.moderation._shared import NO_REASON
from bot.config import theme
from bot.core.command import Command, Param
from bot.lib import action_icons, emoji, ui
from bot.lib.cases import Case, CaseBook
from bot.lib.ctx import bot_of
from bot.lib.duration import humanize

E = emoji.E

COMMAND = Command(
    name="case",
    category="moderation",
    icon="book",
    description="Open a moderation case by number, or list recent cases.",
    usage="case [number]",
    examples=["?case 12", "?case", "/case number:12"],
    params=(
        Param(
            name="number",
            description="Case number. Leave empty to list recent cases.",
            type="integer",
            required=False,
            min_value=1,
        ),
    ),
    cooldown=1,
    guild_only=True,
    permissions=("moderate_members",),
)

RECENT = 10


def _accent(action: str) -> int:
    if "role" in action.lower():
        return theme.ACCENT
    if action_icons.is_clear(action):
        return theme.SUCCESS
    return theme.WARNING


def _member_text(case: Case) -> str:
    if case.target_id:
        return f"<@{case.target_id}> `{case.target_id}`"
    return case.target_name or "—"


def _moderator_text(case: Case) -> str:
    if case.moderator_id:
        return f"<@{case.moderator_id}>"
    return case.moderator_name or "—"


async def execute(
    target: discord.Interaction | commands.Context,
    number: int | None = None,
) -> None:
    guild = target.guild
    bot = bot_of(target)
    book = CaseBook(bot.store)  # type: ignore[attr-defined]

    if number is None:
        recent = book.recent(guild.id, limit=RECENT)
        if not recent:
            await ui.deliver(
                target,
                ui.notice(
                    "No moderation cases have been recorded in this server yet.",
                    title="No cases",
                    footer=guild.name,
                ),
            )
            return

        lines = [
            f"The last **{len(recent)}** case(s) in {guild.name}.",
            "",
        ]
        for case in recent:
            icon = E[action_icons.icon_for(case.action)]
            stamp = int(case.created_at)
            reason = ui.clip(case.reason or NO_REASON, 80)
            lines.append(
                f"{icon} **Case #{case.id}** · {case.action} · "
                f"<t:{stamp}:R>"
            )
            lines.append(f"-# {_member_text(case)} · {reason}")
            lines.append("")

        await ui.deliver(
            target,
            ui.card(
                title=f"{E.book} Recent cases",
                body="\n".join(lines),
                footer=f"{guild.name} · ?case <number> for details",
                accent=theme.ACCENT,
            ),
        )
        return

    case = book.get(guild.id, number)
    if case is None:
        bounds = book.bounds(guild.id)
        if bounds is None:
            reason = "No moderation cases have been recorded in this server yet."
        else:
            reason = (
                f"No case **#{number}**. This server has cases "
                f"**#{bounds[0]}–#{bounds[1]}**."
            )
        await ui.deliver(
            target,
            ui.error(reason, title="Case not found"),
            ephemeral=True,
        )
        return

    stamp = int(case.created_at)
    rows = [
        ui.row("book", "Case", f"#{case.id}"),
        ui.row("shield", "Action", case.action),
        ui.row("user", "User", _member_text(case)),
        ui.row("shield", "Moderator", _moderator_text(case)),
        ui.row("clock", "When", f"<t:{stamp}:f> · <t:{stamp}:R>"),
    ]
    if case.target_name and case.target_id:
        rows.append(ui.row("info", "Stored name", ui.clip(case.target_name, 80)))
    if case.duration:
        rows.append(ui.row("timer", "Duration", humanize(case.duration)))
    rows.append(ui.row("note", "Reason", ui.clip(case.reason or NO_REASON, 500)))
    for label, value in case.fields:
        rows.append(ui.row("pin", label, ui.clip(value, 200)))
    if case.note:
        rows.append(ui.row("info", "Note", ui.clip(case.note, 300)))

    target_member = guild.get_member(case.target_id) if case.target_id else None
    thumbnail = (
        target_member.display_avatar.url
        if target_member is not None
        else None
    )
    await ui.deliver(
        target,
        ui.card(
            title=(
                f"{E[action_icons.icon_for(case.action)]} "
                f"Case #{case.id} · {case.action}"
            ),
            body="\n".join(rows),
            footer=f"{guild.name} · case #{case.id}",
            accent=_accent(case.action),
            thumbnail=thumbnail,
        ),
    )
