# Advanced Discord Bot

A modular Discord bot built on `discord.py` for moderation, leveling, tickets,
giveaways, staff tools, anti-nuke protection, service requests, and Roblox
account verification.

## Requirements

- Python 3.11+
- A Discord bot application with the Message Content and Server Members intents
  enabled

## Setup

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Fill in `.env` with your bot token and server ID. `DEV_GUILD_ID` is required when
`SYNC_SCOPE=guild`.

## Run

```bash
python app.py
```

`python -m bot` works the same way. The entrypoint handles config loading,
logging, the single-instance lock, and shutdown.

## Roblox verification

Roblox no longer exposes profile bios to anonymous API calls. Users verify by
setting the code as their Roblox display name or saving an avatar outfit named
the code.

To also check codes in public bios, create a Roblox Open Cloud API key with the
`user.advanced:read` scope and add it to `.env`:

```bash
ROBLOX_OPENCLOUD_KEY=your-key
```

## Project layout

- `app.py` — project entrypoint
- `bot/commands/` — prefix and slash commands
- `bot/components/` — buttons, selects, and modal handlers
- `bot/events/` — gateway event listeners
- `bot/lib/` — feature logic and storage
- `bot/config/` — per-feature settings
- `bot/core/` — loaders, routing, guards, and timers
- `scripts/` — development helpers
- `docs/` — feature notes

## Repository notes

- `.env` is ignored and must never be committed.
- `data/` is runtime state: levels, moderation cases, tickets, logs, transcripts,
  and other live records. It is intentionally not part of the repository.
- Back up `data/` separately. Weekly maintenance only prunes disposable records;
  it does not replace a backup.
