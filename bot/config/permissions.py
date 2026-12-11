"""Per-command authority lists.

COMMAND_ROLES
    command name -> role IDs allowed to run it.
COMMAND_CHANNELS
    command name -> channel IDs the command may run in.

No entry (or an empty tuple) means open: everyone, every channel.
Both lists can be set on one command; every configured gate must pass.

ADMIN_BYPASS lets server administrators skip the role list.
Bot owners always bypass every gate.
"""

from __future__ import annotations

ADMIN_BYPASS = True

COMMAND_ROLES: dict[str, tuple[int, ...]] = {
    # Example:
    # "ping": (123456789012345678, 987654321098765432),
}

COMMAND_CHANNELS: dict[str, tuple[int, ...]] = {
    # Example:
    # "help": (123456789012345678,),
}


def roles_for(command_name: str) -> tuple[int, ...]:
    return COMMAND_ROLES.get(command_name, ())


def channels_for(command_name: str) -> tuple[int, ...]:
    return COMMAND_CHANNELS.get(command_name, ())
