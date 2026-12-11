from __future__ import annotations

import logging

import discord
from discord import app_commands
from discord.ext import commands

from bot.config import (
    PREFIX,
    Settings,
    activities,
    antinuke as antinuke_settings,
    autorole,
    boosts,
    breaks as break_settings,
    counting,
    emoji_only as emoji_only_settings,
    giveaways,
    invites,
    leveling,
    maintenance as maintenance_settings,
    moderation,
    quotas,
    service,
    staff_apps as staff_app_settings,
    staff_report,
    tickets,
)
from bot.core.guards import GuardState
from bot.core.loader import load_commands, load_components, load_events
from bot.core.registry import Registry
from bot.core.router import ComponentRouter
from bot.core.syncer import sync
from bot.core.timers import TimerService
from bot.lib import emoji, errors, ui
from bot.lib import autorole as autorole_lib
from bot.lib.maintenance import MaintenanceService
from bot.lib.metrics import Metrics
from bot.lib.store import Store
from bot.web import HealthServer

GENERIC_ERROR = errors.FALLBACK


class Bot(commands.Bot):
    """Client shell. Loaders and routers attach in later phases."""

    def __init__(self, settings: Settings) -> None:
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        super().__init__(
            command_prefix=commands.when_mentioned_or(PREFIX),
            intents=intents,
            help_command=None,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True),
        )
        self.settings = settings
        self.log = logging.getLogger("bot.client")
        self.registry = Registry()
        self.components = ComponentRouter()
        self.guards = GuardState()
        self.metrics = Metrics()
        self.store = Store(settings.store_dir)
        self.timers = TimerService(self, self.store)
        self.maintenance = MaintenanceService(self)
        self._synced = False
        self.web = (
            HealthServer(self, settings.web_host, settings.web_port)
            if settings.web_enabled
            else None
        )
        self.tree.on_error = self._on_app_command_error

    async def setup_hook(self) -> None:
        self.log.info(
            "boot config: scope=%s ui=%s guild=%s",
            self.settings.sync_scope,
            self.settings.ui_mode,
            self.settings.dev_guild_id,
        )

        load_events(self)
        load_commands(self)
        load_components(self)
        await self.timers.start()
        await self.maintenance.start()

        issues = emoji.validate()
        if issues:
            for issue in issues:
                self.log.warning("emoji index: %s", issue)

        categories = ", ".join(self.registry.categories()) or "none"
        self.log.info(
            "loaded %d command(s) in %d categories: %s",
            len(self.registry),
            len(self.registry.categories()),
            categories,
        )

        if self.web is not None:
            try:
                await self.web.start()
            except OSError as error:
                self.log.warning("health server unavailable on %s:%d (%s)", self.settings.web_host, self.settings.web_port, error)
                self.web = None

    async def close(self) -> None:
        autorole_lib.save_heartbeat(self.store)
        await self.maintenance.stop()
        await self.timers.stop()
        if self.web is not None:
            await self.web.stop()
        await super().close()

    async def on_ready(self) -> None:
        user = self.user
        self.log.info(
            "ready as %s (id=%s) guilds=%d app_commands=%d",
            user,
            user.id if user else "?",
            len(self.guilds),
            len(self.tree.get_commands()),
        )

        self.log.info(
            "moderation config: jail_role=%s log_channel=%s warn_channel=%s dm=%s",
            moderation.JAIL_ROLE_ID or "UNSET",
            moderation.MOD_LOG_CHANNEL_ID or "UNSET",
            moderation.WARN_CHANNEL_ID or "UNSET",
            moderation.DM_ON_ACTION,
        )

        self.log.info(
            "activities config: enabled=%s count=%d interval=%ds",
            activities.ENABLED,
            len(activities.configured()),
            activities.interval_seconds(),
        )

        self.log.info(
            "autorole config: human=%s bot=%s",
            ", ".join(str(i) for i in autorole.configured_humans()) or "UNSET",
            ", ".join(str(i) for i in autorole.configured_bots()) or "UNSET",
        )

        self.log.info(
            "leveling config: enabled=%s rewards=%d stack=%s voice_xp=%d/min",
            leveling.ENABLED,
            len(leveling.configured_rewards()),
            leveling.STACK_ROLES,
            leveling.VOICE_XP_PER_MINUTE,
        )

        self.log.info(
            "boosts config: enabled=%s rewards=%d stack=%s remove_on_unboost=%s",
            boosts.ENABLED,
            len(boosts.configured_rewards()),
            boosts.STACK_BOOST_ROLES,
            boosts.REMOVE_ON_UNBOOST,
        )

        self.log.info(
            "quotas config: enabled=%s staff_roles=%d messages=%s/%d moderation=%s/%d period=%gh check=%02d:00 UTC dm=%s",
            quotas.ENABLED,
            len(quotas.configured_staff_roles()),
            "on" if quotas.MESSAGE_QUOTA_ENABLED else "off",
            quotas.MESSAGE_QUOTA_REQUIRED,
            "on" if quotas.MODERATION_QUOTA_ENABLED else "off",
            quotas.MODERATION_QUOTA_REQUIRED,
            quotas.PERIOD_HOURS,
            quotas.CHECK_HOUR_UTC,
            quotas.DM_ON_FAILURE,
        )

        self.log.info(
            "staff report config: enabled=%s channel=%s prize_role=%s weekday=%d hour=%02d UTC points=%d/%d",
            staff_report.ENABLED,
            staff_report.CHANNEL_ID or "UNSET",
            staff_report.STAFF_OF_WEEK_ROLE_ID or "UNSET",
            staff_report.REPORT_WEEKDAY,
            staff_report.REPORT_HOUR_UTC,
            staff_report.MESSAGE_POINTS,
            staff_report.MODERATION_POINTS,
        )

        self.log.info(
            "staff breaks config: enabled=%s role=%s max=%dd/month",
            break_settings.ENABLED,
            break_settings.ROLE_ID
            or f"auto ({break_settings.ROLE_NAME})",
            break_settings.MAX_DAYS_PER_MONTH,
        )

        self.log.info(
            "giveaways config: enabled=%s base_entries=%d role_bonuses=%d max_winners=%d",
            giveaways.ENABLED,
            giveaways.base_entries(),
            len(giveaways.configured_bonuses()),
            giveaways.MAX_WINNERS,
        )

        self.log.info(
            "counting config: enabled=%s channel=%s reaction=%s",
            counting.ENABLED,
            counting.CHANNEL_ID or "UNSET",
            counting.REACTION or "none",
        )

        self.log.info(
            "emoji-only config: enabled=%s channels=%d dm_warn=%s",
            emoji_only_settings.ENABLED,
            len(emoji_only_settings.configured_channels()),
            emoji_only_settings.WARN_IN_DM,
        )

        self.log.info(
            "tickets config: max_open=%d max_staff_roles=%d category=%s",
            tickets.MAX_OPEN_PER_USER,
            tickets.MAX_STAFF_ROLES,
            tickets.AUTO_CATEGORY_NAME,
        )

        self.log.info(
            "maintenance config: enabled=%s interval=%dd logs=%dd audit=%dd",
            maintenance_settings.ENABLED,
            maintenance_settings.INTERVAL_DAYS,
            maintenance_settings.LOG_RETENTION_DAYS,
            maintenance_settings.AUDIT_RETENTION_DAYS,
        )

        self.log.info(
            "staff apps config: enabled=%s auto_post=%s questions=%d/%d "
            "max_answer=%d",
            staff_app_settings.ENABLED,
            staff_app_settings.AUTO_POST,
            len(staff_app_settings.STAFF_QUESTIONS),
            len(staff_app_settings.SERVICE_QUESTIONS),
            staff_app_settings.MAX_ANSWER_LENGTH,
        )

        self.log.info(
            "service tickets config: enabled=%s vouch_channel=%s vouch_role=%s "
            "ratings_channel=%s report_channel=%s report=%d %02d:00 UTC",
            service.ENABLED,
            service.VOUCH_CHANNEL_ID or "UNSET",
            service.SERVICE_ROLE_ID or "UNSET",
            service.RATING_CHANNEL_ID or "UNSET",
            service.REPORT_CHANNEL_ID or service.RATING_CHANNEL_ID or "UNSET",
            service.REPORT_WEEKDAY,
            service.REPORT_HOUR_UTC,
        )

        self.log.info(
            "invite tracking config: enabled=%s channel=%s bots=%s",
            invites.ENABLED,
            invites.LOG_CHANNEL_ID or "UNSET",
            invites.TRACK_BOTS,
        )

        self.log.info(
            "anti-nuke config: enabled=%s default=%s window=%dm log=%s owner_dm=%s beast=%s",
            antinuke_settings.ENABLED,
            antinuke_settings.DEFAULT_GUILD_ENABLED,
            antinuke_settings.WINDOW_SECONDS // 60,
            antinuke_settings.SECURITY_LOG_CHANNEL_ID or "per-guild",
            antinuke_settings.OWNER_DM,
            antinuke_settings.BEAST.get("enabled", False),
        )

        if self.settings.sync_on_start and not self._synced:
            self._synced = True
            guild_id = (
                self.settings.dev_guild_id if self.settings.sync_scope == "guild" else None
            )
            try:
                result = await sync(self, guild_id=guild_id)
                if result.applied:
                    self.log.info("auto-sync pushed %d command(s)", result.synced)
            except Exception:
                self.log.exception("auto-sync failed; commands may be stale")

    async def on_command_error(self, ctx: commands.Context, error: commands.CommandError) -> None:
        if isinstance(error, commands.CommandNotFound):
            return

        original = getattr(error, "original", error)
        usage = self._usage_for(getattr(ctx.command, "name", None))

        if errors.is_user_error(original):
            self.log.info("rejected %s: %s", getattr(ctx.command, "name", "?"), original)
        else:
            self.log.error("prefix command %r failed", ctx.command, exc_info=original)

        try:
            body = errors.render(original, usage=usage)
            await ui.deliver(
                ctx,
                ui.error(body, title=errors.headline(original)),
                ephemeral=True,
            )
        except discord.HTTPException:
            pass

    def _usage_for(self, name: str | None) -> str | None:
        if not name:
            return None
        command = self.registry.get(name)
        return command.usage_line() if command is not None else None

    async def _on_app_command_error(
        self, interaction: discord.Interaction, error: app_commands.AppCommandError
    ) -> None:
        original = getattr(error, "original", error)

        if isinstance(original, app_commands.CommandNotFound):
            return

        usage = self._usage_for(getattr(interaction.command, "name", None))

        if errors.is_user_error(original):
            self.log.info(
                "rejected %s by %s: %s",
                getattr(interaction.command, "qualified_name", "?"),
                interaction.user.id,
                original,
            )
        else:
            self.log.error(
                "command %r failed in guild %s by %s",
                getattr(interaction.command, "qualified_name", "unknown"),
                interaction.guild_id,
                interaction.user.id,
                exc_info=original,
            )

        widget = ui.error(
            errors.render(original, usage=usage),
            title=errors.headline(original),
        )
        try:
            await ui.deliver(interaction, widget, ephemeral=True)
        except discord.HTTPException:
            pass
