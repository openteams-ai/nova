"""How MongoDB compares words in a sort that asks for it (``nova.natural.COLLATION``: English, numbers by their value).

ICU's order, for the characters below and no others: their classes and their order were read from the real server, which
puts what a text *says* first (letters without case or accent, a run of digits as one number, punctuation before digits before
letters), then its accents, then its case (small before capital). Any other character, language or option is refused."""

from __future__ import annotations

import functools
import unicodedata

from .values import NotInStandin

_IGNORED = frozenset([*map(chr, range(0x00, 0x09)), *map(chr, range(0x0E, 0x20)), "\x7f", "\u00ad", "\u200b", "\ufeff"])
_FIRST = "\t\n\x0b\x0c\r _-–—,;:!?.·'‘’\"“”()[]{}§@*/\\&#%•`´^¨°©®←→+±<=>|~≤≥$£€"   # in this order, before the digits
_PRIMARY = {c: i + 1 for i, c in enumerate(_FIRST)}
_DIGIT = len(_FIRST) + 1
_LETTER = {c: _DIGIT + 1 + i for i, c in enumerate("abcdefghijklmnopqrstuvwxyz")}
_MARK = {c: i + 1 for i, c in enumerate("\u0301\u0300\u0306\u0302\u030c\u030a\u0308\u030b\u0303\u0307\u0327\u0328\u0304")}


def words_of(collation):
    """The sort key of a text under ``collation``, or None when there is none."""
    if collation is None:
        return None
    if collation != {"locale": "en", "numericOrdering": True}:
        raise NotInStandin(f"the collation {collation}")
    return key


@functools.lru_cache(maxsize=65536)
def key(text: str) -> tuple:
    says, marks, case = [], [], []
    number = ""

    def end():
        nonlocal number
        if number:
            says.append((_DIGIT, int(number)))
            marks.append(0)
            case.append(0)
            number = ""
    for ch in text:
        if "0" <= ch <= "9":
            number += ch
            continue
        end()
        if ch in _IGNORED:
            continue
        if ch == "…":   # three full stops, and after them when nothing else differs
            says += [(_PRIMARY["."], 0)] * 3
            marks += [0] * 3
            case += [2] * 3
            continue
        if ch in _PRIMARY:
            says.append((_PRIMARY[ch], 0))
            marks.append(0)
            case.append(0)
            continue
        base, *more = unicodedata.normalize("NFD", ch)
        low = base.lower()
        if low not in _LETTER or len(more) > 1 or (more and more[0] not in _MARK) or unicodedata.combining(ch):
            raise NotInStandin(f"the character {ch!r} in a sort by words")
        says.append((_LETTER[low], 0))
        marks.append(_MARK[more[0]] if more else 0)
        case.append(int(base != low))
    end()
    return tuple(says), tuple(marks), tuple(case)
