from __future__ import annotations

import argparse
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMANDS_DIR = ROOT / "bot" / "commands"

_TYPE_MAP = {
    "string": "str",
    "integer": "int",
    "number": "float",
    "boolean": "bool",
    "user": "discord.Member",
    "channel": "discord.TextChannel",
    "role": "discord.Role",
    "mentionable": "discord.Member",
    "attachment": "discord.Attachment",
}

_NAME_RE = re.compile(r"^[a-z0-9_-]{1,32}$")


def parse_param(raw: str) -> tuple[str, str, bool]:
    parts = raw.split(":")
    if len(parts) < 2:
        raise SystemExit(f"bad --param {raw!r}; use name:type[:required|optional]")
    name = parts[0].strip()
    kind = parts[1].strip()
    flag = parts[2].strip().lower() if len(parts) > 2 else "required"
    if not _NAME_RE.match(name):
        raise SystemExit(f"param name {name!r} must match [a-z0-9_-]")
    if kind not in _TYPE_MAP:
        raise SystemExit(f"unknown param type {kind!r}; pick from {sorted(_TYPE_MAP)}")
    if flag not in {"required", "optional"}:
        raise SystemExit(f"param flag must be required or optional, got {flag!r}")
    return name, kind, flag == "required"


def build_source(
    *,
    name: str,
    category: str,
    description: str,
    params: list[tuple[str, str, bool]],
    cooldown: float,
    guild_only: bool,
    permissions: tuple[str, ...],
) -> str:
    ordered = [p for p in params if p[2]] + [p for p in params if not p[2]]

    param_lines: list[str] = []
    for param_name, kind, required in ordered:
        param_lines.append(
            "        Param(\n"
            f'            name="{param_name}",\n'
            f'            description="TODO: describe {param_name}.",\n'
            f'            type="{kind}",\n'
            f"            required={required},\n"
            "        ),"
        )
    params_block = "\n".join(param_lines)

    signature_parts = ["target: discord.Interaction | commands.Context"]
    for param_name, kind, required in ordered:
        annotation = _TYPE_MAP[kind]
        signature_parts.append(
            f"{param_name}: {annotation}" if required else f"{param_name}: {annotation} | None = None"
        )
    signature = ", ".join(signature_parts)

    usage_bits = [" ".join([f"<{p[0]}>" if p[2] else f"[{p[0]}]"]) for p in ordered]
    usage = f"{name} " + " ".join(usage_bits) if usage_bits else name
    permissions_literal = "(" + ", ".join(f'"{p}"' for p in permissions) + (
        "," if len(permissions) == 1 else ""
    ) + ")"

    params_literal = f"params=(\n{params_block}\n    )," if ordered else "params=(),"

    return f'''from __future__ import annotations

import discord
from discord.ext import commands

from bot.core.command import Command, Param
from bot.lib import ui

COMMAND = Command(
    name="{name}",
    category="{category}",
    description="{description}",
    usage="{usage}",
    examples=["?{name}", "/{name}"],
    {params_literal}
    cooldown={cooldown:g},
    guild_only={guild_only},
    permissions={permissions_literal},
)


async def execute({signature}) -> None:
    await ui.deliver(target, ui.notice("Not implemented yet."))
'''


def main() -> None:
    parser = argparse.ArgumentParser(description="Scaffold a command module.")
    parser.add_argument("category", help="Category folder, e.g. moderation")
    parser.add_argument("name", help="Command name, lowercase")
    parser.add_argument("--description", default="", help="One-line command description")
    parser.add_argument(
        "--param",
        action="append",
        default=[],
        metavar="NAME:TYPE[:required|optional]",
        help="Repeatable. name:type[:flag]",
    )
    parser.add_argument("--cooldown", type=float, default=3.0)
    parser.add_argument("--guild-only", action="store_true")
    parser.add_argument(
        "--permissions", default="", help="Comma-separated permission flags, e.g. manage_roles"
    )
    parser.add_argument("--force", action="store_true", help="Overwrite an existing file")
    args = parser.parse_args()

    if not _NAME_RE.match(args.name):
        raise SystemExit("command name must match [a-z0-9_-]{1,32}")
    if not _NAME_RE.match(args.category):
        raise SystemExit("category must match [a-z0-9_-]{1,32}")

    params = [parse_param(raw) for raw in args.param]
    description = args.description or f"TODO: describe {args.name}"
    if len(description) > 100:
        raise SystemExit("description must be 100 characters or fewer")

    permissions = tuple(p.strip() for p in args.permissions.split(",") if p.strip())

    source = build_source(
        name=args.name,
        category=args.category,
        description=description,
        params=params,
        cooldown=args.cooldown,
        guild_only=args.guild_only,
        permissions=permissions,
    )

    folder = COMMANDS_DIR / args.category
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{args.name}.py"
    if target.exists() and not args.force:
        raise SystemExit(f"{target} already exists; pass --force to overwrite")
    target.write_text(source, encoding="utf-8")

    print(f"created {target.relative_to(ROOT)}")
    print("next: restart the bot, then run python -m scripts.deploy")


if __name__ == "__main__":
    main()
