# Emoji index

Every icon the bot uses has a stable name. The name is what the code asks for;
the value is what Discord renders.

## Add your custom emoji

Open `bot/lib/emoji_index.py` and fill the `EMOJI` dict:

```python
EMOJI: dict[str, str] = {
    "check":   "<:check:123456789012345678>",    # static
    "loading": "<a:loading:123456789012345678>",  # animated
}
```

Rules:

- Keep the key exactly as listed. Renaming a key breaks the screens that ask for it.
- Only replace values; the Unicode fallback stays as a safety net.
- `emoji.validate()` checks the tag shape at startup and logs any mistake.
- The custom emoji must be available to the bot (uploaded in a server it is in).

If you want a new icon, add a fallback here first, then use `E.name` in a card.

## Navigation

| Name | Fallback | Where it appears |
| --- | --- | --- |
| `dot` | • | List bullets, quiet rows |
| `arrow` | ➜ | Example lines, next-step rows |
| `back` | ◀️ | Help back button |
| `next` | ▶️ | Help next button |
| `home` | 🏠 | Help home button, AFK local choice |
| `page` | 📄 | Reserved |
| `list` | 📋 | Reserved |
| `search` | 🔍 | Reserved |
| `book` | 📖 | Reserved |
| `compass` | 🧭 | Help title |
| `all` | 📚 | Help "All commands" option |

## State

| Name | Fallback | Where it appears |
| --- | --- | --- |
| `check` | ✅ | Success cards, configured autorole rows |
| `tick` | ✅ | Legacy alias of `check` |
| `cross` | ❌ | Error cards, failed rows |
| `info` | ℹ️ | Notice cards, note rows |
| `question` | ❓ | Unknown command screen |
| `warn` | ⚠️ | Warning cards, missing-role rows |
| `loading` | ⏳ | Long operations, measuring |
| `plus` | ➕ | XP given |
| `minus` | ➖ | XP or role removed |
| `refresh` | 🔄 | Reserved |
| `sync` | 🔁 | Reserved |

## People and things

| Name | Fallback | Where it appears |
| --- | --- | --- |
| `trash` | 🗑️ | Reserved |
| `broom` | 🧹 | XP reset, server XP cleared |
| `wrench` | 🛠️ | Level admin command, handler latency |
| `gear` | ⚙️ | Admin category |
| `tools` | 🧰 | Utility category |
| `key` | 🔑 | Reserved |
| `shield` | 🛡️ | Moderation category, moderator rows, DM fallback |
| `hammer` | 🔨 | Reserved |
| `folder` | 🗂️ | Reserved |
| `note` | 🧾 | Reason rows, mod log |
| `id` | 🪪 | Reserved |
| `pin` | 📌 | Mod log extra fields |
| `link` | 🔗 | AFK DM jump link |
| `bell` | 🔔 | AFK mention card, welcome-back |
| `dm` | 📨 | Kick and warning DM status |
| `inbox` | 📥 | Reserved |
| `target` | 🎯 | XP set title |
| `clock` | 🕒 | Reserved |
| `timer` | ⏱️ | Duration rows |
| `hourglass` | ⌛ | Expiry rows, warning expiry |
| `calendar` | 📅 | Reserved |
| `globe` | 🌐 | Global AFK |
| `server` | 🏰 | Server row in DMs |
| `user` | 👤 | Member rows, humans section, user option type |
| `members` | 👥 | Mentionable option type |
| `robot` | 🤖 | Autorole, bots section |
| `message` | 💬 | Channel rows |
| `voice` | 🎙️ | Reserved for voice stats |
| `number` | #️⃣ | Rank row |
| `attachment` | 📎 | Attachment option type |
| `text` | 🔤 | Text option type |
| `integer` | 🔢 | Number option types |
| `boolean` | 🔘 | Boolean option type |
| `reply` | ↩️ | Reserved |
| `satellite` | 🛰️ | Gateway latency |
| `signal` | 📶 | Reserved |
| `ping` | 🏓 | Ping title |

## Moderation

| Name | Fallback | Where it appears |
| --- | --- | --- |
| `boot` | 👢 | Kick title |
| `mute` | 🔇 | Timeout title |
| `speaker` | 🔊 | Timeout lifted title |
| `chains` | ⛓️ | Jail title |
| `dove` | 🕊️ | Jail lifted, expiry |
| `tag` | 🏷️ | Role rows, role added title |
| `locked` | 🔒 | Lock title |
| `unlocked` | 🔓 | Unlock title |

## Leveling

| Name | Fallback | Where it appears |
| --- | --- | --- |
| `chart` | 📈 | Leveling category, level rows |
| `xp` | ✴️ | XP rows and titles |
| `levelup` | 🆙 | Level-up announcement |
| `trophy` | 🏆 | Leaderboard |
| `medal` | 🏅 | Rank card, reward rows |
| `gold` | 🥇 | Leaderboard first place |
| `silver` | 🥈 | Leaderboard second place |
| `bronze` | 🥉 | Leaderboard third place |
| `gift` | 🎁 | Next reward, rewards screen |
| `crown` | 👑 | Max level |
| `star` | ⭐ | Reserved |
| `sparkle` | ✨ | Reserved |

## Accents

| Name | Fallback | Where it appears |
| --- | --- | --- |
| `fire` | 🔥 | Reserved |
| `bolt` | ⚡ | API latency, lock effect |
| `wave` | 👋 | Welcome back |
| `moon` | 🌙 | AFK command and title |
| `sleep` | 😴 | Reserved |
| `heart` | 🩷 | Reserved |
| `skull` | 💀 | Reserved |
| `laugh` | 😂 | Reserved |
| `up` | ⬆️ | Next level |
| `down` | ⬇️ | Reserved |

## Quick check

```text
?help          help cards and icons
?ping true     ping card and latency rows
?rank          rank card and avatar thumbnail
?leaderboard   medals and ranked rows
?rewards       reward rows
?afk lunch     choice menu and activation
?autorole list empty state and role rows
?level sync    loading state and result card
?warn @member  warning ladder
?mute @member  timeout card
?jail @member  jail card
?lock          lock card and undo hint
```
