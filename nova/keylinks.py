"""Record keys inside words that Nova wrote, kept apart from the words: ``Filled by the analyst agent from DOC-12 and DOC-31``.

The words stay plain text for everything that reads them (an agent, an export, a person's screen reader). Beside them a producer may keep
``links``, a list of ``{"at": offset, "key": "DOC-12"}``: the place in the text where Nova itself put a record's key. The web layer links
a key there when the reader may open that record (``nova/web/records_pages.py``, ``linked_words``) and leaves it as text when not.

What makes this safe is where the list comes from, never what the text says. Only code that composes the words (a module's own
function) makes ``links``; a key that merely appears in a template's guidance, in a model's answer or in a person's comment has none,
so it is never a link. A link that does not match its text (a key moved by an edit to the words, one cut off by a limit) is dropped by
:func:`clean`, wherever the words and the list were kept apart.
"""

from __future__ import annotations

import re

KEY = re.compile(r"[A-Za-z][A-Za-z0-9]{0,7}-[0-9]{1,9}")   # as ``Hub.find_key`` reads a key
MAX_LINKS = 50   # in one text, at most


def clean(text, links) -> list[dict]:
    """The links of ``text`` that are really there: ``{"at", "key"}`` where ``text[at:at+len(key)] == key``, the key is of the form a
    record's key has (a whole one, not DOC-3 of DOC-31), in the order they come and none overlapping, at most :data:`MAX_LINKS`. Anything else in ``links`` (not a list, a
    row that is not a table, a key the text does not hold at that place) is left out, so nothing wrong is ever linked."""
    if not isinstance(text, str) or not isinstance(links, list):
        return []
    out: list[dict] = []
    end = 0
    for link in links:
        if not isinstance(link, dict):
            continue
        at, key = link.get("at"), link.get("key")
        if isinstance(at, bool) or not isinstance(at, int) or not isinstance(key, str) or not KEY.fullmatch(key):
            continue
        stop = at + len(key)
        if at < end or text[at:stop] != key or (at and re.match(r"[\w-]", text[at - 1])) or re.match(r"[\w-]", text[stop:stop + 1]):
            continue   # not there, not a whole key (DOC-3 in DOC-31), or overlapping the one before
        out.append({"at": at, "key": key})
        end = stop
        if len(out) >= MAX_LINKS:
            break
    return out


def shift(links, by: int) -> list[dict]:
    """``links`` moved ``by`` characters (the text they belong to was put after that many)."""
    return [{"at": link["at"] + by, "key": link.get("key")} for link in links if isinstance(link, dict)
            and isinstance(link.get("at"), int) and not isinstance(link.get("at"), bool)] if isinstance(links, list) else []


def join(parts, sep: str = " ") -> tuple[str, list[dict]]:
    """Words from pieces, with their links: each piece is a text or a ``(text, links)`` pair; the result is the pieces joined by
    ``sep`` and the pieces' links at their new places."""
    text, links = "", []
    for n, part in enumerate(parts):
        words, own = (part, []) if isinstance(part, str) else part
        if n:
            text += sep
        links += shift(own, len(text))
        text += words
    return text, links


def keyed(keys: list[str], last: str = " and ") -> tuple[str, list[dict]]:
    """``DOC-12``, ``DOC-12 and DOC-31``, ``DOC-12, DOC-31 and DOC-40``: a list of keys as words, each with its link."""
    parts: list = []
    for n, key in enumerate(keys):
        if n:
            parts.append(last if n == len(keys) - 1 else ", ")
        parts.append((key, [{"at": 0, "key": key}]))
    return join(parts, "")
