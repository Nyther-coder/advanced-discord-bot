"""Anti-nuke defaults, exemptions, and protected permissions.

The per-guild switches, thresholds, punishments, whitelists, and state are
stored in the JSON store. This file holds the safe defaults and the IDs that
should never be touched, regardless of guild.

Set ``EXEMPT_USER_IDS`` and ``EXEMPT_ROLE_IDS`` to keep trusted people out of
every anti-nuke check. Per-trigger exemptions can be added at runtime with the
``?antinuke whitelist`` command.
"""

from __future__ import annotations

# Master switch for the feature module. Per-guild protection is still off until
# an administrator runs ``?antinuke enable``.
ENABLED = True

# New guilds start protected only after an administrator enables anti-nuke.
DEFAULT_GUILD_ENABLED = False

# Optional fallback security log. A per-guild channel can be set with
# ``?antinuke log_channel #channel``.
SECURITY_LOG_CHANNEL_ID = 0

# DM the server owner for warnings, punishments, and lockdowns.
OWNER_DM = True

# Always-exempt people and roles. Put IDs here, one per line.
EXEMPT_USER_IDS: tuple[int, ...] = ()
EXEMPT_ROLE_IDS: tuple[int, ...] = ()

# People/roles allowed to configure anti-nuke without being administrators.
SECURITY_ADMIN_USER_IDS: tuple[int, ...] = (1571105809687912554,)
SECURITY_ADMIN_ROLE_IDS: tuple[int, ...] = ()

# Rolling counter window.
WINDOW_SECONDS = 10 * 60

# Audit-log attribution.
AUDIT_LOOKBACK_SECONDS = 90
AUDIT_TOLERANCE_SECONDS = 20
AUDIT_RETRIES = 3
AUDIT_RETRY_DELAY = 0.6

# Webhook cleanup after a verified webhook-create action.
WEBHOOK_LOOKBACK_SECONDS = 5 * 60

# Restore resources deleted by a punished executor in this window.
RECOVERY_AUTO_WINDOW_SECONDS = 30 * 60
DELETED_RETENTION_DAYS = 90
ROLE_RESTORE_DAYS = 7
SNAPSHOT_LIMIT = 500
EMOJI_MAX_BYTES = 512 * 1024

# Snapshot emoji images are re-encoded as WebP. Emoji are already small, but
# one snapshot keeps every custom emoji and base64 in JSON inflates it by ~33%.
# This cuts the snapshot file by roughly 60% while still allowing a restore.
EMOJI_COMPRESSION = True
EMOJI_MAX_EDGE = 128
EMOJI_WEBP_QUALITY = 72
EMOJI_ANIMATED_QUALITY = 60

# Mention-spam policy.
MENTION_SPAM_EXEMPT_ADMINS = True

# Bot-add policy. The inviter is only punished when the bot cannot be
# neutralised and this is explicitly enabled.
BOT_ADD_PUNISH_INVITER = False

DANGEROUS_PERMISSIONS: tuple[str, ...] = (
    "administrator",
    "kick_members",
    "ban_members",
    "manage_channels",
    "manage_roles",
    "manage_guild",
    "manage_webhooks",
    "manage_messages",
    "manage_threads",
    "manage_nicknames",
)

LOCKDOWN_PERMISSIONS: tuple[str, ...] = (
    "administrator",
    "ban_members",
    "kick_members",
    "manage_channels",
    "manage_roles",
    "manage_guild",
    "manage_webhooks",
)

PUNISHMENTS: tuple[str, ...] = ("clear_roles", "kick", "ban")

# Count-based triggers. A guild inherits these until it changes them.
COUNT_TRIGGERS: dict[str, dict[str, object]] = {
    "ban": {"label": "Anti-Ban", "limit": 5, "punishment": "clear_roles", "enabled": True},
    "kick": {"label": "Anti-Kick", "limit": 5, "punishment": "clear_roles", "enabled": True},
    "channel_create": {
        "label": "Anti-Channel Create",
        "limit": 8,
        "punishment": "clear_roles",
        "enabled": True,
    },
    "channel_delete": {
        "label": "Anti-Channel Delete",
        "limit": 3,
        "punishment": "clear_roles",
        "enabled": True,
    },
    "role_create": {
        "label": "Anti-Role Create",
        "limit": 8,
        "punishment": "clear_roles",
        "enabled": True,
    },
    "role_delete": {
        "label": "Anti-Role Delete",
        "limit": 3,
        "punishment": "clear_roles",
        "enabled": True,
    },
    "mention_spam": {
        "label": "Anti-Mention Spam",
        "limit": 8,
        "punishment": "clear_roles",
        "enabled": True,
    },
}

# Instant triggers. ``limit`` is kept at 1 for a common command surface.
INSTANT_TRIGGERS: dict[str, dict[str, object]] = {
    "prune": {"label": "Anti-Prune", "punishment": "kick", "enabled": True},
    "admin_role": {
        "label": "Anti-Admin Role Assignment",
        "punishment": "clear_roles",
        "enabled": True,
    },
    "role_permissions": {
        "label": "Anti-Role Permission Change",
        "punishment": "clear_roles",
        "enabled": True,
    },
    "bot_add": {"label": "Anti-Bot Add", "punishment": "clear_roles", "enabled": True},
    "webhook_create": {
        "label": "Anti-Webhook Creation",
        "punishment": "clear_roles",
        "enabled": True,
    },
    "vanity_url": {
        "label": "Anti-Vanity URL Change",
        "punishment": "clear_roles",
        "enabled": True,
    },
    "server_name": {
        "label": "Anti-Server Rename",
        "punishment": "clear_roles",
        "enabled": True,
    },
    "server_icon": {
        "label": "Anti-Server Icon Change",
        "punishment": "clear_roles",
        "enabled": True,
    },
    "channel_rename": {
        "label": "Anti-Channel Rename",
        "punishment": "clear_roles",
        "enabled": True,
    },
    "role_rename": {
        "label": "Anti-Role Rename",
        "punishment": "clear_roles",
        "enabled": True,
    },
    "emoji_rename": {
        "label": "Anti-Emoji Rename",
        "punishment": "clear_roles",
        "enabled": True,
    },
    "emoji_delete": {
        "label": "Anti-Emoji Delete",
        "punishment": "clear_roles",
        "enabled": True,
    },
    "invite_delete": {
        "label": "Anti-Invite Delete",
        "punishment": "clear_roles",
        "enabled": True,
    },
}

BEAST: dict[str, object] = {
    "enabled": False,
    "threshold": 100,
    "punishment": "clear_roles",
    "duration_seconds": 90 * 60,
    "decay_per_hour": 25,
    "points": {
        "ban": 25,
        "kick": 20,
        "channel_create": 6,
        "channel_delete": 25,
        "role_create": 6,
        "role_delete": 25,
        "mention_spam": 5,
        "prune": 30,
        "admin_role": 30,
        "role_permissions": 30,
        "bot_add": 20,
        "webhook_create": 15,
        "vanity_url": 20,
        "server_name": 15,
        "server_icon": 15,
        "channel_rename": 5,
        "role_rename": 5,
        "emoji_rename": 5,
        "emoji_delete": 10,
        "invite_delete": 10,
    },
}


def trigger_specs() -> dict[str, dict[str, object]]:
    """Every trigger name with its static defaults."""
    merged: dict[str, dict[str, object]] = {}
    for key, spec in COUNT_TRIGGERS.items():
        merged[key] = {**spec, "kind": "count"}
    for key, spec in INSTANT_TRIGGERS.items():
        merged[key] = {**spec, "kind": "instant"}
    return merged


def trigger_labels() -> dict[str, str]:
    return {
        key: str(spec["label"])
        for key, spec in trigger_specs().items()
    }
