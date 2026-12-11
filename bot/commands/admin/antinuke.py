from __future__ import annotations

import re
import time

import discord
from discord.ext import commands

from bot.config import antinuke as settings
from bot.config import theme
from bot.core.command import Choice, Command, Param
from bot.lib import emoji, ui
from bot.lib.antinuke import book as book_lib
from bot.lib.antinuke import counters, incidents, policy, punish, spec
from bot.lib.ctx import bot_of, user_of

E = emoji.E

ACTIONS = (
    Choice(name="Status", value="status"),
    Choice(name="Setup checklist", value="setup"),
    Choice(name="Enable", value="enable"),
    Choice(name="Disable", value="disable"),
    Choice(name="Toggle", value="toggle"),
    Choice(name="Trigger on/off", value="trigger"),
    Choice(name="Set limit", value="limit"),
    Choice(name="Set punishment", value="punishment"),
    Choice(name="Whitelist", value="whitelist"),
    Choice(name="Set log channel", value="log_channel"),
    Choice(name="Trust bot", value="trust_bot"),
    Choice(name="Restore roles", value="restore_roles"),
    Choice(name="Test a trigger", value="test"),
    Choice(name="Recent incidents", value="logs"),
)

COMMAND = Command(
    name="antinuke",
    category="admin",
    icon="shield",
    description="Configure and inspect the anti-nuke protection system.",
    usage="antinuke <status|setup|enable|disable|toggle|trigger|limit|punishment|whitelist|log_channel|trust_bot|restore_roles|test|logs> [arguments]",
    examples=[
        "?antinuke status",
        "?antinuke enable",
        "?antinuke disable",
        "?antinuke limit channel_delete 3",
        "?antinuke punishment ban ban",
        "?antinuke trigger off mention_spam",
        "?antinuke whitelist add user 123456789012345678",
        "?antinuke whitelist add role 123456789012345678 ban",
        "?antinuke whitelist remove user 123456789012345678",
        "?antinuke whitelist list",
        "?antinuke log_channel 123456789012345678",
        "?antinuke test channel_delete 123456789012345678",
        "?antinuke restore_roles 123456789012345678",
        "/antinuke action:status",
    ],
    params=(
        Param(
            name="action",
            description="What to change or inspect.",
            type="string",
            required=True,
            choices=ACTIONS,
        ),
        Param(
            name="arguments",
            description="Extra words for the action, e.g. 'channel_delete 3'.",
            type="string",
            required=False,
        ),
    ),
    cooldown=3,
    guild_only=True,
)


def _member(target) -> discord.Member | None:
    user = user_of(target)
    guild = target.guild
    if isinstance(user, discord.Member):
        return user
    return guild.get_member(user.id) if guild is not None else None


def _authorized(target, guild: discord.Guild) -> bool:
    member = _member(target)
    return member is not None and policy.is_authorized(member, guild)


def _channel_text(guild: discord.Guild, channel_id: int) -> str:
    if not channel_id:
        return "not set"
    channel = guild.get_channel(channel_id)
    return channel.mention if channel is not None else f"`{channel_id}`"


def _raw_arguments(target, arguments: str) -> str:
    if not isinstance(target, commands.Context):
        return (arguments or "").strip()
    content = target.message.content or ""
    prefix = target.prefix or ""
    if prefix and content.startswith(prefix):
        content = content[len(prefix) :]
    invoked = target.invoked_with or ""
    if invoked and content.lower().startswith(invoked.lower()):
        content = content[len(invoked) :]
    content = content.strip()
    parts = content.split(maxsplit=1)
    return parts[1].strip() if len(parts) > 1 else ""


def _digits(token: str) -> int:
    match = re.search(r"\d{15,25}", token)
    return int(match.group(0)) if match else 0


def _find_member(guild: discord.Guild, token: str) -> discord.Member | None:
    token = token.strip()
    if not token:
        return None
    found = _digits(token)
    if found:
        return guild.get_member(found)
    name = token.lstrip("@")
    return guild.get_member_named(name)


def _find_role(guild: discord.Guild, token: str) -> discord.Role | None:
    token = token.strip()
    found = _digits(token)
    if found:
        return guild.get_role(found)
    return discord.utils.get(guild.roles, name=token.lstrip("@"))


def _find_channel(guild: discord.Guild, token: str) -> discord.abc.GuildChannel | None:
    token = token.strip()
    found = _digits(token)
    if found:
        return guild.get_channel(found)
    return discord.utils.get(guild.channels, name=token.lstrip("#"))


def _trigger_rows(config: dict) -> tuple[str, str]:
    count_rows: list[str] = []
    instant_rows: list[str] = []
    for info in sorted(spec.triggers(), key=lambda item: item.label):
        key = info.key
        item = config["triggers"][key]
        mark = E.check if item.get("enabled") else E.cross
        punishment = str(item.get("punishment", "clear_roles")).replace("_", " ")
        if info.kind == "count":
            count_rows.append(
                f"{mark} **{info.label}** · {item.get('limit')}/10m · {punishment}"
            )
        else:
            instant_rows.append(f"{mark} **{info.label}** · {punishment}")
    return (
        "\n".join(count_rows) or "No count triggers.",
        "\n".join(instant_rows) or "No instant triggers.",
    )


def _status_card(bot: discord.Client, guild: discord.Guild, config: dict) -> ui.Widget:
    health = policy.health(guild, bot)
    count_rows, instant_rows = _trigger_rows(config)
    enabled = sum(1 for item in config["triggers"].values() if item.get("enabled"))
    missing = health["missing"]
    health_line = "healthy" if not missing else f"missing: {', '.join(missing)}"
    lockdown = config["lockdown"]
    beast = config["beast"]
    recovery_config = config["recovery"]
    exemption_line = (
        f"users **{len(config['exempt_users'])}** · "
        f"roles **{len(config['exempt_roles'])}**"
    )
    body = (
        f"Protection is **{'on' if config['enabled'] else 'off'}**.\n"
        f"{enabled}/{len(config['triggers'])} triggers enabled · "
        f"security log {_channel_text(guild, int(config['log_channel_id']))}"
    )
    sections = (
        (f"{E.shield} Count triggers", count_rows),
        (f"{E.bolt} Instant triggers", instant_rows),
        (
            f"{E.gear} Health",
            "\n".join(
                [
                    ui.row("check", "Permissions", health_line),
                    ui.row("tag", "My top role", f"position {health['top_role']}"),
                    ui.row("user", "Exemptions", exemption_line),
                    ui.row(
                        "fire",
                        "Beast Mode",
                        (
                            f"{'on' if beast.get('enabled') else 'off'} · "
                            f"{float(beast.get('score', 0)):.0f}/{beast.get('threshold')}"
                        ),
                    ),
                    ui.row(
                        "refresh",
                        "Recovery",
                        "on" if recovery_config.get("enabled") else "off",
                    ),
                    ui.row(
                        "locked",
                        "Lockdown",
                        "ACTIVE" if lockdown.get("active") else "off",
                    ),
                ]
            ),
        ),
    )
    return ui.card(
        title=f"{E.shield} Anti-Nuke",
        body=body,
        sections=sections,
        footer="?antinuke whitelist list · ?antinuke test · ?antinuke logs",
        accent=theme.SUCCESS if config["enabled"] else theme.MUTED,
    )


def _setup_card(bot: discord.Client, guild: discord.Guild, config: dict) -> ui.Widget:
    health = policy.health(guild, bot)
    missing = health["missing"]
    steps = [
        f"{E.check if not missing else E.warn} **Permissions** — "
        + ("all required permissions are present" if not missing else "missing: " + ", ".join(missing)),
        f"{E.check if config['log_channel_id'] else E.warn} **Security log** — "
        + ("set" if config["log_channel_id"] else "not set; use `?antinuke log_channel`"),
        f"{E.check if health['can_manage'] else E.warn} **Role position** — "
        + (
            f"top role position {health['top_role']}"
            if health["can_manage"]
            else "move my role above the roles I must manage"
        ),
        f"{E.check if config['enabled'] else E.warn} **Protection** — "
        + ("enabled" if config["enabled"] else "disabled; run `?antinuke enable`"),
        f"{E.info} **Whitelist** — global users "
        f"**{len(settings.EXEMPT_USER_IDS)}** + server users "
        f"**{len(config['exempt_users'])}**, roles "
        f"**{len(settings.EXEMPT_ROLE_IDS)}** + **{len(config['exempt_roles'])}**",
        f"{E.fire} **Beast Mode** — "
        + ("on" if config["beast"].get("enabled") else "off (optional)"),
        f"{E.refresh} **Recovery** — "
        + ("on" if config["recovery"].get("enabled") else "off (optional)"),
    ]
    return ui.card(
        title=f"{E.shield} Anti-Nuke setup",
        body=(
            "Enable only after checking the audit log and role position. "
            "No one is punished by a test card."
        ),
        sections=(
            (f"{E.gear} Checklist", "\n".join(steps)),
            (
                f"{E.warn} Safe order",
                "\n".join(
                    [
                        ui.bullet("Invite with Server Members and Message Content intents."),
                        ui.bullet("Grant View Audit Log and move my role above target roles."),
                        ui.bullet("Set the security log channel."),
                        ui.bullet("Run `?antinuke test channel_delete` before enabling."),
                        ui.bullet("Enable, then tune limits and punishments per trigger."),
                    ]
                ),
            ),
        ),
        footer="Full guide: docs/antinuke.md · ?antinuke status",
        accent=theme.SUCCESS if config["enabled"] else theme.WARNING,
    )


def _whitelist_card(guild: discord.Guild, config: dict) -> ui.Widget:
    users = [f"{E.check} <@{value}> `{value}`" for value in settings.EXEMPT_USER_IDS]
    roles = [f"{E.check} <@&{value}> `{value}`" for value in settings.EXEMPT_ROLE_IDS]
    users.extend(f"{E.check} <@{value}> `{value}`" for value in config["exempt_users"])
    roles.extend(f"{E.check} <@&{value}> `{value}`" for value in config["exempt_roles"])
    per_trigger: list[str] = []
    for info in sorted(spec.triggers(), key=lambda item: item.label):
        key = info.key
        item = config["triggers"][key]
        found = [
            *[f"<@{value}>" for value in item.get("exempt_users", ())],
            *[f"<@&{value}>" for value in item.get("exempt_roles", ())],
        ]
        if found:
            per_trigger.append(f"{E.check} **{info.label}** · {', '.join(found)}")
    if not users:
        users = [ui.bullet("No global user exemptions.")]
    if not roles:
        roles = [ui.bullet("No global role exemptions.")]
    if not per_trigger:
        per_trigger = [ui.bullet("No per-trigger exemptions.")]
    return ui.card(
        title=f"{E.shield} Anti-Nuke whitelist",
        body="Exempt people are logged and never punished.",
        sections=(
            (f"{E.user} Users", "\n".join(users)),
            (f"{E.tag} Roles", "\n".join(roles)),
            (f"{E.bolt} Per trigger", "\n".join(per_trigger)),
        ),
        footer="Config IDs are always exempt and cannot be removed here.",
        accent=theme.ACCENT,
    )


def _incidents_card(records: list[dict]) -> ui.Widget:
    if not records:
        return ui.card(
            title=f"{E.shield} Anti-Nuke incidents",
            body="No incidents recorded yet.",
            accent=theme.MUTED,
        )
    rows: list[str] = []
    for record in records:
        when = int(float(record.get("created_at", 0) or 0))
        executor = int(record.get("executor_id", 0) or 0)
        result = str(record.get("result", "pending"))
        rows.append(
            f"{E.warn} **{record.get('label', record.get('trigger'))}** · "
            f"<@{executor}> · <t:{when}:R>\n-# {result}"
        )
    return ui.card(
        title=f"{E.shield} Anti-Nuke incidents",
        body="\n".join(rows),
        footer="Use ?antinuke restore_roles <user id> to return saved roles.",
        accent=theme.WARNING,
    )


async def _whitelist(
    target,
    book,
    guild: discord.Guild,
    tokens: list[str],
) -> None:
    if not tokens or tokens[0].lower() == "list":
        await ui.deliver(target, _whitelist_card(guild, book.config(guild.id)), ephemeral=True)
        return
    if len(tokens) < 3:
        await ui.deliver(
            target,
            ui.error(
                "Use `whitelist add user <id> [trigger]` or "
                "`whitelist add role <id> [trigger]`.",
                title="Whitelist arguments",
            ),
            ephemeral=True,
        )
        return

    sub, kind, raw_target = tokens[0].lower(), tokens[1].lower(), tokens[2]
    trigger = tokens[3].lower() if len(tokens) > 3 else ""
    if sub not in {"add", "remove"}:
        await ui.deliver(
            target,
            ui.error("Use `whitelist add`, `whitelist remove`, or `whitelist list`.", title="Whitelist action"),
            ephemeral=True,
        )
        return
    if kind not in {"user", "role"}:
        await ui.deliver(
            target,
            ui.error("Pick `user` or `role`.", title="Whitelist kind"),
            ephemeral=True,
        )
        return
    if trigger and trigger not in settings.trigger_specs():
        await ui.deliver(
            target,
            ui.error("Unknown trigger.", title="Unknown trigger"),
            ephemeral=True,
        )
        return

    if kind == "user":
        member = _find_member(guild, raw_target)
        target_id = member.id if member is not None else _digits(raw_target)
        label = f"<@{target_id}>" if target_id else raw_target
    else:
        role = _find_role(guild, raw_target)
        target_id = role.id if role is not None else _digits(raw_target)
        label = f"<@&{target_id}>" if target_id else raw_target
    if not target_id:
        await ui.deliver(
            target,
            ui.error("Could not read that member or role. Use an ID or mention.", title="Not found"),
            ephemeral=True,
        )
        return

    if sub == "add":
        problem = book.add_exemption(guild.id, kind, target_id, trigger=trigger or None)
        if problem:
            await ui.deliver(target, ui.notice(problem, title="Not added"), ephemeral=True)
            return
        scope = f" for **{spec.trigger_label(trigger)}**" if trigger else " globally"
        await ui.deliver(
            target,
            ui.success(f"{label} is now exempt{scope}.", title="Whitelist updated"),
            ephemeral=True,
        )
        return

    problem = book.remove_exemption(guild.id, kind, target_id, trigger=trigger or None)
    if problem:
        if target_id in settings.EXEMPT_USER_IDS or target_id in settings.EXEMPT_ROLE_IDS:
            problem += " Remove it from `bot/config/antinuke.py` instead."
        await ui.deliver(target, ui.notice(problem, title="Not removed"), ephemeral=True)
        return
    scope = f" for **{spec.trigger_label(trigger)}**" if trigger else " globally"
    await ui.deliver(
        target,
        ui.success(f"{label} is no longer exempt{scope}.", title="Whitelist updated"),
        ephemeral=True,
    )


async def _test(
    target,
    bot,
    guild: discord.Guild,
    tokens: list[str],
) -> None:
    if not tokens or tokens[0] not in settings.trigger_specs():
        await ui.deliver(
            target,
            ui.error("Use `test <trigger> [user id]`.", title="Trigger missing"),
            ephemeral=True,
        )
        return
    trigger = tokens[0]
    member = _find_member(guild, tokens[1]) if len(tokens) > 1 else _member(target)
    if member is None:
        member = _member(target)
    if member is None:
        await ui.deliver(target, ui.error("Could not resolve the member.", title="Member missing"), ephemeral=True)
        return

    book = book_lib.book(bot)
    config = book.config(guild.id)
    info = next(item for item in spec.triggers() if item.key == trigger)
    item = config["triggers"][trigger]
    exemption = policy.is_exempt(
        guild,
        bot,
        config,
        trigger,
        member.id,
        mention_admin=trigger == "mention_spam",
    )
    rows = [
        ui.row("bolt", "Kind", info.kind),
        ui.row("check", "Enabled", "yes" if item.get("enabled") else "no"),
        ui.row("shield", "Punishment", str(item.get("punishment", "clear_roles"))),
        ui.row(
            "number",
            "Threshold",
            f"{item.get('limit')}/10m" if info.kind == "count" else "instant",
        ),
        ui.row(
            "user",
            "Exempt",
            f"{'yes' if exemption.exempt else 'no'} — {exemption.reason or 'not exempt'}",
        ),
        ui.row("tag", "Manageable", "yes" if exemption.manageable else "no"),
    ]
    if info.kind == "count":
        current = counters.current(
            book.store,
            guild.id,
            trigger,
            member.id,
            window=settings.WINDOW_SECONDS,
            now=time.time(),
        )
        rows.append(ui.row("clock", "Current count", f"{current}/{item.get('limit')}"))
    await ui.deliver(
        target,
        ui.card(
            title=f"{E.shield} Anti-Nuke test",
            body="Safe simulation — nothing was changed or punished.",
            sections=((f"{E.bolt} {info.label}", "\n".join(rows)),),
            footer="No counters, incidents, or Discord state were written.",
            accent=theme.ACCENT,
        ),
        ephemeral=True,
    )


async def execute(
    target: discord.Interaction | commands.Context,
    action: str,
    arguments: str = "",
) -> None:
    guild = target.guild
    if guild is None:
        await ui.deliver(target, ui.error("Use this inside a server.", title="Server only"), ephemeral=True)
        return
    if not _authorized(target, guild):
        await ui.deliver(
            target,
            ui.error(
                "Only the server owner, administrators, or configured security admins can do that.",
                title="Not allowed",
            ),
            ephemeral=True,
        )
        return

    bot = bot_of(target)
    book = book_lib.book(bot)
    raw = _raw_arguments(target, arguments)
    tokens = raw.split()
    chosen = (action or "status").strip().lower()
    if tokens and tokens[0].lower() == chosen:
        tokens = tokens[1:]

    if chosen == "status":
        await ui.deliver(target, _status_card(bot, guild, book.config(guild.id)), ephemeral=True)
        return

    if chosen == "setup":
        await ui.deliver(target, _setup_card(bot, guild, book.config(guild.id)), ephemeral=True)
        return

    if chosen == "toggle":
        enabled = not book.enabled(guild.id)
        book.set_enabled(guild.id, enabled)
        await ui.deliver(
            target,
            ui.success(
                f"Anti-Nuke is now **{'on' if enabled else 'off'}**.",
                title=f"Anti-Nuke {'enabled' if enabled else 'disabled'}",
            ),
            ephemeral=True,
        )
        return

    if chosen in {"enable", "disable"}:
        book.set_enabled(guild.id, chosen == "enable")
        enabled = chosen == "enable"
        await ui.deliver(
            target,
            ui.success(
                f"Anti-Nuke is now **{'on' if enabled else 'off'}**.\n"
                + (
                    "Dangerous actions will now be counted and punished."
                    if enabled
                    else "Detection stays quiet until you enable it again."
                ),
                title=f"Anti-Nuke {'enabled' if enabled else 'disabled'}",
            ),
            ephemeral=True,
        )
        return

    if chosen == "logs":
        records = incidents.recent(book.store, guild.id, 50)
        if tokens:
            needle = tokens[0].lower()
            records = [
                record
                for record in records
                if needle
                in " ".join(
                    str(record.get(key, ""))
                    for key in ("trigger", "label", "executor_id", "result")
                ).lower()
            ]
        await ui.deliver(
            target,
            _incidents_card(records[:10]),
            ephemeral=True,
        )
        return

    if chosen == "whitelist":
        await _whitelist(target, book, guild, tokens)
        return

    if chosen == "test":
        await _test(target, bot, guild, tokens)
        return

    if chosen == "log_channel":
        channel = _find_channel(guild, tokens[0]) if tokens else None
        if channel is None or not isinstance(channel, discord.TextChannel):
            await ui.deliver(
                target,
                ui.error("Give a text channel ID or mention.", title="Channel missing"),
                ephemeral=True,
            )
            return
        book.set_log_channel(guild.id, channel.id)
        await ui.deliver(
            target,
            ui.success(f"Security cards will go to {channel.mention}.", title="Security log set"),
            ephemeral=True,
        )
        return

    if chosen == "trust_bot":
        if not tokens:
            await ui.deliver(target, ui.error("Give the bot's user ID.", title="Bot missing"), ephemeral=True)
            return
        found = _digits(tokens[0])
        member = guild.get_member(found) if found else None
        if member is None or not member.bot:
            await ui.deliver(target, ui.error("Mention a bot account in this server.", title="Not a bot"), ephemeral=True)
            return
        book.trust_bot(guild.id, member.id)
        await ui.deliver(
            target,
            ui.success(
                f"{member.mention} is now trusted. Its dangerous permissions will not be neutralised.",
                title="Bot trusted",
            ),
            ephemeral=True,
        )
        return

    if chosen == "restore_roles":
        member = _find_member(guild, tokens[0]) if tokens else None
        if member is None:
            await ui.deliver(
                target,
                ui.error("Give the member's ID or mention.", title="Member missing"),
                ephemeral=True,
            )
            return
        record = incidents.latest_for_user(
            book.store,
            guild.id,
            member.id,
            within_seconds=settings.ROLE_RESTORE_DAYS * 86400,
            require_roles=True,
        )
        if record is None or not record.get("removed_roles"):
            await ui.deliver(
                target,
                ui.notice(
                    "No saved role removal was found for that member in the last "
                    f"{settings.ROLE_RESTORE_DAYS} days.",
                    title="Nothing to restore",
                ),
                ephemeral=True,
            )
            return
        added, failed = await punish.restore_roles(
            guild,
            bot,
            member.id,
            list(record.get("removed_roles", [])),
        )
        body = f"Added **{len(added)}** role(s)."
        if failed:
            body += f" Could not add: {', '.join(failed[:5])}."
        await ui.deliver(target, ui.success(body, title="Roles restored"), ephemeral=True)
        return

    if not tokens:
        await ui.deliver(
            target,
            ui.error("This action needs a trigger. Use `?antinuke status` for names.", title="Trigger missing"),
            ephemeral=True,
        )
        return

    sub = tokens[0].lower()
    if chosen == "trigger":
        if sub not in {"on", "off"} or len(tokens) < 2:
            await ui.deliver(
                target,
                ui.error("Use `trigger on <trigger>` or `trigger off <trigger>`.", title="Trigger action"),
                ephemeral=True,
            )
            return
        trigger = tokens[1].lower()
        if trigger not in settings.trigger_specs():
            await ui.deliver(target, ui.error("Unknown trigger.", title="Unknown trigger"), ephemeral=True)
            return
        book.set_trigger(guild.id, trigger, enabled=sub == "on")
        await ui.deliver(
            target,
            ui.success(
                f"**{spec.trigger_label(trigger)}** is now **{sub}**.",
                title="Trigger updated",
            ),
            ephemeral=True,
        )
        return

    trigger = sub
    if trigger not in settings.trigger_specs():
        await ui.deliver(target, ui.error("Unknown trigger.", title="Unknown trigger"), ephemeral=True)
        return

    if chosen == "limit":
        if spec.trigger_kind(trigger) != "count":
            await ui.deliver(
                target,
                ui.notice(
                    f"**{spec.trigger_label(trigger)}** is instant and has no threshold.",
                    title="Instant trigger",
                ),
                ephemeral=True,
            )
            return
        try:
            value = int(tokens[1])
        except (IndexError, ValueError):
            value = 0
        if not 1 <= value <= 100:
            await ui.deliver(
                target,
                ui.error("Give a threshold between 1 and 100.", title="Threshold needed"),
                ephemeral=True,
            )
            return
        book.set_trigger(guild.id, trigger, limit=value)
        await ui.deliver(
            target,
            ui.success(
                f"**{spec.trigger_label(trigger)}** now triggers at **{value}** actions in 10 minutes.",
                title="Threshold updated",
            ),
            ephemeral=True,
        )
        return

    if chosen == "punishment":
        selected = tokens[1].lower() if len(tokens) > 1 else ""
        if selected not in settings.PUNISHMENTS:
            await ui.deliver(
                target,
                ui.error("Choose `clear_roles`, `kick`, or `ban`.", title="Punishment needed"),
                ephemeral=True,
            )
            return
        book.set_trigger(guild.id, trigger, punishment=selected)
        await ui.deliver(
            target,
            ui.success(
                f"**{spec.trigger_label(trigger)}** now uses **{selected.replace('_', ' ')}**.",
                title="Punishment updated",
            ),
            ephemeral=True,
        )
        return

    await ui.deliver(
        target,
        ui.error(
            "Unknown action. Use `?antinuke status` to see the available options.",
            title="Unknown action",
        ),
        ephemeral=True,
    )
