# Rotating bot activity

The bot cycles through a list of custom statuses. Edit the tuple in
`bot/config/activities.py`:

```python
ENABLED = True
INTERVAL_SECONDS = 45

ACTIVITIES = (
    "Did you know that Waffel and Nyther are the GOATS of the server",
    "Did you know that Soul's Empire is the best server out there",
    "Moderating Members",
    "Touching grass is optional btw",
    "I use Arch btw",
)
```

Changes need a restart. The rotation starts when the bot becomes ready, shows
one status immediately, then switches every `INTERVAL_SECONDS`.

Notes:

- Discord limits a custom status to **128 characters**; longer entries are
  shortened with `…`.
- Presence updates are rate limited, so the interval is clamped to
  **20–3600 seconds**.
- Blank entries are skipped.
- The status is a *custom activity* (the "Custom Status" line), not a
  "Playing …" activity.

## Verification

`bot/config/activities.py` also exposes:

```python
configured()        # non-empty statuses in rotation order
activity_at(index)  # the status at a given position
interval_seconds()  # clamped rotation interval
clip(text)          # shorten to Discord's 128-character limit
```
