"""Service tickets: purchase details, vouch gate, ratings, and weekly report.

A service ticket opens from the **Buy a Service Ticket** panel button. The
customer fills a modal with the service, payment, and any details. When the
service is done, the customer or staff can request closure. That request:

* adds ``SERVICE_ROLE_ID`` to the customer,
* pings them in the ticket with instructions, and
* keeps the channel open until they say the vouch phrase in
  ``VOUCH_CHANNEL_ID``.

After the vouch (or ``?ticket forceclose`` by an administrator) the private
channel closes, the customer receives a 1-10 rating prompt by DM, and the
rating is posted in ``RATING_CHANNEL_ID``. A weekly summary is posted in
``REPORT_CHANNEL_ID`` (or the ratings channel when it is 0).

``0`` means unset. Changing any value requires a restart.
"""

from __future__ import annotations

ENABLED = True

# Where customers must vouch after a service is marked complete.
VOUCH_CHANNEL_ID = 1558401901454827520

# Role added while a service ticket is waiting for that vouch. Removed when
# the vouch arrives, or when an administrator force-closes the ticket.
SERVICE_ROLE_ID = 1564348066079965294

# Where each 1-10 service rating is posted.
RATING_CHANNEL_ID = 1579370551166771342

# Weekly summary channel. 0 = use RATING_CHANNEL_ID.
REPORT_CHANNEL_ID = 1564345129207209984

# 0 = Monday, 6 = Sunday. Time is UTC.
REPORT_WEEKDAY = 0
REPORT_HOUR_UTC = 0

# The exact phrase, ignoring case and punctuation.
VOUCH_PHRASE = "I vouch this service"

# Rating buttons and the reason modal.
RATING_MIN = 1
RATING_MAX = 10
RATING_NOTE_MAX = 500
