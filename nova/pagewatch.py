"""Watching an outside page: when has its readable text changed, and what changed.

Pure functions, no network and no database. ``Hub.read_page`` reads a page; this module says whether two readings
are the same page and shows the difference. Standard library only.
"""
from __future__ import annotations

import difflib
import hashlib
import unicodedata

DIFF_LIMIT = 20_000  # characters of a diff kept (a person reads it on a task; the whole text is kept elsewhere)


def _normal(text: str) -> str:
    return unicodedata.normalize("NFKC", str(text or ""))


def readable_fingerprint(text: str) -> str:
    """The SHA-256 (hex) of the readable text after Unicode NFKC and with every run of whitespace made one space.
    The same words with other spacing, line breaks or non-breaking spaces give the same fingerprint; one changed word,
    number or date gives another."""
    return hashlib.sha256(" ".join(_normal(text).split()).encode("utf-8")).hexdigest()


def _lines(text: str) -> list[str]:
    out = (" ".join(line.split()) for line in _normal(text).splitlines())
    return [line for line in out if line]


def diff(old: str, new: str, *, limit: int = DIFF_LIMIT) -> str:
    """A unified diff of two readings, line by line with each line's whitespace collapsed and blank lines dropped (so
    spacing alone shows nothing), cut at ``limit`` characters with a closing line that says so. ``""`` when the
    readable text is the same."""
    shown = "\n".join(difflib.unified_diff(_lines(old), _lines(new), "before", "after", lineterm="", n=2))
    if len(shown) > limit:
        shown = shown[:limit].rstrip() + "\n[the rest of the difference is not shown]"
    return shown
