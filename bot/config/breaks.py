"""Staff break leave.

A moderator can take a break from quota for up to seven days per calendar
month. While a break overlaps a quota period, that member is left out of the
period check, so the break never produces a missed-quota DM.

``ROLE_ID = 0`` makes the bot find a role named ``ROLE_NAME``, or create it the
first time someone takes a break. Set ``ROLE_ID`` to use an existing role
instead. Changing any value requires a restart.
"""

from __future__ import annotations

ENABLED = True

# Existing role to use. 0 = find ROLE_NAME, creating it when missing.
ROLE_ID = 1580785360756146236
ROLE_NAME = "On Break"
ROLE_COLOUR = 0x95A5A6

# A single break and the total taken in one calendar month (UTC).
MAX_BREAK_SECONDS = 7 * 24 * 3600
MAX_DAYS_PER_MONTH = 7

# Keep reasons short enough to read in a card and a mod-log entry.
MAX_REASON_LENGTH = 300
