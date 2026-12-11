"""Roblox account linking settings.

Linking asks for a Roblox username and a short code. The user puts the code in
their profile About section (or, when Roblox hides the bio from apps, sets it
as their display name) and the bot checks it through the public Roblox APIs.

Roblox bios are not always visible to unauthenticated callers, so verification
accepts either the bio or an exact display-name match.
"""

from __future__ import annotations

ENABLED = True

# Public API endpoints. Both are unauthenticated.
USERS_API = "https://users.roblox.com"
PROFILE_API = "https://apis.roblox.com/profile-platform-api/v1/profiles/get"

# Total time allowed for one lookup or verification pass.
TIMEOUT_SECONDS = 15

# Roblox usernames are 3-20 characters, letters, numbers, or underscores.
USERNAME_PATTERN = r"^[A-Za-z0-9_]{3,20}$"

# A code like VRF7KQ2M9P is 11 characters, so it also fits a display name.
CODE_PREFIX = "VRF"
CODE_LENGTH = 8
CODE_TTL_SECONDS = 20 * 60
