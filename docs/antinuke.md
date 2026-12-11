# Anti-Nuke setup and operation

The anti-nuke module is a separate, modular feature under `bot/lib/antinuke/` with its Discord event bridge in `bot/events/antinuke.py`. It is disabled per guild until an authorized administrator runs the enable command.

## Required Discord setup

### Gateway intents

The bot requests:

- **Server Members** (`members`) — role changes, joins, leaves, and member lookup.
- **Message Content** (`message_content`) — only used to detect `@everyone` and `@here` mention spam.
- **Guild Moderation** (`moderation`, enabled by `discord.Intents.default()`) — audit-log entry events, bans, and prunes.
- **Guilds**, **Guild Messages**, **Guild Emojis and Stickers**, **Guild Invites**, **Guild Webhooks** — already part of the default intent set.

Enable **Server Members** and **Message Content** in the Discord Developer Portal before inviting the bot.

### Bot permissions

Grant these in the anti-nuke role or the bot's managed role:

- **View Audit Log** — required for executor attribution. Without it, no one is punished.
- **Manage Roles** — clear roles, assign/remove dangerous roles, lockdown, role recovery.
- **Kick Members** and **Ban Members** — kick/ban punishments.
- **Manage Channels** — channel creation/deletion detection and recovery.
- **Manage Webhooks** — delete recently created unsafe webhooks.
- **Manage Messages** — pruning detection and message cleanup where needed.
- **Manage Expressions** (or **Manage Emojis and Stickers**) — emoji recovery.
- **Send Messages** — security log delivery.
- **Read Message History** — reading the security log channel if needed.

Place the bot's highest role **above** every role and member it must manage. Discord does not allow the bot to punish the owner, itself, or anyone whose highest role is equal to or above the bot's top role. Those people are reported as unmanageable and are not guessed at.

### Security log

Set a per-guild channel with:

```text
?antinuke log_channel #security
```

If no channel is set, actions are decided normally but security cards are skipped. Owner DMs are controlled by `OWNER_DM` in `bot/config/antinuke.py`.

## Configuration

Static defaults and global allowlists live in `bot/config/antinuke.py`:

```python
ENABLED = True
DEFAULT_GUILD_ENABLED = False
EXEMPT_USER_IDS = (123456789012345678,)
EXEMPT_ROLE_IDS = (987654321098765432,)
SECURITY_ADMIN_USER_IDS = ()
SECURITY_ADMIN_ROLE_IDS = ()
```

`EXEMPT_USER_IDS` and `EXEMPT_ROLE_IDS` are always exempt from every trigger. Per-trigger exemptions are managed at runtime and exempt only that trigger.

Per-guild settings are persisted in the JSON store under `data/store/security__antinuke*.json`. A restart preserves toggles, thresholds, punishments, allowlists, counters, incidents, Beast Mode state, lockdown snapshots, and recovery records.

## Commands

All of these are hybrid commands (prefix and slash):

```text
?antinuke status
?antinuke setup
?antinuke enable
?antinuke disable
?antinuke toggle
?antinuke trigger on <trigger> | trigger off <trigger>
?antinuke limit <trigger> <1-100>
?antinuke punishment <trigger> <clear_roles|kick|ban>
?antinuke whitelist add user <id> [trigger]
?antinuke whitelist add role <id> [trigger]
?antinuke whitelist remove user <id> [trigger]
?antinuke whitelist remove role <id> [trigger]
?antinuke whitelist list
?antinuke log_channel <channel-id>
?antinuke trust_bot <bot-id>
?antinuke restore_roles <member-id>
?antinuke test <trigger> [member-id]
?antinuke logs [trigger-or-executor-id]
```

```text
?beastmode status
?beastmode configure enable|disable
?beastmode configure threshold <points>
?beastmode configure duration <minutes>
?beastmode configure decay <points-per-hour>
?beastmode configure punishment <clear_roles|kick|ban>
?beastmode configure points <trigger> <points>
?beastmode simulate [trigger|points] [points]
?beastmode deactivate
```

```text
?emergency status
?emergency lockdown [reason]
?emergency restore [reason]
```

```text
?recovery status
?recovery enable
?recovery disable
?recovery auto_on
?recovery auto_off
?recovery snapshot
?recovery recently_deleted
?recovery preview <record-prefix>
?recovery restore <record-prefix>
?recovery backup_list
?recovery backup_restore
```

`restore_roles` returns roles saved by the last Clear Roles punishment for that member within 7 days. Dangerous roles are not restored automatically; the command is the explicit authorized action.

## Triggers

Count-based, rolling 10-minute window per executor and per action:

- Anti-Ban: 5
- Anti-Kick: 5
- Anti-Channel Create: 8
- Anti-Channel Delete: 3
- Anti-Role Create: 8
- Anti-Role Delete: 3
- Anti-Mention Spam: 8 (`@everyone`/`@here`; each message counts once)

Instant, one verified action is enough:

- Anti-Prune
- Anti-Admin Role Assignment
- Anti-Role Permission Change
- Anti-Bot Add
- Anti-Webhook Creation
- Anti-Vanity URL Change
- Anti-Server Rename
- Anti-Server Icon Change
- Anti-Channel Rename
- Anti-Role Rename
- Anti-Emoji Rename
- Anti-Emoji Delete
- Anti-Invite Delete

Every trigger has its own enable switch, threshold where applicable, and punishment. Every verified action is checked against global, role, and per-trigger exemptions. The action that reaches the limit is the one punished; earlier actions are recorded and a warning is sent one action before the limit.

## Attribution

Every event is matched to an audit-log entry by action type, target ID (or invite code), and a narrow time window around the event. The resolver retries with a short bounded delay for audit-log propagation, consumes each entry once, and refuses to punish when no reliable match is found. Attribution failures are written to the security log and sent to the owner; no guessed user is punished.

## Beast Mode

Beast Mode is a guild-wide threat score. Verified, non-exempt actions add configurable points. When the score reaches the threshold, subsequent risky actions are punished immediately for the configured duration. Points decay hourly. `?beastmode simulate` is a read-only simulation; it does not punish or modify counters.

Beast Mode is off by default. Configure it only after choosing point values that match your server.

## Emergency lockdown

`?emergency lockdown` saves each manageable role's original permission value, then removes Administrator, Ban Members, Kick Members, Manage Channels, Manage Roles, Manage Guild, and Manage Webhooks. Roles above the bot's top role, managed roles, the default role, and the bot's own roles are skipped and reported.

`?emergency restore` re-adds only the permission bits removed by that lockdown, preserving unrelated permission changes made afterward. State survives restart. Both actions are written to the security log and DMed to the owner.

## Recovery

Recovery is separately disabled until `?recovery enable`. Once enabled:

- Before a verified channel, role, or emoji deletion is processed, its metadata is stored durably. Channels include type, name, topic, position, parent, NSFW, slowmode, and overwrites. Roles include permissions, colour, hoist, mentionable, and position. Emoji image bytes are captured when Discord permits and the file is within the configured size limit.
- `?recovery snapshot` stores a baseline of current roles, channels, and custom emojis.
- With `?recovery auto_on`, punishing an executor restores eligible resources that the same executor deleted in the preceding 30 minutes.
- `?recovery recently_deleted`, `preview`, and `restore` provide the manual workflow.
- `?recovery backup_list` and `backup_restore` work from the baseline snapshot and only recreate items that are currently missing.

Recovery never restores messages, original Discord IDs, invite codes, webhook tokens, or message history. Recreated channels, roles, and emojis get new IDs. An emoji whose image bytes were not captured cannot be faithfully recreated.

## Safe staging test

Use a private test guild, not production:

1. Give the bot the permissions above and move its role near the top.
2. Set `?antinuke log_channel #security`, then `?antinuke enable`.
3. Lower Anti-Channel Delete to 3: `?antinuke limit channel_delete 3`.
4. Create two throwaway channels, then delete them. The second deletion should warn; the third should punish and log one incident.
5. Restore the test executor's roles with `?antinuke restore_roles <id>`.
6. Test owner exemption by trying the same action as the owner; confirm the log says the owner is exempt.
7. Add a test role to `?antinuke whitelist add role <id>` and confirm its members are ignored with a reason.
8. Test `?antinuke test channel_delete <id>`; confirm it writes no counters or incidents.
9. Enable recovery, delete a throwaway channel, then use `?recovery recently_deleted`, `preview`, and `restore`.
10. Test lockdown on a test role with a harmless extra permission. Restore and compare the role's permissions before and after.
11. Test kick/ban failures with a member above the bot's role; confirm the security log reports the failure honestly and no success is claimed.
12. Restart the bot and confirm the enabled state, thresholds, allowlists, counters, Beast Mode score, lockdown snapshot, and recovery records persist.

Discord's UI and audit-log propagation can lag by a few seconds. The resolver retries, but a test that deletes and immediately checks may need a short wait.

## Operational notes

- The bot's singleton lock (`data/bot.lock`) prevents two local bot processes from writing the same store. The JSON store uses atomic replacement per write.
- Audit-log reads require View Audit Log. If the permission is missing, affected detections are degraded and the owner is told through attribution-failure cards.
- A missing audit-log entry never causes a guess. The action is left unpunished and recorded.
- Punishment, logging, and recovery are separate steps. A failed punishment does not stop logging or recovery, and a failed recovery does not stop punishment.
