"""Staff and service staff applications.

Two independent tracks share one flow:

1. A panel is posted in the track's panel channel.
2. The applicant presses **Apply** and the bot confirms in DMs.
3. When they start, the bot asks the questions below one at a time.
4. The finished application is posted in the track's review channel.
5. Staff press **Accept application** or **Reject application**.
   Accept gives both configured roles; reject sends a rejection DM.

Channel and role IDs can be set here for the first guild, or in Discord with
``?staffapp setup`` / ``?serviceapp setup`` (stored per guild). ``0`` and empty
tuples mean unset.
"""

from __future__ import annotations

ENABLED = True

# Post/refresh configured panels when the bot becomes ready.
AUTO_POST = True

# Number of characters accepted for one answer.
MAX_ANSWER_LENGTH = 800

# Typing any of these in a DM stops an application in progress.
CANCEL_WORDS = ("cancel", "stop", "quit")

# --- Staff applications ---------------------------------------------------

STAFF_TITLE = "Staff Applications"
STAFF_DESCRIPTION = (
    "Want to join the staff team? Press **Apply** and answer the questions "
    "in your DMs. Staff review every application."
)

STAFF_PANEL_CHANNEL_ID = 0
STAFF_REVIEW_CHANNEL_ID = 0
STAFF_ACCEPT_ROLE_IDS: tuple[int, ...] = ()

STAFF_QUESTIONS = (
    "What is your name and age?",
    "What is your timezone, and how active can you be each day?",
    "Why do you want to join the staff team?",
    "What relevant experience do you have?",
    "A member is breaking the rules and arguing with you. How do you handle it?",
    "Is there anything else the staff team should know?",
)

# --- Service staff applications ------------------------------------------

SERVICE_TITLE = "Service Staff Applications"
SERVICE_DESCRIPTION = (
    "Want to join the service team? Press **Apply** and tell us what you "
    "offer. Staff review every application."
)

SERVICE_PANEL_CHANNEL_ID = 0
SERVICE_REVIEW_CHANNEL_ID = 0
SERVICE_ACCEPT_ROLE_IDS: tuple[int, ...] = ()

SERVICE_QUESTIONS = (
    "What services do you offer?",
    "How much experience do you have with these services?",
    "What is your timezone, and when are you usually available?",
    "How do you price your services, and how do you handle payment?",
    "A customer is unhappy with the final result. How do you handle it?",
    "Is there anything else the service team should know?",
)
