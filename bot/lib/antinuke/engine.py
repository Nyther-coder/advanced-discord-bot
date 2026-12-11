"""Anti-nuke orchestration: attribution, decisions, punishment, recovery."""

from __future__ import annotations

import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

import discord

from bot.config import antinuke as settings
from bot.config import theme
from bot.lib import emoji
from bot.lib.antinuke import (
    audit,
    beast,
    book as state,
    counters,
    incidents,
    logs,
    policy,
    punish,
    recovery,
    spec,
)

E = emoji.E
log = logging.getLogger("bot.antinuke")

Neutralizer = Callable[[], Awaitable[str]]


class AntiNuke:
    def __init__(self, bot: discord.Client) -> None:
        self.bot = bot
        self.store = bot.store  # type: ignore[attr-defined]
        self.book = state.book(bot)
        self.audit = audit.AuditResolver()
        self._health_warned: set[int] = set()

    # --- helpers ----------------------------------------------------------

    def active(self, guild_id: int) -> bool:
        return bool(settings.ENABLED and self.book.enabled(guild_id))

    def _channel(self, guild_id: int) -> int:
        return self.book.log_channel(guild_id)

    def _label(self, trigger: str) -> str:
        if trigger == "beast":
            return "Beast Mode"
        try:
            return spec.trigger_label(trigger)
        except KeyError:
            return trigger.replace("_", " ").title()

    def _self_id(self) -> int:
        return int(getattr(getattr(self.bot, "user", None), "id", 0) or 0)

    def is_self(self, user_id: int) -> bool:
        return int(user_id or 0) == self._self_id()

    def _claim(
        self,
        guild: discord.Guild,
        *,
        trigger: str,
        event_key: str,
        executor_id: int,
        target_id: int = 0,
        target_name: str = "",
        audit_id: str = "",
        at: float | None = None,
    ) -> tuple[str, bool]:
        key = event_key or f"{trigger}:{guild.id}:{executor_id}:{int((at or time.time()) * 1000)}"
        incident_id = f"event:{key}"
        record = {
            "guild_id": guild.id,
            "trigger": trigger,
            "label": self._label(trigger),
            "event_key": key,
            "executor_id": executor_id,
            "target_id": target_id,
            "target_name": target_name,
            "audit_id": audit_id,
            "created_at": at or time.time(),
            "result": "",
        }
        claimed = incidents.claim(self.store, incident_id, record)
        return incident_id, claimed

    async def _ignored(
        self,
        guild: discord.Guild,
        *,
        trigger: str,
        executor_id: int,
        target_name: str,
        reason: str,
        audit_id: str = "",
    ) -> None:
        if not self._channel(guild.id):
            log.info(
                "antinuke: ignored %s by %s in %s: %s",
                trigger,
                executor_id,
                guild.name,
                reason,
            )
            return
        await logs.security(
            self.bot,
            guild,
            title=f"{E.info} Anti-Nuke ignored",
            trigger=self._label(trigger),
            executor_id=executor_id,
            action="ignored",
            body=f"The action was exempt. **{reason}**",
            fields=[("Target", target_name or "none")],
            accent=theme.MUTED,
            channel_id=self._channel(guild.id),
        )

    async def _recorded(
        self,
        guild: discord.Guild,
        *,
        trigger: str,
        executor_id: int,
        target_name: str,
        count: int,
        limit: int,
        window: int,
        audit_id: str,
    ) -> None:
        if not self._channel(guild.id):
            return
        beast_score = float(self.book.config(guild.id)["beast"].get("score", 0) or 0)
        await logs.security(
            self.bot,
            guild,
            title=f"{E.shield} Anti-Nuke action",
            trigger=self._label(trigger),
            executor_id=executor_id,
            action="recorded",
            body="A verified action was added to the rolling counter.",
            fields=[
                ("Target", target_name or "none"),
                ("Count", f"{count}/{limit}"),
                ("Window", f"{window // 60} minutes"),
                ("Audit entry", audit_id or "unavailable"),
                ("Beast score", f"{beast_score:.0f}"),
            ],
            accent=theme.MUTED,
            channel_id=self._channel(guild.id),
        )

    async def _attribution_failure(
        self,
        guild: discord.Guild,
        *,
        trigger: str,
        target_name: str,
        reason: str,
    ) -> None:
        await logs.security(
            self.bot,
            guild,
            title=f"{E.warn} Attribution failed",
            trigger=self._label(trigger),
            executor_id=0,
            action="attribution",
            body=(
                "I could not verify who performed this action, so no one was punished.\n"
                f"**{reason}**"
            ),
            fields=[("Target", target_name or "none")],
            accent=theme.ERROR,
            channel_id=self._channel(guild.id),
            owner_dm=True,
        )

    async def _beast_event(
        self,
        guild: discord.Guild,
        trigger: str,
        event_key: str,
        executor_id: int,
    ) -> tuple[beast.BeastUpdate, bool]:
        was_active = beast.is_active(self.book, guild.id)
        update = beast.add(self.book, guild.id, trigger, event_key)
        if update.expired:
            log.info("antinuke: Beast Mode expired in %s", guild.name)
        if update.activated:
            await logs.security(
                self.bot,
                guild,
                title=f"{E.fire} Beast Mode activated",
                trigger="Beast Mode",
                executor_id=executor_id,
                action="activation",
                body=(
                    "Distributed destructive activity crossed the guild threat "
                    "threshold. New verified actions are punished immediately."
                ),
                fields=[
                    ("Score", f"{update.score:.0f}/{update.threshold}"),
                    ("Duration", f"{max(1, self.book.config(guild.id)['beast']['duration_seconds']) // 60} min"),
                ],
                accent=theme.ERROR,
                channel_id=self._channel(guild.id),
                owner_dm=True,
            )
        return update, was_active

    async def _beast_punish(
        self,
        guild: discord.Guild,
        *,
        trigger: str,
        event_key: str,
        executor_id: int,
        target_id: int,
        target_name: str,
        audit_id: str,
        at: float,
    ) -> None:
        config = self.book.config(guild.id)
        punishment = str(config["beast"]["punishment"])
        incident_id, claimed = self._claim(
            guild,
            trigger="beast",
            event_key=event_key,
            executor_id=executor_id,
            target_id=target_id,
            target_name=target_name,
            audit_id=audit_id,
            at=at,
        )
        if not claimed:
            return
        await self._execute(
            guild,
            incident_id=incident_id,
            executor_id=executor_id,
            trigger="beast",
            punishment=punishment,
            target_id=target_id,
            target_name=target_name,
            audit_id=audit_id,
            extra_fields=[
                ("Original action", self._label(trigger)),
                ("Mode", "Beast Mode"),
            ],
            at=at,
        )

    async def _execute(
        self,
        guild: discord.Guild,
        *,
        incident_id: str,
        executor_id: int,
        trigger: str,
        punishment: str,
        target_id: int = 0,
        target_name: str = "",
        audit_id: str = "",
        count: int = 0,
        limit: int = 0,
        window: int = 0,
        extra_fields: list[tuple[str, str]] | None = None,
        at: float | None = None,
    ) -> punish.PunishmentResult:
        label = self._label(trigger)
        result = await punish.apply(
            guild,
            self.bot,
            executor_id,
            punishment,
            reason=f"Anti-Nuke: {label}",
        )
        incidents.update(
            self.store,
            guild.id,
            incident_id,
            result=result.detail,
            punishment=punishment,
            removed_roles=result.removed_roles,
            ok=result.ok,
            resolved_at=time.time(),
        )

        fields: list[tuple[str, str]] = []
        if target_name or target_id:
            fields.append(
                (
                    "Target",
                    f"{target_name} `{target_id}`" if target_id else target_name,
                )
            )
        if limit:
            fields.append(("Count", f"{count}/{limit} · {window // 60} min"))
        if audit_id:
            fields.append(("Audit entry", audit_id))
        fields.append(("Punishment", punishment.replace("_", " ").title()))
        fields.append(("Result", result.detail))
        beast_config = self.book.config(guild.id)["beast"]
        fields.append(("Beast score", f"{float(beast_config.get('score', 0) or 0):.0f}"))
        for name, value in extra_fields or ():
            fields.append((name, value))

        await logs.security(
            self.bot,
            guild,
            title=(
                f"{E.shield} {label} punished"
                if result.ok
                else f"{E.warn} {label} punishment failed"
            ),
            trigger=label,
            executor_id=executor_id,
            action="punishment",
            body=(
                "Discord accepted the configured punishment."
                if result.ok
                else "The configured punishment did not complete."
            ),
            fields=fields,
            accent=theme.WARNING if result.ok else theme.ERROR,
            channel_id=self._channel(guild.id),
            owner_dm=True,
        )

        recovery_config = self.book.config(guild.id)["recovery"]
        if recovery_config.get("enabled") and recovery_config.get("auto_restore"):
            since = (at or time.time()) - settings.RECOVERY_AUTO_WINDOW_SECONDS
            try:
                restored = await recovery.auto_restore(
                    self.store,
                    guild,
                    executor_id,
                    since=since,
                )
            except Exception:  # noqa: BLE001 - recovery must not break punishment
                log.exception("antinuke: automatic recovery crashed")
            else:
                if restored:
                    await logs.security(
                        self.bot,
                        guild,
                        title=f"{E.refresh} Anti-Nuke recovery",
                        trigger=label,
                        executor_id=executor_id,
                        action="recovery",
                        body="Restored resources deleted by the same executor.",
                        fields=[("Restored", "\n".join(restored[:10]))],
                        accent=theme.SUCCESS,
                        channel_id=self._channel(guild.id),
                    )
        return result

    # --- count-based actions ----------------------------------------------

    async def handle_count(
        self,
        trigger: str,
        guild: discord.Guild,
        executor_id: int,
        *,
        target_id: int = 0,
        target_name: str = "",
        event_key: str,
        at: float,
        audit_id: str = "",
        extra_fields: list[tuple[str, str]] | None = None,
        mention_admin: bool = False,
    ) -> None:
        if not self.active(guild.id):
            return
        config = self.book.config(guild.id)
        trigger_config = config["triggers"].get(trigger)
        if not isinstance(trigger_config, dict) or not trigger_config.get("enabled"):
            return

        exemption = policy.is_exempt(
            guild,
            self.bot,
            config,
            trigger,
            executor_id,
            mention_admin=mention_admin,
        )
        if exemption.exempt:
            await self._ignored(
                guild,
                trigger=trigger,
                executor_id=executor_id,
                target_name=target_name,
                reason=exemption.reason,
                audit_id=audit_id,
            )
            return

        _, was_active = await self._beast_event(guild, trigger, event_key, executor_id)
        if was_active:
            await self._beast_punish(
                guild,
                trigger=trigger,
                event_key=event_key,
                executor_id=executor_id,
                target_id=target_id,
                target_name=target_name,
                audit_id=audit_id,
                at=at,
            )
            return

        limit = max(1, int(trigger_config.get("limit", 1)))
        window = settings.WINDOW_SECONDS
        result = counters.record(
            self.store,
            guild.id,
            trigger,
            executor_id,
            event_key,
            limit=limit,
            window=window,
            now=at,
        )
        if result.duplicate:
            log.debug("antinuke: duplicate %s event %s", trigger, event_key)
            return

        if result.threshold:
            incident_id, claimed = self._claim(
                guild,
                trigger=trigger,
                event_key=event_key,
                executor_id=executor_id,
                target_id=target_id,
                target_name=target_name,
                audit_id=audit_id,
                at=at,
            )
            if not claimed:
                log.info("antinuke: %s already punished for %s", trigger, event_key)
                return
            await self._execute(
                guild,
                incident_id=incident_id,
                executor_id=executor_id,
                trigger=trigger,
                punishment=str(trigger_config.get("punishment", "clear_roles")),
                target_id=target_id,
                target_name=target_name,
                audit_id=audit_id,
                count=result.count,
                limit=result.limit,
                window=result.window,
                extra_fields=extra_fields,
                at=at,
            )
            return

        if result.warning:
            member = guild.get_member(executor_id)
            if member is not None:
                await logs.warning(
                    self.bot,
                    guild,
                    member,
                    trigger=trigger,
                    label=self._label(trigger),
                    count=result.count,
                    limit=result.limit,
                    remaining=max(0, result.limit - result.count),
                    window=result.window,
                    channel_id=self._channel(guild.id),
                )
            return

        await self._recorded(
            guild,
            trigger=trigger,
            executor_id=executor_id,
            target_name=target_name,
            count=result.count,
            limit=result.limit,
            window=result.window,
            audit_id=audit_id,
        )

    # --- instant actions ---------------------------------------------------

    async def handle_instant(
        self,
        trigger: str,
        guild: discord.Guild,
        executor_id: int,
        *,
        target_id: int = 0,
        target_name: str = "",
        event_key: str,
        at: float,
        audit_id: str = "",
        extra_fields: list[tuple[str, str]] | None = None,
        neutralize: Neutralizer | None = None,
    ) -> None:
        if not self.active(guild.id):
            return
        config = self.book.config(guild.id)
        trigger_config = config["triggers"].get(trigger)
        if not isinstance(trigger_config, dict) or not trigger_config.get("enabled"):
            return

        exemption = policy.is_exempt(
            guild,
            self.bot,
            config,
            trigger,
            executor_id,
        )
        if exemption.exempt:
            await self._ignored(
                guild,
                trigger=trigger,
                executor_id=executor_id,
                target_name=target_name,
                reason=exemption.reason,
                audit_id=audit_id,
            )
            return

        await self._beast_event(guild, trigger, event_key, executor_id)
        incident_id, claimed = self._claim(
            guild,
            trigger=trigger,
            event_key=event_key,
            executor_id=executor_id,
            target_id=target_id,
            target_name=target_name,
            audit_id=audit_id,
            at=at,
        )
        if not claimed:
            log.info("antinuke: %s already punished for %s", trigger, event_key)
            return

        fields = list(extra_fields or ())
        if neutralize is not None:
            try:
                summary = await neutralize()
            except Exception:  # noqa: BLE001 - punishment still continues
                log.exception("antinuke: neutralisation failed for %s", trigger)
                summary = "Neutralisation failed; check my permissions."
            fields.append(("Response", summary))

        await self._execute(
            guild,
            incident_id=incident_id,
            executor_id=executor_id,
            trigger=trigger,
            punishment=str(trigger_config.get("punishment", "clear_roles")),
            target_id=target_id,
            target_name=target_name,
            audit_id=audit_id,
            extra_fields=fields,
            at=at,
        )

    # --- event handlers ---------------------------------------------------

    async def on_message(self, message: discord.Message) -> None:
        if message.guild is None or not self.active(message.guild.id):
            return
        if message.author.bot or getattr(message, "webhook_id", None) is not None:
            return
        if not message.mention_everyone:
            return
        await self.handle_count(
            "mention_spam",
            message.guild,
            message.author.id,
            target_id=message.channel.id,
            target_name=getattr(message.channel, "mention", str(message.channel.id)),
            event_key=f"msg:{message.id}",
            at=message.created_at.timestamp() if message.created_at else time.time(),
            mention_admin=True,
        )

    async def on_member_ban(self, guild: discord.Guild, user: discord.User) -> None:
        if not self.active(guild.id):
            return
        at = time.time()
        match = await self.audit.resolve(
            guild,
            discord.AuditLogAction.ban,
            target_id=user.id,
            at=at,
        )
        if match.duplicate:
            return
        if match.entry is None:
            await self._attribution_failure(
                guild,
                trigger="ban",
                target_name=str(user),
                reason=match.error or "No matching ban entry.",
            )
            return
        executor_id = int(match.user_id)
        if self.is_self(executor_id):
            return
        await self.handle_count(
            "ban",
            guild,
            executor_id,
            target_id=user.id,
            target_name=str(user),
            event_key=str(match.entry.id),
            audit_id=str(match.entry.id),
            at=at,
            extra_fields=[("Audit", "ban")],
        )

    async def on_member_remove(self, member: discord.Member) -> None:
        if not self.active(member.guild.id):
            return
        at = time.time()
        match = await self.audit.resolve(
            member.guild,
            discord.AuditLogAction.kick,
            target_id=member.id,
            at=at,
            retries=2,
        )
        if match.duplicate or match.entry is None:
            return
        executor_id = int(match.user_id)
        if self.is_self(executor_id):
            return
        await self.handle_count(
            "kick",
            member.guild,
            executor_id,
            target_id=member.id,
            target_name=str(member),
            event_key=str(match.entry.id),
            audit_id=str(match.entry.id),
            at=at,
            extra_fields=[("Audit", "kick")],
        )

    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel) -> None:
        guild = channel.guild
        if not self.active(guild.id):
            return
        at = time.time()
        match = await self.audit.resolve(
            guild,
            discord.AuditLogAction.channel_create,
            target_id=channel.id,
            at=at,
        )
        if match.duplicate:
            return
        if match.entry is None:
            await self._attribution_failure(
                guild,
                trigger="channel_create",
                target_name=channel.name,
                reason=match.error or "No matching channel-create entry.",
            )
            return
        executor_id = int(match.user_id)
        if self.is_self(executor_id):
            return
        await self.handle_count(
            "channel_create",
            guild,
            executor_id,
            target_id=channel.id,
            target_name=channel.name,
            event_key=str(match.entry.id),
            audit_id=str(match.entry.id),
            at=at,
        )

    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel) -> None:
        guild = channel.guild
        if not settings.ENABLED:
            return
        config = self.book.config(guild.id)
        protected = bool(config["enabled"])
        recovery_enabled = bool(config["recovery"].get("enabled"))
        if not protected and not recovery_enabled:
            return
        at = time.time()
        match = await self.audit.resolve(
            guild,
            discord.AuditLogAction.channel_delete,
            target_id=channel.id,
            at=at,
        )
        if match.duplicate:
            return
        if match.entry is None:
            if self.active(guild.id):
                await self._attribution_failure(
                    guild,
                    trigger="channel_delete",
                    target_name=channel.name,
                    reason=match.error or "No matching channel-delete entry.",
                )
            return
        executor_id = int(match.user_id)
        if self.is_self(executor_id):
            return
        recovery_config = config["recovery"]
        if recovery_config.get("enabled"):
            try:
                await recovery.record_channel(
                    self.store,
                    guild.id,
                    channel,
                    executor_id,
                    str(match.entry.id),
                )
            except Exception:  # noqa: BLE001
                log.exception("antinuke: channel snapshot failed")
        if self.active(guild.id):
            await self.handle_count(
                "channel_delete",
                guild,
                executor_id,
                target_id=channel.id,
                target_name=channel.name,
                event_key=str(match.entry.id),
                audit_id=str(match.entry.id),
                at=at,
            )

    async def on_guild_role_create(self, role: discord.Role) -> None:
        guild = role.guild
        if not self.active(guild.id):
            return
        at = time.time()
        match = await self.audit.resolve(
            guild,
            discord.AuditLogAction.role_create,
            target_id=role.id,
            at=at,
        )
        if match.duplicate:
            return
        if match.entry is None:
            await self._attribution_failure(
                guild,
                trigger="role_create",
                target_name=role.name,
                reason=match.error or "No matching role-create entry.",
            )
            return
        executor_id = int(match.user_id)
        if self.is_self(executor_id):
            return
        await self.handle_count(
            "role_create",
            guild,
            executor_id,
            target_id=role.id,
            target_name=role.name,
            event_key=str(match.entry.id),
            audit_id=str(match.entry.id),
            at=at,
        )

    async def on_guild_role_delete(self, role: discord.Role) -> None:
        guild = role.guild
        if not settings.ENABLED:
            return
        config = self.book.config(guild.id)
        protected = bool(config["enabled"])
        recovery_enabled = bool(config["recovery"].get("enabled"))
        if not protected and not recovery_enabled:
            return
        at = time.time()
        match = await self.audit.resolve(
            guild,
            discord.AuditLogAction.role_delete,
            target_id=role.id,
            at=at,
        )
        if match.duplicate:
            return
        if match.entry is None:
            if self.active(guild.id):
                await self._attribution_failure(
                    guild,
                    trigger="role_delete",
                    target_name=role.name,
                    reason=match.error or "No matching role-delete entry.",
                )
            return
        executor_id = int(match.user_id)
        if self.is_self(executor_id):
            return
        recovery_config = config["recovery"]
        if recovery_config.get("enabled"):
            try:
                await recovery.record_role(
                    self.store,
                    guild.id,
                    role,
                    executor_id,
                    str(match.entry.id),
                )
            except Exception:  # noqa: BLE001
                log.exception("antinuke: role snapshot failed")
        if self.active(guild.id):
            await self.handle_count(
                "role_delete",
                guild,
                executor_id,
                target_id=role.id,
                target_name=role.name,
                event_key=str(match.entry.id),
                audit_id=str(match.entry.id),
                at=at,
            )

    async def on_guild_channel_update(
        self,
        before: discord.abc.GuildChannel,
        after: discord.abc.GuildChannel,
    ) -> None:
        if before.name == after.name or not self.active(after.guild.id):
            return
        at = time.time()
        match = await self.audit.resolve(
            after.guild,
            discord.AuditLogAction.channel_update,
            target_id=after.id,
            at=at,
        )
        if match.duplicate:
            return
        if match.entry is None:
            await self._attribution_failure(
                after.guild,
                trigger="channel_rename",
                target_name=after.name,
                reason=match.error or "No matching channel-update entry.",
            )
            return
        executor_id = int(match.user_id)
        if self.is_self(executor_id):
            return
        await self.handle_instant(
            "channel_rename",
            after.guild,
            executor_id,
            target_id=after.id,
            target_name=after.name,
            event_key=str(match.entry.id),
            audit_id=str(match.entry.id),
            at=at,
            extra_fields=[("Old name", before.name), ("New name", after.name)],
        )

    async def on_guild_role_update(self, before: discord.Role, after: discord.Role) -> None:
        guild = after.guild
        if not self.active(guild.id):
            return
        added = spec.added_names(before.permissions.value, after.permissions.value)
        renamed = before.name != after.name
        if not added and not renamed:
            return
        at = time.time()
        match = await self.audit.resolve(
            guild,
            discord.AuditLogAction.role_update,
            target_id=after.id,
            at=at,
        )
        if match.duplicate:
            return
        if match.entry is None:
            await self._attribution_failure(
                guild,
                trigger="role_permissions" if added else "role_rename",
                target_name=after.name,
                reason=match.error or "No matching role-update entry.",
            )
            return

        executor_id = int(match.user_id)
        if self.is_self(executor_id):
            return
        if added:
            added_mask = 0
            for name in added:
                added_mask |= getattr(discord.Permissions, name).flag

            async def neutralize() -> str:
                if not policy.manageable_role(guild, after):
                    return "I cannot edit this role; it is above me or managed."
                try:
                    await after.edit(
                        permissions=discord.Permissions(
                            after.permissions.value & ~added_mask
                        ),
                        reason="Anti-Nuke: removed newly added dangerous permissions",
                    )
                except discord.HTTPException:
                    return "Discord refused to remove the dangerous permissions."
                return "Removed the newly added dangerous permissions."

            await self.handle_instant(
                "role_permissions",
                guild,
                executor_id,
                target_id=after.id,
                target_name=after.name,
                event_key=str(match.entry.id),
                audit_id=str(match.entry.id),
                at=at,
                extra_fields=[("Permissions added", spec.human_permissions(added))],
                neutralize=neutralize,
            )
            if renamed:
                await self._ignored(
                    guild,
                    trigger="role_rename",
                    executor_id=executor_id,
                    target_name=after.name,
                    reason="The same audit entry already triggered the permission response.",
                    audit_id=str(match.entry.id),
                )
            return

        await self.handle_instant(
            "role_rename",
            guild,
            executor_id,
            target_id=after.id,
            target_name=after.name,
            event_key=str(match.entry.id),
            audit_id=str(match.entry.id),
            at=at,
            extra_fields=[("Old name", before.name), ("New name", after.name)],
        )

    async def on_guild_update(self, before: discord.Guild, after: discord.Guild) -> None:
        if not self.active(after.id):
            return
        changed: list[tuple[str, list[tuple[str, str]]]] = []
        if before.vanity_url_code != after.vanity_url_code:
            changed.append(
                (
                    "vanity_url",
                    [
                        ("Old vanity", before.vanity_url_code or "none"),
                        ("New vanity", after.vanity_url_code or "none"),
                    ],
                )
            )
        if before.name != after.name:
            changed.append(("server_name", [("Old name", before.name), ("New name", after.name)]))
        before_icon = getattr(before.icon, "key", None)
        after_icon = getattr(after.icon, "key", None)
        if before_icon != after_icon:
            changed.append(("server_icon", [("Icon", "changed")]))
        if not changed:
            return

        at = time.time()
        match = await self.audit.resolve(
            after,
            discord.AuditLogAction.guild_update,
            target_id=after.id,
            at=at,
        )
        if match.duplicate:
            return
        if match.entry is None:
            await self._attribution_failure(
                after,
                trigger=changed[0][0],
                target_name=after.name,
                reason=match.error or "No matching guild-update entry.",
            )
            return

        executor_id = int(match.user_id)
        if self.is_self(executor_id):
            return
        for index, (trigger, fields) in enumerate(changed):
            if index == 0:
                await self.handle_instant(
                    trigger,
                    after,
                    executor_id,
                    target_id=after.id,
                    target_name=after.name,
                    event_key=str(match.entry.id),
                    audit_id=str(match.entry.id),
                    at=at,
                    extra_fields=fields,
                )
            else:
                await self._ignored(
                    after,
                    trigger=trigger,
                    executor_id=executor_id,
                    target_name=after.name,
                    reason="The same audit entry already triggered a response.",
                    audit_id=str(match.entry.id),
                )

    async def on_guild_emojis_update(
        self,
        guild: discord.Guild,
        before: list[discord.Emoji],
        after: list[discord.Emoji],
    ) -> None:
        config = self.book.config(guild.id)
        protected = bool(config["enabled"])
        recovery_enabled = bool(config["recovery"].get("enabled"))
        if not protected and not recovery_enabled:
            return
        old = {emoji.id: emoji for emoji in before}
        new = {emoji.id: emoji for emoji in after}
        at = time.time()

        for emoji_id in set(old) - set(new):
            emoji = old[emoji_id]
            match = await self.audit.resolve(
                guild,
                discord.AuditLogAction.emoji_delete,
                target_id=emoji_id,
                at=at,
            )
            if match.duplicate:
                continue
            if match.entry is None:
                if protected:
                    await self._attribution_failure(
                        guild,
                        trigger="emoji_delete",
                        target_name=emoji.name,
                        reason=match.error or "No matching emoji-delete entry.",
                    )
                continue
            executor_id = int(match.user_id)
            if self.is_self(executor_id):
                continue
            recovery_config = config["recovery"]
            if recovery_config.get("enabled"):
                try:
                    await recovery.record_emoji(
                        self.store,
                        guild.id,
                        emoji,
                        executor_id,
                        str(match.entry.id),
                    )
                except Exception:  # noqa: BLE001
                    log.exception("antinuke: emoji snapshot failed")
            await self.handle_instant(
                "emoji_delete",
                guild,
                executor_id,
                target_id=emoji_id,
                target_name=emoji.name,
                event_key=str(match.entry.id),
                audit_id=str(match.entry.id),
                at=at,
            )

        if not protected:
            return

        for emoji_id in set(old) & set(new):
            old_emoji = old[emoji_id]
            new_emoji = new[emoji_id]
            if old_emoji.name == new_emoji.name:
                continue
            match = await self.audit.resolve(
                guild,
                discord.AuditLogAction.emoji_update,
                target_id=emoji_id,
                at=at,
            )
            if match.duplicate:
                continue
            if match.entry is None:
                await self._attribution_failure(
                    guild,
                    trigger="emoji_rename",
                    target_name=new_emoji.name,
                    reason=match.error or "No matching emoji-update entry.",
                )
                continue
            executor_id = int(match.user_id)
            if self.is_self(executor_id):
                continue
            await self.handle_instant(
                "emoji_rename",
                guild,
                executor_id,
                target_id=emoji_id,
                target_name=new_emoji.name,
                event_key=str(match.entry.id),
                audit_id=str(match.entry.id),
                at=at,
                extra_fields=[
                    ("Old name", old_emoji.name),
                    ("New name", new_emoji.name),
                ],
            )

    async def on_invite_delete(self, invite: discord.Invite) -> None:
        guild = invite.guild
        if not isinstance(guild, discord.Guild) or not self.active(guild.id):
            return
        at = time.time()
        match = await self.audit.resolve(
            guild,
            discord.AuditLogAction.invite_delete,
            target_code=invite.code,
            at=at,
        )
        if match.duplicate:
            return
        if match.entry is None:
            await self._attribution_failure(
                guild,
                trigger="invite_delete",
                target_name=invite.code,
                reason=match.error or "No matching invite-delete entry.",
            )
            return
        executor_id = int(match.user_id)
        if self.is_self(executor_id):
            return
        await self.handle_instant(
            "invite_delete",
            guild,
            executor_id,
            target_name=invite.code,
            event_key=str(match.entry.id),
            audit_id=str(match.entry.id),
            at=at,
        )

    async def on_member_update(
        self,
        before: discord.Member,
        after: discord.Member,
    ) -> None:
        guild = after.guild
        if not self.active(guild.id):
            return
        added = [role for role in after.roles if role not in before.roles]
        dangerous = [role for role in added if spec.has_dangerous(role.permissions.value)]
        if not dangerous:
            return
        at = time.time()
        match = await self.audit.resolve(
            guild,
            discord.AuditLogAction.member_role_update,
            target_id=after.id,
            at=at,
        )
        if match.duplicate:
            return
        if match.entry is None:
            await self._attribution_failure(
                guild,
                trigger="admin_role",
                target_name=str(after),
                reason=match.error or "No matching member-role-update entry.",
            )
            return

        executor_id = int(match.user_id)
        if self.is_self(executor_id):
            return

        async def neutralize() -> str:
            removable = [role for role in dangerous if policy.manageable_role(guild, role)]
            if not removable:
                return "No dangerous assigned role is below my top role."
            try:
                await after.remove_roles(
                    *removable,
                    reason="Anti-Nuke: removed newly assigned dangerous role",
                )
            except discord.HTTPException:
                return "Discord refused to remove the dangerous role."
            return f"Removed: {', '.join(role.name for role in removable)}."

        await self.handle_instant(
            "admin_role",
            guild,
            executor_id,
            target_id=after.id,
            target_name=str(after),
            event_key=str(match.entry.id),
            audit_id=str(match.entry.id),
            at=at,
            extra_fields=[
                ("Added roles", ", ".join(role.name for role in dangerous)),
                (
                    "Dangerous permissions",
                    spec.human_permissions(
                        sorted(
                            {
                                name
                                for role in dangerous
                                for name in spec.names_from_value(role.permissions.value)
                            }
                        )
                    ),
                ),
            ],
            neutralize=neutralize,
        )

    async def on_member_join(self, member: discord.Member) -> None:
        if not member.bot or not self.active(member.guild.id):
            return
        await self._bot_add(member)

    async def _bot_add(self, member: discord.Member) -> None:
        guild = member.guild
        config = self.book.config(guild.id)
        trigger_config = config["triggers"].get("bot_add")
        if not isinstance(trigger_config, dict) or not trigger_config.get("enabled"):
            return
        if member.id in self.book.trusted_bots(guild.id):
            return
        dangerous = spec.names_from_value(member.guild_permissions.value)
        if not dangerous:
            return

        at = time.time()
        match = await self.audit.resolve(
            guild,
            discord.AuditLogAction.bot_add,
            target_id=member.id,
            at=at,
        )
        inviter_id = int(match.user_id) if match.entry else 0
        event_key = str(match.entry.id) if match.entry else f"bot:{member.id}:{int(at)}"
        neutralized, detail, remaining = await self._neutralize_bot(member)

        if neutralized:
            await logs.security(
                self.bot,
                guild,
                title=f"{E.warn} New bot restricted",
                trigger=self._label("bot_add"),
                executor_id=inviter_id,
                action="bot_add",
                body=(
                    "A new bot joined with dangerous permissions. I removed the "
                    "roles I can manage."
                ),
                fields=[
                    ("Bot", f"{member.mention} `{member.id}`"),
                    ("Dangerous permissions", spec.human_permissions(dangerous)),
                    ("Response", detail),
                    ("Remaining", spec.human_permissions(remaining) or "none"),
                ],
                accent=theme.WARNING,
                channel_id=self._channel(guild.id),
                owner_dm=True,
            )
            return

        fields = [
            ("Bot", f"{member.mention} `{member.id}`"),
            ("Dangerous permissions", spec.human_permissions(dangerous)),
            ("Response", detail),
            ("Remaining", spec.human_permissions(remaining) or "unknown"),
        ]
        if inviter_id and settings.BOT_ADD_PUNISH_INVITER:
            exemption = policy.is_exempt(guild, self.bot, config, "bot_add", inviter_id)
            if exemption.exempt:
                await self._ignored(
                    guild,
                    trigger="bot_add",
                    executor_id=inviter_id,
                    target_name=str(member),
                    reason=exemption.reason,
                    audit_id=str(match.entry.id) if match.entry else "",
                )
                return
            incident_id, claimed = self._claim(
                guild,
                trigger="bot_add",
                event_key=event_key,
                executor_id=inviter_id,
                target_id=member.id,
                target_name=str(member),
                audit_id=str(match.entry.id) if match.entry else "",
                at=at,
            )
            if claimed:
                await self._execute(
                    guild,
                    incident_id=incident_id,
                    executor_id=inviter_id,
                    trigger="bot_add",
                    punishment=str(trigger_config.get("punishment", "clear_roles")),
                    target_id=member.id,
                    target_name=str(member),
                    audit_id=str(match.entry.id) if match.entry else "",
                    extra_fields=fields,
                    at=at,
                )
            return

        await logs.security(
            self.bot,
            guild,
            title=f"{E.warn} New bot could not be neutralised",
            trigger=self._label("bot_add"),
            executor_id=inviter_id,
            action="bot_add",
            body=(
                "A new bot joined with dangerous permissions and its role position "
                "prevents me from removing them. The inviter was not punished "
                "automatically."
            ),
            fields=fields,
            accent=theme.ERROR,
            channel_id=self._channel(guild.id),
            owner_dm=True,
        )

    async def _neutralize_bot(
        self,
        member: discord.Member,
    ) -> tuple[bool, str, list[str]]:
        guild = member.guild
        dangerous_roles = [
            role
            for role in member.roles
            if spec.has_dangerous(role.permissions.value)
        ]
        removable = [
            role for role in dangerous_roles if policy.manageable_role(guild, role)
        ]
        if not removable:
            return (
                False,
                "No dangerous role is below my top role.",
                spec.names_from_value(member.guild_permissions.value),
            )
        try:
            await member.remove_roles(
                *removable,
                reason="Anti-Nuke: neutralised newly added bot",
            )
        except discord.HTTPException:
            return (
                False,
                "Discord refused to remove the dangerous roles.",
                spec.names_from_value(member.guild_permissions.value),
            )

        removed_ids = {role.id for role in removable}
        remaining_value = guild.default_role.permissions.value
        for role in member.roles:
            if role.id in removed_ids:
                continue
            remaining_value |= role.permissions.value
        remaining = spec.names_from_value(remaining_value)
        return (
            not remaining,
            f"Removed: {', '.join(role.name for role in removable)}.",
            remaining,
        )

    async def on_audit_log_entry_create(self, entry: discord.AuditLogEntry) -> None:
        guild = entry.guild
        if guild is None or not self.active(guild.id):
            return
        if int(entry.user_id or 0) == getattr(getattr(self.bot, "user", None), "id", 0):
            return

        if entry.action is discord.AuditLogAction.member_prune:
            extra = entry.extra
            removed = int(getattr(extra, "members_removed", 0) or 0)
            days = int(getattr(extra, "delete_member_days", 0) or 0)
            await self.handle_instant(
                "prune",
                guild,
                int(entry.user_id or 0),
                event_key=str(entry.id),
                audit_id=str(entry.id),
                at=time.time(),
                extra_fields=[
                    ("Members removed", str(removed)),
                    ("Inactive days", str(days)),
                ],
            )
            return

        if entry.action is discord.AuditLogAction.webhook_create:
            target = entry.target
            target_id = int(getattr(target, "id", 0) or 0)
            target_name = getattr(target, "name", "webhook")
            at = time.time()

            async def neutralize() -> str:
                return await self._cleanup_webhooks(
                    guild,
                    int(entry.user_id or 0),
                    at,
                )

            await self.handle_instant(
                "webhook_create",
                guild,
                int(entry.user_id or 0),
                target_id=target_id,
                target_name=str(target_name),
                event_key=str(entry.id),
                audit_id=str(entry.id),
                at=at,
                neutralize=neutralize,
            )

    async def _cleanup_webhooks(
        self,
        guild: discord.Guild,
        executor_id: int,
        at: float,
    ) -> str:
        since = at - settings.WEBHOOK_LOOKBACK_SECONDS
        target_ids: set[int] = set()
        try:
            async for entry in guild.audit_logs(
                limit=50,
                action=discord.AuditLogAction.webhook_create,
            ):
                if int(entry.user_id or 0) != executor_id:
                    continue
                if entry.created_at.timestamp() < since:
                    continue
                target = entry.target
                target_id = int(getattr(target, "id", 0) or 0)
                if target_id:
                    target_ids.add(target_id)
        except discord.HTTPException:
            return "Could not read the webhook audit log."

        if not target_ids:
            return "No recent webhooks by this executor were found."

        try:
            hooks = await guild.webhooks()
        except discord.HTTPException:
            return "Could not list the guild webhooks."

        deleted: list[str] = []
        failed: list[str] = []
        for hook in hooks:
            if hook.id not in target_ids:
                continue
            label = f"{getattr(hook, 'name', 'webhook')} `{hook.id}`"
            try:
                await hook.delete(reason="Anti-Nuke: unsafe webhook creation")
            except discord.HTTPException:
                failed.append(label)
            else:
                deleted.append(label)
        detail = f"Deleted {len(deleted)} recent webhook(s)."
        if deleted:
            detail += " " + ", ".join(deleted[:5]) + "."
        if failed:
            detail += f" {len(failed)} could not be deleted: {', '.join(failed[:5])}."
        if not deleted and not failed:
            detail += " They were already gone when I checked."
        return detail

    # --- startup / status -------------------------------------------------

    async def on_ready(self) -> None:
        if not settings.ENABLED:
            return
        protected = 0
        for guild in self.bot.guilds:
            config = self.book.config(guild.id)
            if not config["enabled"]:
                continue
            protected += 1
            health = policy.health(guild, self.bot)
            missing = health["missing"]
            if missing:
                log.warning(
                    "antinuke: guild %s is degraded; missing permissions: %s",
                    guild.name,
                    ", ".join(str(item) for item in missing),
                )
            if not health["can_manage"]:
                log.warning("antinuke: guild %s has no manageable role position", guild.name)

            degraded = bool(missing) or not health["can_manage"]
            if degraded and guild.id not in self._health_warned:
                self._health_warned.add(guild.id)
                await logs.owner_notice(
                    self.bot,
                    guild,
                    title=f"{E.warn} Anti-Nuke setup needs attention",
                    body=(
                        "Protection is enabled, but some actions cannot be verified "
                        "or punished until this is fixed."
                    ),
                    fields=[
                        (
                            "Missing permissions",
                            ", ".join(str(item) for item in missing) or "none",
                        ),
                        (
                            "Role position",
                            f"my top role is position {health['top_role']}",
                        ),
                        (
                            "Fix",
                            "Grant View Audit Log plus the punishment permissions and "
                            "move my role above the roles I must manage.",
                        ),
                    ],
                    accent=theme.ERROR,
                )

            lockdown = config["lockdown"]
            if lockdown.get("active"):
                log.warning(
                    "antinuke: lockdown is still active in %s since %s",
                    guild.name,
                    int(lockdown.get("started_at", 0) or 0),
                )

            recovery_config = config["recovery"]
            if recovery_config.get("enabled"):
                snapshot = incidents.snapshot(self.store, guild.id)
                if snapshot is None:
                    try:
                        await recovery.capture_snapshot(self.store, guild)
                    except Exception:  # noqa: BLE001
                        log.exception("antinuke: startup snapshot failed for %s", guild.name)

        log.info("antinuke: %d protected guild(s)", protected)


def service(bot: Any) -> AntiNuke:
    existing = getattr(bot, "_antinuke_service", None)
    if existing is None:
        existing = AntiNuke(bot)
        bot._antinuke_service = existing
    return existing
