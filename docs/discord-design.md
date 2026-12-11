# Discord design language

The bot should feel like a calm, capable tool with a playful edge. The words stay
plain; the icons carry the personality.

## Personality

- Short sentences. No exclamation inflation. No mascot voice.
- Icons identify concepts; they never replace the label.
- State is always written in text. Colour and emoji only reinforce it.
- One headline, a few supporting rows, one accent.

## Density

- Default: compact. One blank line separates blocks, never every line.
- Max three primary blocks per screen.
- Lists show 6-10 rows before they need pagination or a detail view.
- Metadata and provenance go in the grey `-#` footer, not the body.

## Status vocabulary

Use these words everywhere:

`Level up` · `Reward` · `Rank` · `XP` · `Timeout` · `Jail` · `Locked` ·
`Warning` · `Synced` · `Cleared` · `Break` · `Quota` · `Emoji only` ·
`Unranked` · `Member` · `Reason` · `Duration`

An action keeps its name from the command to the button to the confirmation.
`?level sync` produces "Level roles synced", never "Backfill complete".

## Accent semantics

| Accent | Meaning | Examples |
| --- | --- | --- |
| Blurple `ACCENT` | Neutral information, lists, profiles | rank, leaderboard, rewards, help |
| Green `SUCCESS` | The action completed | locked, unlocked, synced, role added |
| Amber `WARNING` | A restriction or caution | timeout, warning, jail, mod log |
| Red `ERROR` | The action did not complete | validation failures, denied actions |
| Dark `MUTED` | Quiet notice, nothing changed | empty states, already-set states |

One accent per message. State words must still make sense without colour.

## Hierarchy

```text
### Icon + identity      screen title
**Bold label** value     one fact per row, same order everywhere
plain                    explanation or headline sentence
-# subtext               provenance, timestamps, next-step hints
`code`                   commands, IDs, values
```

Titles carry one icon. Rows carry at most one icon and one bold span. Footers
carry no emphasis.

## Motif

- Icon + title on every card.
- Detail rows read `icon **Label** value`.
- Lists use one identical prefix for every row.
- The first line states the outcome; rows hold the supporting facts.
- Every failure names the recovery step.

## Components

| Need | Use |
| --- | --- |
| Immediate choice | Button |
| Known option set | Select |
| Structured input | Modal |
| Same-screen navigation | Edit the existing message |
| Personal feedback | Ephemeral response |
| Shared state | Public response |

One primary button per group. Danger style only for irreversible damage. Never
mix a select and buttons in one action row.

## Do not

- No ASCII dividers, fake tables, or whitespace alignment.
- No emoji trains, celebratory spam, or emoji in place of a label.
- No raw exception text in user-facing copy.
- No second message for a same-screen step.
- No "successfully processed" filler; say what changed.
