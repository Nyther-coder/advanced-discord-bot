"""Ticket system settings."""

from __future__ import annotations

MAX_OPEN_PER_USER = 2
MAX_STAFF_ROLES = 5

# --- transcripts -----------------------------------------------------------
# A self-contained HTML transcript is posted here before the ticket channel is
# deleted. Local copies are written under data/transcripts/<guild>/.
# Set TRANSCRIPT_CHANNEL_ID to 0 to keep local copies only.
TRANSCRIPT_ENABLED = True
TRANSCRIPT_CHANNEL_ID = 1558366396931510352

# Maximum messages kept per transcript. If a ticket exceeds this, the oldest
# messages are kept and the archive is marked as truncated.
TRANSCRIPT_MESSAGE_LIMIT = 2500

# Inline images make the HTML archive useful after Discord's signed attachment
# URLs expire. MAX_INLINE_IMAGE_BYTES caps the raw download; the encoded budget
# below is what actually lands in the HTML.
TRANSCRIPT_INLINE_IMAGES = True
TRANSCRIPT_MAX_BYTES = 7_500_000
MAX_INLINE_IMAGE_BYTES = 4_000_000
MAX_INLINE_TOTAL_BYTES = 2_000_000

# Screenshots dominate transcript size. Re-encode them as WebP before inlining
# and gzip the local backup. The uploaded HTML stays directly viewable.
TRANSCRIPT_IMAGE_COMPRESSION = True
TRANSCRIPT_IMAGE_MAX_EDGE = 1600
TRANSCRIPT_IMAGE_QUALITY = 76
TRANSCRIPT_IMAGE_ANIMATED_QUALITY = 60
TRANSCRIPT_LOCAL_GZIP = True
TRANSCRIPT_GZIP_LEVEL = 9

AUTO_CATEGORY_NAME = "Tickets"

# Roles with any of these permissions can see and handle tickets when no
# explicit staff roles are selected in setup. Administrators always can.
STAFF_PERMISSIONS = (
    "manage_guild",
    "manage_channels",
    "manage_roles",
    "manage_messages",
    "kick_members",
    "ban_members",
    "moderate_members",
)
