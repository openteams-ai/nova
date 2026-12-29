"""The code a record holds for the keys of others (``key_code``: WEB starts WEB-12), made from its name when nobody gives it one.

A field that says ``"made_from": "<field>"`` need not be required: left empty, the record is given a code as it is written, and one
kept from before the field was there is given its code when the first record is keyed by it (``Hub._scoped_key``), so nobody has to
think of one before they can begin. It is short and reads as the name does: the first letters of its words (Customer portal: CP), or
the start of its one word (Website: WEB), and a number behind it where that is taken (WEB2). It is a code like any other: whoever may
edit the record changes it, until a record is keyed by it.
"""
from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable

LONGEST = 8   # as ``schema.TYPE_KEY`` has it


def made_from(name: str, label: str, taken: Callable[[str], bool]) -> str:
    """A code for a record called ``name``, that nothing has yet. ``label``: its type's, for a name with no letter a code may hold."""
    base = _short(name) or _short(label) or "K"
    n = 1
    while taken(code := base if n == 1 else f"{base[:LONGEST - len(str(n))]}{n}"):
        n += 1
    return code


def _short(words: str) -> str:
    plain = unicodedata.normalize("NFKD", str(words or "")).encode("ascii", "ignore").decode()
    found = [w for w in re.findall(r"[A-Za-z0-9]+", plain.replace("'", "")) if w[0].isalpha()]
    return ("".join(w[0] for w in found[:4]) if len(found) > 1 else (found or [""])[0][:3]).upper()
