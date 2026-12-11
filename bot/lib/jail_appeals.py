"""Persistent jail appeal panel, setup, and review cards.

Everything the panel and review buttons need lives in the store and in a
stable ``custom_id``. A restart therefore loses no clickable control.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import discord

from bot.config import moderation, theme
from bot.lib import emoji, ui

E = emoji.E
log = logging.getLogger("bot.jail_appeals")

NAMESPACE = "jail_appeals:data"

MAX_APPEAL_LENGTH = 1200
MIN_APPEAL_LENGTH = 10

PANEL_OPEN_ID = "jailappeal:open"
MODAL_ID = "jailappeal:submit"

SETUP_PANEL_ID = "jailappeal:setup:panel"
SETUP_APPEAL_ID = "jailappeal:setup:appeal"
SETUP_POST_ID = "jailappeal:setup:post"
SETUP_REFRESH_ID = "jailappeal:setup:refresh"
SETUP_CLOSE_ID = "jailappeal:setup:close"

ACCEPT_PREFIX = "jailappeal:accept:"
REJECT_PREFIX = "jailappeal:reject:"

PENDING = "pending"
ACCEPTED = "accepted"
REJECTED = "rejected"
_STATUSES = {PENDING, ACCEPTED, REJECTED}


def _int(value: object, default: int = 0) -> int:
    try:
        return int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _float(value: object, default: float = 0.0) -> float:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _text(value: object, default: str = "") -> str:
    return value if isinstance(value, str) else default


@dataclass(slots=True)
class GuildConfig:
    panel_channel_id: int = 0
    panel_message_id: int = 0
    panel_message_channel_id: int = 0
    appeal_channel_id: int = 0
    panel_posted_at: float = 0.0

    @classmethod
    def from_dict(cls, raw: object) -> GuildConfig:
        if not isinstance(raw, dict):
            return cls()
        return cls(
            panel_channel_id=max(0, _int(raw.get("panel_channel_id"))),
            panel_message_id=max(0, _int(raw.get("panel_message_id"))),
            panel_message_channel_id=max(0, _int(raw.get("panel_message_channel_id"))),
            appeal_channel_id=max(0, _int(raw.get("appeal_channel_id"))),
            panel_posted_at=max(0.0, _float(raw.get("panel_posted_at"))),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "panel_channel_id": self.panel_channel_id,
            "panel_message_id": self.panel_message_id,
            "panel_message_channel_id": self.panel_message_channel_id,
            "appeal_channel_id": self.appeal_channel_id,
            "panel_posted_at": self.panel_posted_at,
        }


@dataclass(slots=True)
class Appeal:
    id: int
    guild_id: int
    user_id: int
    text: str
    status: str = PENDING
    created_at: float = field(default_factory=time.time)
    channel_id: int = 0
    message_id: int = 0
    reviewer_id: int = 0
    reviewed_at: float = 0.0
    note: str = ""

    @classmethod
    def from_dict(cls, raw: object) -> Appeal | None:
        if not isinstance(raw, dict):
            return None
        appeal_id = _int(raw.get("id"))
        guild_id = _int(raw.get("guild_id"))
        user_id = _int(raw.get("user_id"))
        text = _text(raw.get("text")).strip()
        if appeal_id <= 0 or guild_id <= 0 or user_id <= 0 or not text:
            return None
        status = _text(raw.get("status"), PENDING)
        if status not in _STATUSES:
            status = PENDING
        return cls(
            id=appeal_id,
            guild_id=guild_id,
            user_id=user_id,
            text=text,
            status=status,
            created_at=max(0.0, _float(raw.get("created_at"))),
            channel_id=max(0, _int(raw.get("channel_id"))),
            message_id=max(0, _int(raw.get("message_id"))),
            reviewer_id=max(0, _int(raw.get("reviewer_id"))),
            reviewed_at=max(0.0, _float(raw.get("reviewed_at"))),
            note=_text(raw.get("note")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "guild_id": self.guild_id,
            "user_id": self.user_id,
            "text": self.text,
            "status": self.status,
            "created_at": self.created_at,
            "channel_id": self.channel_id,
            "message_id": self.message_id,
            "reviewer_id": self.reviewer_id,
            "reviewed_at": self.reviewed_at,
            "note": self.note,
        }


class JailAppealBook:
    """JSON-backed panel configuration and appeal records."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self.lock = asyncio.Lock()
        self._io_lock = threading.RLock()

    def _raw(self) -> dict[str, Any]:
        data = self.store.read(NAMESPACE, {})
        guilds = data.get("guilds")
        appeals = data.get("appeals")
        return {
            "guilds": guilds if isinstance(guilds, dict) else {},
            "appeals": appeals if isinstance(appeals, dict) else {},
            "next_id": max(1, _int(data.get("next_id"), 1)),
        }

    def _write(self, data: dict[str, Any]) -> None:
        self.store.write(NAMESPACE, data)

    def config(self, guild_id: int) -> GuildConfig:
        with self._io_lock:
            raw = self._raw()
            return GuildConfig.from_dict(raw["guilds"].get(str(guild_id)))

    def _save_config(self, guild_id: int, config: GuildConfig) -> GuildConfig:
        with self._io_lock:
            raw = self._raw()
            raw["guilds"][str(guild_id)] = config.to_dict()
            self._write(raw)
        return config

    def set_panel_channel(self, guild_id: int, channel_id: int) -> GuildConfig:
        config = self.config(guild_id)
        config.panel_channel_id = max(0, channel_id)
        return self._save_config(guild_id, config)

    def set_appeal_channel(self, guild_id: int, channel_id: int) -> GuildConfig:
        config = self.config(guild_id)
        config.appeal_channel_id = max(0, channel_id)
        return self._save_config(guild_id, config)

    def set_panel_message(
        self,
        guild_id: int,
        channel_id: int,
        message_id: int,
    ) -> GuildConfig:
        config = self.config(guild_id)
        config.panel_channel_id = max(0, channel_id)
        config.panel_message_id = max(0, message_id)
        config.panel_message_channel_id = max(0, channel_id)
        config.panel_posted_at = time.time()
        return self._save_config(guild_id, config)

    def clear_panel_message(self, guild_id: int) -> GuildConfig:
        config = self.config(guild_id)
        config.panel_message_id = 0
        config.panel_message_channel_id = 0
        config.panel_posted_at = 0.0
        return self._save_config(guild_id, config)

    def create(self, guild_id: int, user_id: int, text: str) -> Appeal:
        with self._io_lock:
            raw = self._raw()
            next_id = max(1, _int(raw["next_id"], 1))
            while str(next_id) in raw["appeals"]:
                next_id += 1
            appeal = Appeal(
                id=next_id,
                guild_id=guild_id,
                user_id=user_id,
                text=text,
            )
            raw["appeals"][str(next_id)] = appeal.to_dict()
            raw["next_id"] = next_id + 1
            self._write(raw)
        return appeal

    def by_id(self, appeal_id: int) -> Appeal | None:
        with self._io_lock:
            raw = self._raw()["appeals"].get(str(appeal_id))
        return Appeal.from_dict(raw)

    def pending_for(self, guild_id: int, user_id: int) -> Appeal | None:
        with self._io_lock:
            appeals = self._raw()["appeals"]
        found = [
            appeal
            for raw in appeals.values()
            if (appeal := Appeal.from_dict(raw)) is not None
            and appeal.guild_id == guild_id
            and appeal.user_id == user_id
            and appeal.status == PENDING
        ]
        if not found:
            return None
        return max(found, key=lambda appeal: (appeal.created_at, appeal.id))

    def pending_count(self, guild_id: int) -> int:
        with self._io_lock:
            appeals = self._raw()["appeals"]
        return sum(
            1
            for raw in appeals.values()
            if (appeal := Appeal.from_dict(raw)) is not None
            and appeal.guild_id == guild_id
            and appeal.status == PENDING
        )

    def attach_message(self, appeal_id: int, channel_id: int, message_id: int) -> Appeal | None:
        with self._io_lock:
            raw = self._raw()
            appeal = Appeal.from_dict(raw["appeals"].get(str(appeal_id)))
            if appeal is None:
                return None
            appeal.channel_id = max(0, channel_id)
            appeal.message_id = max(0, message_id)
            raw["appeals"][str(appeal_id)] = appeal.to_dict()
            self._write(raw)
        return appeal

    def resolve(
        self,
        appeal_id: int,
        *,
        status: str,
        reviewer_id: int,
        note: str = "",
    ) -> Appeal | None:
        if status not in {ACCEPTED, REJECTED}:
            raise ValueError(f"bad appeal status {status!r}")
        with self._io_lock:
            raw = self._raw()
            appeal = Appeal.from_dict(raw["appeals"].get(str(appeal_id)))
            if appeal is None or appeal.status != PENDING:
                return None
            appeal.status = status
            appeal.reviewer_id = max(0, reviewer_id)
            appeal.reviewed_at = time.time()
            appeal.note = note.strip()
            raw["appeals"][str(appeal_id)] = appeal.to_dict()
            self._write(raw)
        return appeal

    def delete(self, appeal_id: int) -> bool:
        with self._io_lock:
            raw = self._raw()
            if str(appeal_id) not in raw["appeals"]:
                return False
            del raw["appeals"][str(appeal_id)]
            self._write(raw)
        return True


def book(bot: Any) -> JailAppealBook:
    existing = getattr(bot, "_jail_appeal_book", None)
    if existing is None:
        existing = JailAppealBook(bot.store)
        bot._jail_appeal_book = existing
    return existing


def _button(
    label: str,
    icon: str,
    custom_id: str,
    *,
    style: discord.ButtonStyle = discord.ButtonStyle.secondary,
    disabled: bool = False,
) -> discord.ui.Button:
    return discord.ui.Button(
        style=style,
        label=label,
        emoji=ui.partial(icon),
        custom_id=custom_id,
        disabled=disabled,
    )


def channel_problem(
    guild: discord.Guild,
    channel: discord.abc.GuildChannel,
    *,
    history: bool = True,
) -> str | None:
    if channel is None:
        return "Pick a text channel."
    if not hasattr(channel, "permissions_for") or not hasattr(channel, "send"):
        return "Pick a text channel."
    me = getattr(guild, "me", None)
    if me is None:
        return "I cannot read my permissions right now."
    permissions = channel.permissions_for(me)
    missing: list[str] = []
    if not permissions.view_channel:
        missing.append("**View Channel**")
    if not permissions.send_messages:
        missing.append("**Send Messages**")
    if history and not permissions.read_message_history:
        missing.append("**Read Message History**")
    if missing:
        return f"I need {' and '.join(missing)} in {channel.mention}."
    return None


def _can_view(channel: discord.abc.GuildChannel, role: discord.Role) -> bool:
    try:
        return bool(channel.permissions_for(role).view_channel)
    except Exception:  # noqa: BLE001 - a missing overwrite must not break setup
        return True


def setup_status(
    guild: discord.Guild,
    config: GuildConfig,
) -> tuple[bool, list[str], list[str]]:
    """Return ``(ready, problems, warnings)`` for the setup card."""
    problems: list[str] = []
    warnings: list[str] = []

    role = guild.get_role(moderation.JAIL_ROLE_ID)
    panel = guild.get_channel(config.panel_channel_id) if config.panel_channel_id else None
    appeal = guild.get_channel(config.appeal_channel_id) if config.appeal_channel_id else None

    if role is None:
        problems.append("Set `JAIL_ROLE_ID` in `bot/config/moderation.py` and restart.")
    elif getattr(guild, "me", None) is not None:
        top = getattr(guild.me, "top_role", None)
        top_position = getattr(top, "position", None)
        role_position = getattr(role, "position", None)
        if top_position is not None and role_position is not None:
            if top_position <= role_position:
                problems.append("My role must sit above the jail role.")

    if panel is None:
        problems.append("Choose a panel channel.")
    else:
        problem = channel_problem(guild, panel)
        if problem:
            problems.append(problem)
        elif role is not None and not _can_view(panel, role):
            problems.append(f"The jail role cannot see {panel.mention}.")

    if appeal is None:
        problems.append("Choose a staff appeal channel.")
    else:
        problem = channel_problem(guild, appeal)
        if problem:
            problems.append(problem)
        elif getattr(guild, "default_role", None) is not None:
            if _can_view(appeal, guild.default_role):
                warnings.append(f"{appeal.mention} is visible to `@everyone`.")

    if panel is not None and appeal is not None and panel.id == appeal.id:
        problems.append("Use two different channels.")

    return not problems, problems, warnings


def _panel_state(guild: discord.Guild, config: GuildConfig) -> str:
    if not config.panel_channel_id or not config.appeal_channel_id:
        return "Setup incomplete"
    if not config.panel_message_id:
        return "Ready to post"
    live = guild.get_channel(config.panel_message_channel_id)
    if live is None:
        return "Ready to post"
    if live.id != config.panel_channel_id:
        return f"Panel is live in {live.mention}"
    return "Panel is live"


def setup_card(
    guild: discord.Guild,
    config: GuildConfig,
    *,
    pending_count: int = 0,
) -> discord.ui.LayoutView:
    ready, problems, warnings = setup_status(guild, config)
    panel = guild.get_channel(config.panel_channel_id) if config.panel_channel_id else None
    appeal = guild.get_channel(config.appeal_channel_id) if config.appeal_channel_id else None
    role = guild.get_role(moderation.JAIL_ROLE_ID)

    lines = [
        ui.row("info", "Status", _panel_state(guild, config)),
        ui.row("chains", "Jail role", role.mention if role else "Not configured"),
        ui.row("message", "Panel channel", panel.mention if panel else "Not set"),
        ui.row("inbox", "Appeal channel", appeal.mention if appeal else "Not set"),
        ui.row("shield", "Reviewers", "Manage Roles"),
        ui.row("clock", "Pending appeals", str(max(0, pending_count))),
    ]

    for problem in problems:
        lines.append("")
        lines.append(ui.line("warn", problem))
    for warning in warnings:
        lines.append("")
        lines.append(ui.line("info", warning))

    panel_default = (
        [panel] if isinstance(panel, discord.abc.GuildChannel) else []
    )
    appeal_default = (
        [appeal] if isinstance(appeal, discord.abc.GuildChannel) else []
    )
    rows = (
        discord.ui.ActionRow(
            discord.ui.ChannelSelect(
                custom_id=SETUP_PANEL_ID,
                placeholder="Choose the panel channel",
                min_values=1,
                max_values=1,
                channel_types=[discord.ChannelType.text, discord.ChannelType.news],
                default_values=panel_default,
            )
        ),
        discord.ui.ActionRow(
            discord.ui.ChannelSelect(
                custom_id=SETUP_APPEAL_ID,
                placeholder="Choose the staff appeal channel",
                min_values=1,
                max_values=1,
                channel_types=[discord.ChannelType.text, discord.ChannelType.news],
                default_values=appeal_default,
            )
        ),
        discord.ui.ActionRow(
            _button(
                "Post panel",
                "check",
                SETUP_POST_ID,
                style=discord.ButtonStyle.success,
                disabled=not ready,
            ),
            _button("Refresh", "refresh", SETUP_REFRESH_ID),
            _button("Close", "cross", SETUP_CLOSE_ID),
        ),
    )

    return ui.card(
        title=f"{E.gear} Jail appeal setup",
        body=(
            "Choose where jailed members see the appeal panel, and where staff "
            "review the appeals."
        ),
        sections=(("Configuration", "\n".join(lines)),),
        footer=(
            "Manage Server required · Panel and appeals stay available after "
            "restarts."
        ),
        accent=theme.ACCENT,
        actions=rows,
    )


def panel_card(guild: discord.Guild | None = None) -> discord.ui.LayoutView:
    thumbnail = None
    if guild is not None and guild.icon is not None:
        thumbnail = guild.icon.url
    return ui.card(
        title=f"{E.chains} Jail appeals",
        body=(
            "Jailed and want the staff to take another look?\n"
            "Submit an appeal and the staff team will review it."
        ),
        sections=(
            (
                "How it works",
                "1. Press **Appeal** below.\n"
                "2. Explain what happened in your own words.\n"
                "3. Wait for staff to accept or reject the appeal.",
            ),
        ),
        footer="One appeal at a time · Staff review every appeal.",
        accent=theme.ACCENT,
        thumbnail=thumbnail,
        actions=(
            discord.ui.ActionRow(
                _button(
                    "Appeal",
                    "inbox",
                    PANEL_OPEN_ID,
                    style=discord.ButtonStyle.primary,
                )
            ),
        ),
    )


def appeal_modal() -> discord.ui.Modal:
    modal = discord.ui.Modal(title="Jail appeal", custom_id=MODAL_ID, timeout=None)
    modal.add_item(
        discord.ui.Label(
            text="Your appeal",
            description="Explain what happened and why the jail should be lifted.",
            component=discord.ui.TextInput(
                custom_id="text",
                placeholder="Write your appeal here…",
                style=discord.TextStyle.paragraph,
                required=True,
                min_length=MIN_APPEAL_LENGTH,
                max_length=MAX_APPEAL_LENGTH,
            ),
        )
    )
    return modal


def _appeal_status_line(appeal: Appeal) -> str:
    if appeal.status == PENDING:
        return "Pending review"
    verb = "Accepted" if appeal.status == ACCEPTED else "Rejected"
    if appeal.reviewer_id:
        return f"{verb} by <@{appeal.reviewer_id}>"
    return verb


def appeal_card(
    appeal: Appeal,
    guild: discord.Guild,
    member: discord.Member | None = None,
) -> discord.ui.LayoutView:
    role = guild.get_role(moderation.JAIL_ROLE_ID)
    member_text = (
        f"{member.mention} `{member.id}`"
        if member is not None
        else f"<@{appeal.user_id}> `{appeal.user_id}`"
    )
    created = int(appeal.created_at)
    status_icon = (
        "hourglass"
        if appeal.status == PENDING
        else ("check" if appeal.status == ACCEPTED else "cross")
    )
    lines = [
        ui.row("user", "Member", member_text),
        ui.row("tag", "Jail role", role.mention if role else "Not configured"),
        ui.row("clock", "Submitted", f"<t:{created}:f> · <t:{created}:R>"),
        ui.row(status_icon, "Status", _appeal_status_line(appeal)),
    ]
    if appeal.status != PENDING and appeal.reviewed_at:
        reviewed = int(appeal.reviewed_at)
        lines.append(
            ui.row("clock", "Reviewed", f"<t:{reviewed}:f> · <t:{reviewed}:R>")
        )
    if appeal.note:
        lines.append(ui.row("note", "Outcome", appeal.note))

    actions: tuple[discord.ui.ActionRow, ...] = ()
    if appeal.status == PENDING:
        actions = (
            discord.ui.ActionRow(
                _button(
                    "Accept appeal",
                    "check",
                    f"{ACCEPT_PREFIX}{appeal.id}",
                    style=discord.ButtonStyle.success,
                ),
                _button(
                    "Reject appeal",
                    "cross",
                    f"{REJECT_PREFIX}{appeal.id}",
                    style=discord.ButtonStyle.danger,
                ),
            ),
        )

    if appeal.status == ACCEPTED:
        title = f"{E.check} Appeal accepted · #{appeal.id}"
        accent = theme.SUCCESS
    elif appeal.status == REJECTED:
        title = f"{E.cross} Appeal rejected · #{appeal.id}"
        accent = theme.ERROR
    else:
        title = f"{E.inbox} Jail appeal #{appeal.id}"
        accent = theme.WARNING

    footer = (
        f"Appeal #{appeal.id} · One decision closes this appeal"
        if appeal.status == PENDING
        else f"Appeal #{appeal.id} · Closed"
    )
    thumbnail = member.display_avatar.url if member is not None else None
    return ui.card(
        title=title,
        body="\n".join(lines),
        sections=(("Appeal", appeal.text),),
        footer=footer,
        accent=accent,
        thumbnail=thumbnail,
        actions=actions,
    )


def panel_posted_card(
    panel_channel: discord.abc.GuildChannel,
    message: discord.Message,
    appeal_channel: discord.abc.GuildChannel,
) -> discord.ui.LayoutView:
    return ui.card(
        title=f"{E.check} Jail appeal panel is live",
        body=(
            f"{panel_channel.mention} · [Open the panel]({message.jump_url})\n"
            f"Appeals are sent to {appeal_channel.mention}."
        ),
        footer="The panel stays available after restarts.",
        accent=theme.SUCCESS,
    )


async def post_panel(
    bot: Any,
    guild: discord.Guild,
) -> tuple[discord.Message | None, str | None]:
    """Create or refresh the panel. Returns ``(message, problem)``."""
    config = book(bot).config(guild.id)
    if not config.panel_channel_id:
        return None, "Choose a panel channel first. Run `?jailappeal setup`."
    if not config.appeal_channel_id:
        return None, "Choose a staff appeal channel first. Run `?jailappeal setup`."

    panel = guild.get_channel(config.panel_channel_id)
    appeal = guild.get_channel(config.appeal_channel_id)
    if panel is None or not hasattr(panel, "send"):
        return None, "The panel channel no longer exists. Choose another one."
    if appeal is None or not hasattr(appeal, "send"):
        return None, "The appeal channel no longer exists. Choose another one."
    if panel.id == appeal.id:
        return None, "The panel and appeals need two different channels."

    role = guild.get_role(moderation.JAIL_ROLE_ID)
    if role is None:
        return None, "The jail role is not configured. Set `JAIL_ROLE_ID` and restart."

    problem = channel_problem(guild, panel) or channel_problem(guild, appeal)
    if problem:
        return None, problem
    if not _can_view(panel, role):
        return None, f"The jail role cannot see {panel.mention}. Fix its channel access first."

    if config.panel_message_id:
        old_channel = guild.get_channel(config.panel_message_channel_id)
        if old_channel is not None:
            old = old_channel.get_partial_message(config.panel_message_id)
            if old_channel.id == panel.id:
                try:
                    message = await old.edit(
                        view=panel_card(guild),
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                except discord.NotFound:
                    pass
                except discord.HTTPException:
                    log.exception("jail appeals: could not edit the existing panel")
                    return None, f"I could not update the panel in {panel.mention}."
                else:
                    book(bot).set_panel_message(guild.id, panel.id, message.id)
                    return message, None
            else:
                try:
                    await old.delete()
                except discord.NotFound:
                    pass
                except discord.HTTPException:
                    log.exception("jail appeals: could not remove the old panel")
                    return None, f"I could not remove the old panel in {old_channel.mention}."

    try:
        message = await panel.send(
            view=panel_card(guild),
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.exception("jail appeals: panel send failed")
        return None, f"I could not post the panel in {panel.mention}. Check my permissions."

    book(bot).set_panel_message(guild.id, panel.id, message.id)
    return message, None
