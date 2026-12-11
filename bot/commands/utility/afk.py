from __future__ import annotations

import discord
from discord.ext import commands

from bot.config import theme
from bot.core.command import Command, Param
from bot.lib import emoji, ui
from bot.lib.afk import GLOBAL, LOCAL, book
from bot.lib.ctx import bot_of, user_of

E = emoji.E

BLOCKED = ("discord.gg", "gg/")
DEFAULT_REASON = "I am AFK"

COMMAND = Command(
    name="afk",
    category="utility",
    icon="moon",
    description="Mark yourself away and tell people why.",
    usage="afk [reason]",
    examples=["?afk", "?afk lunch", "?afk sleeping 2h", "/afk reason:lunch"],
    params=(
        Param(
            name="reason",
            description="Why you are away. Defaults to AFK.",
            type="string",
            required=False,
        ),
    ),
    cooldown=3,
    guild_only=True,
)


class AfkChoice(discord.ui.LayoutView):
    """Two buttons, one decision: this server only, or everywhere."""

    def __init__(self, author_id: int, reason: str) -> None:
        super().__init__(timeout=60)
        self.author_id = author_id
        self.value: str | None = None

        container = discord.ui.Container(accent_colour=theme.ACCENT)
        container.add_item(
            discord.ui.TextDisplay(
                emoji.render(
                    f"### {E.moon} Going AFK\n"
                    f"**Reason** {reason}\n"
                    f"{E.globe} **Global** — answers in every server we share.\n"
                    f"{E.home} **Local** — answers only here."
                )
            )
        )

        row = discord.ui.ActionRow()
        everywhere = discord.ui.Button(
            label="Global",
            emoji=ui.partial("globe"),
            style=discord.ButtonStyle.primary,
            custom_id=f"afk:{author_id}:global",
        )
        here = discord.ui.Button(
            label="Local",
            emoji=ui.partial("home"),
            style=discord.ButtonStyle.secondary,
            custom_id=f"afk:{author_id}:local",
        )
        everywhere.callback = self._pick_global
        here.callback = self._pick_local
        row.add_item(everywhere)
        row.add_item(here)
        container.add_item(row)
        self.add_item(container)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                f"{E.locked} This AFK menu belongs to <@{self.author_id}>.",
                ephemeral=True,
            )
            return False
        return True

    async def _pick_global(self, interaction: discord.Interaction) -> None:
        self.value = GLOBAL
        await interaction.response.defer()
        self.stop()

    async def _pick_local(self, interaction: discord.Interaction) -> None:
        self.value = LOCAL
        await interaction.response.defer()
        self.stop()


async def execute(
    target: discord.Interaction | commands.Context,
    *,
    reason: str = "",
) -> None:
    guild = target.guild
    bot = bot_of(target)
    author = user_of(target)
    book_ = book(bot)

    text = (reason or "").strip()
    lowered = text.lower()
    if any(token in lowered for token in BLOCKED):
        await ui.deliver(
            target,
            ui.error(
                "Links can't go in an AFK reason. Describe it in plain words instead.",
                title="Link blocked",
            ),
            ephemeral=True,
        )
        return

    reason_text = text or DEFAULT_REASON

    existing = book_.active(author.id, guild.id)
    if existing is not None:
        scope = "Global" if existing.get("scope") == GLOBAL else "Local"
        await ui.deliver(
            target,
            ui.notice(
                f"**Reason** {existing.get('reason')}\n"
                f"**Scope** {scope}\n"
                "Send a message here to clear it.",
                title="You are already AFK",
            ),
            ephemeral=True,
        )
        return

    view = AfkChoice(author.id, reason_text)
    message = await ui.deliver(target, view)
    if message is None:
        return

    await view.wait()

    if view.value is None:
        try:
            await message.edit(view=ui.notice("AFK menu closed — nothing changed."))
        except discord.HTTPException:
            pass
        return

    book_.set(
        user_id=author.id,
        scope=view.value,
        reason=reason_text,
        guild_id=guild.id,
    )

    scope_word = "Global" if view.value == GLOBAL else "Local"
    widget = ui.card(
        title=f"{E.moon} AFK activated",
        body="\n".join(
            [
                f"You're marked **{scope_word} AFK**.",
                ui.row("note", "Reason", reason_text),
                ui.row("arrow", "Clear it", "send any message here"),
            ]
        ),
        accent=theme.SUCCESS,
        thumbnail=getattr(author, "display_avatar", None)
        and author.display_avatar.url,
    )
    try:
        await message.edit(view=widget)
    except discord.HTTPException:
        await ui.deliver(target, widget)
