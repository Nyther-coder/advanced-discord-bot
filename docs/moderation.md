# Moderation history

Warnings and every logged moderation action now have stable identifiers that
survive restarts and deleted log messages.

## Case numbers

Every call to the mod log allocates the next **case number for the guild** and
writes a small record to the store *before* it touches the log channel. The log
card footer shows `case #N`, and the record is kept even when:

- `MOD_LOG_CHANNEL_ID` is `0`,
- the log channel was deleted,
- the log message was deleted,
- the bot restarts.

Case numbers are sequential per guild and never rewind. The oldest records are
dropped after 400 cases per guild; the numbering continues from where it left
off.

```text
?case        # the last 10 cases
?case 42     # one case in full
```

A case includes the action, user, moderator, reason, duration, note, and any
extra fields the action logged (channel, role, warning ID, and so on).

## Warnings

Each warning gets a stable numeric ID, shown by `?warns`:

```text
?warns @member
?unwarn @member 4
```

- `?warns` lists active warnings with ID, reason, moderator, date, and expiry.
- `?unwarn` removes exactly one warning by ID. It logs a **Warning removed**
  case and DMs the member when their DMs are open.
- Warning IDs are global across guilds and stay attached to the warning until
  it is removed or expires.
- Records created before IDs existed are migrated automatically the first time
  they are read, so `?unwarn` works on old data.

Warnings expire on their own using `WARN_EXPIRY_SECONDS`. Escalation still
uses the existing thresholds:

```python
WARN_EXPIRY_SECONDS = 2 * 24 * 3600
WARN_MUTE_AT = 3
WARN_MUTE_SECONDS = 24 * 3600
WARN_JAIL_AT = 5
WARN_JAIL_SECONDS = 3 * 24 * 3600
```

## Member history

```text
?history @member
```

One card with four parts:

- **Moderation** — the last 8 cases against the member, including warnings,
  mutes, jails, kicks, and role actions.
- **Warnings** — active warning count, IDs, reasons, and the next escalation.
- **Applications and tickets** — the member's latest staff/service
  applications and support/service tickets.

`?history` works for members who have left the server as long as you pass their
user ID; mentions resolve while they are still in the guild.

## Permissions

All four commands require **Moderate Members**:

```text
?warns
?unwarn
?case
?history
```

They are guild-only hybrid commands, so the slash forms are:

```text
/warns user:@member
/unwarn user:@member warning:4
/case number:42
/history user:@member
```

## Role toggle

```text
?role @member Regular
```

`?role` is a toggle: if the member does not have the role it is added; if they
already have it, the same command removes it. The result is logged as a
**Role added** or **Role removed** case.

The role must sit below both the bot's highest role and the moderator's highest
role. Managed roles and `@everyone` are refused.

## Storage

| Data | Namespace | File |
| --- | --- | --- |
| Cases | `moderation:cases` | `data/moderation__cases.json` |
| Warnings | `moderation:warns` | `data/moderation__warns.json` |

Case records are capped at 400 per guild. Warning records are pruned as they
expire. No migration step is required; both books accept the old formats.

## Related configuration

```python
# bot/config/moderation.py
MOD_LOG_CHANNEL_ID = 0   # 0 keeps the channel card off, but cases are still stored
WARN_CHANNEL_ID = 0      # fallback channel when a warned member has DMs closed
```

Case numbers and warning IDs are always recorded, even with the log channel
unset. Set `MOD_LOG_CHANNEL_ID` to mirror the cases into a staff channel.
