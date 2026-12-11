"""Structural snapshots and restoration for deleted channels, roles, emojis."""

from __future__ import annotations

import base64
import logging
import time
from dataclasses import dataclass, field

import discord

from bot.config import antinuke as settings
from bot.lib import media
from bot.lib.antinuke import incidents
from bot.lib.store import Store

log = logging.getLogger("bot.antinuke.recovery")


@dataclass(slots=True)
class RestoreResult:
    ok: bool
    detail: str
    new_id: int = 0
    skipped: list[str] = field(default_factory=list)


def _channel_kind(channel: discord.abc.GuildChannel) -> str:
    if isinstance(channel, discord.CategoryChannel):
        return "category"
    if isinstance(channel, discord.ForumChannel):
        return "media" if channel.type == discord.ChannelType.media else "forum"
    if isinstance(channel, discord.StageChannel):
        return "stage"
    if isinstance(channel, discord.VoiceChannel):
        return "voice"
    if isinstance(channel, discord.TextChannel):
        return "news" if channel.type == discord.ChannelType.news else "text"
    return "text"


def _overwrites(channel: discord.abc.GuildChannel) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    for target, overwrite in channel.overwrites.items():
        allow, deny = overwrite.pair()
        found.append(
            {
                "id": target.id,
                "type": "role" if isinstance(target, discord.Role) else "member",
                "allow": allow.value,
                "deny": deny.value,
            }
        )
    return found


def serialize_channel(channel: discord.abc.GuildChannel) -> dict[str, object]:
    payload: dict[str, object] = {
        "kind": _channel_kind(channel),
        "name": channel.name,
        "position": channel.position,
        "category_id": getattr(channel, "category_id", None) or 0,
        "overwrites": _overwrites(channel),
    }
    if isinstance(channel, discord.TextChannel):
        payload.update(
            {
                "topic": channel.topic,
                "nsfw": channel.nsfw,
                "slowmode_delay": channel.slowmode_delay,
                "default_auto_archive_duration": channel.default_auto_archive_duration,
                "default_thread_slowmode_delay": channel.default_thread_slowmode_delay,
            }
        )
    elif isinstance(channel, discord.ForumChannel):
        payload.update(
            {
                "topic": channel.topic,
                "nsfw": channel.nsfw,
                "slowmode_delay": channel.slowmode_delay,
                "default_auto_archive_duration": channel.default_auto_archive_duration,
                "default_thread_slowmode_delay": channel.default_thread_slowmode_delay,
            }
        )
    elif isinstance(channel, discord.VoiceChannel):
        payload.update(
            {
                "bitrate": channel.bitrate,
                "user_limit": channel.user_limit,
                "rtc_region": channel.rtc_region,
                "video_quality_mode": int(channel.video_quality_mode.value),
                "nsfw": channel.nsfw,
            }
        )
    elif isinstance(channel, discord.StageChannel):
        payload.update(
            {
                "bitrate": channel.bitrate,
                "user_limit": channel.user_limit,
                "rtc_region": channel.rtc_region,
                "video_quality_mode": int(channel.video_quality_mode.value),
            }
        )
    return payload


def serialize_role(role: discord.Role) -> dict[str, object]:
    return {
        "name": role.name,
        "permissions": role.permissions.value,
        "colour": role.colour.value,
        "hoist": role.hoist,
        "mentionable": role.mentionable,
        "position": role.position,
    }


async def serialize_emoji(emoji: discord.Emoji) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": emoji.name,
        "animated": emoji.animated,
        "image": "",
    }
    try:
        data = await emoji.read()
    except (discord.HTTPException, discord.Forbidden, OSError):
        return payload

    if settings.EMOJI_COMPRESSION:
        compact = media.compress(
            data,
            max_edge=settings.EMOJI_MAX_EDGE,
            quality=settings.EMOJI_WEBP_QUALITY,
            animated_quality=settings.EMOJI_ANIMATED_QUALITY,
        )
        if (
            compact is not None
            and len(compact.data) < len(data)
            and len(compact.data) <= settings.EMOJI_MAX_BYTES
        ):
            payload["image"] = base64.b64encode(compact.data).decode("ascii")
            payload["image_format"] = "webp"
            payload["image_animated"] = compact.animated
            return payload

    if len(data) <= settings.EMOJI_MAX_BYTES:
        payload["image"] = base64.b64encode(data).decode("ascii")
    return payload


def _emoji_bytes(payload: dict[str, object]) -> bytes:
    """Decode a stored emoji image and convert WebP back for Discord."""
    raw = base64.b64decode(str(payload.get("image", "")))
    if payload.get("image_format") != "webp":
        return raw
    return media.to_discord_bytes(
        raw,
        animated=bool(payload.get("image_animated", False)),
        max_bytes=settings.EMOJI_MAX_BYTES,
    )


def _overwrite_map(
    guild: discord.Guild,
    raw: object,
) -> tuple[dict[object, discord.PermissionOverwrite], list[str]]:
    found: dict[object, discord.PermissionOverwrite] = {}
    skipped: list[str] = []
    if not isinstance(raw, list):
        return found, skipped
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            target_id = int(item.get("id", 0))
            allow = int(item.get("allow", 0))
            deny = int(item.get("deny", 0))
        except (TypeError, ValueError):
            continue
        if item.get("type") == "role":
            target = guild.get_role(target_id)
            if target is None:
                skipped.append(f"role overwrite {target_id} missing")
                continue
        else:
            target = guild.get_member(target_id)
            if target is None:
                skipped.append(f"member overwrite {target_id} missing")
                continue
        found[target] = discord.PermissionOverwrite.from_pair(
            discord.Permissions(allow),
            discord.Permissions(deny),
        )
    return found, skipped


async def _create_channel(
    guild: discord.Guild,
    payload: dict[str, object],
    category_map: dict[int, int],
    reason: str,
) -> tuple[discord.abc.GuildChannel, list[str]]:
    kind = str(payload.get("kind", "text"))
    name = str(payload.get("name", "restored-channel"))
    category_id = int(payload.get("category_id", 0) or 0)
    category = None
    if category_id:
        resolved = category_map.get(category_id, category_id)
        current = guild.get_channel(resolved)
        if isinstance(current, discord.CategoryChannel):
            category = current
    overwrites, skipped = _overwrite_map(guild, payload.get("overwrites"))
    position = int(payload.get("position", 0) or 0)
    common = {
        "reason": reason,
        "category": category,
        "position": position,
        "overwrites": overwrites,
    }

    if kind == "category":
        channel = await guild.create_category_channel(name=name, **common)
    elif kind == "voice":
        channel = await guild.create_voice_channel(
            name=name,
            bitrate=int(payload.get("bitrate", 64000) or 64000),
            user_limit=int(payload.get("user_limit", 0) or 0),
            rtc_region=payload.get("rtc_region") or None,
            video_quality_mode=discord.VideoQualityMode(
                int(payload.get("video_quality_mode", 1) or 1)
            ),
            nsfw=bool(payload.get("nsfw", False)),
            **common,
        )
    elif kind == "stage":
        channel = await guild.create_stage_channel(
            name=name,
            bitrate=int(payload.get("bitrate", 64000) or 64000),
            user_limit=int(payload.get("user_limit", 0) or 0),
            rtc_region=payload.get("rtc_region") or None,
            video_quality_mode=discord.VideoQualityMode(
                int(payload.get("video_quality_mode", 1) or 1)
            ),
            **common,
        )
    elif kind in {"forum", "media"}:
        channel = await guild.create_forum(
            name=name,
            topic=payload.get("topic") or "",
            slowmode_delay=int(payload.get("slowmode_delay", 0) or 0),
            nsfw=bool(payload.get("nsfw", False)),
            media=kind == "media",
            default_auto_archive_duration=int(
                payload.get("default_auto_archive_duration", 1440) or 1440
            ),
            default_thread_slowmode_delay=int(
                payload.get("default_thread_slowmode_delay", 0) or 0
            ),
            **common,
        )
    else:
        channel = await guild.create_text_channel(
            name=name,
            news=kind == "news",
            topic=payload.get("topic") or "",
            slowmode_delay=int(payload.get("slowmode_delay", 0) or 0),
            nsfw=bool(payload.get("nsfw", False)),
            default_auto_archive_duration=int(
                payload.get("default_auto_archive_duration", 1440) or 1440
            ),
            default_thread_slowmode_delay=int(
                payload.get("default_thread_slowmode_delay", 0) or 0
            ),
            **common,
        )
    return channel, skipped


async def restore_record(
    store: Store,
    guild: discord.Guild,
    record: dict[str, object],
    *,
    reason: str = "Anti-Nuke recovery",
    category_map: dict[int, int] | None = None,
) -> RestoreResult:
    payload = record.get("payload")
    if not isinstance(payload, dict):
        return RestoreResult(False, "The record has no saved structure.")
    kind = str(record.get("kind", ""))
    record_id = str(record.get("record_id", ""))
    guild_id = guild.id
    mapping = category_map if category_map is not None else {}

    try:
        if kind == "channel":
            channel, skipped = await _create_channel(guild, payload, mapping, reason)
            if str(payload.get("kind")) == "category":
                try:
                    mapping[int(payload.get("original_id", 0) or 0)] = channel.id
                except (TypeError, ValueError):
                    pass
            incidents.mark_restored(store, guild_id, record_id, new_id=channel.id)
            detail = f"Recreated {channel.mention}."
            if skipped:
                detail += f" Skipped {len(skipped)} overwrite(s)."
            return RestoreResult(True, detail, channel.id, skipped)
        if kind == "role":
            role = await guild.create_role(
                name=str(payload.get("name", "restored-role")),
                permissions=discord.Permissions(int(payload.get("permissions", 0) or 0)),
                colour=discord.Colour(int(payload.get("colour", 0) or 0)),
                hoist=bool(payload.get("hoist", False)),
                mentionable=bool(payload.get("mentionable", False)),
                reason=reason,
            )
            position = int(payload.get("position", 0) or 0)
            if position:
                try:
                    await role.edit(position=position, reason=reason)
                except discord.HTTPException:
                    pass
            incidents.mark_restored(store, guild_id, record_id, new_id=role.id)
            return RestoreResult(True, f"Recreated {role.mention}.", role.id)
        if kind == "emoji":
            image = str(payload.get("image", ""))
            if not image:
                raise ValueError("the original image bytes were not captured")
            emoji = await guild.create_custom_emoji(
                name=str(payload.get("name", "restored_emoji")),
                image=_emoji_bytes(payload),
                reason=reason,
            )
            incidents.mark_restored(store, guild_id, record_id, new_id=emoji.id)
            return RestoreResult(True, f"Recreated {emoji}.", emoji.id)
    except discord.Forbidden:
        error = "Discord refused: check my permissions and role position."
    except discord.HTTPException as exc:
        error = f"Discord rejected the recreation ({exc.__class__.__name__})."
    except (ValueError, TypeError) as exc:
        error = str(exc)
    else:
        error = "Unknown record kind."

    incidents.mark_restored(store, guild_id, record_id, error=error)
    return RestoreResult(False, error)


async def restore_records(
    store: Store,
    guild: discord.Guild,
    records: list[dict[str, object]],
) -> list[str]:
    order = {"category": 0, "channel": 1, "role": 2, "emoji": 3}
    pending = sorted(
        [record for record in records if not record.get("restored")],
        key=lambda record: (
            order.get(str(record.get("kind")), 9),
            0 if str(record.get("kind")) != "channel"
            else 0 if str((record.get("payload") or {}).get("kind")) == "category"
            else 1,
            float(record.get("created_at", 0) or 0),
        ),
    )
    category_map: dict[int, int] = {}
    results: list[str] = []
    for record in pending:
        result = await restore_record(
            store,
            guild,
            record,
            category_map=category_map,
        )
        results.append(result.detail)
        if not result.ok:
            log.warning("antinuke: recovery failed: %s", result.detail)
    return results


async def record_channel(
    store: Store,
    guild_id: int,
    channel: discord.abc.GuildChannel,
    executor_id: int,
    event_key: str,
) -> dict[str, object]:
    payload = serialize_channel(channel)
    payload["original_id"] = channel.id
    return incidents.add_deleted(
        store,
        guild_id,
        kind="channel",
        name=channel.name,
        payload=payload,
        executor_id=executor_id,
        event_key=event_key,
    )


async def record_role(
    store: Store,
    guild_id: int,
    role: discord.Role,
    executor_id: int,
    event_key: str,
) -> dict[str, object]:
    payload = serialize_role(role)
    payload["original_id"] = role.id
    return incidents.add_deleted(
        store,
        guild_id,
        kind="role",
        name=role.name,
        payload=payload,
        executor_id=executor_id,
        event_key=event_key,
    )


async def record_emoji(
    store: Store,
    guild_id: int,
    emoji: discord.Emoji,
    executor_id: int,
    event_key: str,
) -> dict[str, object]:
    payload = await serialize_emoji(emoji)
    payload["original_id"] = emoji.id
    return incidents.add_deleted(
        store,
        guild_id,
        kind="emoji",
        name=emoji.name,
        payload=payload,
        executor_id=executor_id,
        event_key=event_key,
    )


async def auto_restore(
    store: Store,
    guild: discord.Guild,
    executor_id: int,
    *,
    since: float,
) -> list[str]:
    records = incidents.deleted_for_executor(
        store,
        guild.id,
        executor_id,
        since=since,
    )
    if not records:
        return []
    return await restore_records(store, guild, records)


def status(store: Store, guild_id: int) -> dict[str, object]:
    snapshot = incidents.snapshot(store, guild_id)
    records = incidents.deleted(store, guild_id)
    pending = [record for record in records if not record.get("restored")]
    return {
        "snapshot_at": float(snapshot.get("captured_at", 0.0)) if snapshot else 0.0,
        "records": len(records),
        "pending": len(pending),
        "last": records[0] if records else None,
    }


async def capture_snapshot(store: Store, guild: discord.Guild) -> dict[str, object]:
    roles = [
        {"id": role.id, **serialize_role(role)}
        for role in guild.roles
        if not role.is_default() and not role.managed
    ]
    channels = [
        {"id": channel.id, **serialize_channel(channel)}
        for channel in guild.channels
        if isinstance(
            channel,
            (
                discord.TextChannel,
                discord.VoiceChannel,
                discord.StageChannel,
                discord.ForumChannel,
                discord.CategoryChannel,
            ),
        )
    ]
    emojis = []
    for emoji in guild.emojis:
        emoji_payload = await serialize_emoji(emoji)
        emoji_payload["id"] = emoji.id
        emojis.append(emoji_payload)
    payload = {
        "captured_at": time.time(),
        "roles": roles,
        "channels": channels,
        "emojis": emojis,
    }
    incidents.save_snapshot(store, guild.id, payload)
    return payload


async def restore_snapshot(store: Store, guild: discord.Guild) -> list[str]:
    """Recreate only missing structures from the latest backup snapshot."""
    snapshot = incidents.snapshot(store, guild.id)
    if snapshot is None:
        return ["No backup snapshot exists for this server."]

    details: list[str] = []
    channels = snapshot.get("channels")
    category_map: dict[int, int] = {}
    if isinstance(channels, list):
        incoming = [item for item in channels if isinstance(item, dict)]
        incoming.sort(
            key=lambda item: 0 if str(item.get("kind")) == "category" else 1
        )
        for payload in incoming:
            try:
                old_id = int(payload.get("id", 0) or 0)
            except (TypeError, ValueError):
                old_id = 0
            if old_id and guild.get_channel(old_id) is not None:
                continue
            try:
                channel, skipped = await _create_channel(
                    guild,
                    payload,
                    category_map,
                    "Anti-Nuke backup restore",
                )
            except discord.Forbidden:
                details.append(
                    f"Could not recreate channel {payload.get('name', '?')}: forbidden."
                )
                continue
            except (discord.HTTPException, ValueError, TypeError) as error:
                details.append(
                    f"Could not recreate channel {payload.get('name', '?')}: "
                    f"{error.__class__.__name__}."
                )
                continue
            if old_id and str(payload.get("kind")) == "category":
                category_map[old_id] = channel.id
            detail = f"Recreated {channel.mention}."
            if skipped:
                detail += f" Skipped {len(skipped)} overwrite(s)."
            details.append(detail)

    roles = snapshot.get("roles")
    if isinstance(roles, list):
        for payload in roles:
            if not isinstance(payload, dict):
                continue
            try:
                old_id = int(payload.get("id", 0) or 0)
            except (TypeError, ValueError):
                old_id = 0
            if old_id and guild.get_role(old_id) is not None:
                continue
            try:
                role = await guild.create_role(
                    name=str(payload.get("name", "restored-role")),
                    permissions=discord.Permissions(
                        int(payload.get("permissions", 0) or 0)
                    ),
                    colour=discord.Colour(int(payload.get("colour", 0) or 0)),
                    hoist=bool(payload.get("hoist", False)),
                    mentionable=bool(payload.get("mentionable", False)),
                    reason="Anti-Nuke backup restore",
                )
            except discord.Forbidden:
                details.append(
                    f"Could not recreate role {payload.get('name', '?')}: forbidden."
                )
                continue
            except (discord.HTTPException, ValueError, TypeError) as error:
                details.append(
                    f"Could not recreate role {payload.get('name', '?')}: "
                    f"{error.__class__.__name__}."
                )
                continue
            details.append(f"Recreated {role.mention}.")

    emojis = snapshot.get("emojis")
    if isinstance(emojis, list):
        for payload in emojis:
            if not isinstance(payload, dict):
                continue
            try:
                old_id = int(payload.get("id", 0) or 0)
            except (TypeError, ValueError):
                old_id = 0
            if old_id and guild.get_emoji(old_id) is not None:
                continue
            image = str(payload.get("image", ""))
            if not image:
                details.append(
                    f"Emoji {payload.get('name', '?')} was not captured with image data."
                )
                continue
            try:
                emoji = await guild.create_custom_emoji(
                    name=str(payload.get("name", "restored_emoji")),
                    image=_emoji_bytes(payload),
                    reason="Anti-Nuke backup restore",
                )
            except discord.Forbidden:
                details.append(
                    f"Could not recreate emoji {payload.get('name', '?')}: forbidden."
                )
                continue
            except (discord.HTTPException, ValueError, TypeError) as error:
                details.append(
                    f"Could not recreate emoji {payload.get('name', '?')}: "
                    f"{error.__class__.__name__}."
                )
                continue
            details.append(f"Recreated {emoji}.")

    if not details:
        return ["Every item in the backup still exists; nothing was recreated."]
    return details
