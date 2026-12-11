"""Recognition for messages that contain only emoji and whitespace."""

from __future__ import annotations

import re
import unicodedata

# Discord custom emoji: <:name:id> and animated <a:name:id>.
CUSTOM_EMOJI_RE = re.compile(r"<a?:[A-Za-z0-9_]{1,32}:\d{15,25}>")

# Keycap emoji: 1️⃣, #️⃣, *️⃣.
KEYCAP_RE = re.compile(r"[#*0-9]\ufe0f?\u20e3")

# Broad emoji blocks, plus a few standalone symbols and arrows whose Unicode
# category is not "So". Most newer emoji live in 1F000-1FAFF.
BASE_RANGES = (
    (0x1F000, 0x1FAFF),
    (0x2190, 0x21FF),
    (0x2300, 0x23FF),
    (0x25A0, 0x25FF),
    (0x2600, 0x27BF),
    (0x2B00, 0x2BFF),
)

BASE_CODEPOINTS = frozenset(
    {
        0x00A9,  # ©
        0x00AE,  # ®
        0x203C,  # ‼
        0x2049,  # ⁉
        0x2122,  # ™
        0x2139,  # ℹ
        0x24C2,  # Ⓜ
        0x3030,  # 〰
        0x303D,  # 〽
        0x3297,  # ㊗
        0x3299,  # ㊙
    }
)

# Skin tones, variation selectors, joiners, keycap marks, and tag characters.
MODIFIER_RANGES = (
    (0x1F3FB, 0x1F3FF),
    (0xE0020, 0xE007F),
)
MODIFIER_CODEPOINTS = frozenset(
    {
        0x200D,  # zero-width joiner
        0x20E3,  # combining enclosing keycap
        0xFE0E,  # text presentation selector
        0xFE0F,  # emoji presentation selector
    }
)


def _is_modifier(char: str) -> bool:
    codepoint = ord(char)
    if codepoint in MODIFIER_CODEPOINTS:
        return True
    return any(start <= codepoint <= end for start, end in MODIFIER_RANGES)


def _is_base(char: str) -> bool:
    codepoint = ord(char)
    if codepoint in BASE_CODEPOINTS:
        return True
    if any(start <= codepoint <= end for start, end in BASE_RANGES):
        return True
    return unicodedata.category(char) == "So"


def is_emoji_only(text: str) -> bool:
    """True when ``text`` has at least one emoji and nothing but emoji/space."""
    if not text or not text.strip():
        return False

    remaining = CUSTOM_EMOJI_RE.sub("", text)
    remaining = KEYCAP_RE.sub("", remaining)

    has_base = remaining != text
    for char in remaining:
        if char.isspace():
            continue
        if _is_modifier(char):
            continue
        if not _is_base(char):
            return False
        has_base = True

    return has_base
