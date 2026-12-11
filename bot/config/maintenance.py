"""Periodic local storage maintenance.

The sweep only deletes disposable records. Gameplay and accountability data
are deliberately excluded: leveling profiles, moderation cases, active
warnings, tickets, service ratings, quotas, anti-nuke settings, and transcripts
are never removed by this job.
"""

from __future__ import annotations

# Run a sweep on startup when the last one is old, then every INTERVAL_DAYS.
ENABLED = True
INTERVAL_DAYS = 7
RUN_ON_START = True

# Disposable history. Set a value to 0 to disable that specific cleanup.
LOG_RETENTION_DAYS = 30
AUDIT_RETENTION_DAYS = 90
GIVEAWAY_RETENTION_DAYS = 30
APPEAL_RETENTION_DAYS = 90
APPLICATION_RETENTION_DAYS = 180
INVITE_LEAVE_RETENTION_DAYS = 180
BREAK_RETENTION_DAYS = 730

# 0 keeps every transcript forever. The local .html.gz copies are already
# compressed, so keeping them is cheap.
TRANSCRIPT_RETENTION_DAYS = 0

# Housekeeping for interrupted writes and decoded store failures.
CORRUPT_RETENTION_DAYS = 14
TEMP_RETENTION_HOURS = 24

# The anti-nuke snapshot is the largest file in data/store because it keeps a
# copy of every custom emoji. Compress those images to WebP instead of letting
# them grow. Set SNAPSHOT_DROP_EMOJI_IMAGES to True to discard image bytes
# entirely (emoji re-creation then relies on real-time deletion captures).
SNAPSHOT_EMOJI_COMPRESSION = True
SNAPSHOT_DROP_EMOJI_IMAGES = False
