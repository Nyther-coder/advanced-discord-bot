"""Compact images stored inside JSON snapshots and HTML transcripts.

A 128x128 animated GIF can be hundreds of KB once base64-encoded, and ticket
screenshots are much larger. This module re-encodes images as WebP and converts
stored WebP back to a format Discord accepts when an emoji is restored.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

from PIL import Image, ImageSequence, UnidentifiedImageError

# A malformed file should never be able to allocate an unbounded image.
Image.MAX_IMAGE_PIXELS = 40_000_000


@dataclass(frozen=True, slots=True)
class CompactImage:
    data: bytes
    animated: bool
    width: int
    height: int


def _has_alpha(image: Image.Image) -> bool:
    if image.mode in {"RGBA", "LA", "PA"}:
        return True
    return image.mode == "P" and "transparency" in image.info


def _resize(image: Image.Image, max_edge: int) -> Image.Image:
    if max_edge <= 0 or max(image.size) <= max_edge:
        return image
    copy = image.copy()
    copy.thumbnail((max_edge, max_edge), Image.Resampling.LANCZOS)
    return copy


def compress(
    raw: bytes,
    *,
    max_edge: int,
    quality: int,
    animated_quality: int,
) -> CompactImage | None:
    """Return a WebP version of ``raw``, or None when it cannot be decoded."""
    if not raw:
        return None
    try:
        with Image.open(io.BytesIO(raw)) as source:
            source.load()
            animated = bool(getattr(source, "is_animated", False))
            if animated:
                frames: list[Image.Image] = []
                durations: list[int] = []
                for frame in ImageSequence.Iterator(source):
                    converted = frame.convert("RGBA")
                    frames.append(_resize(converted, max_edge))
                    durations.append(max(20, int(frame.info.get("duration", 100) or 100)))
                if not frames:
                    return None
                output = io.BytesIO()
                frames[0].save(
                    output,
                    format="WEBP",
                    save_all=True,
                    append_images=frames[1:],
                    duration=durations,
                    loop=int(source.info.get("loop", 0) or 0),
                    quality=animated_quality,
                    method=4,
                    minimize_size=True,
                )
                data = output.getvalue()
                width, height = frames[0].size
            else:
                converted = (
                    source.convert("RGBA") if _has_alpha(source) else source.convert("RGB")
                )
                converted = _resize(converted, max_edge)
                output = io.BytesIO()
                converted.save(output, format="WEBP", quality=quality, method=6)
                data = output.getvalue()
                width, height = converted.size
    except Exception:  # noqa: BLE001 - compression is best-effort
        return None

    if not data:
        return None
    return CompactImage(data=data, animated=animated, width=width, height=height)


def to_discord_bytes(raw: bytes, *, animated: bool, max_bytes: int = 512_000) -> bytes:
    """Convert a stored WebP back to PNG/GIF bytes for Discord's emoji API."""
    try:
        with Image.open(io.BytesIO(raw)) as source:
            actually_animated = bool(getattr(source, "is_animated", False))
            if animated or actually_animated:
                frames = [frame.convert("RGBA") for frame in ImageSequence.Iterator(source)]
                if not frames:
                    return raw
                output = io.BytesIO()
                frames[0].save(
                    output,
                    format="GIF",
                    save_all=True,
                    append_images=frames[1:],
                    duration=int(source.info.get("duration", 100) or 100),
                    loop=int(source.info.get("loop", 0) or 0),
                    disposal=2,
                )
            else:
                output = io.BytesIO()
                source.convert("RGBA").save(output, format="PNG", optimize=True)
            data = output.getvalue()
    except Exception:  # noqa: BLE001 - fall back to the stored bytes
        return raw

    if len(data) > max_bytes:
        # A restored GIF can grow past Discord's cap. A still PNG is better than
        # failing the whole restore.
        try:
            with Image.open(io.BytesIO(raw)) as source:
                source.seek(0)
                output = io.BytesIO()
                source.convert("RGBA").save(output, format="PNG", optimize=True)
                still = output.getvalue()
                if len(still) <= max_bytes:
                    return still
        except (UnidentifiedImageError, OSError, ValueError):
            pass
    return data
