"""Emergency permission lockdown and safe restoration."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import discord

from bot.lib.antinuke import spec
from bot.lib.antinuke.book import AntiNukeBook


@dataclass(slots=True)
class LockdownResult:
    ok: bool
    detail: str
    changed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def _skippable(guild: discord.Guild, role: discord.Role) -> bool:
    me = guild.me
    if me is None or role.managed or role.is_default():
        return True
    if role in me.roles:
        return True
    return role >= me.top_role


async def activate(
    book: AntiNukeBook,
    guild: discord.Guild,
    actor_id: int,
) -> LockdownResult:
    state = book.lockdown(guild.id)
    if state.get("active"):
        return LockdownResult(False, "Lockdown is already active.")

    changed: dict[str, dict[str, int]] = {}
    skipped: list[dict[str, str]] = []
    state = {
        "active": True,
        "started_at": time.time(),
        "actor_id": actor_id,
        "roles": changed,
        "skipped": skipped,
    }
    # Persist active state before touching roles so a restart can still restore.
    book.save_lockdown(guild.id, state)

    for role in sorted(guild.roles, key=lambda item: item.position):
        if _skippable(guild, role):
            skipped.append(
                {"id": str(role.id), "name": role.name, "reason": "role order or managed"}
            )
            book.save_lockdown(guild.id, state)
            continue
        dangerous = role.permissions.value & spec.LOCKDOWN_MASK
        if not dangerous:
            continue
        try:
            await role.edit(
                permissions=discord.Permissions(role.permissions.value & ~spec.LOCKDOWN_MASK),
                reason=f"Anti-Nuke emergency lockdown by {actor_id}",
            )
        except discord.Forbidden:
            skipped.append({"id": str(role.id), "name": role.name, "reason": "forbidden"})
        except discord.HTTPException:
            skipped.append({"id": str(role.id), "name": role.name, "reason": "Discord error"})
        else:
            changed[str(role.id)] = {
                "original": role.permissions.value,
                "removed": dangerous,
            }
        book.save_lockdown(guild.id, state)

    if not changed:
        book.clear_lockdown(guild.id)
        return LockdownResult(
            False,
            "No manageable role had dangerous permissions; nothing changed.",
            changed=[],
            skipped=[item["name"] for item in skipped],
        )

    book.save_lockdown(guild.id, state)
    return LockdownResult(
        True,
        f"Removed dangerous permissions from {len(changed)} role(s).",
        changed=[str(key) for key in changed],
        skipped=[item["name"] for item in skipped],
    )


async def restore(
    book: AntiNukeBook,
    guild: discord.Guild,
    actor_id: int,
) -> LockdownResult:
    state = book.lockdown(guild.id)
    if not state.get("active"):
        return LockdownResult(False, "There is no active lockdown.")

    roles = state.get("roles")
    if not isinstance(roles, dict):
        roles = {}

    restored: list[str] = []
    skipped: list[str] = []
    remaining: dict[str, dict[str, int]] = {}
    for role_id, value in roles.items():
        if not isinstance(value, dict):
            continue
        try:
            resolved_id = int(role_id)
        except (TypeError, ValueError):
            continue
        role = guild.get_role(resolved_id)
        if role is None:
            skipped.append(f"role {resolved_id} deleted")
            continue
        if _skippable(guild, role):
            skipped.append(f"{role.name} not manageable")
            remaining[str(role_id)] = value
            continue
        try:
            removed = int(value.get("removed", 0))
        except (TypeError, ValueError):
            removed = 0
        desired = role.permissions.value | (removed & spec.LOCKDOWN_MASK)
        try:
            await role.edit(
                permissions=discord.Permissions(desired),
                reason=f"Anti-Nuke lockdown restore by {actor_id}",
            )
        except discord.Forbidden:
            skipped.append(f"{role.name} forbidden")
            remaining[str(role_id)] = value
        except discord.HTTPException:
            skipped.append(f"{role.name} Discord error")
            remaining[str(role_id)] = value
        else:
            restored.append(role.name)

    if remaining:
        state["roles"] = remaining
        book.save_lockdown(guild.id, state)
        detail = f"Restored permissions on {len(restored)} role(s); {len(remaining)} still pending."
    else:
        book.clear_lockdown(guild.id)
        detail = f"Restored permissions on {len(restored)} role(s)."
    if skipped:
        detail += f" Skipped: {', '.join(skipped[:5])}."
    return LockdownResult(
        bool(restored) or not remaining,
        detail,
        changed=restored,
        skipped=skipped,
    )


def status(book: AntiNukeBook, guild_id: int) -> dict[str, object]:
    state = book.lockdown(guild_id)
    roles = state.get("roles")
    return {
        "active": bool(state.get("active")),
        "started_at": float(state.get("started_at", 0.0) or 0.0),
        "actor_id": int(state.get("actor_id", 0) or 0),
        "roles": len(roles) if isinstance(roles, dict) else 0,
        "skipped": len(state.get("skipped", ())),
    }
