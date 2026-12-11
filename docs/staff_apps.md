# Staff applications

Two independent application tracks share one flow:

- **Staff applications** — `?staffapp`
- **Service staff applications** — `?serviceapp`

Each track has its own panel channel, review channel, question list, and two
acceptance roles. Panels are posted automatically on startup once configured,
or manually with the panel command.

## Required Discord setup

### Intents

- **Server Members** — resolving the applicant and giving roles.
- **Message Content** — reading answers in DMs and detecting the apply flow.
- **Guilds**, **Guild Messages**, **Direct Messages** — already part of the
  default intent set.

### Bot permissions

- **View Channel** and **Send Messages** in both the panel and review channels.
- **Manage Roles** — giving the two acceptance roles.
- **Attach Files** is not required; answers are text only.

The bot's highest role must sit **above** both acceptance roles and above the
applicant's highest role when accepting. Discord will refuse the role change
otherwise.

## Setup

Run one of these inside the server:

```text
?staffapp setup
?serviceapp setup
```

The setup card lets you choose:

1. The public panel channel.
2. The staff review channel.
3. Exactly **two** acceptance roles.

Press **Post panel** when the card is ready. `?staffapp status` and
`?serviceapp status` show the current configuration without the selectors.

The same values can be set before the first setup in
`bot/config/staff_apps.py`:

```python
STAFF_PANEL_CHANNEL_ID = 0
STAFF_REVIEW_CHANNEL_ID = 0
STAFF_ACCEPT_ROLE_IDS = ()

SERVICE_PANEL_CHANNEL_ID = 0
SERVICE_REVIEW_CHANNEL_ID = 0
SERVICE_ACCEPT_ROLE_IDS = ()
```

The setup card stores values per guild and survives restarts.

## Applicant flow

1. The applicant presses **Apply** on the panel.
2. The bot sends a DM with **Start application** and **Cancel** buttons.
3. Pressing start asks the configured questions one at a time in the DM.
   Typing `cancel`, `stop`, or `quit` ends the application.
4. After the final answer, the bot posts the application in the review channel
   with **Accept application** and **Reject application** buttons.
5. Accept gives both acceptance roles and sends an acceptance DM.
6. Reject sends a rejection DM explaining that the team did not move forward
   this time and that the applicant may apply again later.

If the applicant's DMs are closed, the bot sends an ephemeral message in the
panel channel telling them to allow direct messages from server members, then
they can press Apply again. No application record is kept until the DM starts.

Only one application per user can be pending, in progress, or under review at
a time. The bot remembers the current question and answers across restarts.
Completed applications that could not reach the review channel are retried
when the bot starts.

## Review permissions

The server owner, administrators, and members with **Manage Server** or
**Manage Roles** can review applications. The decision is final; buttons on a
reviewed card are removed.

## Custom questions

Edit the question tuples in `bot/config/staff_apps.py` and restart:

```python
STAFF_QUESTIONS = (
    "What is your name and age?",
    "What is your timezone, and how active can you be each day?",
    ...
)

SERVICE_QUESTIONS = (
    "What services do you offer?",
    ...
)
```

The panel shows up to twelve questions. Answers are stored in full; the review
card shortens very long text to stay inside Discord's Components V2 budget.

Other settings:

```python
ENABLED = True
AUTO_POST = True
MAX_ANSWER_LENGTH = 800
CANCEL_WORDS = ("cancel", "stop", "quit")
```

## Commands

```text
?staffapp setup
?staffapp panel
?staffapp status

?serviceapp setup
?serviceapp panel
?serviceapp status
```

All are hybrid commands, so `/staffapp action:setup` and
`/serviceapp action:panel` also work. Setup requires **Manage Server**.
