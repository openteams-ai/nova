"""Manual order: a place in a list kept as a string, so that putting one record between two others writes only that
record.

A rank is a string of digits and letters (``0-9A-Za-z``, compared as plain text, which is how the database orders
it) that does not end in ``0``. ``between(a, b)`` is a rank that sorts after ``a`` and before ``b`` (``a`` empty:
no record above; ``b`` None: none below), the midpoint of the two, so a record dropped between two others needs
nothing else rewritten. The strings grow only where a place is split again and again.

This is fractional indexing, as in the well-known write-ups of it. Ranks are kept in two places, and neither writes the other:

* **the order of a list**: a field of a type with ``rank = true`` (``schema.rank_field``), one order over every record of the
  type's family (``Hub.place_record``). It is where the record is listed, so writing it makes no version either;
* **the order under a parent**: every record under another has one, whatever its type, with no field to add. It is part of the
  record's place, beside its owner and parent, so ``Hub.place`` makes no version. It is kept in the record's ``meta``
  (``rank``: ``{"in": the parent, "at": the rank}``), where its version and key are, which no write of the record's own reaches.
  A parent nobody has put in order has none, and its records are read by title (``Hub.in_order``, the one function that
  puts records in order; a query sorts by ``AT``).
"""

from __future__ import annotations

DIGITS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
MAX_LENGTH = 120  # a rank this long was split too often: the records around it are given places again
IN, AT = "data.meta.rank.in", "data.meta.rank.at"  # where the database keeps a record's rank under its parent
_STEP = 3  # the digits ``after`` counts in: 62 ** 3 places, half of them left free by ``spread``


def valid(rank) -> bool:
    """A rank Nova writes: digits and letters, not empty, not ending in ``0``, not longer than ``MAX_LENGTH``."""
    return (isinstance(rank, str) and 0 < len(rank) <= MAX_LENGTH and rank[-1] != DIGITS[0]
            and all(c in DIGITS for c in rank))


def between(a: str, b: str | None) -> str:
    """A rank after ``a`` and before ``b``. ``a`` is "" when nothing is above, ``b`` None when nothing is below.
    Raises ValueError when ``a`` is not before ``b`` or either is not a rank."""
    if (a and not valid(a)) or (b is not None and not valid(b)):
        raise ValueError("not a rank")
    if b is not None and a >= b:
        raise ValueError("a place is between a rank and one after it")
    out = _mid(a, b)
    if len(out) > MAX_LENGTH:
        raise ValueError("too long")
    return out


def _mid(a: str, b: str | None) -> str:
    zero = DIGITS[0]
    if b:
        n = 0  # the digits they share stay: the middle is in what follows them
        while (a[n] if n < len(a) else zero) == b[n]:
            n += 1
        if n:
            return b[:n] + _mid(a[n:], b[n:])
    da = DIGITS.index(a[0]) if a else 0
    db = DIGITS.index(b[0]) if b else len(DIGITS)
    if db - da > 1:
        return DIGITS[round((da + db) / 2)]
    if b and len(b) > 1:
        return b[:1]
    return DIGITS[da] + _mid(a[1:], None)


def after(a: str) -> str:
    """A rank after ``a`` with nothing below it, for a record that comes last: one step on, not halfway to the end, so that a
    thousand added one after the other keep short ranks."""
    n = _number((a + DIGITS[0] * _STEP)[:_STEP]) + 1
    return _digits(n, _STEP) if n < len(DIGITS) ** _STEP else between(a, None)


def spread(n: int) -> list[str]:
    """``n`` ranks in order, evenly apart over the lower half: room between each two, and after the last."""
    width = 1
    while len(DIGITS) ** width // 2 < (n + 1) * len(DIGITS):
        width += 1
    half = len(DIGITS) ** width // 2
    return [_digits((i + 1) * half // (n + 1), width) for i in range(n)]


def under(rec: dict | None, parent: str | None) -> str | None:
    """The place of ``rec`` among the records under ``parent`` (``Type/id``), or None: it has been given none there. A rank it was
    given under another parent says nothing here."""
    kept = ((rec or {}).get("meta") or {}).get("rank") or {}
    here = parent and str(kept.get("in") or "").partition("/")[2] == parent.partition("/")[2]
    return kept["at"] if here and valid(kept.get("at")) else None


def _number(digits: str) -> int:
    n = 0
    for d in digits:
        n = n * len(DIGITS) + DIGITS.index(d)
    return n


def _digits(n: int, width: int) -> str:
    out = ""
    for _ in range(width):
        n, d = divmod(n, len(DIGITS))
        out = DIGITS[d] + out
    return out.rstrip(DIGITS[0])
