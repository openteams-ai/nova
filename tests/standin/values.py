"""How MongoDB compares, orders and names the values a document holds.

Every value here is one ``bson.decode`` gave (whole numbers, ``Decimal128``, dates to the millisecond without a zone...), or
``MISSING``: what a path to a field that is not there leads to, which is not null."""

from __future__ import annotations

import contextlib
import re
from datetime import datetime

from bson import Binary, Decimal128, Int64, MaxKey, MinKey, ObjectId, Regex, Timestamp


class NotInStandin(BaseException):
    """The stand-in database was asked for something it doesn't do. It says so and answers nothing. Not an ``Exception``, so
    that code which catches those cannot take a refusal for an answer; the test that gets one fails (tests/conftest.py)."""

    said: list = []   # every refusal of the test under way: one raised where nobody sees it (a server's thread) counts too

    def __init__(self, what: str):
        super().__init__(f"the stand-in database (tests/standin) does not know {what}. Teach it, and prove it against the real "
                         "one in tests/test_standin_same_answers.py, or mark the test `integration` when it needs what only a real one has")
        self.said.append(what)


class _Missing:
    __slots__ = ()

    def __repr__(self):
        return "MISSING"

    def __bool__(self):
        return False


MISSING = _Missing()
_LOW = float("-inf")

RANK = {_Missing: 0, type(None): 5, int: 10, Int64: 10, float: 10, Decimal128: 10, str: 15, dict: 20, list: 25, bytes: 30,
        Binary: 30, ObjectId: 35, bool: 40, datetime: 45, Timestamp: 47, Regex: 50}
NAMES = {_Missing: "missing", type(None): "null", int: "int", Int64: "long", float: "double", Decimal128: "decimal", str: "string",
         dict: "object", list: "array", bytes: "binData", Binary: "binData", ObjectId: "objectId", bool: "bool", datetime: "date",
         Timestamp: "timestamp", Regex: "regex"}
CODES = {1: "double", 2: "string", 3: "object", 4: "array", 5: "binData", 7: "objectId", 8: "bool", 9: "date", 10: "null",
         11: "regex", 16: "int", 17: "timestamp", 18: "long", 19: "decimal"}
NUMBERS = frozenset((int, Int64, float, Decimal128))
NUMERIC_NAMES = frozenset(("int", "long", "double", "decimal"))


def rank(v) -> int:
    """Which kind of value: kinds are ordered among themselves, whatever they hold."""
    try:
        return RANK[type(v)]
    except KeyError:
        raise NotInStandin(f"a value of the type {type(v).__name__}") from None


def name(v) -> str:
    rank(v)
    return NAMES[type(v)]


def number(v):
    """A number as Python compares and adds it."""
    return v.to_decimal() if type(v) is Decimal128 else v


def key(v, words=None):
    """A key that sorts and equals as MongoDB compares ``v``: kinds first, numbers by their value whatever their type, an
    object field by field in the order it has them. ``words``: what a collation makes of a text."""
    t = type(v)
    if t is str:
        return (15, words(v)) if words else (15, v)
    if t in NUMBERS:
        n = number(v)
        return (10, _LOW, 0) if n != n else (10, n, 1)   # not-a-number is below every number, and equals itself
    if t is dict:
        return (20, tuple([(rank(x), k, key(x, words)) for k, x in v.items()]))
    if t is list:
        return (25, tuple([key(x, words) for x in v]))
    if t is bool or t is datetime:
        return (RANK[t], v)
    if v is None:
        return (5,)
    if v is MISSING:
        return (0,)
    if t is bytes or t is Binary:
        return (30, len(v), getattr(v, "subtype", 0), bytes(v))
    if t is ObjectId:
        return (35, v.binary)
    if t is Timestamp:
        return (47, v.time, v.inc)
    if t is Regex:
        return (50, v.pattern, v.flags)
    if t is MinKey or t is MaxKey:
        raise NotInStandin("MinKey and MaxKey")
    raise NotInStandin(f"a value of the type {t.__name__}")


_COLLATED: list = [None]


def collating():
    """What makes a text's place in the collation of the pipeline being read (None: texts compare by their bytes)."""
    return _COLLATED[0]


@contextlib.contextmanager
def collated(words):
    was, _COLLATED[0] = _COLLATED[0], words
    try:
        yield
    finally:
        _COLLATED[0] = was


def hold(v):
    """``v`` as the key of a Python dict: a text is itself, anything else its ``key``."""
    return v if type(v) is str else key(v)


# ------------------------------------------------------------------------------------------------- patterns
_ESCAPES = {"d": "0-9", "w": "A-Za-z0-9_", "s": " \\t\\n\\r\\f\\v"}
_SAFE_AFTER = set("tnrf" + "\\^$.|?*+()[]{}-/ #&~\"'<>=!:,;@%`_")
_FLAGS = {"i": re.I, "m": re.M, "s": re.S, "x": re.X, "u": 0}
_REGEXES: dict = {}


def regex(pattern: str, options: str = ""):
    """A pattern as MongoDB's (PCRE over UTF-8) reads it: ``\\d``, ``\\w``, ``\\s`` and ``\\b`` know only ASCII there, though
    case is ignored for every letter. What the two languages read differently is refused."""
    got = _REGEXES.get((pattern, options))
    if got is not None:
        return got
    flags = 0
    for o in options:
        if o not in _FLAGS:
            raise NotInStandin(f"the pattern option {o!r}")
        flags |= _FLAGS[o]
    out, i, inside = [], 0, False
    while i < len(pattern):
        c = pattern[i]
        if c == "\\" and i + 1 < len(pattern):
            n = pattern[i + 1]
            if n in _ESCAPES:
                out.append(_ESCAPES[n] if inside else f"[{_ESCAPES[n]}]")
            elif n in "DWS" and not inside:
                out.append(f"[^{_ESCAPES[n.lower()]}]")
            elif n in "bB" and not inside:
                out.append(f"(?a:\\{n})")
            elif n in _SAFE_AFTER or (ord(n) > 127 and not n.isalnum()):
                out.append(c + n)
            else:
                raise NotInStandin(f"\\{n} in a pattern ({pattern!r})")
            i += 2
            continue
        if inside:
            if c == "[" and pattern[i + 1:i + 2] in (":", ".", "="):
                raise NotInStandin(f"[{pattern[i + 1]} in a pattern ({pattern!r})")
            out.append("\\[" if c == "[" else c)
            inside = c != "]" or out[-2:-1] in (["["], ["[^"])
        elif c == "[":
            inside = True
            if pattern[i + 1:i + 2] == "^":
                out.append("[^")
                i += 1
            else:
                out.append("[")
        elif c == "(" and pattern[i + 1:i + 2] == "?" and pattern[i + 2:i + 3] not in (":", "=", "!") \
                and pattern[i + 2:i + 4] not in ("<=", "<!"):
            raise NotInStandin(f"the group {pattern[i:i + 4]!r} in a pattern ({pattern!r})")
        else:
            out.append(c)
        i += 1
    try:
        got = re.compile("".join(out), flags)
    except re.error as exc:
        raise NotInStandin(f"the pattern {pattern!r} ({exc})") from None
    _REGEXES[(pattern, options)] = got
    return got


def options_of(v: Regex) -> str:
    return "".join(c for c, f in (("i", re.I), ("m", re.M), ("s", re.S), ("x", re.X)) if v.flags & f)
