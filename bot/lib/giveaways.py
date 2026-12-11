"""Giveaway storage, entries, drawing, panels, and ending flows."""

from __future__ import annotations

import logging
import random
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

import discord

from bot.config import giveaways as settings
from bot.config import theme
from bot.lib import duration, emoji, ui
from bot.lib.store import Store

E = emoji.E
log = logging.getLogger("bot.giveaways")

NAMESPACE = "giveaways:items"
ACTIVE = "active"
ENDING = "ending"
ENDED = "ended"
STATUSES = {ACTIVE, ENDING, ENDED}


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


def _str(value: object) -> str:
    return value if isinstance(value, str) else ""


def _entry_word(amount: int) -> str:
    return "entry" if amount == 1 else "entries"


def parse_message_id(text: str) -> int | None:
    """Accept a snowflake or a Discord message link."""
    raw = (text or "").strip().rstrip("/")
    if "/" in raw:
        raw = raw.rsplit("/", 1)[-1]
    if not raw.isdigit():
        return None
    value = int(raw)
    return value if value > 0 else None


@dataclass(slots=True)
class Giveaway:
    giveaway_id: str
    message_id: int
    channel_id: int
    guild_id: int
    prize: str
    description: str
    host_id: int
    created_by: int
    created_at: float
    ends_at: float
    winners_count: int
    base_entries: int
    bonus_roles: dict[int, int]
    entries: dict[int, int]
    status: str = ACTIVE
    winners: list[int] = field(default_factory=list)
    ended_at: float = 0.0
    rerolls: int = 0
    last_reroll_by: int = 0
    rigged_by: int = 0
    rigged_user: int = 0
    panel_done: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Giveaway | None":
        message_id = _int(data.get("message_id"))
        if message_id <= 0:
            return None

        status = _str(data.get("status")) or ACTIVE
        if status not in STATUSES:
            status = ACTIVE

        bonus_roles: dict[int, int] = {}
        raw_bonus = data.get("bonus_roles")
        if isinstance(raw_bonus, dict):
            for raw_id, raw_amount in raw_bonus.items():
                role_id = _int(raw_id)
                amount = _int(raw_amount)
                if role_id > 0 and amount > 0:
                    bonus_roles[role_id] = amount

        entries: dict[int, int] = {}
        raw_entries = data.get("entries")
        if isinstance(raw_entries, dict):
            for raw_id, raw_amount in raw_entries.items():
                user_id = _int(raw_id)
                amount = _int(raw_amount)
                if user_id > 0 and amount > 0:
                    entries[user_id] = amount

        raw_winners = data.get("winners")
        winners = [
            user_id
            for user_id in (
                _int(value)
                for value in (raw_winners if isinstance(raw_winners, list) else [])
            )
            if user_id > 0
        ]

        giveaway_id = _str(data.get("giveaway_id")) or str(message_id)
        return cls(
            giveaway_id=giveaway_id,
            message_id=message_id,
            channel_id=_int(data.get("channel_id")),
            guild_id=_int(data.get("guild_id")),
            prize=_str(data.get("prize")),
            description=_str(data.get("description")),
            host_id=_int(data.get("host_id")),
            created_by=_int(data.get("created_by")),
            created_at=_float(data.get("created_at")),
            ends_at=_float(data.get("ends_at")),
            winners_count=max(1, _int(data.get("winners_count"), 1)),
            base_entries=max(0, _int(data.get("base_entries"))),
            bonus_roles=bonus_roles,
            entries=entries,
            status=status,
            winners=winners,
            ended_at=_float(data.get("ended_at")),
            rerolls=max(0, _int(data.get("rerolls"))),
            last_reroll_by=_int(data.get("last_reroll_by")),
            rigged_by=_int(data.get("rigged_by")),
            rigged_user=_int(data.get("rigged_user")),
            panel_done=bool(data.get("panel_done")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "giveaway_id": self.giveaway_id,
            "message_id": self.message_id,
            "channel_id": self.channel_id,
            "guild_id": self.guild_id,
            "prize": self.prize,
            "description": self.description,
            "host_id": self.host_id,
            "created_by": self.created_by,
            "created_at": self.created_at,
            "ends_at": self.ends_at,
            "winners_count": self.winners_count,
            "base_entries": self.base_entries,
            "bonus_roles": {str(key): value for key, value in self.bonus_roles.items()},
            "entries": {str(key): value for key, value in self.entries.items()},
            "status": self.status,
            "winners": list(self.winners),
            "ended_at": self.ended_at,
            "rerolls": self.rerolls,
            "last_reroll_by": self.last_reroll_by,
            "rigged_by": self.rigged_by,
            "rigged_user": self.rigged_user,
            "panel_done": self.panel_done,
        }

    def total_entries(self) -> int:
        return sum(max(0, value) for value in self.entries.values())


class GiveawayBook:
    """JSON-backed giveaways keyed by panel message ID."""

    def __init__(self, store: Store) -> None:
        self.store = store

    def _raw(self) -> dict[str, Any]:
        data = self.store.read(NAMESPACE, {"items": {}})
        items = data.get("items")
        return {"items": items if isinstance(items, dict) else {}}

    def _write(self, data: dict[str, Any]) -> None:
        self.store.write(NAMESPACE, data)

    def all(self) -> list[Giveaway]:
        result: list[Giveaway] = []
        for raw in self._raw()["items"].values():
            if not isinstance(raw, dict):
                continue
            item = Giveaway.from_dict(raw)
            if item is not None:
                result.append(item)
        return result

    def by_message(self, guild_id: int, message_id: int) -> Giveaway | None:
        raw = self._raw()["items"].get(str(message_id))
        if not isinstance(raw, dict):
            return None
        item = Giveaway.from_dict(raw)
        if item is None or item.guild_id != guild_id:
            return None
        return item

    def by_giveaway_id(self, giveaway_id: str) -> Giveaway | None:
        for raw in self._raw()["items"].values():
            if not isinstance(raw, dict):
                continue
            item = Giveaway.from_dict(raw)
            if item is not None and item.giveaway_id == giveaway_id:
                return item
        return None

    def create(self, item: Giveaway) -> None:
        data = self._raw()
        data["items"][str(item.message_id)] = item.to_dict()
        self._write(data)

    def add_entry(
        self,
        giveaway_id: str,
        user_id: int,
        count: int,
    ) -> tuple[Giveaway | None, bool, bool]:
        """Set one member's entries. Returns (item, accepted, changed)."""
        if count <= 0:
            return self.by_giveaway_id(giveaway_id), False, False

        data = self._raw()
        found_key: str | None = None
        found: Giveaway | None = None
        for key, raw in data["items"].items():
            if not isinstance(raw, dict):
                continue
            item = Giveaway.from_dict(raw)
            if item is not None and item.giveaway_id == giveaway_id:
                found_key = key
                found = item
                break

        if found is None or found_key is None:
            return None, False, False
        if found.status != ACTIVE:
            return found, False, False

        previous = found.entries.get(user_id, 0)
        found.entries[user_id] = count
        data["items"][found_key] = found.to_dict()
        self._write(data)
        return found, True, previous != count

    def claim_end(self, guild_id: int, message_id: int) -> Giveaway | None:
        data = self._raw()
        key = str(message_id)
        raw = data["items"].get(key)
        if not isinstance(raw, dict):
            return None
        item = Giveaway.from_dict(raw)
        if item is None or item.guild_id != guild_id or item.status != ACTIVE:
            return None
        item.status = ENDING
        data["items"][key] = item.to_dict()
        self._write(data)
        return item

    def set_rigged(
        self,
        giveaway_id: str,
        user_id: int,
        admin_id: int,
    ) -> Giveaway | None:
        """Remember a winner without ending the giveaway or revealing it."""
        data = self._raw()
        for key, raw in data["items"].items():
            if not isinstance(raw, dict):
                continue
            item = Giveaway.from_dict(raw)
            if item is None or item.giveaway_id != giveaway_id:
                continue
            if item.status != ACTIVE:
                return None
            item.rigged_user = user_id
            item.rigged_by = admin_id
            data["items"][key] = item.to_dict()
            self._write(data)
            return item
        return None

    def finish(
        self,
        giveaway_id: str,
        winners: list[int],
        ended_at: float,
        *,
        rigged_by: int = 0,
    ) -> Giveaway | None:
        data = self._raw()
        for key, raw in data["items"].items():
            if not isinstance(raw, dict):
                continue
            item = Giveaway.from_dict(raw)
            if item is None or item.giveaway_id != giveaway_id:
                continue
            if item.status == ENDED:
                return item
            item.status = ENDED
            item.winners = list(dict.fromkeys(winners))
            item.ended_at = ended_at
            item.rigged_by = rigged_by
            item.panel_done = False
            data["items"][key] = item.to_dict()
            self._write(data)
            return item
        return None

    def release(self, giveaway_id: str) -> None:
        data = self._raw()
        for key, raw in data["items"].items():
            if not isinstance(raw, dict):
                continue
            item = Giveaway.from_dict(raw)
            if item is None or item.giveaway_id != giveaway_id:
                continue
            if item.status == ENDING:
                item.status = ACTIVE
                data["items"][key] = item.to_dict()
                self._write(data)
            return

    def set_winners(
        self,
        giveaway_id: str,
        winners: list[int],
        admin_id: int,
    ) -> Giveaway | None:
        data = self._raw()
        for key, raw in data["items"].items():
            if not isinstance(raw, dict):
                continue
            item = Giveaway.from_dict(raw)
            if item is None or item.giveaway_id != giveaway_id:
                continue
            if item.status != ENDED:
                return None
            item.winners = list(dict.fromkeys(winners))
            item.rerolls += 1
            item.last_reroll_by = admin_id
            item.panel_done = False
            data["items"][key] = item.to_dict()
            self._write(data)
            return item
        return None

    def mark_panel_done(self, giveaway_id: str) -> None:
        data = self._raw()
        for key, raw in data["items"].items():
            if not isinstance(raw, dict):
                continue
            item = Giveaway.from_dict(raw)
            if item is None or item.giveaway_id != giveaway_id:
                continue
            if not item.panel_done:
                item.panel_done = True
                data["items"][key] = item.to_dict()
                self._write(data)
            return

    def recover_ending(self) -> int:
        data = self._raw()
        changed = 0
        for key, raw in data["items"].items():
            if not isinstance(raw, dict):
                continue
            item = Giveaway.from_dict(raw)
            if item is None or item.status != ENDING:
                continue
            item.status = ACTIVE
            data["items"][key] = item.to_dict()
            changed += 1
        if changed:
            self._write(data)
        return changed

    def due(self, now: float | None = None) -> list[Giveaway]:
        moment = time.time() if now is None else now
        return [
            item
            for item in self.all()
            if item.status == ACTIVE and 0 < item.ends_at <= moment
        ]

    def missing_panels(self) -> list[Giveaway]:
        return [
            item
            for item in self.all()
            if item.status == ENDED and not item.panel_done
        ]


def book(bot: Any) -> GiveawayBook:
    existing = getattr(bot, "_giveaway_book", None)
    if existing is None:
        existing = GiveawayBook(bot.store)
        bot._giveaway_book = existing
    return existing


# --- builder state ---------------------------------------------------------

BUILDERS = "giveaways:builders"
MIN_BUILDER_TTL_SECONDS = 5 * 60


@dataclass(slots=True)
class Builder:
    token: str
    owner_id: int
    guild_id: int
    channel_id: int
    host_id: int
    prize: str = ""
    description: str = ""
    duration_seconds: int = settings.DEFAULT_DURATION_SECONDS
    winners: int = settings.DEFAULT_WINNERS
    created_at: float = field(default_factory=time.time)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Builder | None":
        token = _str(data.get("token"))
        owner_id = _int(data.get("owner_id"))
        guild_id = _int(data.get("guild_id"))
        channel_id = _int(data.get("channel_id"))
        host_id = _int(data.get("host_id"))
        if not token or owner_id <= 0 or guild_id <= 0:
            return None
        if host_id <= 0:
            return None

        return cls(
            token=token,
            owner_id=owner_id,
            guild_id=guild_id,
            channel_id=channel_id,
            host_id=host_id,
            prize=_str(data.get("prize")),
            description=_str(data.get("description")),
            duration_seconds=max(
                60, _int(data.get("duration_seconds"), settings.DEFAULT_DURATION_SECONDS)
            ),
            winners=max(1, _int(data.get("winners"), settings.DEFAULT_WINNERS)),
            created_at=_float(data.get("created_at")),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "token": self.token,
            "owner_id": self.owner_id,
            "guild_id": self.guild_id,
            "channel_id": self.channel_id,
            "host_id": self.host_id,
            "prize": self.prize,
            "description": self.description,
            "duration_seconds": self.duration_seconds,
            "winners": self.winners,
            "created_at": self.created_at,
        }


def builder_ttl_seconds() -> int:
    """Never less than five minutes, even if the config is smaller."""
    try:
        configured = int(settings.BUILDER_TTL_SECONDS)
    except (TypeError, ValueError):
        configured = 0
    return max(MIN_BUILDER_TTL_SECONDS, configured)


def _builder_data(store: Store) -> dict[str, Any]:
    data = store.read(BUILDERS, {"items": {}})
    items = data.get("items")
    return {"items": items if isinstance(items, dict) else {}}


def _builder_write(store: Store, data: dict[str, Any]) -> None:
    store.write(BUILDERS, data)


def prune_builders(bot: Any) -> None:
    store = bot.store
    data = _builder_data(store)
    cutoff = time.time() - builder_ttl_seconds()
    stale = [
        token
        for token, raw in data["items"].items()
        if not isinstance(raw, dict)
        or _float(raw.get("created_at")) < cutoff
    ]
    if stale:
        for token in stale:
            data["items"].pop(token, None)
        _builder_write(store, data)


def new_builder(
    bot: Any,
    owner_id: int,
    guild_id: int,
    channel_id: int,
    host_id: int,
) -> Builder:
    store = bot.store
    prune_builders(bot)
    data = _builder_data(store)
    token = secrets.token_hex(8)
    while token in data["items"]:
        token = secrets.token_hex(8)
    builder = Builder(
        token=token,
        owner_id=owner_id,
        guild_id=guild_id,
        channel_id=channel_id,
        host_id=host_id,
    )
    data["items"][token] = builder.to_dict()
    _builder_write(store, data)
    return builder


def get_builder(bot: Any, token: str) -> Builder | None:
    store = bot.store
    data = _builder_data(store)
    raw = data["items"].get(token)
    if not isinstance(raw, dict):
        return None

    builder = Builder.from_dict(raw)
    if builder is None or time.time() - builder.created_at > builder_ttl_seconds():
        data["items"].pop(token, None)
        _builder_write(store, data)
        return None
    return builder


def save_builder(bot: Any, builder: Builder) -> None:
    store = bot.store
    data = _builder_data(store)
    if builder.token in data["items"]:
        data["items"][builder.token] = builder.to_dict()
        _builder_write(store, data)


def drop_builder(bot: Any, token: str) -> None:
    store = bot.store
    data = _builder_data(store)
    if data["items"].pop(token, None) is not None:
        _builder_write(store, data)


# --- entries ---------------------------------------------------------------


def entry_breakdown(
    member: discord.Member,
    base: int,
    bonuses: dict[int, int],
    *,
    stack: bool | None = None,
) -> tuple[int, list[str]]:
    """Return the member's entry count and the lines shown on the panel."""
    total = max(0, base)
    lines: list[str] = []
    if base > 0:
        lines.append(f"Everyone : {base} {_entry_word(base)}")

    held = {getattr(role, "id", 0) for role in getattr(member, "roles", ())}
    matched: list[tuple[discord.Role, int]] = []
    for role_id, amount in bonuses.items():
        if role_id not in held or amount <= 0:
            continue
        role = next(
            (candidate for candidate in getattr(member, "roles", ()) if candidate.id == role_id),
            None,
        )
        if role is not None:
            matched.append((role, amount))

    stacking = settings.STACK_ROLE_ENTRIES if stack is None else stack
    if stacking:
        for role, amount in matched:
            total += amount
            lines.append(f"{role.mention} : {amount} {_entry_word(amount)}")
    elif matched:
        role, amount = max(matched, key=lambda pair: pair[1])
        total += amount
        lines.append(f"{role.mention} : {amount} {_entry_word(amount)}")

    return total, lines


def eligible_weights(
    item: Giveaway,
    guild: discord.Guild,
    *,
    exclude: set[int] | None = None,
) -> dict[int, int]:
    skipped = exclude or set()
    weights: dict[int, int] = {}
    for user_id, amount in item.entries.items():
        if user_id in skipped or amount <= 0:
            continue
        member = guild.get_member(user_id)
        if member is None or getattr(member, "bot", False):
            continue
        weights[user_id] = amount
    return weights


def draw_winners(
    item: Giveaway,
    guild: discord.Guild,
    *,
    count: int | None = None,
    exclude: set[int] | None = None,
    rng: random.Random | random.SystemRandom | None = None,
) -> list[int]:
    weights = eligible_weights(item, guild, exclude=exclude)
    wanted = item.winners_count if count is None else count
    return _weighted_sample(weights, max(0, wanted), rng)


def _weighted_sample(
    weights: dict[int, int],
    count: int,
    rng: random.Random | random.SystemRandom | None = None,
) -> list[int]:
    generator = rng or random.SystemRandom()
    pool = dict(weights)
    winners: list[int] = []
    while pool and len(winners) < count:
        total = sum(pool.values())
        if total <= 0:
            break
        roll = generator.uniform(0, total)
        upto = 0.0
        picked: int | None = None
        for user_id, amount in pool.items():
            upto += amount
            if roll <= upto:
                picked = user_id
                break
        if picked is None:
            picked = next(reversed(pool))
        winners.append(picked)
        pool.pop(picked, None)
    return winners


def reroll_winners(
    item: Giveaway,
    guild: discord.Guild,
    *,
    rng: random.Random | random.SystemRandom | None = None,
) -> list[int]:
    """Pick new winners, avoiding the current ones when enough people remain."""
    current = set(item.winners)
    count = max(1, item.winners_count)
    fresh = draw_winners(item, guild, count=count, exclude=current, rng=rng)
    if len(fresh) >= count:
        return fresh

    # Not enough other entrants: fill the remaining slots from everyone.
    everyone = draw_winners(item, guild, count=count, rng=rng)
    for user_id in everyone:
        if user_id not in fresh:
            fresh.append(user_id)
        if len(fresh) >= count:
            break
    return fresh


def rig_winners(
    item: Giveaway,
    guild: discord.Guild,
    user_id: int,
    *,
    rng: random.Random | random.SystemRandom | None = None,
) -> list[int]:
    """Place the chosen member first, then fill the remaining winner slots."""
    winners = [user_id]
    remaining = max(0, max(1, item.winners_count) - 1)
    if remaining:
        winners.extend(
            draw_winners(
                item,
                guild,
                count=remaining,
                exclude={user_id},
                rng=rng,
            )
        )
    return list(dict.fromkeys(winners))


# --- views -----------------------------------------------------------------


def _v2_card(
    title: str,
    body: str,
    *,
    footer: str | None = None,
    accent: int = theme.ACCENT,
    actions: tuple[discord.ui.ActionRow, ...] = (),
    thumbnail: str | None = None,
) -> discord.ui.LayoutView:
    container = discord.ui.Container(accent_colour=accent)
    head = discord.ui.TextDisplay(emoji.render(f"### {title}\n{body}"))
    if thumbnail:
        container.add_item(
            discord.ui.Section(head, accessory=discord.ui.Thumbnail(thumbnail))
        )
    else:
        container.add_item(head)

    for row in actions:
        container.add_item(row)

    if footer:
        container.add_item(discord.ui.Separator(spacing=discord.SeparatorSpacing.small))
        container.add_item(discord.ui.TextDisplay(ui.subtext(emoji.render(footer))))

    view = discord.ui.LayoutView(timeout=None)
    view.add_item(container)
    return view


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


def _bonus_lines(
    guild: discord.Guild,
    base: int,
    bonuses: dict[int, int],
) -> list[str]:
    lines: list[str] = []
    if base > 0:
        lines.append(ui.bullet(f"Everyone : {base} {_entry_word(base)}"))
    for role_id, amount in bonuses.items():
        role = guild.get_role(role_id)
        if role is None or role.is_default():
            continue
        lines.append(ui.bullet(f"{role.mention} : {amount} {_entry_word(amount)}"))
    if not lines:
        lines.append(ui.bullet("No entry bonuses configured."))
    return lines


def panel_bonus_lines(item: Giveaway, guild: discord.Guild) -> list[str]:
    return _bonus_lines(guild, item.base_entries, item.bonus_roles)


def builder_view(builder: Builder, guild: discord.Guild) -> discord.ui.LayoutView:
    channel = f"<#{builder.channel_id}>" if builder.channel_id else "Not set"
    host = guild.get_member(builder.host_id)
    lines = [
        ui.row("gift", "Prize", builder.prize or "Not set"),
        ui.row("message", "Channel", channel),
        ui.row("user", "Host", f"<@{builder.host_id}>"),
        ui.row("clock", "Duration", duration.humanize(builder.duration_seconds)),
        ui.row("members", "Winners", str(builder.winners)),
    ]
    if builder.description:
        lines.append(ui.row("note", "Description", builder.description))

    lines.append("")
    lines.append("**Bonus entries**")
    lines.extend(
        _bonus_lines(guild, settings.base_entries(), settings.configured_bonuses())
    )

    token = builder.token
    rows = (
        discord.ui.ActionRow(
            _button("Prize", "gift", f"giveaway:build:{token}:prize"),
            _button("Description", "note", f"giveaway:build:{token}:description"),
            _button("Duration", "clock", f"giveaway:build:{token}:duration"),
            _button("Winners", "members", f"giveaway:build:{token}:winners"),
        ),
        discord.ui.ActionRow(
            discord.ui.UserSelect(
                custom_id=f"giveaway:build:{token}:host",
                placeholder="Change host",
                min_values=1,
                max_values=1,
            )
        ),
        discord.ui.ActionRow(
            discord.ui.ChannelSelect(
                custom_id=f"giveaway:build:{token}:channel",
                placeholder="Change channel",
                min_values=1,
                max_values=1,
                channel_types=[
                    discord.ChannelType.text,
                    discord.ChannelType.news,
                ],
            )
        ),
        discord.ui.ActionRow(
            _button(
                "Send panel",
                "check",
                f"giveaway:build:{token}:send",
                style=discord.ButtonStyle.success,
            ),
            _button(
                "Cancel",
                "cross",
                f"giveaway:build:{token}:cancel",
                style=discord.ButtonStyle.danger,
            ),
        ),
    )

    expires_at = int(builder.created_at + builder_ttl_seconds())
    return _v2_card(
        f"{E.gift} Giveaway builder",
        "\n".join(lines),
        footer=(
            "Only you can use this builder. Nothing is posted until you press "
            f"Send panel.\nExpires <t:{expires_at}:R>; survives bot restarts."
        ),
        accent=theme.ACCENT,
        actions=rows,
        thumbnail=host.display_avatar.url if host is not None else None,
    )


def builder_modal(builder: Builder, field_name: str) -> discord.ui.Modal:
    labels = {
        "prize": "Prize",
        "description": "Description",
        "duration": "Duration",
        "winners": "Winners",
    }
    defaults = {
        "prize": builder.prize,
        "description": builder.description,
        "duration": duration.humanize(builder.duration_seconds),
        "winners": str(builder.winners),
    }
    max_lengths = {
        "prize": settings.MAX_PRIZE_LENGTH,
        "description": settings.MAX_DESCRIPTION_LENGTH,
        "duration": 20,
        "winners": 2,
    }
    placeholders = {
        "duration": "e.g. 1h, 12h, 7d",
        "winners": f"1-{settings.MAX_WINNERS}",
    }

    modal = discord.ui.Modal(
        title=f"Giveaway {labels[field_name].lower()}",
        custom_id=f"giveaway:modal:{builder.token}:{field_name}",
        timeout=300,
    )
    modal.add_item(
        discord.ui.TextInput(
            label=labels[field_name],
            custom_id="value",
            default=defaults[field_name],
            placeholder=placeholders.get(field_name),
            required=field_name != "description",
            max_length=max_lengths[field_name],
            style=(
                discord.TextStyle.paragraph
                if field_name == "description"
                else discord.TextStyle.short
            ),
        )
    )
    return modal


def _winner_text(item: Giveaway) -> str:
    if not item.winners:
        return "No valid entries."
    return ", ".join(f"<@{user_id}>" for user_id in item.winners)


def panel_view(item: Giveaway, guild: discord.Guild) -> discord.ui.LayoutView:
    ended = item.status == ENDED
    host = guild.get_member(item.host_id)
    lines = [ui.row("gift", "Prize", item.prize or "Untitled prize")]
    if item.description:
        lines.append("")
        lines.append(item.description)

    lines.append("")
    lines.append(ui.row("user", "Host", f"<@{item.host_id}>"))
    if ended:
        lines.append(ui.row("clock", "Ended", f"<t:{int(item.ended_at)}:R>"))
        lines.append(ui.row("trophy", "Winners", _winner_text(item)))
        lines.append(
            ui.row(
                "sparkle",
                "Entries",
                f"{item.total_entries():,} from {len(item.entries):,} "
                f"{'member' if len(item.entries) == 1 else 'members'}",
            )
        )
    else:
        lines.append(ui.row("clock", "Ends", f"<t:{int(item.ends_at)}:R>"))
        lines.append(ui.row("members", "Winners", str(item.winners_count)))
        lines.append(ui.row("sparkle", "Entries", "Click the button below to join"))

    lines.append("")
    lines.append("**Bonus entries**")
    lines.extend(panel_bonus_lines(item, guild))

    if item.rerolls:
        lines.append("")
        who = f"<@{item.last_reroll_by}>" if item.last_reroll_by else "a staff member"
        lines.append(ui.line("refresh", f"Rerolled by {who} · {item.rerolls} total"))

    if ended:
        button = _button(
            "Giveaway ended",
            "trophy",
            f"giveaway:ended:{item.giveaway_id}",
            disabled=True,
        )
        footer = f"Ended <t:{int(item.ended_at)}:R>."
        accent = theme.SUCCESS if item.winners else theme.MUTED
        title = f"{E.trophy} Giveaway ended"
    else:
        button = _button(
            "Enter giveaway",
            "gift",
            f"giveaway:enter:{item.giveaway_id}",
            style=discord.ButtonStyle.primary,
        )
        footer = (
            "Entries stack. Click the button to join."
            if settings.STACK_ROLE_ENTRIES
            else "The highest role bonus applies. Click the button to join."
        )
        accent = theme.ACCENT
        title = f"{E.gift} Giveaway"

    return _v2_card(
        title,
        "\n".join(lines),
        footer=footer,
        accent=accent,
        actions=(discord.ui.ActionRow(button),),
        thumbnail=host.display_avatar.url if host is not None else None,
    )


def entry_card(
    item: Giveaway,
    total: int,
    lines: list[str],
    *,
    updated: bool,
    already: bool,
) -> discord.ui.LayoutView:
    if already and updated:
        title = f"{E.sparkle} Entries updated"
        body = (
            f"Your entries are now **{total} {_entry_word(total)}** in the "
            f"giveaway for **{item.prize}**."
        )
    elif already:
        title = f"{E.check} Already entered"
        body = (
            f"You already have **{total} {_entry_word(total)}** in the giveaway "
            f"for **{item.prize}**."
        )
    else:
        title = f"{E.gift} You're in"
        body = (
            f"You have **{total} {_entry_word(total)}** in the giveaway for "
            f"**{item.prize}**."
        )

    if lines:
        body = body + "\n\n" + "\n".join(ui.bullet(line) for line in lines)

    return _v2_card(
        title,
        body,
        footer="Click again later to refresh your role bonuses.",
        accent=theme.SUCCESS if not already else theme.ACCENT,
    )


# --- posting and ending ----------------------------------------------------


def channel_problem(guild: discord.Guild, channel: Any) -> str:
    if channel is None:
        return "Pick a channel for the giveaway."
    if getattr(channel, "guild", None) is None or channel.guild.id != guild.id:
        return "That channel is not in this server."
    if not hasattr(channel, "send") or not hasattr(channel, "permissions_for"):
        return "Pick a text channel or thread."

    me = getattr(guild, "me", None)
    if me is None:
        return "I cannot check my channel permissions."
    permissions = channel.permissions_for(me)
    if not permissions.view_channel:
        return f"I cannot view {channel.mention}."
    if isinstance(channel, discord.Thread):
        if not permissions.send_messages_in_threads:
            return f"I cannot send messages in {channel.mention}."
    elif not permissions.send_messages:
        return f"I cannot send messages in {channel.mention}."
    return ""


async def post_giveaway(
    bot: Any,
    guild: discord.Guild,
    channel: Any,
    builder: Builder,
) -> tuple[Giveaway, discord.Message]:
    bonus_roles: dict[int, int] = {}
    for role_id, amount in settings.configured_bonuses().items():
        role = guild.get_role(role_id)
        if role is not None and not role.is_default():
            bonus_roles[role_id] = amount

    now = time.time()
    item = Giveaway(
        giveaway_id=secrets.token_hex(8),
        message_id=0,
        channel_id=channel.id,
        guild_id=guild.id,
        prize=builder.prize,
        description=builder.description,
        host_id=builder.host_id,
        created_by=builder.owner_id,
        created_at=now,
        ends_at=now + builder.duration_seconds,
        winners_count=builder.winners,
        base_entries=settings.base_entries(),
        bonus_roles=bonus_roles,
        entries={},
    )

    message = await channel.send(
        view=panel_view(item, guild),
        allowed_mentions=discord.AllowedMentions.none(),
    )
    item.message_id = message.id
    try:
        book(bot).create(item)
    except Exception:
        try:
            await message.delete()
        except discord.HTTPException:
            pass
        raise
    return item, message


async def update_panel(bot: Any, item: Giveaway) -> bool:
    guild = bot.get_guild(item.guild_id)
    channel = bot.get_channel(item.channel_id)
    if guild is None or channel is None:
        book(bot).mark_panel_done(item.giveaway_id)
        return False

    try:
        await channel.get_partial_message(item.message_id).edit(
            view=panel_view(item, guild)
        )
    except discord.NotFound:
        book(bot).mark_panel_done(item.giveaway_id)
        return False
    except discord.HTTPException:
        log.warning("giveaway: could not update panel %s", item.message_id)
        return False

    book(bot).mark_panel_done(item.giveaway_id)
    return True


async def announce(bot: Any, item: Giveaway, content: str) -> bool:
    channel = bot.get_channel(item.channel_id)
    if channel is None:
        return False
    try:
        await channel.send(
            content=content,
            allowed_mentions=discord.AllowedMentions(
                users=True,
                roles=False,
                everyone=False,
            ),
        )
    except discord.HTTPException:
        log.warning("giveaway: could not announce in channel %s", item.channel_id)
        return False
    return True


def ended_text(item: Giveaway) -> str:
    if item.winners:
        winners = ", ".join(f"<@{user_id}>" for user_id in item.winners)
        return f"{E.trophy} **Giveaway ended** — {item.prize}\nWinners: {winners}"
    return (
        f"{E.trophy} **Giveaway ended** — {item.prize}\n"
        "No valid entries, so there is no winner."
    )


def rerolled_text(item: Giveaway) -> str:
    winners = ", ".join(f"<@{user_id}>" for user_id in item.winners)
    return f"{E.refresh} **Giveaway rerolled** — {item.prize}\nNew winners: {winners}"


async def publish_ended(bot: Any, item: Giveaway) -> None:
    await update_panel(bot, item)
    await announce(bot, item, ended_text(item))


async def repair_panel(bot: Any, item: Giveaway) -> bool:
    return await update_panel(bot, item)


async def end_due(bot: Any, item: Giveaway) -> bool:
    book_ = book(bot)
    claimed = book_.claim_end(item.guild_id, item.message_id)
    if claimed is None:
        return False

    guild = bot.get_guild(claimed.guild_id)
    if guild is None:
        finished = book_.finish(claimed.giveaway_id, [], time.time()) or claimed
        book_.mark_panel_done(finished.giveaway_id)
        log.warning("giveaway: guild %s is gone", claimed.guild_id)
        return True

    if claimed.rigged_user > 0:
        winners = rig_winners(claimed, guild, claimed.rigged_user)
    else:
        winners = draw_winners(claimed, guild)
    finished = book_.finish(
        claimed.giveaway_id,
        winners,
        time.time(),
        rigged_by=claimed.rigged_by if claimed.rigged_user > 0 else 0,
    )
    if finished is None:
        book_.release(claimed.giveaway_id)
        return False

    if claimed.rigged_user > 0:
        log.info(
            "giveaway: ended %s with scheduled winner %s",
            finished.message_id,
            claimed.rigged_user,
        )

    await publish_ended(bot, finished)
    log.info(
        "giveaway: ended %s with %d winner(s)",
        finished.message_id,
        len(finished.winners),
    )
    return True


async def reroll_giveaway(
    bot: Any,
    guild: discord.Guild,
    item: Giveaway,
    admin_id: int,
    *,
    rng: random.Random | random.SystemRandom | None = None,
) -> tuple[Giveaway | None, str]:
    if item.status != ENDED:
        return None, "This giveaway is still active. Wait for it to end before rerolling."

    winners = reroll_winners(item, guild, rng=rng)
    if not winners:
        return None, "There are no valid entries to reroll."

    updated = book(bot).set_winners(item.giveaway_id, winners, admin_id)
    if updated is None:
        return None, "That giveaway is no longer ended."

    await update_panel(bot, updated)
    await announce(bot, updated, rerolled_text(updated))
    log.info(
        "giveaway: rerolled %s by %s to %s",
        updated.message_id,
        admin_id,
        updated.winners,
    )
    return updated, ""


async def rig_giveaway(
    bot: Any,
    item: Giveaway,
    user_id: int,
    admin_id: int,
) -> tuple[Giveaway | None, str]:
    """Schedule a hidden winner. Entries and the timer stay untouched."""
    if item.status != ACTIVE:
        return None, "This giveaway already ended. Use `?groll` to reroll it."

    updated = book(bot).set_rigged(item.giveaway_id, user_id, admin_id)
    if updated is None:
        return None, "This giveaway just ended or is no longer active."

    log.info(
        "giveaway: %s scheduled winner %s by %s",
        updated.message_id,
        user_id,
        admin_id,
    )
    return updated, ""
