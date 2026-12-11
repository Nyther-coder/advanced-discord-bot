"""Self-contained HTML transcripts for closed ticket channels.

The channel is fetched before it is deleted. The HTML is posted to the
configured ticket-log channel and a gzip-compressed copy is kept under
``data/transcripts/<guild>/``, so a record survives channel deletion, restarts,
and Discord attachment URL expiry. Images are re-encoded as WebP and inlined
when they fit the budget.
"""

from __future__ import annotations

import base64
import gzip
import html
import io
import logging
import re
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import discord

from bot.config import theme
from bot.config import tickets as settings
from bot.lib import emoji, media, ui

E = emoji.E
log = logging.getLogger("bot.transcripts")

CUSTOM_EMOJI_RE = re.compile(r"&lt;(a?):([A-Za-z0-9_]{2,32}):(\d{15,25})&gt;")
USER_RE = re.compile(r"&lt;@!?(\d{15,25})&gt;")
ROLE_RE = re.compile(r"&lt;@&amp;(\d{15,25})&gt;")
CHANNEL_RE = re.compile(r"&lt;#(\d{15,25})&gt;")
TIMESTAMP_RE = re.compile(r"&lt;t:(\d{1,12})(?::([tTdDfFR]))?&gt;")
URL_RE = re.compile(r"https?://[^\s<]+")

_IMAGE_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/webp"})

_STYLES = """
:root { color-scheme: dark; }
* { box-sizing: border-box; }
body {
  margin: 0;
  background: #1e1f22;
  color: #dbdee1;
  font-family: "gg sans", "Noto Sans", "Segoe UI", sans-serif;
  font-size: 15px;
}
.wrap { max-width: 980px; margin: 0 auto; padding: 28px 20px 48px; }
header { border-bottom: 1px solid #3f4147; padding-bottom: 18px; margin-bottom: 10px; }
h1 { margin: 0 0 10px; font-size: 24px; color: #f2f3f5; }
h2 { margin: 22px 0 8px; font-size: 16px; color: #f2f3f5; }
.meta { color: #b5bac1; font-size: 13px; line-height: 1.65; }
.meta b { color: #dbdee1; font-weight: 600; }
.msg { display: flex; gap: 12px; padding: 12px 0; border-bottom: 1px solid #2b2d31; }
.msg:last-child { border-bottom: 0; }
.avatar { width: 40px; height: 40px; border-radius: 50%; flex: 0 0 40px; background: #313338; }
.body { min-width: 0; flex: 1; }
.head { margin-bottom: 3px; }
.author { font-weight: 600; color: #f2f3f5; }
.bot { background: #5865f2; color: #fff; border-radius: 3px; font-size: 10px; padding: 1px 4px; margin-left: 6px; vertical-align: 1px; }
.time { color: #949ba4; font-size: 12px; margin-left: 8px; }
.content { line-height: 1.45; overflow-wrap: anywhere; }
.muted { color: #949ba4; font-size: 12px; }
.attachment { margin-top: 8px; }
.attachment img { display: block; max-width: 100%; max-height: 520px; border-radius: 8px; border: 1px solid #3f4147; }
.caption { margin-top: 5px; font-size: 12px; color: #b5bac1; }
a { color: #00a8fc; text-decoration: none; }
a:hover { text-decoration: underline; }
.embed { border-left: 4px solid #5865f2; background: #2b2d31; padding: 9px 12px; border-radius: 4px; margin-top: 8px; }
.embed-title { font-weight: 600; color: #f2f3f5; margin-bottom: 4px; }
.reactions { margin-top: 7px; color: #b5bac1; font-size: 13px; }
.system { color: #949ba4; font-style: italic; font-size: 13px; }
.emoji { width: 22px; height: 22px; vertical-align: -4px; }
footer { margin-top: 26px; padding-top: 14px; border-top: 1px solid #3f4147; color: #949ba4; font-size: 12px; line-height: 1.6; }
"""


@dataclass(slots=True)
class _Stats:
    messages: int = 0
    images: int = 0
    raw_image_bytes: int = 0
    inline_image_bytes: int = 0
    truncated: bool = False
    bytes_used: int = 0


class _Budget:
    def __init__(self) -> None:
        self.bytes_left = max(32_000, int(settings.TRANSCRIPT_MAX_BYTES) - 48_000)
        self.inline_left = max(0, int(settings.MAX_INLINE_TOTAL_BYTES))

    def take(self, block: str) -> bool:
        size = len(block.encode("utf-8"))
        if size > self.bytes_left:
            return False
        self.bytes_left -= size
        return True


def _stamp(moment: float | None) -> str:
    if not moment:
        return "unknown"
    try:
        return datetime.fromtimestamp(float(moment), tz=timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S UTC"
        )
    except (OverflowError, OSError, ValueError):
        return "unknown"


def _relative(seconds: int) -> str:
    delta = int(seconds - time.time())
    future = delta > 0
    amount = abs(delta)
    for size, label in ((86400, "day"), (3600, "hour"), (60, "minute")):
        if amount >= size:
            value = amount // size
            text = f"{value} {label}{'' if value == 1 else 's'}"
            return f"in {text}" if future else f"{text} ago"
    return "now"


def _member_name(guild: discord.Guild | None, user_id: int) -> str:
    member = guild.get_member(user_id) if guild is not None else None
    if member is not None:
        return f"@{member.display_name}"
    return "@unknown-user"


def _role_name(guild: discord.Guild | None, role_id: int) -> str:
    role = guild.get_role(role_id) if guild is not None else None
    if role is not None:
        return f"@{role.name}"
    return "@deleted-role"


def _channel_name(guild: discord.Guild | None, channel_id: int) -> str:
    channel = guild.get_channel(channel_id) if guild is not None else None
    if channel is not None:
        return f"#{channel.name}"
    return "#deleted-channel"


def _timestamp(match: re.Match[str]) -> str:
    seconds = int(match.group(1))
    style = match.group(2) or "f"
    if style == "R":
        return _relative(seconds)
    try:
        moment = datetime.fromtimestamp(seconds, tz=timezone.utc)
    except (OverflowError, OSError, ValueError):
        return "invalid timestamp"
    patterns = {
        "t": "%H:%M",
        "T": "%H:%M:%S",
        "d": "%Y-%m-%d",
        "D": "%B %d, %Y",
        "f": "%B %d, %Y %H:%M",
        "F": "%A, %B %d, %Y %H:%M",
    }
    return moment.strftime(patterns.get(style, patterns["f"]))


def _custom_emoji(match: re.Match[str]) -> str:
    animated, name, emoji_id = match.groups()
    extension = "gif" if animated else "png"
    return (
        f'<img class="emoji" src="https://cdn.discordapp.com/emojis/{emoji_id}.{extension}" '
        f'alt=":{name}:" loading="lazy">'
    )


def _link(match: re.Match[str]) -> str:
    url = match.group(0)
    return f'<a href="{url}" target="_blank" rel="noreferrer">{url}</a>'


def _render(text: str, guild: discord.Guild | None) -> str:
    rendered = html.escape(text or "")
    rendered = URL_RE.sub(_link, rendered)
    rendered = CUSTOM_EMOJI_RE.sub(_custom_emoji, rendered)
    rendered = USER_RE.sub(
        lambda match: html.escape(_member_name(guild, int(match.group(1)))),
        rendered,
    )
    rendered = ROLE_RE.sub(
        lambda match: html.escape(_role_name(guild, int(match.group(1)))),
        rendered,
    )
    rendered = CHANNEL_RE.sub(
        lambda match: html.escape(_channel_name(guild, int(match.group(1)))),
        rendered,
    )
    rendered = TIMESTAMP_RE.sub(_timestamp, rendered)
    return rendered.replace("\n", "<br>")


def _safe_url(url: object) -> str:
    if isinstance(url, str) and url.startswith(("https://", "http://")):
        return html.escape(url, quote=True)
    return ""


def _human_size(size: object) -> str:
    try:
        amount = float(size)
    except (TypeError, ValueError):
        return "unknown size"
    for unit in ("B", "KB", "MB", "GB"):
        if amount < 1024 or unit == "GB":
            return f"{amount:.0f} {unit}" if unit == "B" else f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} GB"


def _image_mime(attachment: discord.Attachment) -> str:
    content_type = (attachment.content_type or "").split(";")[0].strip().lower()
    if content_type in _IMAGE_TYPES:
        return content_type
    name = (attachment.filename or "").lower()
    if name.endswith((".jpg", ".jpeg")):
        return "image/jpeg"
    if name.endswith(".gif"):
        return "image/gif"
    if name.endswith(".webp"):
        return "image/webp"
    if name.endswith(".png"):
        return "image/png"
    return ""


def _is_inline_image(attachment: discord.Attachment) -> bool:
    return bool(_image_mime(attachment))


async def _attachment_html(
    attachment: discord.Attachment,
    budget: _Budget,
    stats: _Stats,
) -> str:
    filename = html.escape(attachment.filename or "attachment")
    link = _safe_url(attachment.url)
    caption = (
        f'<a href="{link}" target="_blank" rel="noreferrer">{filename}</a>'
        f' <span class="muted">({_human_size(attachment.size)})</span>'
        if link
        else filename
    )

    if (
        settings.TRANSCRIPT_INLINE_IMAGES
        and _is_inline_image(attachment)
        and attachment.size <= settings.MAX_INLINE_IMAGE_BYTES
    ):
        # Compression means the source can be much larger than the final data
        # URI. Use a conservative post-compression estimate before downloading.
        source = int(attachment.size)
        if settings.TRANSCRIPT_IMAGE_COMPRESSION:
            source = min(source, 600_000)
        estimated = (source * 4 // 3) + 400
        if estimated <= budget.inline_left and estimated <= budget.bytes_left:
            try:
                raw = await attachment.read()
            except discord.HTTPException:
                raw = None
            if raw:
                content_type = _image_mime(attachment) or "image/png"
                if settings.TRANSCRIPT_IMAGE_COMPRESSION:
                    compact = media.compress(
                        raw,
                        max_edge=settings.TRANSCRIPT_IMAGE_MAX_EDGE,
                        quality=settings.TRANSCRIPT_IMAGE_QUALITY,
                        animated_quality=settings.TRANSCRIPT_IMAGE_ANIMATED_QUALITY,
                    )
                    if compact is not None and len(compact.data) < len(raw):
                        stats.raw_image_bytes += len(raw)
                        raw = compact.data
                        content_type = "image/webp"
                    else:
                        stats.raw_image_bytes += len(raw)
                encoded = base64.b64encode(raw).decode("ascii")
                if len(encoded) <= budget.inline_left:
                    budget.inline_left -= len(encoded)
                    stats.images += 1
                    stats.inline_image_bytes += len(raw)
                    return (
                        '<div class="attachment">'
                        f'<img src="data:{html.escape(content_type, quote=True)};base64,{encoded}" '
                        f'alt="{filename}" loading="lazy">'
                        f'<div class="caption">{caption}</div>'
                        "</div>"
                    )

    return f'<div class="attachment">{caption}</div>'


def _embed_html(embed: discord.Embed, guild: discord.Guild | None) -> str:
    parts = ['<div class="embed">']
    author = getattr(embed, "author", None)
    if author is not None and getattr(author, "name", ""):
        parts.append(
            f'<div class="muted">{_render(str(author.name), guild)}</div>'
        )
    title = getattr(embed, "title", None)
    if title:
        rendered_title = _render(str(title), guild)
        url = _safe_url(getattr(embed, "url", None))
        if url:
            rendered_title = (
                f'<a href="{url}" target="_blank" rel="noreferrer">{rendered_title}</a>'
            )
        parts.append(f'<div class="embed-title">{rendered_title}</div>')
    description = getattr(embed, "description", None)
    if description:
        parts.append(f'<div class="content">{_render(str(description), guild)}</div>')
    for field in getattr(embed, "fields", ()):
        parts.append(
            f'<div class="content"><b>{_render(str(field.name), guild)}</b><br>'
            f"{_render(str(field.value), guild)}</div>"
        )
    footer = getattr(embed, "footer", None)
    if footer is not None and getattr(footer, "text", ""):
        parts.append(f'<div class="muted">{_render(str(footer.text), guild)}</div>')
    image = getattr(embed, "image", None)
    image_url = _safe_url(getattr(image, "url", None))
    if image_url:
        parts.append(
            f'<div class="attachment"><a href="{image_url}" target="_blank" '
            'rel="noreferrer">Embed image</a></div>'
        )
    parts.append("</div>")
    return "".join(parts)


def _sticker_html(sticker: discord.StickerItem, guild: discord.Guild | None) -> str:
    name = html.escape(getattr(sticker, "name", "sticker"))
    url = _safe_url(getattr(sticker, "url", None))
    if url:
        return (
            f'<div class="attachment">Sticker: <a href="{url}" target="_blank" '
            f'rel="noreferrer">{name}</a></div>'
        )
    return f'<div class="attachment">Sticker: {name}</div>'


def _poll_html(poll: object, guild: discord.Guild | None) -> str:
    question = getattr(poll, "question", "") or ""
    answers = [
        str(getattr(answer, "text", ""))
        for answer in getattr(poll, "answers", ())
        if getattr(answer, "text", "")
    ]
    body = _render(str(question), guild)
    if answers:
        body += "<br>" + " · ".join(_render(answer, guild) for answer in answers)
    return f'<div class="embed"><b>Poll</b><div class="content">{body}</div></div>'


async def _message_html(
    message: discord.Message,
    guild: discord.Guild | None,
    budget: _Budget,
    stats: _Stats,
) -> str:
    author = message.author
    name = html.escape(getattr(author, "display_name", None) or author.name)
    avatar = _safe_url(getattr(getattr(author, "display_avatar", None), "url", None))
    colour = getattr(author, "color", None)
    colour_style = f' style="color:{colour}"' if colour is not None else ""
    created = _stamp(message.created_at.timestamp())
    edited = (
        f' <span class="muted">(edited {_stamp(message.edited_at.timestamp())})</span>'
        if message.edited_at
        else ""
    )
    bot_tag = '<span class="bot">BOT</span>' if getattr(author, "bot", False) else ""
    head = (
        f'<div class="head"><span class="author"{colour_style}>{name}</span>'
        f"{bot_tag}<span class=\"time\">{created}{edited}</span>"
        f'<span class="muted"> · ID {message.id}</span></div>'
    )

    content = message.content or getattr(message, "system_content", "") or ""
    body: list[str] = []
    if content:
        body.append(f'<div class="content">{_render(content, guild)}</div>')
    elif message.type not in {discord.MessageType.default, discord.MessageType.reply}:
        label = str(message.type).replace("MessageType.", "").replace("_", " ")
        body.append(f'<div class="system">[{label}]</div>')

    for attachment in message.attachments:
        body.append(await _attachment_html(attachment, budget, stats))
    for embed in message.embeds:
        body.append(_embed_html(embed, guild))
    for sticker in message.stickers:
        body.append(_sticker_html(sticker, guild))
    poll = getattr(message, "poll", None)
    if poll is not None:
        body.append(_poll_html(poll, guild))

    reactions = []
    for reaction in message.reactions:
        count = getattr(reaction, "count", 0)
        reactions.append(f"{html.escape(str(reaction.emoji))} {count}")
    if reactions:
        body.append(f'<div class="reactions">{" · ".join(reactions)}</div>')

    block = (
        '<div class="msg">'
        f'<img class="avatar" src="{avatar}" alt="" loading="lazy">'
        f'<div class="body">{head}{"".join(body)}</div>'
        "</div>"
    )
    if not budget.take(block):
        stats.truncated = True
        return ""
    stats.messages += 1
    return block


def _kind_label(kind: str) -> str:
    from bot.lib import tickets as ticket_lib

    return ticket_lib.type_label(kind)


def _filename(ticket: Any) -> str:
    kind = re.sub(r"[^a-z0-9-]+", "-", str(ticket.kind).lower()).strip("-") or "ticket"
    return f"ticket-{int(ticket.id)}-{kind}.html"


def _document(
    ticket: Any,
    guild: discord.Guild | None,
    *,
    closer_id: int,
    note: str,
    stats: _Stats,
) -> str:
    kind = _kind_label(ticket.kind)
    closed_at = ticket.closed_at or time.time()
    opener = html.escape(_member_name(guild, int(ticket.user_id)))
    closer = html.escape(_member_name(guild, closer_id)) if closer_id else ""
    lines = [
        f"<b>Ticket</b> #{ticket.id} · {html.escape(kind)}",
        f"<b>Opened by</b> {opener} <span class=\"muted\">({ticket.user_id})</span>"
        f" · {_stamp(ticket.created_at)}",
        (
            f"<b>Closed by</b> {closer} <span class=\"muted\">({closer_id})</span>"
            f" · {_stamp(closed_at)}"
            if closer
            else f"<b>Closed</b> · {_stamp(closed_at)}"
        ),
    ]
    if ticket.kind == "service":
        if ticket.service_name:
            lines.append(
                f"<b>Service</b> {html.escape(str(ticket.service_name))}"
            )
        if ticket.service_payment:
            lines.append(
                f"<b>Payment</b> {html.escape(str(ticket.service_payment))}"
            )
        if ticket.service_details:
            lines.append(
                f"<b>Details</b> {html.escape(str(ticket.service_details))}"
            )
        if ticket.rating:
            lines.append(
                f"<b>Rating</b> {int(ticket.rating)}/10"
                + (
                    f" · {html.escape(str(ticket.rating_note))}"
                    if ticket.rating_note
                    else ""
                )
            )
        lines.append(f"<b>Vouched</b> {'yes' if ticket.vouched_at else 'no'}")
    if note:
        lines.append(f"<b>Close note</b> {html.escape(str(note))}")
    lines.append(
        f"<b>Archive</b> {stats.messages} message(s)"
        + (
            f" · {stats.images} inline image(s)"
            if stats.images
            else ""
        )
        + (" · truncated" if stats.truncated else "")
    )

    header = (
        "<header>"
        f"<h1>Ticket #{ticket.id} — {html.escape(kind)}</h1>"
        f'<div class="meta">{"<br>".join(lines)}</div>'
        "</header>"
    )
    footer = (
        "<footer>"
        "Generated by the ticket system. Messages are shown as written; "
        "edited messages appear with an edit timestamp. "
        "Attachment links are Discord signed URLs and may expire, so images "
        "were inlined where possible."
        + (
            " The bot keeps a gzip-compressed local backup of this archive."
            if settings.TRANSCRIPT_LOCAL_GZIP
            else ""
        )
        + (" This archive was truncated to fit the upload limit." if stats.truncated else "")
        + "</footer>"
    )
    return (
        "<!doctype html>"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>Ticket #{ticket.id} transcript</title>"
        f"<style>{_STYLES}</style></head>"
        f'<body><div class="wrap">{header}<main>'
        f"{_BODY_PLACEHOLDER}"
        f"</main>{footer}</div></body></html>"
    )


_BODY_PLACEHOLDER = "{{BODY}}"


async def _build(
    guild: discord.Guild,
    channel: discord.TextChannel,
    ticket: Any,
    *,
    closer_id: int,
    note: str,
) -> tuple[str, _Stats]:
    stats = _Stats()
    budget = _Budget()
    blocks: list[str] = []

    limit = max(1, int(settings.TRANSCRIPT_MESSAGE_LIMIT))
    fetched: list[discord.Message] = []
    async for message in channel.history(limit=limit + 1, oldest_first=True):
        fetched.append(message)
    if len(fetched) > limit:
        fetched = fetched[:limit]
        stats.truncated = True

    for message in fetched:
        block = await _message_html(message, guild, budget, stats)
        if block:
            blocks.append(block)

    document = _document(ticket, guild, closer_id=closer_id, note=note, stats=stats)
    document = document.replace(_BODY_PLACEHOLDER, "".join(blocks))
    stats.bytes_used = len(document.encode("utf-8"))
    return document, stats


def _summary(ticket: Any, stats: _Stats, closer_id: int) -> discord.Embed:
    closed_at = ticket.closed_at or time.time()
    rows = [
        ui.row("user", "Opened by", f"<@{ticket.user_id}>"),
        ui.row("user", "Closed by", f"<@{closer_id}>" if closer_id else "unknown"),
        ui.row("clock", "Opened", _stamp(ticket.created_at)),
        ui.row("clock", "Closed", _stamp(closed_at)),
        ui.row("message", "Messages", str(stats.messages)),
    ]
    if ticket.kind == "service":
        if ticket.service_name:
            rows.append(ui.row("cart", "Service", str(ticket.service_name)))
        if ticket.rating:
            rows.append(ui.row("star", "Rating", f"{int(ticket.rating)}/10"))
        rows.append(ui.row("check", "Vouched", "yes" if ticket.vouched_at else "no"))
    if stats.truncated:
        rows.append(ui.row("warn", "Archive", "truncated to fit the upload limit"))
    return ui.embed(
        title=f"{E.inbox} Ticket transcript",
        body=f"Ticket **#{ticket.id}** · {_kind_label(ticket.kind)}",
        sections=((f"{E.note} Record", "\n".join(rows)),),
        footer=(
            "HTML archive attached · gzip-compressed copy saved under "
            "data/transcripts."
            if settings.TRANSCRIPT_LOCAL_GZIP
            else "HTML archive attached · copy saved under data/transcripts."
        ),
        accent=theme.SUCCESS,
    )


def _save_local(bot: Any, guild_id: int, filename: str, data: bytes) -> None:
    config = getattr(bot, "settings", None)
    if config is None:
        return
    stored = data
    stored_name = filename
    if settings.TRANSCRIPT_LOCAL_GZIP:
        stored = gzip.compress(
            data,
            compresslevel=max(1, min(9, int(settings.TRANSCRIPT_GZIP_LEVEL))),
            mtime=0,
        )
        stored_name = f"{filename}.gz"
    try:
        path = config.data_dir / "transcripts" / str(guild_id) / stored_name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(stored)
        if stored_name != filename:
            # Remove an uncompressed copy left by an older version.
            path.with_name(filename).unlink(missing_ok=True)
        log.info(
            "transcripts: saved %s (%d -> %d bytes)",
            path.name,
            len(data),
            len(stored),
        )
    except OSError:
        log.exception("transcripts: local save failed for %s", stored_name)


async def archive(
    bot: Any,
    guild: discord.Guild,
    channel: discord.TextChannel | discord.Thread,
    ticket: Any,
    *,
    closer_id: int,
    note: str = "",
) -> bool:
    """Write and post one transcript. Never raises for expected Discord errors."""
    if not settings.TRANSCRIPT_ENABLED:
        return False

    try:
        document, stats = await _build(
            guild,
            channel,
            ticket,
            closer_id=closer_id,
            note=note,
        )
    except discord.Forbidden:
        log.warning("transcripts: missing Read Message History in #%s", channel.id)
        return False
    except discord.HTTPException:
        log.warning("transcripts: history fetch failed for ticket #%s", ticket.id, exc_info=True)
        return False

    data = document.encode("utf-8")
    filename = _filename(ticket)
    _save_local(bot, guild.id, filename, data)

    channel_id = int(settings.TRANSCRIPT_CHANNEL_ID)
    if not channel_id:
        return True

    target = guild.get_channel(channel_id)
    if target is None:
        try:
            target = await bot.fetch_channel(channel_id)
        except discord.HTTPException:
            target = None
    if not isinstance(target, discord.abc.Messageable):
        log.warning("transcripts: channel %s is not available", channel_id)
        return False
    if getattr(target, "id", 0) == getattr(channel, "id", 0):
        log.warning("transcripts: log channel is the ticket channel; skipping upload")
        return True

    file = discord.File(io.BytesIO(data), filename=filename)
    try:
        await target.send(
            embed=_summary(ticket, stats, closer_id),
            file=file,
            allowed_mentions=discord.AllowedMentions.none(),
        )
    except discord.HTTPException:
        log.warning(
            "transcripts: could not post ticket #%s transcript",
            ticket.id,
            exc_info=True,
        )
        return False

    log.info(
        "transcripts: ticket #%s archived (%d messages, %d bytes, "
        "%d image(s) %d -> %d bytes)",
        ticket.id,
        stats.messages,
        len(data),
        stats.images,
        stats.raw_image_bytes,
        stats.inline_image_bytes,
    )
    return True
