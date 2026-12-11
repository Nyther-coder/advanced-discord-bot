"""Roblox account linking.

Users prove ownership with a short code in their profile. About/bio text is
checked when an Open Cloud key is configured and the bio is visible to
everyone; otherwise an exact display-name match or an avatar outfit named the
code is used. Roblox no longer exposes bios to unauthenticated callers.

The link is stored in ``roblox:accounts``. Maintenance never prunes it.
"""

from __future__ import annotations

import asyncio
import html
import re
import secrets
import time
from dataclasses import dataclass
from typing import Any

import aiohttp
import discord

from bot.config import roblox as settings
from bot.config import theme
from bot.lib import emoji, ui
from bot.lib.store import Store

E = emoji.E

NAMESPACE = "roblox:accounts"

LINK_PREFIX = "roblox:link:"
MODAL_PREFIX = "roblox:modal:"
VERIFY_PREFIX = "roblox:verify:"
CANCEL_PREFIX = "roblox:cancel:"
UNLINK_PREFIX = "roblox:unlink:"
UNLINK_CONFIRM_PREFIX = "roblox:unlink-confirm:"
KEEP_PREFIX = "roblox:keep:"

_USERNAME_RE = re.compile(settings.USERNAME_PATTERN)
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\ufeff"), None)
_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

USER_AGENT = "AdvancedDiscordBot/1.0 (+https://discord.com)"


class RobloxError(Exception):
    """Base class for user-facing Roblox lookup failures."""

    message = "Roblox did not answer. Try again in a moment."

    def __init__(self, message: str | None = None) -> None:
        super().__init__(message or self.message)
        self.message = message or self.message


class RobloxNotFound(RobloxError):
    message = "That Roblox username does not exist."


class RobloxRateLimited(RobloxError):
    message = "Roblox is rate limiting lookups. Try again in a minute."


class RobloxUnavailable(RobloxError):
    message = "I could not reach Roblox. Try again in a moment."


@dataclass(frozen=True, slots=True)
class RobloxProfile:
    id: int
    username: str
    display_name: str
    description: str = ""

    @property
    def url(self) -> str:
        return profile_url(self.id)


@dataclass(frozen=True, slots=True)
class Link:
    discord_id: int
    roblox_id: int
    username: str
    display_name: str
    linked_at: int

    @property
    def url(self) -> str:
        return profile_url(self.roblox_id)


@dataclass(frozen=True, slots=True)
class Pending:
    discord_id: int
    roblox_id: int
    username: str
    display_name: str
    code: str
    created_at: int
    expires_at: int

    @property
    def url(self) -> str:
        return profile_url(self.roblox_id)


def profile_url(roblox_id: int) -> str:
    return f"https://www.roblox.com/users/{int(roblox_id)}/profile"


def valid_username(username: str) -> bool:
    return bool(_USERNAME_RE.fullmatch((username or "").strip()))


def new_code() -> str:
    tail = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(settings.CODE_LENGTH))
    return f"{settings.CODE_PREFIX}{tail}"


def _text(value: Any) -> str:
    """Turn a profile description value into searchable plain text."""
    if not isinstance(value, str):
        return ""
    cleaned = html.unescape(_TAG_RE.sub(" ", value))
    return _SPACE_RE.sub(" ", cleaned).strip()


def _normalize(value: str) -> str:
    return _SPACE_RE.sub("", (value or "").translate(_ZERO_WIDTH)).casefold()


def code_matches(profile: RobloxProfile, code: str) -> bool:
    needle = _normalize(code)
    if not needle:
        return False
    if needle in _normalize(profile.description):
        return True
    return _normalize(profile.display_name) == needle


async def _json(
    session: aiohttp.ClientSession,
    method: str,
    url: str,
    *,
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> Any:
    request_headers = {
        "Accept": "application/json",
        "Cache-Control": "no-cache",
        "User-Agent": USER_AGENT,
    }
    if headers:
        request_headers.update(headers)
    try:
        async with session.request(
            method,
            url,
            json=payload,
            headers=request_headers,
        ) as response:
            if response.status == 404:
                raise RobloxNotFound
            if response.status == 429:
                raise RobloxRateLimited
            if response.status >= 500:
                raise RobloxUnavailable
            if response.status != 200:
                raise RobloxUnavailable(f"Roblox returned HTTP {response.status}.")
            try:
                return await response.json(content_type=None)
            except (aiohttp.ContentTypeError, ValueError) as error:
                raise RobloxUnavailable("Roblox sent an unreadable response.") from error
    except asyncio.TimeoutError as error:
        raise RobloxUnavailable("Roblox took too long to answer. Try again.") from error
    except aiohttp.ClientError as error:
        raise RobloxUnavailable from error


async def _opencloud_description(
    session: aiohttp.ClientSession, roblox_id: int
) -> str:
    key = settings.opencloud_key()
    if not key:
        return ""
    data = await _json(
        session,
        "GET",
        f"{settings.OPENCLOUD_API}/users/{int(roblox_id)}",
        headers={"x-api-key": key},
    )
    return _text(data.get("about")) if isinstance(data, dict) else ""


async def _profile(session: aiohttp.ClientSession, roblox_id: int) -> RobloxProfile:
    data = await _json(
        session,
        "GET",
        f"{settings.USERS_API}/v1/users/{int(roblox_id)}",
    )
    if not isinstance(data, dict):
        raise RobloxUnavailable("Roblox sent an unreadable profile.")

    username = str(data.get("name") or "")
    if not username:
        raise RobloxNotFound

    # Roblox returns an empty description to unauthenticated callers. An Open
    # Cloud key can still read bios that the owner has made visible to everyone.
    description = _text(data.get("description"))
    if not description:
        try:
            description = await _opencloud_description(session, roblox_id)
        except RobloxError:
            description = ""

    return RobloxProfile(
        id=int(data.get("id") or roblox_id),
        username=username,
        display_name=str(data.get("displayName") or username),
        description=description,
    )


OUTFITS_PAGE_SIZE = 50


async def _outfit_names(session: aiohttp.ClientSession, roblox_id: int) -> list[str]:
    data = await _json(
        session,
        "GET",
        f"{settings.AVATAR_API}/v1/users/{int(roblox_id)}/outfits"
        f"?page=1&itemsPerPage={OUTFITS_PAGE_SIZE}",
    )
    rows = data.get("data") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return []
    return [
        str(row.get("name") or "")
        for row in rows
        if isinstance(row, dict) and row.get("name")
    ]


def outfit_matches(names: list[str], code: str) -> bool:
    needle = _normalize(code)
    if not needle:
        return False
    return any(_normalize(name) == needle for name in names)


async def check_code(profile: RobloxProfile, code: str) -> bool | None:
    """Check the display name, the bio if exposed, then outfits.

    Returns ``True`` when the code is found, ``False`` when every readable
    source was checked and it is absent, and ``None`` when the outfit list
    could not be read (private inventory or a Roblox rate limit).
    """
    if code_matches(profile, code):
        return True

    timeout = aiohttp.ClientTimeout(total=max(5, int(settings.TIMEOUT_SECONDS)))
    try:
        async with aiohttp.ClientSession(timeout=timeout) as session:
            names = await _outfit_names(session, profile.id)
    except RobloxError:
        return None
    return outfit_matches(names, code)


async def lookup(username: str) -> RobloxProfile:
    """Resolve a username and return the freshest profile we can read."""
    cleaned = (username or "").strip()
    if not valid_username(cleaned):
        raise RobloxNotFound("That does not look like a Roblox username.")

    timeout = aiohttp.ClientTimeout(total=max(5, int(settings.TIMEOUT_SECONDS)))
    async with aiohttp.ClientSession(timeout=timeout) as session:
        data = await _json(
            session,
            "POST",
            f"{settings.USERS_API}/v1/usernames/users",
            payload={"usernames": [cleaned], "excludeBannedUsers": False},
        )
        rows = data.get("data") if isinstance(data, dict) else None
        if not isinstance(rows, list) or not rows:
            raise RobloxNotFound
        row = rows[0]
        if not isinstance(row, dict) or not row.get("id"):
            raise RobloxNotFound
        return await _profile(session, int(row["id"]))


async def fetch(roblox_id: int) -> RobloxProfile:
    """Re-read a profile immediately before a verification check."""
    timeout = aiohttp.ClientTimeout(total=max(5, int(settings.TIMEOUT_SECONDS)))
    async with aiohttp.ClientSession(timeout=timeout) as session:
        return await _profile(session, int(roblox_id))


class RobloxBook:
    """Verified links and in-flight verification codes, JSON-backed."""

    def __init__(self, store: Store) -> None:
        self.store = store

    @staticmethod
    def _default() -> dict[str, Any]:
        return {"links": {}, "pending": {}}

    def _read(self) -> dict[str, Any]:
        data = self.store.read(NAMESPACE, self._default())
        if not isinstance(data, dict):
            return self._default()
        if not isinstance(data.get("links"), dict):
            data["links"] = {}
        if not isinstance(data.get("pending"), dict):
            data["pending"] = {}
        return data

    @staticmethod
    def _link(record: Any) -> Link | None:
        if not isinstance(record, dict):
            return None
        try:
            return Link(
                discord_id=int(record.get("discord_id", 0)),
                roblox_id=int(record.get("roblox_id", 0)),
                username=str(record.get("username", "")),
                display_name=str(record.get("display_name", "")),
                linked_at=int(record.get("linked_at", 0)),
            )
        except (TypeError, ValueError):
            return None

    def get(self, discord_id: int) -> Link | None:
        return self._link(self._read()["links"].get(str(discord_id)))

    def owner(self, roblox_id: int) -> int | None:
        for raw_id, record in self._read()["links"].items():
            link = self._link(record)
            if link is not None and link.roblox_id == int(roblox_id):
                try:
                    return int(raw_id)
                except ValueError:
                    return link.discord_id
        return None

    @staticmethod
    def _pending(record: Any) -> Pending | None:
        if not isinstance(record, dict):
            return None
        try:
            pending = Pending(
                discord_id=int(record.get("discord_id", 0)),
                roblox_id=int(record.get("roblox_id", 0)),
                username=str(record.get("username", "")),
                display_name=str(record.get("display_name", "")),
                code=str(record.get("code", "")),
                created_at=int(record.get("created_at", 0)),
                expires_at=int(record.get("expires_at", 0)),
            )
        except (TypeError, ValueError):
            return None
        return pending if pending.code and pending.roblox_id else None

    def pending(self, discord_id: int) -> Pending | None:
        record = self._read()["pending"].get(str(discord_id))
        pending = self._pending(record)
        if pending is None:
            return None
        if pending.expires_at and pending.expires_at < time.time():
            self.clear_pending(discord_id)
            return None
        return pending

    def set_pending(self, discord_id: int, profile: RobloxProfile, code: str) -> Pending:
        now = int(time.time())
        pending = Pending(
            discord_id=int(discord_id),
            roblox_id=profile.id,
            username=profile.username,
            display_name=profile.display_name,
            code=code,
            created_at=now,
            expires_at=now + max(60, int(settings.CODE_TTL_SECONDS)),
        )

        def apply(data: dict[str, Any]) -> bool:
            pending_rows = data.setdefault("pending", {})
            if not isinstance(pending_rows, dict):
                data["pending"] = pending_rows = {}
            pending_rows[str(discord_id)] = {
                "discord_id": pending.discord_id,
                "roblox_id": pending.roblox_id,
                "username": pending.username,
                "display_name": pending.display_name,
                "code": pending.code,
                "created_at": pending.created_at,
                "expires_at": pending.expires_at,
            }
            return True

        self.store.mutate(NAMESPACE, self._default(), apply)
        return pending

    def clear_pending(self, discord_id: int) -> None:
        def apply(data: dict[str, Any]) -> bool:
            pending_rows = data.get("pending")
            if not isinstance(pending_rows, dict):
                return False
            return pending_rows.pop(str(discord_id), None) is not None

        self.store.mutate(NAMESPACE, self._default(), apply)

    def link(self, discord_id: int, profile: RobloxProfile) -> Link:
        linked_at = int(time.time())
        record = {
            "discord_id": int(discord_id),
            "roblox_id": profile.id,
            "username": profile.username,
            "display_name": profile.display_name,
            "linked_at": linked_at,
        }

        def apply(data: dict[str, Any]) -> bool:
            links = data.setdefault("links", {})
            if not isinstance(links, dict):
                data["links"] = links = {}
            links[str(discord_id)] = record
            pending_rows = data.get("pending")
            if isinstance(pending_rows, dict):
                pending_rows.pop(str(discord_id), None)
            return True

        self.store.mutate(NAMESPACE, self._default(), apply)
        return Link(
            discord_id=int(discord_id),
            roblox_id=profile.id,
            username=profile.username,
            display_name=profile.display_name,
            linked_at=linked_at,
        )

    def unlink(self, discord_id: int) -> bool:
        removed = False

        def apply(data: dict[str, Any]) -> bool:
            nonlocal removed
            links = data.get("links")
            if isinstance(links, dict):
                removed = links.pop(str(discord_id), None) is not None
            pending_rows = data.get("pending")
            if isinstance(pending_rows, dict):
                pending_rows.pop(str(discord_id), None)
            return removed

        self.store.mutate(NAMESPACE, self._default(), apply)
        return removed


def book(bot: Any) -> RobloxBook:
    existing = getattr(bot, "_roblox_book", None)
    if existing is None:
        existing = RobloxBook(bot.store)
        bot._roblox_book = existing
    return existing


# --- panels ---------------------------------------------------------------


def _account(roblox_id: int, username: str) -> str:
    return f"[{username}]({profile_url(roblox_id)}) · `{roblox_id}`"


def _bio_note() -> str:
    if settings.opencloud_key():
        return (
            "Your **About/bio** is checked too when it is visible to everyone."
        )
    return (
        "Roblox no longer shares **About/bio** text with apps, so codes pasted "
        "there cannot be checked."
    )


def setup_card(discord_id: int) -> discord.ui.LayoutView:
    row = discord.ui.ActionRow(
        discord.ui.Button(
            label="Link account",
            style=discord.ButtonStyle.primary,
            custom_id=f"{LINK_PREFIX}{discord_id}",
            emoji=ui.partial("link"),
        )
    )
    return ui.card(
        title=f"{E.id} Link your Roblox account",
        body="Verify the Roblox account you own so staff know who they are talking to.",
        sections=(
            (
                "How it works",
                "\n".join(
                    [
                        ui.bullet("Press **Link account** and enter your Roblox username."),
                        ui.bullet(
                            "Set the code as your **Display Name**, or save an avatar "
                            "outfit named the code."
                        ),
                        ui.bullet(_bio_note()),
                        ui.bullet("Press **Verify now** so we can check it and save your ID."),
                    ]
                ),
            ),
        ),
        footer="Only you can use these buttons.",
        actions=(row,),
    )


def linked_card(link: Link, *, success: bool = False) -> discord.ui.LayoutView:
    when = f"<t:{link.linked_at}:R>" if link.linked_at else "just now"
    body = "\n".join(
        [
            ui.row("user", "Username", f"[{link.username}]({link.url})"),
            ui.row("id", "Roblox ID", f"`{link.roblox_id}`"),
            ui.row("clock", "Linked", when),
        ]
    )
    row = discord.ui.ActionRow(
        discord.ui.Button(
            label="Open profile",
            style=discord.ButtonStyle.link,
            url=link.url,
            emoji=ui.partial("globe"),
        ),
        discord.ui.Button(
            label="Unlink",
            style=discord.ButtonStyle.secondary,
            custom_id=f"{UNLINK_PREFIX}{link.discord_id}",
            emoji=ui.partial("trash"),
        ),
    )
    title = f"{E.check} Roblox account linked" if success else f"{E.id} Roblox account"
    footer = "Run `?roblox` anytime to see this again · only you can use these buttons."
    if success:
        footer += "\nRoblox display names can be changed again after 7 days."
    return ui.card(
        title=title,
        body=body,
        footer=footer,
        accent=theme.SUCCESS if success else theme.ACCENT,
        actions=(row,),
    )


def verification_card(
    pending: Pending,
    *,
    missing: bool = False,
    display_name: str | None = None,
    check_failed: bool = False,
) -> discord.ui.LayoutView:
    title = (
        f"{E.warn} Code not found yet"
        if missing
        else f"{E.id} Verify your Roblox account"
    )
    body = "\n".join(
        [
            ui.row("user", "Account", _account(pending.roblox_id, pending.username)),
            ui.row("id", "Code", f"`{pending.code}`"),
        ]
    )
    bio_sources = " or **About/bio**" if settings.opencloud_key() else ""
    if missing:
        if check_failed:
            body += (
                f"\n{E.warn} Your display name{bio_sources} does not match, and "
                "I could not read your outfit list (private inventory or Roblox "
                "rate limit). Try again in a minute, or set the code as your "
                "**Display Name**."
            )
        else:
            body += (
                f"\n{E.warn} I could not find that code as your **Display Name**"
                f"{bio_sources} or in your outfit names."
            )
        if display_name:
            body += f"\nI currently read your display name as **{display_name}**."

    bio_line = (
        "**About/bio** — also checked when it is visible to everyone."
        if settings.opencloud_key()
        else "Codes in **About/bio** can no longer be read by apps."
    )
    sections = (
        (
            "Where to put it",
            "\n".join(
                [
                    "**Display Name** (recommended)",
                    "Profile → Edit → Display Name → paste the code → Save.",
                    "Roblox allows one display-name change every 7 days.",
                    "",
                    "**Avatar outfit** (alternative)",
                    "Save your avatar as an outfit named exactly the code. "
                    "Your inventory must be public for this check.",
                    "",
                    bio_line,
                ]
            ),
        ),
    )
    row = discord.ui.ActionRow(
        discord.ui.Button(
            label="Open profile",
            style=discord.ButtonStyle.link,
            url=pending.url,
            emoji=ui.partial("globe"),
        ),
        discord.ui.Button(
            label="Verify now",
            style=discord.ButtonStyle.success,
            custom_id=f"{VERIFY_PREFIX}{pending.discord_id}",
            emoji=ui.partial("check"),
        ),
        discord.ui.Button(
            label="Cancel",
            style=discord.ButtonStyle.secondary,
            custom_id=f"{CANCEL_PREFIX}{pending.discord_id}",
        ),
    )
    return ui.card(
        title=title,
        body=body,
        sections=sections,
        footer=f"Code expires <t:{pending.expires_at}:R>.",
        accent=theme.WARNING if missing else theme.ACCENT,
        actions=(row,),
    )


def unlink_card(link: Link) -> discord.ui.LayoutView:
    row = discord.ui.ActionRow(
        discord.ui.Button(
            label="Keep it",
            style=discord.ButtonStyle.secondary,
            custom_id=f"{KEEP_PREFIX}{link.discord_id}",
        ),
        discord.ui.Button(
            label="Unlink",
            style=discord.ButtonStyle.danger,
            custom_id=f"{UNLINK_CONFIRM_PREFIX}{link.discord_id}",
            emoji=ui.partial("trash"),
        ),
    )
    return ui.card(
        title=f"{E.warn} Unlink Roblox account?",
        body=f"{_account(link.roblox_id, link.username)}\nYour Roblox account is not affected.",
        footer="You can link it again later.",
        accent=theme.WARNING,
        actions=(row,),
    )


def panel(book_: RobloxBook, discord_id: int) -> discord.ui.LayoutView:
    link = book_.get(discord_id)
    if link is not None:
        return linked_card(link)
    pending = book_.pending(discord_id)
    if pending is not None:
        return verification_card(pending)
    return setup_card(discord_id)


def link_modal(discord_id: int) -> discord.ui.Modal:
    modal = discord.ui.Modal(
        title="Link Roblox account",
        custom_id=f"{MODAL_PREFIX}{discord_id}",
        timeout=None,
    )
    modal.add_item(
        discord.ui.Label(
            text="Roblox username",
            description="The username you sign in with, not your display name.",
            component=discord.ui.TextInput(
                custom_id="username",
                placeholder="e.g. Builderman",
                style=discord.TextStyle.short,
                required=True,
                min_length=3,
                max_length=20,
            ),
        )
    )
    return modal
