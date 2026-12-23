"""
The tongues the Entity speaks, shared by the Pi and the echo: their names, which
are written without spaces (and so measured in characters), and the marks the
mind may leave in its words, never to be shown or spoken.
"""

from __future__ import annotations

import re

DEFAULT_LANGUAGE = "ja"

LANGUAGE_NAMES = {"en": "English", "ja": "Japanese"}
# Tongues written without spaces, measured in characters rather than words.
CHARACTER_COUNTED = {"ja"}

TAG_RE = re.compile(r"\[[^\]\n]{1,40}\]")          # [pause], [emotion]
MARKDOWN_RE = re.compile(r"^#+\s*", re.MULTILINE)  # stray headings


def words_in(text: str, language: str) -> int:
    return len(text.replace(" ", "")) if language in CHARACTER_COUNTED else len(text.split())
