"""The formulas of a workbook, read with the standard library only: which cells they read (:func:`cells_read`), so that a mark in
words is not put where a total would choke on it, and what they show once the workbook is calculated (:func:`check`).

Nova does not calculate. The office editor does, in one pass over a copy (``xlsx_fill.calculated``), and only what its formulas then
show is read: the copy is not kept."""

import re
import time

CHECK_TIMEOUT = 20.0   # seconds the office editor is given to calculate the workbooks of one fill, all of them together
LISTED = 12            # error values named in a result; the rest are counted
LABEL = 60             # characters of the words beside a cell that name it
LAST = (1048576, 16384)   # the last row and the last column of a sheet
_CELL = re.compile(r"(\$?)([A-Za-z]{1,3})(\$?)(\d{1,7})")
_TOKEN = re.compile(r"""
    (?P<text>"(?:[^"]|"")*")                                                   # words: nothing in them is a cell
  | (?<![\w.!\]])
    (?:(?P<sheet>'(?:[^']|'')+'|[^\W\d][\w.]*(?::[^\W\d][\w.]*)?)!)?           # Rates!  'Year 1'!  Jan:Mar!
    (?: (?P<cells>\$?[A-Za-z]{1,3}\$?\d{1,7}(?::\$?[A-Za-z]{1,3}\$?\d{1,7})?)(?![\w.(!])
      | (?P<cols>\$?[A-Za-z]{1,3}:\$?[A-Za-z]{1,3})(?![\w.(!])
      | (?P<rows>\$?\d{1,7}:\$?\d{1,7})(?![\w.(!])
      | (?P<name>[^\W\d][\w.\\]*)(?![\w.(!]) )
""", re.X)


def _rect(m, grow) -> tuple[int, int, int, int]:
    """The rectangle (first column, first row, last column, last row) a reference covers. ``grow``: how far the cells that share the formula
    lie from the one that holds it (columns before and after, rows before and after), which moves every part with no ``$``."""
    col = lib.xlsx_fill.col_number   # noqa: F821
    cols, rows = [], []
    if m["cells"]:
        for fixed_c, letters, fixed_r, number in _CELL.findall(m["cells"]):
            cols += [col(letters) + d for d in ((0,) if fixed_c else grow[:2])]
            rows += [int(number) + d for d in ((0,) if fixed_r else grow[2:])]
    for end in (m["cols"] or m["rows"] or "").split(":"):
        if m["cols"]:
            cols += [col(end.lstrip("$")) + d for d in ((0,) if end.startswith("$") else grow[:2])]
            rows += [1, LAST[0]]
        elif m["rows"]:
            rows += [int(end.lstrip("$")) + d for d in ((0,) if end.startswith("$") else grow[2:])]
            cols += [1, LAST[1]]
    return min(cols), min(rows), max(cols), max(rows)


def cells_read(book) -> dict[str, set[tuple[int, int, int, int]]]:
    """The rectangles of cells the formulas of a workbook (an ``xlsx_fill.Book``) read, by sheet part: a cell, a range, whole columns
    or rows, a sheet or several (``Jan:Mar!B2``), a defined name, a table (the whole of it, whichever column is named) and the cells a shared formula reads from each place it stands.
    A cell reached only by a reference worked out in words (``INDIRECT``) or by an offset is not seen: :func:`check` then names the error."""
    f, xf = lib.office_flip, lib.xlsx_fill   # noqa: F821
    ns = "{%s}" % xf.MAIN_NS
    parts = [part for _, part in book.sheets]
    place = {name.casefold(): i for i, (name, _) in reversed(list(enumerate(book.sheets)))}
    names = {(n.scope, n.name.casefold()): n.text for n in book.names}
    tables, out, followed = {}, {}, set()

    def sheets(said: str | None, home: int) -> list[int]:
        if not said:
            return [home]
        said = (said[1:-1].replace("''", "'") if said.startswith("'") else said).casefold()
        if said in place:
            return [place[said]]
        ends = [place.get(s) for s in said.split(":")]
        return list(range(min(ends), max(ends) + 1)) if len(ends) == 2 and None not in ends else []

    def read(text: str, home: int, grow=(0, 0, 0, 0)) -> None:
        for m in _TOKEN.finditer(text or ""):
            if m["text"]:
                continue
            for at in sheets(m["sheet"], home):
                if not m["name"]:
                    out.setdefault(parts[at], set()).add(_rect(m, grow))
                    continue
                key = m["name"].casefold()
                scope = at if (at, key) in names else None
                if (scope, key) in names:
                    if (scope, key) not in followed:   # each name is followed once: one that names itself ends here
                        followed.add((scope, key))
                        read(names[(scope, key)], at)
                elif key in tables:
                    part, rect = tables[key]
                    out.setdefault(part, set()).add(rect)

    for part in parts:
        for kind, path in f.rels(book.zf, part).values():
            if kind.endswith("/table") and (root := f.xml_root(book.zf, path)) is not None and (rect := xf._parse_rect(root.get("ref") or "")):
                tables[(root.get("displayName") or root.get("name") or "").casefold()] = (part, rect)
    for i, part in enumerate(parts):
        root = f.xml_root(book.zf, part)
        for c in root.iter(ns + "c") if root is not None else ():
            fe = c.find(ns + "f")
            if fe is None or not fe.text:
                continue
            grow, own = (0, 0, 0, 0), xf._parse_rect(c.get("r") or "")
            if fe.get("t") == "shared" and own and (area := xf._parse_rect(fe.get("ref") or "")):
                grow = (area[0] - own[0], area[2] - own[0], area[1] - own[1], area[3] - own[1])
            read(fe.text, i, grow)
    return out


def reads(found: dict, part: str, row: int, col: int) -> bool:
    """Whether a formula reads the cell, by what :func:`cells_read` found."""
    return any(c1 <= col <= c2 and r1 <= row <= r2 for c1, r1, c2, r2 in found.get(part, ()))


# ----------------------------------------------------------------------------------------------------- calculated once
def _errors(data: bytes) -> list[str]:
    """Each formula cell of a calculated workbook that shows an error value, as ``Summary, Total price: #VALUE!``: its sheet, the
    words to its left, else above it, else where it is."""
    xf = lib.xlsx_fill   # noqa: F821
    book, out = xf.Book(data), []
    for name, part in book.sheets:
        sh = xf.Sheet(book, part, LAST)
        for (row, col), (_, kind, value, _) in sorted(sh.cells.items()):
            if kind != "e" or (row, col) not in sh.formulas:
                continue
            words = next((w for c in range(col - 1, 0, -1) if (w := book.cell_text(sh, row, c))), "") or next(
                (w for r in range(row - 1, 0, -1) if (w := book.cell_text(sh, r, col))), "")
            words = " ".join(words.split()).rstrip(":")[:LABEL].rstrip()
            out.append(f"{name}, {words or xf.cell_ref(col, row)}: {value or '#ERROR'}")
    return list(dict.fromkeys(out))


def time_limit() -> float:
    """When the checks of one fill must be over (:data:`CHECK_TIMEOUT` from now), for :func:`check` of each of its workbooks. They run in the
    fill's own transaction, which the database ends after a minute: an editor that hangs on each would undo what was filled."""
    return time.monotonic() + CHECK_TIMEOUT


def check(data: bytes, until: float | None = None) -> dict | None:
    """A workbook calculated once: ``{"checked": True, "errors": ["Summary, Total price: #VALUE!", ...]}`` (at most :data:`LISTED`, then ``more``,
    how many are not named), or ``{"checked": False, "errors": []}`` when the office editor is not set up, did not answer by ``until``
    (:func:`time_limit`, from now when not given; past it, it is not asked) or gave back what cannot be read. None for a workbook with no
    formula: there is nothing to calculate. Nothing is written and nothing raised."""
    xf = lib.xlsx_fill   # noqa: F821
    until, unknown = time_limit() if until is None else until, {"checked": False, "errors": []}
    try:
        book = xf.Book(data)
        roots = (lib.office_flip.xml_root(book.zf, part) for _, part in book.sheets)   # noqa: F821
        if not any(root is not None and next(root.iter("{%s}f" % xf.MAIN_NS), None) is not None for root in roots):
            return None
        left = until - time.monotonic()
        made = xf.calculated(data, left) if left > 0 else None
        if not made:
            return unknown
        errors = _errors(made)
        return {"checked": True, "errors": errors[:LISTED], **({"more": len(errors) - LISTED} if len(errors) > LISTED else {})}
    except (lib.office_flip.OfficeError, ValueError, KeyError):   # noqa: F821
        return unknown


def said(got: dict | None, name: str) -> str:
    """What :func:`check` found of the workbook ``name``, as a sentence for a result ("" when there is nothing to say)."""
    if got is None or (got["checked"] and not got["errors"]):
        return ""
    if not got["checked"]:
        return f"{name} could not be checked for error values: the office editor, which calculates a workbook, is not running or did not answer in time."
    errors, more = got["errors"], got.get("more", 0)
    n = len(errors) + more
    return (f"{name} shows {n} error value{'' if n == 1 else 's'} once it is calculated: {'; '.join(errors)}"
            + (f"; and {more} more" if more else "") + ".")
