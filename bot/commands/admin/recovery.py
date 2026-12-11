from __future__ import annotations

import discord
from discord.ext import commands

from bot.config import antinuke as settings
from bot.config import theme
from bot.core.command import Choice, Command, Param
from bot.lib import emoji, ui
from bot.lib.antinuke import access
from bot.lib.antinuke import book as book_lib
from bot.lib.antinuke import incidents, logs, recovery

E = emoji.E

ACTIONS = (
    Choice(name="Status", value="status"),
    Choice(name="Enable", value="enable"),
    Choice(name="Disable", value="disable"),
    Choice(name="Auto-restore on", value="auto_on"),
    Choice(name="Auto-restore off", value="auto_off"),
    Choice(name="Capture snapshot", value="snapshot"),
    Choice(name="Recently deleted", value="recently_deleted"),
    Choice(name="Preview a record", value="preview"),
    Choice(name="Restore a record", value="restore"),
    Choice(name="Backup list", value="backup_list"),
    Choice(name="Backup restore", value="backup_restore"),
)

COMMAND = Command(
    name="recovery",
    category="admin",
    icon="refresh",
    description="Inspect, capture, and restore deleted server structure.",
    usage="recovery <status|enable|disable|auto_on|auto_off|snapshot|recently_deleted|preview|restore|backup_list|backup_restore> [record]",
    examples=[
        "?recovery status",
        "?recovery enable",
        "?recovery auto_on",
        "?recovery snapshot",
        "?recovery recently_deleted",
        "?recovery preview 1a2b3c4d",
        "?recovery restore 1a2b3c4d",
        "?recovery backup_list",
        "?recovery backup_restore",
        "/recovery action:status",
    ],
    params=(
        Param(
            name="action",
            description="What to inspect or run.",
            type="string",
            required=True,
            choices=ACTIONS,
        ),
        Param(
            name="arguments",
            description="A deletion record prefix for preview or restore.",
            type="string",
            required=False,
        ),
    ),
    cooldown=3,
    guild_only=True,
)


def _when(value: object) -> str:
    stamp = int(float(value or 0))
    return f"<t:{stamp}:f>" if stamp else "unknown"


def _find_record(records: list[dict], token: str) -> tuple[dict | None, str]:
    key = (token or "").strip().lower()
    if not key:
        return None, "Give the record ID from `?recovery recently_deleted`."
    exact = [record for record in records if str(record.get("record_id", "")).lower() == key]
    if exact:
        return exact[0], ""
    match = [
        record
        for record in records
        if str(record.get("record_id", "")).lower().startswith(key)
    ]
    if len(match) == 1:
        return match[0], ""
    if len(match) > 1:
        return None, "That prefix matches more than one record. Use more characters."
    return None, "No deletion record matches that ID."


def _status_card(store, guild: discord.Guild, config: dict) -> ui.Widget:
    data = recovery.status(store, guild.id)
    recovery_config = config["recovery"]
    snapshot_at = int(float(data.get("snapshot_at", 0) or 0))
    last = data.get("last")
    last_line = "none"
    if isinstance(last, dict):
        last_line = (
            f"**{last.get('name', '?')}** · "
            f"{str(last.get('kind', '?')).title()} · {_when(last.get('created_at'))}"
        )
    rows = [
        ui.row(
            "check",
            "Recovery",
            "on" if recovery_config.get("enabled") else "off",
        ),
        ui.row(
            "refresh",
            "Auto-restore",
            "on" if recovery_config.get("auto_restore") else "off",
        ),
        ui.row(
            "clock",
            "Last snapshot",
            f"<t:{snapshot_at}:R>" if snapshot_at else "none",
        ),
        ui.row("number", "Deletion records", str(data.get("records", 0))),
        ui.row("warn", "Pending restore", str(data.get("pending", 0))),
        ui.row("shield", "Last record", last_line),
        ui.row(
            "clock",
            "Retention",
            f"{recovery_config.get('retention_days', settings.DELETED_RETENTION_DAYS)} days",
        ),
    ]
    body = (
        "Recovery must be enabled before something is deleted. "
        "Recreated items receive new Discord IDs."
    )
    return ui.card(
        title=f"{E.refresh} Recovery",
        body=body,
        sections=((f"{E.gear} State", "\n".join(rows)),),
        footer="?recovery snapshot · ?recovery recently_deleted · ?recovery backup_list",
        accent=theme.SUCCESS if recovery_config.get("enabled") else theme.MUTED,
    )


def _deleted_card(records: list[dict]) -> ui.Widget:
    if not records:
        return ui.card(
            title=f"{E.refresh} Recently deleted",
            body=(
                "No deletion records yet. Enable recovery before the next destructive "
                "action so metadata can be captured."
            ),
            accent=theme.MUTED,
        )
    rows: list[str] = []
    for record in records[:10]:
        record_id = str(record.get("record_id", ""))
        status = "restored" if record.get("restored") else "pending"
        rows.append(
            f"{E.warn} **{record.get('name', '?')}** · "
            f"{str(record.get('kind', '?')).title()} · {status}\n"
            f"-# `{record_id}` · {_when(record.get('created_at'))}"
        )
    return ui.card(
        title=f"{E.refresh} Recently deleted",
        body="\n".join(rows),
        footer="?recovery preview <record> · ?recovery restore <record>",
        accent=theme.WARNING,
    )


def _preview_card(record: dict) -> ui.Widget:
    payload = record.get("payload")
    if not isinstance(payload, dict):
        payload = {}
    kind = str(record.get("kind", "?"))
    rows = [
        ui.row("tag", "Kind", kind.title()),
        ui.row("user", "Executor", f"<@{record.get('executor_id')}> `{record.get('executor_id')}`"),
        ui.row("clock", "Deleted", _when(record.get("created_at"))),
        ui.row("check", "Status", "restored" if record.get("restored") else "pending"),
        ui.row("shield", "Original ID", f"`{record.get('original_id')}`"),
    ]
    if kind == "channel":
        rows.extend(
            [
                ui.row("tag", "Channel type", str(payload.get("kind", "text")).title()),
                ui.row("pin", "Category ID", f"`{payload.get('category_id', 0)}`"),
                ui.row("info", "Topic", str(payload.get("topic") or "none")[:120]),
                ui.row("number", "Slowmode", f"{payload.get('slowmode_delay', 0)}s"),
                ui.row("check", "Overwrites", str(len(payload.get("overwrites", ())))),
            ]
        )
    elif kind == "role":
        rows.extend(
            [
                ui.row("shield", "Permissions", f"`{payload.get('permissions', 0)}`"),
                ui.row("tag", "Colour", f"`{payload.get('colour', 0)}`"),
                ui.row("number", "Position", str(payload.get("position", 0))),
                ui.row("check", "Hoist", "yes" if payload.get("hoist") else "no"),
                ui.row("info", "Mentionable", "yes" if payload.get("mentionable") else "no"),
            ]
        )
    elif kind == "emoji":
        rows.extend(
            [
                ui.row("check", "Animated", "yes" if payload.get("animated") else "no"),
                ui.row(
                    "info",
                    "Image captured",
                    "yes" if payload.get("image") else "no — cannot be faithfully recreated",
                ),
            ]
        )
    return ui.card(
        title=f"{E.refresh} Deletion preview",
        body="Review the saved metadata before restoring.",
        sections=((f"{E.gear} Record", "\n".join(rows)),),
        footer="?recovery restore <record> · recreated items receive new IDs",
        accent=theme.ACCENT,
    )


def _backup_card(snapshot: dict | None) -> ui.Widget:
    if not snapshot:
        return ui.card(
            title=f"{E.refresh} Recovery backups",
            body="No backup snapshot exists yet. Run `?recovery snapshot`.",
            accent=theme.MUTED,
        )
    roles = snapshot.get("roles")
    channels = snapshot.get("channels")
    emojis = snapshot.get("emojis")
    rows = [
        ui.row("clock", "Captured", _when(snapshot.get("captured_at"))),
        ui.row("tag", "Roles", str(len(roles) if isinstance(roles, list) else 0)),
        ui.row("pin", "Channels", str(len(channels) if isinstance(channels, list) else 0)),
        ui.row("info", "Emojis", str(len(emojis) if isinstance(emojis, list) else 0)),
    ]
    return ui.card(
        title=f"{E.refresh} Recovery backups",
        body="A baseline snapshot of channels, roles, and custom emoji.",
        sections=((f"{E.gear} Snapshot", "\n".join(rows)),),
        footer="?recovery backup_restore recreates missing items only",
        accent=theme.SUCCESS,
    )


async def execute(
    target: discord.Interaction | commands.Context,
    action: str,
    arguments: str = "",
) -> None:
    guild = target.guild
    if guild is None:
        await ui.deliver(
            target,
            ui.error("Use this inside a server.", title="Server only"),
            ephemeral=True,
        )
        return
    if not access.authorized(target):
        await ui.deliver(
            target,
            ui.error(
                "Only the server owner, administrators, or configured security admins can do that.",
                title="Not allowed",
            ),
            ephemeral=True,
        )
        return

    member = access.member_of(target)
    if member is None:
        await ui.deliver(target, ui.error("Could not resolve you.", title="Not allowed"), ephemeral=True)
        return
    bot = target.client if isinstance(target, discord.Interaction) else target.bot
    book = book_lib.book(bot)
    tokens = access.tokens_after_action(target, action, arguments)
    token = tokens[0] if tokens else ""
    chosen = (action or "status").strip().lower()
    config = book.config(guild.id)

    if chosen == "status":
        await ui.deliver(target, _status_card(book.store, guild, config), ephemeral=True)
        return

    if chosen in {"enable", "disable"}:
        enabled = chosen == "enable"
        book.set_recovery(guild.id, enabled=enabled)
        if not enabled:
            book.set_recovery(guild.id, auto_restore=False)
        payload = None
        if enabled:
            await access.defer(target)
            try:
                payload = await recovery.capture_snapshot(book.store, guild)
            except Exception:  # noqa: BLE001 - the toggle should still be usable
                payload = None
        body = (
            "Deletion metadata will now be captured before recovery is needed."
            if enabled
            else "Recovery is off. Existing records stay available to preview."
        )
        if payload is not None:
            body += (
                f"\nSnapshot: **{len(payload.get('roles', []))}** roles, "
                f"**{len(payload.get('channels', []))}** channels, "
                f"**{len(payload.get('emojis', []))}** emoji."
            )
        await ui.deliver(
            target,
            ui.success(body, title=f"Recovery {'enabled' if enabled else 'disabled'}"),
            ephemeral=True,
        )
        return

    if chosen in {"auto_on", "auto_off"}:
        if not config["recovery"].get("enabled"):
            await ui.deliver(
                target,
                ui.notice("Enable recovery before turning on auto-restore.", title="Recovery is off"),
                ephemeral=True,
            )
            return
        enabled = chosen == "auto_on"
        book.set_recovery(guild.id, auto_restore=enabled)
        await ui.deliver(
            target,
            ui.success(
                (
                    "Resources deleted by a punished executor in the preceding "
                    f"{settings.RECOVERY_AUTO_WINDOW_SECONDS // 60} minutes will be restored."
                )
                if enabled
                else "Punishments will no longer restore resources automatically.",
                title=f"Auto-restore {'on' if enabled else 'off'}",
            ),
            ephemeral=True,
        )
        return

    if chosen == "snapshot":
        await access.defer(target)
        try:
            payload = await recovery.capture_snapshot(book.store, guild)
        except discord.Forbidden:
            await ui.deliver(
                target,
                ui.error("Discord refused the snapshot; check my permissions.", title="Snapshot failed"),
                ephemeral=True,
            )
            return
        except discord.HTTPException:
            await ui.deliver(
                target,
                ui.error("Discord rejected the snapshot request.", title="Snapshot failed"),
                ephemeral=True,
            )
            return
        await logs.security(
            bot,
            guild,
            title=f"{E.refresh} Recovery snapshot captured",
            trigger="Recovery",
            executor_id=member.id,
            action="snapshot",
            body="A baseline snapshot of server structure was saved.",
            fields=[
                ("Roles", str(len(payload.get("roles", [])))),
                ("Channels", str(len(payload.get("channels", [])))),
                ("Emojis", str(len(payload.get("emojis", [])))),
            ],
            accent=theme.SUCCESS,
            channel_id=book.log_channel(guild.id),
        )
        await ui.deliver(
            target,
            ui.success("The baseline snapshot is saved.", title="Snapshot captured"),
            ephemeral=True,
        )
        return

    if chosen == "recently_deleted":
        await ui.deliver(
            target,
            _deleted_card(incidents.deleted(book.store, guild.id)),
            ephemeral=True,
        )
        return

    records = incidents.deleted(book.store, guild.id)
    if chosen == "preview":
        record, problem = _find_record(records, token)
        if record is None:
            await ui.deliver(target, ui.error(problem, title="Record not found"), ephemeral=True)
            return
        await ui.deliver(target, _preview_card(record), ephemeral=True)
        return

    if chosen == "restore":
        record, problem = _find_record(records, token)
        if record is None:
            await ui.deliver(target, ui.error(problem, title="Record not found"), ephemeral=True)
            return
        if record.get("restored"):
            await ui.deliver(
                target,
                ui.notice("That record has already been restored.", title="Nothing to do"),
                ephemeral=True,
            )
            return
        await access.defer(target)
        result = await recovery.restore_record(
            book.store,
            guild,
            record,
            reason=f"Anti-Nuke manual recovery by {member.id}",
        )
        await logs.security(
            bot,
            guild,
            title=f"{E.refresh} Recovery restore",
            trigger="Recovery",
            executor_id=member.id,
            action="restore",
            body=result.detail,
            fields=[
                ("Record", str(record.get("record_id", ""))),
                ("Kind", str(record.get("kind", "?")).title()),
                ("Name", str(record.get("name", "?"))),
                ("Result", "restored" if result.ok else "failed"),
            ],
            accent=theme.SUCCESS if result.ok else theme.ERROR,
            channel_id=book.log_channel(guild.id),
        )
        await ui.deliver(
            target,
            ui.success(result.detail, title="Record restored")
            if result.ok
            else ui.error(result.detail, title="Restore failed"),
            ephemeral=True,
        )
        return

    if chosen == "backup_list":
        await ui.deliver(
            target,
            _backup_card(incidents.snapshot(book.store, guild.id)),
            ephemeral=True,
        )
        return

    if chosen == "backup_restore":
        await access.defer(target)
        details = await recovery.restore_snapshot(book.store, guild)
        await logs.security(
            bot,
            guild,
            title=f"{E.refresh} Recovery backup restore",
            trigger="Recovery",
            executor_id=member.id,
            action="backup_restore",
            body="Recreated missing structures from the baseline snapshot.",
            fields=[
                ("Actions", str(len(details))),
                ("Detail", "\n".join(details[:10])),
            ],
            accent=theme.SUCCESS,
            channel_id=book.log_channel(guild.id),
        )
        await ui.deliver(
            target,
            ui.card(
                title=f"{E.refresh} Backup restore",
                body="\n".join(details[:10]),
                footer="Recreated items receive new IDs; messages are never restored.",
                accent=theme.SUCCESS,
            ),
            ephemeral=True,
        )
        return

    await ui.deliver(
        target,
        ui.error("Unknown action. Use `recovery status`.", title="Unknown action"),
        ephemeral=True,
    )
