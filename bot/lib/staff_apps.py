"""Staff and service staff applications.

The public panel, the DM conversation, and the review buttons all use
store-backed records and stable ``custom_id`` routes, so a restart never
loses an application or a clickable control.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any

import discord

from bot.config import staff_apps as settings
from bot.config import theme
from bot.lib import emoji, ui

E = emoji.E
log = logging.getLogger("bot.staff_apps")

NAMESPACE = "staff_apps:data"

PENDING = "pending"
IN_PROGRESS = "in_progress"
COMPLETE = "complete"
SUBMITTED = "submitted"
ACCEPTED = "accepted"
REJECTED = "rejected"
CANCELLED = "cancelled"

BLOCKING_STATUSES = {PENDING, IN_PROGRESS, COMPLETE, SUBMITTED}
ACTIVE_STATUSES = {PENDING, IN_PROGRESS}
_STATUSES = {
    PENDING,
    IN_PROGRESS,
    COMPLETE,
    SUBMITTED,
    ACCEPTED,
    REJECTED,
    CANCELLED,
}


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


def _role_ids(value: object) -> tuple[int, ...]:
    raw = value if isinstance(value, (list, tuple)) else ()
    found = (max(0, _int(item)) for item in raw)
    unique = dict.fromkeys(role_id for role_id in found if role_id > 0)
    return tuple(unique)[:2]


@dataclass(frozen=True, slots=True)
class Track:
    key: str
    command: str
    title: str
    description: str
    icon: str
    accent: int
    questions: tuple[str, ...]
    default_panel: int
    default_review: int
    default_roles: tuple[int, ...]


STAFF = Track(
    key="staff",
    command="staffapp",
    title=settings.STAFF_TITLE,
    description=settings.STAFF_DESCRIPTION,
    icon="inbox",
    accent=theme.ACCENT,
    questions=tuple(settings.STAFF_QUESTIONS),
    default_panel=_int(settings.STAFF_PANEL_CHANNEL_ID),
    default_review=_int(settings.STAFF_REVIEW_CHANNEL_ID),
    default_roles=_role_ids(settings.STAFF_ACCEPT_ROLE_IDS),
)

SERVICE = Track(
    key="service",
    command="serviceapp",
    title=settings.SERVICE_TITLE,
    description=settings.SERVICE_DESCRIPTION,
    icon="cart",
    accent=theme.SUCCESS,
    questions=tuple(settings.SERVICE_QUESTIONS),
    default_panel=_int(settings.SERVICE_PANEL_CHANNEL_ID),
    default_review=_int(settings.SERVICE_REVIEW_CHANNEL_ID),
    default_roles=_role_ids(settings.SERVICE_ACCEPT_ROLE_IDS),
)

TRACKS = {track.key: track for track in (STAFF, SERVICE)}
COMMANDS = {track.command: track for track in (STAFF, SERVICE)}


def track_for_key(key: str) -> Track | None:
    return TRACKS.get(key)


def track_for_command(command: str) -> Track | None:
    return COMMANDS.get(command)


@dataclass(slots=True)
class GuildTrackConfig:
    panel_channel_id: int = 0
    panel_message_id: int = 0
    panel_message_channel_id: int = 0
    review_channel_id: int = 0
    accept_role_ids: tuple[int, ...] = ()
    panel_posted_at: float = 0.0

    @classmethod
    def from_dict(cls, raw: object) -> "GuildTrackConfig":
        if not isinstance(raw, dict):
            return cls()
        return cls(
            panel_channel_id=max(0, _int(raw.get("panel_channel_id"))),
            panel_message_id=max(0, _int(raw.get("panel_message_id"))),
            panel_message_channel_id=max(
                0, _int(raw.get("panel_message_channel_id"))
            ),
            review_channel_id=max(0, _int(raw.get("review_channel_id"))),
            accept_role_ids=_role_ids(raw.get("accept_role_ids")),
            panel_posted_at=max(0.0, _float(raw.get("panel_posted_at"))),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "panel_channel_id": self.panel_channel_id,
            "panel_message_id": self.panel_message_id,
            "panel_message_channel_id": self.panel_message_channel_id,
            "review_channel_id": self.review_channel_id,
            "accept_role_ids": list(self.accept_role_ids),
            "panel_posted_at": self.panel_posted_at,
        }


@dataclass(slots=True)
class Application:
    id: int
    guild_id: int
    user_id: int
    kind: str
    status: str = PENDING
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    started_at: float = 0.0
    completed_at: float = 0.0
    submitted_at: float = 0.0
    reviewed_at: float = 0.0
    question_index: int = 0
    answers: list[dict[str, str]] = field(default_factory=list)
    channel_id: int = 0
    message_id: int = 0
    reviewer_id: int = 0
    note: str = ""

    @property
    def active(self) -> bool:
        return self.status in ACTIVE_STATUSES

    @property
    def blocking(self) -> bool:
        return self.status in BLOCKING_STATUSES

    @classmethod
    def from_dict(cls, raw: object) -> "Application | None":
        if not isinstance(raw, dict):
            return None
        application_id = _int(raw.get("id"))
        guild_id = _int(raw.get("guild_id"))
        user_id = _int(raw.get("user_id"))
        kind = _text(raw.get("kind"))
        if application_id <= 0 or guild_id <= 0 or user_id <= 0:
            return None
        if kind not in TRACKS:
            return None
        status = _text(raw.get("status"), PENDING)
        if status not in _STATUSES:
            status = CANCELLED
        answers: list[dict[str, str]] = []
        raw_answers = raw.get("answers")
        if isinstance(raw_answers, list):
            for answer in raw_answers:
                if not isinstance(answer, dict):
                    continue
                question = _text(answer.get("question")).strip()
                value = _text(answer.get("answer")).strip()
                if question or value:
                    answers.append({"question": question, "answer": value})
        return cls(
            id=application_id,
            guild_id=guild_id,
            user_id=user_id,
            kind=kind,
            status=status,
            created_at=max(0.0, _float(raw.get("created_at"))),
            updated_at=max(0.0, _float(raw.get("updated_at"))),
            started_at=max(0.0, _float(raw.get("started_at"))),
            completed_at=max(0.0, _float(raw.get("completed_at"))),
            submitted_at=max(0.0, _float(raw.get("submitted_at"))),
            reviewed_at=max(0.0, _float(raw.get("reviewed_at"))),
            question_index=max(0, _int(raw.get("question_index"))),
            answers=answers,
            channel_id=max(0, _int(raw.get("channel_id"))),
            message_id=max(0, _int(raw.get("message_id"))),
            reviewer_id=max(0, _int(raw.get("reviewer_id"))),
            note=_text(raw.get("note")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "guild_id": self.guild_id,
            "user_id": self.user_id,
            "kind": self.kind,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "started_at": self.started_at,
            "completed_at": self.completed_at,
            "submitted_at": self.submitted_at,
            "reviewed_at": self.reviewed_at,
            "question_index": self.question_index,
            "answers": self.answers,
            "channel_id": self.channel_id,
            "message_id": self.message_id,
            "reviewer_id": self.reviewer_id,
            "note": self.note,
        }


class ApplicationBook:
    """JSON-backed per-guild setup and application records."""

    def __init__(self, store: Any) -> None:
        self.store = store
        self.lock = asyncio.Lock()
        self._io_lock = threading.RLock()

    def _raw(self) -> dict[str, Any]:
        data = self.store.read(NAMESPACE, {})
        guilds = data.get("guilds")
        applications = data.get("applications")
        return {
            "guilds": guilds if isinstance(guilds, dict) else {},
            "applications": (
                applications if isinstance(applications, dict) else {}
            ),
            "next_id": max(1, _int(data.get("next_id"), 1)),
        }

    def _write(self, data: dict[str, Any]) -> None:
        self.store.write(NAMESPACE, data)

    def config(self, guild_id: int, kind: str) -> GuildTrackConfig:
        track = track_for_key(kind)
        if track is None:
            raise KeyError(f"unknown application track {kind!r}")
        with self._io_lock:
            raw = self._raw()
            guild = raw["guilds"].get(str(guild_id))
            stored = guild.get(kind) if isinstance(guild, dict) else None
        if not isinstance(stored, dict):
            return GuildTrackConfig(
                panel_channel_id=track.default_panel,
                review_channel_id=track.default_review,
                accept_role_ids=track.default_roles,
            )
        return GuildTrackConfig.from_dict(stored)

    def _save_config(
        self,
        guild_id: int,
        kind: str,
        config: GuildTrackConfig,
    ) -> GuildTrackConfig:
        with self._io_lock:
            raw = self._raw()
            guild = raw["guilds"].get(str(guild_id))
            if not isinstance(guild, dict):
                guild = {}
                raw["guilds"][str(guild_id)] = guild
            guild[kind] = config.to_dict()
            self._write(raw)
        return config

    def set_panel_channel(
        self, guild_id: int, kind: str, channel_id: int
    ) -> GuildTrackConfig:
        config = self.config(guild_id, kind)
        config.panel_channel_id = max(0, channel_id)
        return self._save_config(guild_id, kind, config)

    def set_review_channel(
        self, guild_id: int, kind: str, channel_id: int
    ) -> GuildTrackConfig:
        config = self.config(guild_id, kind)
        config.review_channel_id = max(0, channel_id)
        return self._save_config(guild_id, kind, config)

    def set_accept_roles(
        self, guild_id: int, kind: str, role_ids: tuple[int, ...]
    ) -> GuildTrackConfig:
        config = self.config(guild_id, kind)
        config.accept_role_ids = _role_ids(role_ids)
        return self._save_config(guild_id, kind, config)

    def set_panel_message(
        self,
        guild_id: int,
        kind: str,
        channel_id: int,
        message_id: int,
    ) -> GuildTrackConfig:
        config = self.config(guild_id, kind)
        config.panel_channel_id = max(0, channel_id)
        config.panel_message_id = max(0, message_id)
        config.panel_message_channel_id = max(0, channel_id)
        config.panel_posted_at = time.time()
        return self._save_config(guild_id, kind, config)

    def clear_panel_message(
        self, guild_id: int, kind: str
    ) -> GuildTrackConfig:
        config = self.config(guild_id, kind)
        config.panel_message_id = 0
        config.panel_message_channel_id = 0
        config.panel_posted_at = 0.0
        return self._save_config(guild_id, kind, config)

    def create(self, guild_id: int, user_id: int, kind: str) -> Application:
        if track_for_key(kind) is None:
            raise KeyError(f"unknown application track {kind!r}")
        with self._io_lock:
            raw = self._raw()
            next_id = max(1, _int(raw["next_id"], 1))
            while str(next_id) in raw["applications"]:
                next_id += 1
            application = Application(
                id=next_id,
                guild_id=guild_id,
                user_id=user_id,
                kind=kind,
            )
            raw["applications"][str(next_id)] = application.to_dict()
            raw["next_id"] = next_id + 1
            self._write(raw)
        return application

    def by_id(self, application_id: int) -> Application | None:
        with self._io_lock:
            raw = self._raw()["applications"].get(str(application_id))
        return Application.from_dict(raw)

    def _update(self, application: Application) -> Application:
        with self._io_lock:
            raw = self._raw()
            raw["applications"][str(application.id)] = application.to_dict()
            self._write(raw)
        return application

    def blocking_for_user(self, user_id: int) -> Application | None:
        with self._io_lock:
            records = self._raw()["applications"]
        found = [
            application
            for raw in records.values()
            if (application := Application.from_dict(raw)) is not None
            and application.user_id == user_id
            and application.status in BLOCKING_STATUSES
        ]
        if not found:
            return None
        return max(found, key=lambda item: (item.updated_at, item.id))

    def active_for_user(
        self,
        user_id: int,
        *,
        statuses: set[str] | None = None,
    ) -> Application | None:
        allowed = statuses or ACTIVE_STATUSES
        with self._io_lock:
            records = self._raw()["applications"]
        found = [
            application
            for raw in records.values()
            if (application := Application.from_dict(raw)) is not None
            and application.user_id == user_id
            and application.status in allowed
        ]
        if not found:
            return None
        return max(found, key=lambda item: (item.updated_at, item.id))

    def for_user(self, user_id: int, *, limit: int = 5) -> list[Application]:
        """Every application this user has submitted, newest first."""
        with self._io_lock:
            records = self._raw()["applications"]
        found = [
            application
            for raw in records.values()
            if (application := Application.from_dict(raw)) is not None
            and application.user_id == user_id
        ]
        found.sort(key=lambda item: (item.created_at, item.id), reverse=True)
        return found[: max(0, limit)]

    def complete_ready(self, guild_id: int | None = None) -> list[Application]:
        with self._io_lock:
            records = self._raw()["applications"]
        ready = [
            application
            for raw in records.values()
            if (application := Application.from_dict(raw)) is not None
            and application.status == COMPLETE
            and (guild_id is None or application.guild_id == guild_id)
        ]
        return sorted(ready, key=lambda item: (item.completed_at, item.id))

    def pending_count(self, guild_id: int, kind: str) -> int:
        with self._io_lock:
            records = self._raw()["applications"]
        return sum(
            1
            for raw in records.values()
            if (application := Application.from_dict(raw)) is not None
            and application.guild_id == guild_id
            and application.kind == kind
            and application.status == SUBMITTED
        )

    def start(self, application_id: int) -> Application | None:
        with self._io_lock:
            raw = self._raw()
            application = Application.from_dict(
                raw["applications"].get(str(application_id))
            )
            if application is None or application.status != PENDING:
                return None
            application.status = IN_PROGRESS
            application.started_at = time.time()
            application.updated_at = application.started_at
            raw["applications"][str(application.id)] = application.to_dict()
            self._write(raw)
        return application

    def add_answer(
        self,
        application_id: int,
        question: str,
        answer: str,
        *,
        question_count: int,
    ) -> Application | None:
        with self._io_lock:
            raw = self._raw()
            application = Application.from_dict(
                raw["applications"].get(str(application_id))
            )
            if application is None or application.status != IN_PROGRESS:
                return None
            application.answers.append(
                {"question": question, "answer": answer}
            )
            application.question_index = min(
                question_count, application.question_index + 1
            )
            application.updated_at = time.time()
            if application.question_index >= question_count:
                application.status = COMPLETE
                application.completed_at = application.updated_at
            raw["applications"][str(application.id)] = application.to_dict()
            self._write(raw)
        return application

    def cancel(self, application_id: int) -> Application | None:
        with self._io_lock:
            raw = self._raw()
            application = Application.from_dict(
                raw["applications"].get(str(application_id))
            )
            if application is None or application.status not in ACTIVE_STATUSES:
                return None
            application.status = CANCELLED
            application.updated_at = time.time()
            raw["applications"][str(application.id)] = application.to_dict()
            self._write(raw)
        return application

    def mark_submitted(
        self,
        application_id: int,
        channel_id: int,
        message_id: int,
    ) -> Application | None:
        with self._io_lock:
            raw = self._raw()
            application = Application.from_dict(
                raw["applications"].get(str(application_id))
            )
            if application is None or application.status != COMPLETE:
                return None
            application.status = SUBMITTED
            application.submitted_at = time.time()
            application.updated_at = application.submitted_at
            application.channel_id = max(0, channel_id)
            application.message_id = max(0, message_id)
            raw["applications"][str(application.id)] = application.to_dict()
            self._write(raw)
        return application

    def mark_reviewed(
        self,
        application_id: int,
        *,
        status: str,
        reviewer_id: int,
        note: str = "",
    ) -> Application | None:
        if status not in {ACCEPTED, REJECTED}:
            raise ValueError(f"bad application status {status!r}")
        with self._io_lock:
            raw = self._raw()
            application = Application.from_dict(
                raw["applications"].get(str(application_id))
            )
            if application is None or application.status != SUBMITTED:
                return None
            application.status = status
            application.reviewer_id = max(0, reviewer_id)
            application.reviewed_at = time.time()
            application.updated_at = application.reviewed_at
            application.note = note.strip()
            raw["applications"][str(application.id)] = application.to_dict()
            self._write(raw)
        return application

    def delete(self, application_id: int) -> bool:
        with self._io_lock:
            raw = self._raw()
            if str(application_id) not in raw["applications"]:
                return False
            del raw["applications"][str(application_id)]
            self._write(raw)
        return True


def book(bot: Any) -> ApplicationBook:
    existing = getattr(bot, "_staff_application_book", None)
    if existing is None:
        existing = ApplicationBook(bot.store)
        bot._staff_application_book = existing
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
    channel: Any,
    *,
    history: bool = False,
) -> str | None:
    if channel is None or not hasattr(channel, "send"):
        return "Pick a normal text channel."
    me = getattr(guild, "me", None)
    if me is None:
        return "I cannot read my permissions right now."
    permissions = channel.permissions_for(me) if hasattr(channel, "permissions_for") else None
    if permissions is None:
        return "I cannot read my permissions in that channel."
    missing: list[str] = []
    if not getattr(permissions, "view_channel", False):
        missing.append("**View Channel**")
    if not getattr(permissions, "send_messages", False):
        missing.append("**Send Messages**")
    if history and not getattr(permissions, "read_message_history", False):
        missing.append("**Read Message History**")
    if missing:
        return f"I need {' and '.join(missing)} in {channel.mention}."
    return None


def role_problem(guild: discord.Guild, role: Any) -> str | None:
    if role is None:
        return "One of the acceptance roles no longer exists."
    if getattr(role, "is_default", lambda: False)():
        return "The @everyone role cannot be an acceptance role."
    if getattr(role, "managed", False):
        return f"{role.mention} is managed by an integration."
    me = getattr(guild, "me", None)
    top = getattr(me, "top_role", None) if me is not None else None
    if top is not None and getattr(role, "position", 0) >= getattr(top, "position", 0):
        return f"{role.mention} sits at or above my top role."
    return None


def _accept_roles(
    guild: discord.Guild,
    config: GuildTrackConfig,
) -> tuple[list[Any], str | None]:
    ids = _role_ids(config.accept_role_ids)
    if len(ids) != 2:
        return [], "Choose exactly **2** acceptance roles in setup."
    roles: list[Any] = []
    for role_id in ids:
        role = guild.get_role(role_id)
        problem = role_problem(guild, role)
        if problem:
            return [], problem
        roles.append(role)
    return roles, None


def setup_status(
    guild: discord.Guild,
    track: Track,
    config: GuildTrackConfig,
) -> tuple[bool, list[str], list[str]]:
    problems: list[str] = []
    warnings: list[str] = []

    if not track.questions:
        problems.append("Add at least one question in `bot/config/staff_apps.py`.")

    panel = guild.get_channel(config.panel_channel_id) if config.panel_channel_id else None
    review = guild.get_channel(config.review_channel_id) if config.review_channel_id else None

    if panel is None:
        problems.append("Choose a panel channel.")
    else:
        problem = channel_problem(guild, panel)
        if problem:
            problems.append(problem)

    if review is None:
        problems.append("Choose a review channel.")
    else:
        problem = channel_problem(guild, review)
        if problem:
            problems.append(problem)

    roles, role_problem_text = _accept_roles(guild, config)
    if role_problem_text:
        problems.append(role_problem_text)

    if panel is not None and review is not None and panel.id == review.id:
        warnings.append("The panel and review channels are the same channel.")

    me = getattr(guild, "me", None)
    permissions = getattr(me, "guild_permissions", None) if me is not None else None
    if permissions is not None and not getattr(permissions, "manage_roles", False):
        problems.append("I need **Manage Roles** to give the acceptance roles.")

    if review is not None and roles:
        role_mentions = " ".join(getattr(role, "mention", str(role)) for role in roles)
        warnings.append(f"Accepting gives {role_mentions}.")
    return not problems, problems, warnings


def config_problem(
    guild: discord.Guild,
    track: Track,
    config: GuildTrackConfig,
) -> str | None:
    ready, problems, _warnings = setup_status(guild, track, config)
    if ready:
        return None
    return " ".join(problems)


def _panel_state(
    guild: discord.Guild,
    config: GuildTrackConfig,
) -> str:
    if not config.panel_channel_id or not config.review_channel_id:
        return "Setup incomplete"
    if len(_role_ids(config.accept_role_ids)) != 2:
        return "Setup incomplete"
    if not config.panel_message_id:
        return "Ready to post"
    live = guild.get_channel(config.panel_message_channel_id)
    if live is None:
        return "Ready to post"
    if live.id != config.panel_channel_id:
        return f"Panel is live in {live.mention}"
    return "Panel is live"


def _status_label(application: Application) -> str:
    if application.status == PENDING:
        return "Waiting for the applicant to start"
    if application.status == IN_PROGRESS:
        return f"Question {application.question_index + 1} in progress"
    if application.status == COMPLETE:
        return "Completed, waiting to reach staff"
    if application.status == SUBMITTED:
        return "Waiting for staff review"
    if application.status == ACCEPTED:
        return "Accepted"
    if application.status == REJECTED:
        return "Rejected"
    return "Cancelled"


def _clip(value: str, limit: int) -> str:
    text = str(value or "")
    if len(text) <= limit:
        return text
    if limit <= 1:
        return "…"
    return text[: limit - 1].rstrip() + "…"


def panel_card(track: Track, guild: discord.Guild | None = None) -> discord.ui.LayoutView:
    thumbnail = guild.icon.url if guild is not None and guild.icon is not None else None
    shown = track.questions[:12]
    lines = [
        f"**{index}.** {_clip(question, 120)}"
        for index, question in enumerate(shown, start=1)
    ]
    if len(track.questions) > len(shown):
        lines.append(f"-# …and {len(track.questions) - len(shown)} more in the DM.")
    questions = "\n".join(lines)
    return ui.card(
        title=f"{E[track.icon]} {track.title}",
        body=track.description,
        sections=(
            (
                "How it works",
                "1. Press **Apply** below.\n"
                "2. Check your DMs and press **Start application**.\n"
                "3. Answer each question in the DM.\n"
                "4. Staff review your finished application.",
            ),
            ("Questions you'll be asked", questions or "No questions are configured yet."),
        ),
        footer="One application at a time · Staff review every application.",
        accent=track.accent,
        thumbnail=thumbnail,
        actions=(
            discord.ui.ActionRow(
                _button(
                    "Apply",
                    "inbox",
                    f"{track.command}:apply",
                    style=discord.ButtonStyle.primary,
                )
            ),
        ),
    )


def start_card(track: Track, application: Application) -> discord.ui.LayoutView:
    total = len(track.questions)
    return ui.card(
        title=f"{E.dm} {track.title}",
        body=(
            "I received your application request.\n"
            f"Starting will ask **{total}** question{'s' if total != 1 else ''} "
            "one at a time in this DM."
        ),
        sections=(
            (
                "Before you start",
                "Your answers are sent to the staff team together with your "
                "username and user ID. Do not include passwords or private data.",
            ),
        ),
        footer=f"Application #{application.id} · You can type `cancel` at any time.",
        accent=track.accent,
        actions=(
            discord.ui.ActionRow(
                _button(
                    "Start application",
                    "check",
                    f"{track.command}:start:{application.id}",
                    style=discord.ButtonStyle.success,
                ),
                _button(
                    "Cancel",
                    "cross",
                    f"{track.command}:cancel:{application.id}",
                    style=discord.ButtonStyle.secondary,
                ),
            ),
        ),
    )


def started_card(track: Track) -> discord.ui.LayoutView:
    return ui.card(
        title=f"{E.check} Application started",
        body=(
            f"Your **{track.title}** application is open.\n"
            "Answer each question in this DM. The staff team will see every answer."
        ),
        footer="Type `cancel` if you want to stop.",
        accent=theme.SUCCESS,
    )


def question_card(track: Track, application: Application) -> discord.ui.LayoutView:
    total = max(1, len(track.questions))
    index = min(max(0, application.question_index), total - 1)
    question = track.questions[index] if track.questions else "No question configured."
    bar = ui.progress(index + 1, total)
    return ui.card(
        title=f"{E.question} Question {index + 1} of {total}",
        body=f"{bar}\n\n**{question}**",
        footer="Reply in this DM · Type `cancel` to stop.",
        accent=track.accent,
    )


def submitted_card(track: Track, application: Application) -> discord.ui.LayoutView:
    return ui.card(
        title=f"{E.check} Application submitted",
        body=(
            f"Your **{track.title}** application was sent to staff for review.\n"
            f"Application **#{application.id}** · submitted "
            f"<t:{int(application.submitted_at or time.time())}:R>"
        ),
        footer="You will receive a DM when staff make a decision.",
        accent=theme.SUCCESS,
    )


def cancelled_card(track: Track) -> discord.ui.LayoutView:
    return ui.card(
        title=f"{E.cross} Application cancelled",
        body=(
            f"Your **{track.title}** application was stopped.\n"
            "You can apply again from the panel whenever you are ready."
        ),
        accent=theme.MUTED,
    )


def accepted_dm(track: Track, roles: list[Any]) -> discord.ui.LayoutView:
    names = ", ".join(f"**{getattr(role, 'name', str(role))}**" for role in roles)
    return ui.card(
        title=f"{E.check} Application accepted",
        body=(
            f"Congratulations! Your **{track.title}** application was accepted.\n"
            f"You have been given {names or 'the team roles'}."
        ),
        footer="Welcome to the team.",
        accent=theme.SUCCESS,
    )


def rejected_dm(track: Track) -> discord.ui.LayoutView:
    return ui.card(
        title=f"{E.info} Application not accepted",
        body=(
            f"Your **{track.title}** application was reviewed by the team.\n"
            "The team decided not to move forward with it this time.\n"
            "You are welcome to apply again later."
        ),
        footer="Thank you for taking the time to apply.",
        accent=theme.MUTED,
    )


def review_card(
    application: Application,
    guild: discord.Guild,
    member: discord.Member | None = None,
) -> discord.ui.LayoutView:
    track = track_for_key(application.kind) or STAFF
    member_text = (
        f"{member.mention} `{member.id}`"
        if member is not None
        else f"<@{application.user_id}> `{application.user_id}`"
    )
    status_icon = {
        SUBMITTED: "hourglass",
        ACCEPTED: "check",
        REJECTED: "cross",
        CANCELLED: "cross",
    }.get(application.status, "inbox")
    rows = [
        ui.row("user", "Applicant", member_text),
        ui.row("tag", "Track", track.title),
        ui.row(status_icon, "Status", _status_label(application)),
        ui.row(
            "clock",
            "Started",
            f"<t:{int(application.started_at or application.created_at)}:f>",
        ),
    ]
    if application.submitted_at:
        rows.append(
            ui.row(
                "inbox",
                "Submitted",
                f"<t:{int(application.submitted_at)}:f> · "
                f"<t:{int(application.submitted_at)}:R>",
            )
        )
    if application.reviewer_id:
        rows.append(ui.row("shield", "Reviewed by", f"<@{application.reviewer_id}>"))
    if application.note:
        rows.append(ui.row("note", "Outcome", application.note))

    if application.status == ACCEPTED:
        title = f"{E.check} {track.title} accepted · #{application.id}"
        accent = theme.SUCCESS
    elif application.status == REJECTED:
        title = f"{E.cross} {track.title} rejected · #{application.id}"
        accent = theme.ERROR
    else:
        title = f"{E.inbox} {track.title} · #{application.id}"
        accent = theme.WARNING

    footer = (
        f"Application #{application.id} · One decision closes this application"
        if application.status == SUBMITTED
        else f"Application #{application.id} · Closed"
    )
    body = f"{member_text} applied through **{track.title}**."

    # Components V2 allows 4000 characters across all text displays. Keep a
    # little headroom and shrink displayed answers before Discord rejects the
    # card. The store still holds every answer in full.
    base_length = len(title) + len(body) + len(footer) + 200
    base_length += sum(len(row) + 1 for row in rows)
    sections: list[tuple[str, str]] = [("Application", "\n".join(rows))]
    if application.answers:
        remaining = len(application.answers)
        budget = max(600, 3500 - base_length)
        blocks: list[str] = []
        shortened = False
        for index, answer in enumerate(application.answers, start=1):
            question = answer.get("question") or f"Question {index}"
            heading = f"**Q{index}. {_clip(question, 80)}**"
            reserve = len(heading) + 2
            allowance = budget // max(1, remaining) - reserve
            if allowance < 40:
                allowance = 40
                shortened = True
            value = _clip(
                answer.get("answer") or theme.EMPTY_FIELD,
                max(40, allowance),
            )
            if len(answer.get("answer") or "") > len(value):
                shortened = True
            blocks.append(f"{heading}\n{value}")
            budget -= reserve + len(value)
            remaining -= 1
        answers = "\n\n".join(blocks)
        if shortened or budget < 0:
            answers += "\n\n-# Some answers were shortened to fit this card."
        sections.append(("Answers", answers))
    else:
        sections.append(("Answers", "No answers were recorded."))

    # Keep every answer in one TextDisplay section. A review card with one
    # section per question can exceed Discord's ten-children-per-Container
    # limit even though the text is short.
    actions: tuple[discord.ui.ActionRow, ...] = ()
    if application.status == SUBMITTED:
        actions = (
            discord.ui.ActionRow(
                _button(
                    "Accept application",
                    "check",
                    f"{track.command}:accept:{application.id}",
                    style=discord.ButtonStyle.success,
                ),
                _button(
                    "Reject application",
                    "cross",
                    f"{track.command}:reject:{application.id}",
                    style=discord.ButtonStyle.danger,
                ),
            ),
        )

    thumbnail = None
    avatar = getattr(member, "display_avatar", None) if member is not None else None
    if avatar is not None:
        thumbnail = getattr(avatar, "url", None)

    return ui.card(
        title=title,
        body=body,
        sections=tuple(sections),
        footer=footer,
        accent=accent,
        thumbnail=thumbnail,
        actions=actions,
    )


def panel_posted_card(
    track: Track,
    panel_channel: discord.abc.GuildChannel,
    message: discord.Message,
    review_channel: discord.abc.GuildChannel,
) -> discord.ui.LayoutView:
    return ui.card(
        title=f"{E.check} {track.title} panel is live",
        body=(
            f"{panel_channel.mention} · [Open the panel]({message.jump_url})\n"
            f"Finished applications are sent to {review_channel.mention}."
        ),
        footer="The panel stays available after restarts.",
        accent=theme.SUCCESS,
    )


def _channel_default(channel: Any) -> list[Any]:
    if channel is None:
        return []
    if isinstance(channel, discord.abc.GuildChannel):
        return [channel]
    return [discord.Object(id=int(getattr(channel, "id", 0) or 0))]


def _role_default(role: Any) -> list[Any]:
    if role is None:
        return []
    if isinstance(role, discord.Role):
        return [role]
    return [discord.Object(id=int(getattr(role, "id", 0) or 0))]


def setup_card(
    track: Track,
    guild: discord.Guild,
    config: GuildTrackConfig,
    *,
    pending_count: int = 0,
) -> discord.ui.LayoutView:
    ready, problems, warnings = setup_status(guild, track, config)
    panel = guild.get_channel(config.panel_channel_id) if config.panel_channel_id else None
    review = guild.get_channel(config.review_channel_id) if config.review_channel_id else None
    roles = [guild.get_role(role_id) for role_id in config.accept_role_ids]
    role_text = ", ".join(
        getattr(role, "mention", f"`{role_id}`")
        for role, role_id in zip(roles, config.accept_role_ids)
    ) or "Not set"

    lines = [
        ui.row("info", "Status", _panel_state(guild, config)),
        ui.row("message", "Panel channel", panel.mention if panel else "Not set"),
        ui.row("inbox", "Review channel", review.mention if review else "Not set"),
        ui.row("tag", "Accept roles", role_text),
        ui.row("hourglass", "Pending reviews", str(max(0, pending_count))),
    ]
    for problem in problems:
        lines.append("")
        lines.append(ui.line("warn", problem))
    for warning in warnings:
        lines.append("")
        lines.append(ui.line("info", warning))

    panel_values = _channel_default(panel)
    review_values = _channel_default(review)
    role_values: list[Any] = []
    if len(config.accept_role_ids) == 2 and all(role is not None for role in roles):
        for role, role_id in zip(roles, config.accept_role_ids):
            role_values.extend(_role_default(role))

    return ui.card(
        title=f"{E.gear} {track.title} setup",
        body=(
            "Choose where the public panel is posted, where finished "
            "applications are reviewed, and which **two** roles are given "
            "when an application is accepted."
        ),
        sections=(("Configuration", "\n".join(lines)),),
        footer=(
            "Manage Server required · Panels and pending applications survive restarts."
        ),
        accent=track.accent,
        actions=(
            discord.ui.ActionRow(
                discord.ui.ChannelSelect(
                    custom_id=f"{track.command}:setup:panel",
                    placeholder="Choose the panel channel",
                    min_values=1,
                    max_values=1,
                    channel_types=[discord.ChannelType.text, discord.ChannelType.news],
                    default_values=panel_values,
                )
            ),
            discord.ui.ActionRow(
                discord.ui.ChannelSelect(
                    custom_id=f"{track.command}:setup:review",
                    placeholder="Choose the review channel",
                    min_values=1,
                    max_values=1,
                    channel_types=[discord.ChannelType.text, discord.ChannelType.news],
                    default_values=review_values,
                )
            ),
            discord.ui.ActionRow(
                discord.ui.RoleSelect(
                    custom_id=f"{track.command}:setup:roles",
                    placeholder="Choose exactly 2 acceptance roles",
                    min_values=2,
                    max_values=2,
                    default_values=role_values,
                )
            ),
            discord.ui.ActionRow(
                _button(
                    "Post panel",
                    "check",
                    f"{track.command}:setup:post",
                    style=discord.ButtonStyle.success,
                    disabled=not ready,
                ),
                _button("Refresh", "refresh", f"{track.command}:setup:refresh"),
                _button("Close", "cross", f"{track.command}:setup:close"),
            ),
        ),
    )


def status_card(
    track: Track,
    guild: discord.Guild,
    config: GuildTrackConfig,
    *,
    pending_count: int = 0,
) -> discord.ui.LayoutView:
    ready, problems, warnings = setup_status(guild, track, config)
    lines = [
        ui.row("info", "Status", _panel_state(guild, config)),
        ui.row("message", "Panel", f"<#{config.panel_channel_id}>" if config.panel_channel_id else "Not set"),
        ui.row("inbox", "Review", f"<#{config.review_channel_id}>" if config.review_channel_id else "Not set"),
        ui.row("tag", "Roles", " ".join(f"<@&{role_id}>" for role_id in config.accept_role_ids) or "Not set"),
        ui.row("hourglass", "Pending", str(max(0, pending_count))),
        ui.row("check", "Ready", "yes" if ready else "no"),
    ]
    for problem in problems:
        lines.append("")
        lines.append(ui.line("warn", problem))
    for warning in warnings:
        lines.append("")
        lines.append(ui.line("info", warning))
    return ui.card(
        title=f"{E.info} {track.title} status",
        body="\n".join(lines),
        footer=f"Run `?{track.command} setup` to change this.",
        accent=theme.SUCCESS if ready else theme.WARNING,
    )


async def post_panel(
    bot: Any,
    guild: discord.Guild,
    track: Track,
) -> tuple[discord.Message | None, str | None]:
    """Create or refresh the panel. Returns ``(message, problem)``."""
    book_ = book(bot)
    config = book_.config(guild.id, track.key)
    problem = config_problem(guild, track, config)
    if problem:
        return None, problem

    panel = guild.get_channel(config.panel_channel_id)
    review = guild.get_channel(config.review_channel_id)
    if panel is None or not hasattr(panel, "send"):
        return None, "The panel channel no longer exists. Choose another one."
    if review is None or not hasattr(review, "send"):
        return None, "The review channel no longer exists. Choose another one."

    if config.panel_message_id:
        old_channel = guild.get_channel(config.panel_message_channel_id)
        if old_channel is not None:
            old = old_channel.get_partial_message(config.panel_message_id)
            if old_channel.id == panel.id:
                try:
                    message = await old.edit(
                        view=panel_card(track, guild),
                        allowed_mentions=discord.AllowedMentions.none(),
                    )
                except discord.NotFound:
                    pass
                except discord.HTTPException:
                    log.exception("staff apps: could not edit the existing panel")
                    return None, f"I could not update the panel in {panel.mention}."
                else:
                    book_.set_panel_message(guild.id, track.key, panel.id, message.id)
                    return message, None
            else:
                try:
                    await old.delete()
                except discord.NotFound:
                    pass
                except discord.HTTPException:
                    log.exception("staff apps: could not remove the old panel")
                    return (
                        None,
                        f"I could not remove the old panel in {old_channel.mention}.",
                    )

    try:
        message = await panel.send(
            view=panel_card(track, guild),
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.Forbidden:
        return None, f"I need **Send Messages** in {panel.mention}."
    except discord.HTTPException:
        log.exception("staff apps: panel send failed")
        return None, f"I could not post the panel in {panel.mention}."

    book_.set_panel_message(guild.id, track.key, panel.id, message.id)
    return message, None


async def send_dm(
    user: discord.abc.User,
    widget: discord.ui.LayoutView,
    *,
    fallback: str,
) -> bool:
    try:
        await user.send(view=widget)
        return True
    except discord.Forbidden:
        return False
    except discord.HTTPException:
        log.warning("staff apps: DM widget failed for %s", user.id)
    try:
        await user.send(fallback)
        return True
    except discord.HTTPException:
        return False


async def deliver_application(
    bot: Any,
    application: Application,
) -> tuple[Application | None, str | None]:
    """Post a completed application to its review channel."""
    book_ = book(bot)
    current = book_.by_id(application.id)
    if current is None:
        return None, "This application no longer exists."
    if current.status != COMPLETE:
        return current, "This application is not waiting to be submitted."

    track = track_for_key(current.kind)
    if track is None:
        return None, "This application has an unknown track."

    guild = bot.get_guild(current.guild_id)
    if guild is None:
        return None, "The server is not available right now."
    config = book_.config(guild.id, track.key)
    channel = guild.get_channel(config.review_channel_id)
    if channel is None or not hasattr(channel, "send"):
        return None, "The review channel is not configured or no longer exists."
    problem = channel_problem(guild, channel)
    if problem:
        return None, problem

    member = guild.get_member(current.user_id)
    try:
        message = await channel.send(
            view=review_card(current, guild, member),
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.Forbidden:
        return None, f"I need **Send Messages** in {channel.mention}."
    except discord.HTTPException:
        log.exception(
            "staff apps: could not post application #%s", current.id
        )
        return None, "I could not send the application to the review channel."

    updated = book_.mark_submitted(current.id, channel.id, message.id)
    return updated, None


async def assign_accept_roles(
    guild: discord.Guild,
    member: discord.Member,
    track: Track,
    config: GuildTrackConfig,
    *,
    reviewer_id: int = 0,
) -> tuple[list[Any], str | None]:
    roles, problem = _accept_roles(guild, config)
    if problem:
        return [], problem
    if member.id == getattr(guild, "owner_id", 0):
        return [], "I cannot change the server owner's roles."
    me = getattr(guild, "me", None)
    if me is None:
        return [], "I cannot read my member record right now."
    permissions = getattr(me, "guild_permissions", None)
    if permissions is None or not getattr(permissions, "manage_roles", False):
        return [], "I need **Manage Roles** to accept this application."
    top = getattr(me, "top_role", None)
    member_top = getattr(member, "top_role", None)
    if (
        top is not None
        and member_top is not None
        and getattr(top, "position", 0) <= getattr(member_top, "position", 0)
    ):
        return (
            [],
            f"My role needs to sit above {member.mention}'s highest role.",
        )

    try:
        await member.add_roles(
            *roles,
            reason=f"{track.title} application accepted by {reviewer_id or me.id}",
        )
    except discord.Forbidden:
        return [], "Discord refused the role change. Check my role position and permissions."
    except discord.HTTPException:
        log.warning("staff apps: role assignment failed for %s", member.id, exc_info=True)
        return [], "Discord refused the role change. Try again."

    return roles, None


def format_roles(roles: list[Any]) -> str:
    return ", ".join(getattr(role, "name", str(role)) for role in roles) or "no roles"
