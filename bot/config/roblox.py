"""Roblox account linking settings.

Linking asks for a Roblox username and a short code. Roblox no longer exposes
profile bios to unauthenticated callers, so the code is checked against the
user's exact display name, then against the names of their saved avatar outfits.
"""

from __future__ import annotations

ENABLED = True

# Public API endpoints. Both are unauthenticated.
USERS_API = "https://users.roblox.com"
AVATAR_API = "https://avatar.roblox.com"

# Total time allowed for one lookup or verification pass.
TIMEOUT_SECONDS = 15

# Roblox usernames are 3-20 characters, letters, numbers, or underscores.
USERNAME_PATTERN = r"^[A-Za-z0-9_]{3,20}$"

# A code like VRF7KQ2M9P is 11 characters, so it also fits a display name.
CODE_PREFIX = "VRF"
CODE_LENGTH = 8
CODE_TTL_SECONDS = 20 * 60
