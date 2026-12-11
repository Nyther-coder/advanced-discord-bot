"""Weekly staff report and Staff of the Week prize.

The report ranks the top three staff members by activity:

    score = messages * MESSAGE_POINTS + moderation * MODERATION_POINTS

Messages and moderation use the same staff roles and filters as
``bot/config/quotas.py``. Moderation is warn, mute, jail, and kick; an automatic
mute/jail caused by a warning does not add a second point.

Set ``CHANNEL_ID`` to the channel that should receive the report. Set
``STAFF_OF_WEEK_ROLE_ID`` to the prize role. When the winner changes, the role is
removed from the previous winner and given to the new first place. If the same
person wins again, the role stays.

``REPORT_WEEKDAY`` is 0 for Monday through 6 for Sunday. The report is posted at
``REPORT_HOUR_UTC`` UTC. The week it covers is the seven days before that time.

``0`` means unset. Changing any value requires a restart.
"""

from __future__ import annotations

ENABLED = True

# Where the report is posted, and the role for first place.
CHANNEL_ID = 1560837351863746580
STAFF_OF_WEEK_ROLE_ID = 0

# 0 = Monday, 6 = Sunday. Time is UTC.
REPORT_WEEKDAY = 0
REPORT_HOUR_UTC = 0

# Ranking weights.
MESSAGE_POINTS = 1
MODERATION_POINTS = 3

ROLE_REASON = "Staff of the week"
