"""Roblox account linking settings.

Linking asks for a Roblox username and a short code. The code is checked
against the profile bio when an Open Cloud key can read it, then against the
exact display name, then against the names of saved avatar outfits.
"""

from __future__ import annotations

import os

ENABLED = True

# Public API endpoints. Both are unauthenticated.
USERS_API = "https://users.roblox.com"
AVATAR_API = "https://avatar.roblox.com"
OPENCLOUD_API = "https://apis.roblox.com/cloud/v2"


def opencloud_key() -> str:
    """Open Cloud key with user.advanced:read, used to read public bios."""
    return os.getenv("ROBLOX_OPENCLOUD_KEY", "").strip()

# Total time allowed for one lookup or verification pass.
TIMEOUT_SECONDS = 15

# Roblox usernames are 3-20 characters, letters, numbers, or underscores.
USERNAME_PATTERN = r"^[A-Za-z0-9_]{3,20}$"

# A code like VRF7KQ2M9P is 11 characters, so it also fits a display name.
CODE_PREFIX = "VRF"
CODE_LENGTH = 8
CODE_TTL_SECONDS = 20 * 60
