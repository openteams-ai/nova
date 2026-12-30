"""Excel templates: read the fill-in names of a workbook, check them, and fill them, with the standard library only.

A workbook is a **template** for Nova when it has defined names that start with ``fill_``. Each names one cell or one
rectangle of cells on one sheet: a cell takes a text, a number or a date; a rectangle takes a table's rows. Nova writes the
values straight into the sheet XML (Collabora has no way to fill a spreadsheet), keeping every cell's style, and
leaves every other part of the file as it was, byte for byte. Formulas are never judged: a named cell may hold one, and a
text that starts with ``=`` is written as the text it is.

What is written is read back by Excel and by Collabora as follows. A formula cell's cached value is dropped and the
workbook is told to calculate everything on load (``fullCalcOnLoad``), and its calculation chain is removed, so no
stale number is shown. Collabora calculates a workbook that has no cached values, so :func:`recalculate` makes one pass
through it when Collabora is set up (the text of the file read afterwards then has the numbers).

Parts are read as ``nova/filetext.py`` reads them (``office_flip``): a size bound, no DTD, no entity. A sheet is edited as
text so its namespaces and every attribute stay as Excel wrote them."""

from nova import filecomments
import datetime
import math
import posixpath
import re
from xml.sax.saxutils import escape

PREFIX = "fill_"
MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
MAX_RANGE_CELLS = 100000   # cells of one fill-in rectangle
MAX_TEXT = 6000            # characters of the workbook's words handed to whoever fills it
MAX_VALUE_TEXT = 32000     # characters of one cell's text (Excel's own limit)
_BUILTIN_DATES = set(range(14, 23)) | set(range(27, 37)) | set(range(45, 48)) | set(range(50, 59))
_BUILTIN_NUMBERS = set(range(1, 14)) | set(range(37, 49))
_ATTRS = r"""(?:[^>"']|"[^"]*"|'[^']*')*"""
_REF = re.compile(r"(?:'((?:[^']|'')+)'|([^'!:\s,()]+))!\$?([A-Za-z]{1,3})\$?(\d+)(?::\$?([A-Za-z]{1,3})\$?(\d+))?")
_BAD_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")
_TYPED = re.compile(r"[+-]?(?:(?:0|[1-9][0-9]*)(?:\.[0-9]*)?|\.[0-9]+)")   # a plain number as a person types it, with no leading zero (007 is a code)
MAX_DIGITS = 15            # digits a spreadsheet keeps of a number: a longer one is text, so that none is lost


def _f():
    return lib.office_flip   # noqa: F821 - the module's lib/office_flip.py, run first


def col_number(letters: str) -> int:
    n = 0
    for ch in letters.upper():
        n = n * 26 + ord(ch) - 64
    return n


def col_letters(n: int) -> str:
    out = ""
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


def cell_ref(col: int, row: int) -> str:
    return f"{col_letters(col)}{row}"


def _a1(sheet: str, c1: int, r1: int, c2: int, r2: int) -> str:
    q = f"'{sheet}'" if not re.fullmatch(r"[A-Za-z_][\w.]*", sheet) else sheet
    one = cell_ref(c1, r1) if (c1, r1) == (c2, r2) else f"{cell_ref(c1, r1)}:{cell_ref(c2, r2)}"
    return f"{q}!{one}"


def human(alias: str) -> str:
    """A name's words: ``hourly_rate`` is "Hourly rate"."""
    s = alias.replace("_", " ").strip()
    return s[:1].upper() + s[1:] if s else alias


# ---------------------------------------------------------------------------------------------------------- reading
class Name:
    """A defined name: its text, and the sheet's place in the workbook when it is local to one."""

    def __init__(self, name: str, text: str, scope: int | None = None):
        self.name, self.text, self.scope = name, text, scope


class Field:
    """A ``fill_`` name read: ``name``, ``alias`` (without ``fill_``), ``scope`` (the workbook, or the sheet it is local to),
    ``sheet`` and ``part``, ``rect`` (first column, first row, last column, last row; a rectangle that is exactly one merged
    area is made its one top-left cell), ``shown`` (the rectangle as the name has it), ``problem`` (why it cannot be filled
    or uploaded, in words naming the part), ``kind`` (text, number or date, from the cell's number format), ``text_format``
    (the format is "@": a number is written as the text it is), ``columns``, ``rows_max``, ``guidance`` and ``labels``.
    (A plain class: a module's lib/ code is not an importable module, which dataclasses need.)"""

    def __init__(self, name: str, alias: str, scope: str):
        self.name, self.alias, self.scope = name, alias, scope
        self.sheet, self.part, self.problem, self.kind, self.guidance = "", "", "", "text", ""
        self.rect: tuple = ()
        self.shown: tuple = ()
        self.text_format = False
        self.columns: list = []
        self.rows_max = 0
        self.labels: dict = {}

    @property
    def is_range(self) -> bool:
        return len(self.rect) == 4 and (self.rect[2] > self.rect[0] or self.rect[3] > self.rect[1])

    @property
    def title(self) -> str:
        return human(self.alias)

    @property
    def cells(self) -> str:
        return _a1(self.sheet, *self.shown) if self.shown else ""


class Sheet:
    """One worksheet part, read: its merged areas, its protection, and the cells up to ``limit`` (row, column)."""

    def __init__(self, book: "Book", part: str, limit: tuple[int, int]):
        f, ns = _f(), "{%s}" % MAIN_NS
        root = f.xml_root(book.zf, part)
        if root is None:
            raise f.OfficeError(f"{part} is missing from the file.")
        self.part = part
        self.merges = []
        for m in root.iter(ns + "mergeCell"):
            got = _parse_rect(m.get("ref") or "")
            if got:
                self.merges.append(got)
        self.protected = any((sp.get("sheet") or "").lower() in ("1", "true") for sp in root.iter(ns + "sheetProtection"))
        self.col_styles = [(int(c.get("min") or 0), int(c.get("max") or 0), int(c.get("style") or 0))
                           for c in root.iter(ns + "col") if c.get("style")]
        self.row_styles: dict[int, int] = {}
        self.cells: dict[tuple[int, int], tuple] = {}  # (row, col): (style, type, value, is-the-master-of-a-formula-group)
        self.formulas: set[tuple[int, int]] = set()  # the cells of them that hold a formula
        maxr, maxc = limit
        prev_row = 0
        for row in root.iter(ns + "row"):
            r = int(row.get("r") or prev_row + 1)
            prev_row = r
            if (row.get("customFormat") or "").lower() in ("1", "true") and row.get("s"):
                self.row_styles[r] = int(row.get("s"))
            if r > maxr:
                continue
            prev_col = 0
            for c in row.iter(ns + "c"):
                m = re.fullmatch(r"([A-Za-z]+)(\d+)", c.get("r") or "")
                col = col_number(m.group(1)) if m else prev_col + 1
                prev_col = col
                if col > maxc:
                    continue
                fe = c.find(ns + "f")
                master = fe is not None and ((fe.get("t") == "shared" and bool(fe.get("ref"))) or fe.get("t") == "array")
                v = c.find(ns + "v")
                value = v.text if v is not None else None
                if c.get("t") == "inlineStr":
                    value = "".join(t.text or "" for t in c.iter(ns + "t"))
                self.cells[(r, col)] = (int(c.get("s") or 0), c.get("t") or "", value, master)
                if fe is not None:
                    self.formulas.add((r, col))

    def style_of(self, row: int, col: int) -> int:
        got = self.cells.get((row, col))
        if got is not None and got[0]:
            return got[0]
        if row in self.row_styles:
            return self.row_styles[row]
        return next((s for a, b, s in self.col_styles if a <= col <= b), 0)

    def merge_at(self, col: int, row: int):
        return next((m for m in self.merges if m[0] <= col <= m[2] and m[1] <= row <= m[3]), None)


def _parse_rect(text: str):
    m = re.fullmatch(r"\$?([A-Za-z]{1,3})\$?(\d+)(?::\$?([A-Za-z]{1,3})\$?(\d+))?", (text or "").strip())
    if not m:
        return None
    c1, r1 = col_number(m.group(1)), int(m.group(2))
    c2, r2 = (col_number(m.group(3)), int(m.group(4))) if m.group(3) else (c1, r1)
    return min(c1, c2), min(r1, r2), max(c1, c2), max(r1, r2)


def _looks_like_date(code: str) -> bool:
    code = re.sub(r'"[^"]*"|\\.|_.|\*.', "", code or "")
    code = re.sub(r"\[(?![hHmMsS]+\])[^\]]*\]", "", code)
    return bool(re.search(r"[ymdhsYMDHS]", code))


class Book:
    """A workbook's package, read once: its sheets, its names, its styles."""

    def __init__(self, data: bytes):
        f = _f()
        self.data = data
        self.zf = f.open_zip(data)
        self.main = f.main_part(self.zf, "xl/workbook.xml")
        root = f.xml_root(self.zf, self.main)
        if root is None:
            raise f.OfficeError("The file is not a workbook: it has no xl/workbook.xml.")
        ns = "{%s}" % MAIN_NS
        if root.tag != ns + "workbook":
            raise f.OfficeError(f"{self.main} is not an ordinary workbook (Strict Open XML, or not a workbook at all): "
                                f"save it again as a normal Excel workbook.")
        self.root, self.ns, self.rels = root, ns, f.rels(self.zf, self.main)
        self.sheets = []   # (name, part)
        for s in root.iter(ns + "sheet"):
            rid = s.get("{%s}id" % REL_NS) or ""
            if rid in self.rels:
                self.sheets.append((s.get("name") or "", self.rels[rid][1]))
        pr = root.find(ns + "workbookPr")
        self.date1904 = pr is not None and (pr.get("date1904") or "").lower() in ("1", "true")
        self.names = []
        for d in root.iter(ns + "definedName"):
            ls = d.get("localSheetId")
            self.names.append(Name(d.get("name") or "", (d.text or "").strip(), int(ls) if ls and ls.isdigit() else None))
        self._styles = None
        self._strings = None
        self._sheets: dict[str, Sheet] = {}
        self._noted: dict[str, tuple] = {}
        self.fields = self._analyze()

    # ------------------------------------------------------------------------------------------ styles and strings
    def _read_styles(self):
        if self._styles is None:
            f, ns = _f(), "{%s}" % MAIN_NS
            part = next((p for t, p in self.rels.values() if t.endswith("/styles")), "xl/styles.xml")
            root = f.xml_root(self.zf, part)
            fmts, xfs = {}, []
            if root is not None:
                for n in root.iter(ns + "numFmt"):
                    if (n.get("numFmtId") or "").isdigit():
                        fmts[int(n.get("numFmtId"))] = n.get("formatCode") or ""
                xf_root = root.find(ns + "cellXfs")
                for xf in (xf_root if xf_root is not None else [])[:64000]:
                    prot = xf.find(ns + "protection")
                    locked = not (prot is not None and (prot.get("locked") or "").lower() in ("0", "false"))
                    xfs.append((int(xf.get("numFmtId") or 0), locked))
            self._styles = (fmts, xfs)
        return self._styles

    def kind_of(self, style: int) -> tuple[str, bool]:
        """``(kind, text format)`` of a cell style: date, number or text, from its number format."""
        fmts, xfs = self._read_styles()
        fid = xfs[style][0] if 0 <= style < len(xfs) else 0
        if fid in _BUILTIN_DATES:
            return "date", False
        if fid == 49:
            return "text", True
        if fid in _BUILTIN_NUMBERS:
            return "number", False
        code = fmts.get(fid, "")
        if code.strip() == "@":
            return "text", True
        if fid >= 164 and code and code.lower() != "general":
            return ("date" if _looks_like_date(code) else "number"), False
        return "text", False

    def locked(self, style: int) -> bool:
        _, xfs = self._read_styles()
        return xfs[style][1] if 0 <= style < len(xfs) else True

    def string(self, i: int) -> str:
        if self._strings is None:
            f, ns = _f(), "{%s}" % MAIN_NS
            part = next((p for t, p in self.rels.values() if t.endswith("/sharedStrings")), "xl/sharedStrings.xml")
            root = f.xml_root(self.zf, part)
            self._strings = []
            for si in (root if root is not None else [])[:200000]:
                runs = [si] + si.findall(ns + "r")   # its own text, or the runs of rich text (never the phonetic hints)
                self._strings.append("".join(t.text or "" for r in runs for t in r.findall(ns + "t")))
        return self._strings[i] if 0 <= i < len(self._strings) else ""

    def cell_text(self, sheet: Sheet, row: int, col: int) -> str:
        got = sheet.cells.get((row, col))
        if got is None or got[2] is None:
            return ""
        _, t, v, _ = got
        if t == "s" and (v or "").isdigit():
            return self.string(int(v)).strip()
        return (v or "").strip() if t in ("str", "inlineStr") else ""

    # ----------------------------------------------------------------------------------------------- the names
    def _analyze(self) -> list[Field]:
        f = _f()
        wanted = [n for n in self.names if n.name.lower().startswith(PREFIX) and len(n.name) > len(PREFIX)]
        out, count = [], {}
        for n in wanted:
            count.setdefault(n.name.lower(), []).append(n)
        fields = []
        for n in wanted:
            scope = "the workbook" if n.scope is None else (
                f"the sheet {self.sheets[n.scope][0]}" if n.scope < len(self.sheets) else "a sheet that is not there")
            fd = Field(n.name, n.name[len(PREFIX):], scope)
            twice = count[n.name.lower()]
            if len(twice) > 1:
                where = ", ".join(("the workbook" if t.scope is None else
                                   (f"the sheet {self.sheets[t.scope][0]}" if t.scope < len(self.sheets) else "a missing sheet"))
                                  for t in twice)
                fd.problem = (f"The name {n.name} is defined {len(twice)} times ({where}): each fill name is defined "
                              f"once ({self.main}).")
            else:
                fd.problem = self._place(fd, n.text) or ""
            fields.append(fd)
        limits: dict[str, tuple[int, int]] = {}
        for fd in fields:
            if fd.part and fd.rect:
                a, b = limits.get(fd.part, (0, 0))
                limits[fd.part] = (max(a, fd.rect[3]), max(b, fd.rect[2]))
        for fd in fields:
            if fd.part and fd.rect and not fd.problem:
                try:
                    self._describe(fd, limits[fd.part])
                except f.OfficeError as e:
                    fd.problem = str(e)
        return fields

    def _place(self, fd: Field, text: str) -> str:
        """Where a name points: sets the field's sheet, part and rectangle; the problem, in words, when it is no good."""
        if "#REF!" in text.upper():
            return (f"The name {fd.name} points to #REF! (the cell or sheet it named is gone): point it at one cell or "
                    f"one rectangle ({self.main}).")
        m = _REF.fullmatch(text)
        if not m:
            return (f"The name {fd.name} is not one cell or one rectangle on one sheet (it refers to {text[:80]!r}): "
                    f"name a single cell or a block of cells of one sheet ({self.main}).")
        sheet = (m.group(1) or "").replace("''", "'") if m.group(1) else m.group(2)
        found = next((s for s in self.sheets if s[0].lower() == sheet.lower()), None)
        if found is None:
            return f"The name {fd.name} points to the sheet {sheet!r}, which is not in the workbook ({self.main})."
        c1, r1 = col_number(m.group(3)), int(m.group(4))
        c2, r2 = (col_number(m.group(5)), int(m.group(6))) if m.group(5) else (c1, r1)
        c1, c2, r1, r2 = min(c1, c2), max(c1, c2), min(r1, r2), max(r1, r2)
        if c2 > 16384 or r2 > 1048576:
            return f"The name {fd.name} points past the last cell of a sheet ({self.main})."
        if (c2 - c1 + 1) * (r2 - r1 + 1) > MAX_RANGE_CELLS:
            return f"The name {fd.name} covers more than {MAX_RANGE_CELLS} cells, which is not filled ({self.main})."
        fd.sheet, fd.part, fd.rect, fd.shown = found[0], found[1], (c1, r1, c2, r2), (c1, r1, c2, r2)
        return ""

    def sheet(self, part: str, limit: tuple[int, int] = (0, 0)) -> Sheet:
        """The sheet's part, read once (``limit``: the row and column past which cells are not kept)."""
        if part not in self._sheets:
            self._sheets[part] = Sheet(self, part, limit)
        return self._sheets[part]

    def noted(self, part: str) -> tuple[set[tuple[int, int]], set[tuple[int, int]]]:
        """The cells (row, column) of a sheet part whose note holds :data:`MARK`, and those of them that are empty."""
        if part not in self._noted:
            try:
                notes = filecomments.notes_on(self.zf, part)   # noqa: F821
            except ValueError:   # notes nobody can read: Nova wrote no mark there
                notes = {}
            at = [rect for ref, words in notes.items() if MARK in words and (rect := _parse_rect(ref))]
            sh = Sheet(self, part, (max(r for _, r, _, _ in at), max(c for c, _, _, _ in at))) if at else None
            cells = {(r, c) for c, r, _, _ in at}
            self._noted[part] = cells, {(r, c) for r, c in cells if not (_words_at(self, sh, r, c) or "").strip()}
        return self._noted[part]

    def marked(self, part: str) -> set[tuple[int, int]]:
        """The cells (row, column) of a sheet part that are empty and whose note holds :data:`MARK`: marked for a person as one that
        holds the mark itself is. A cell with a value in it is not one, whatever its note still says."""
        return self.noted(part)[1]

    def _describe(self, fd: Field, limit: tuple[int, int]) -> None:
        sh = self.sheet(fd.part, limit)
        c1, r1, c2, r2 = fd.rect
        where = f"({fd.part})"
        first = sh.merge_at(c1, r1)
        if (c1, r1) == (c2, r2) or (first and first == (c1, r1, c2, r2)):  # one cell, or exactly one merged area
            if first and (first[0], first[1]) != (c1, r1):
                fd.problem = (f"The cell {_a1(fd.sheet, c1, r1, c1, r1)} ({fd.name}) is inside the merged area "
                              f"{cell_ref(first[0], first[1])}:{cell_ref(first[2], first[3])} but is not its top-left cell: "
                              f"name {cell_ref(first[0], first[1])} instead {where}.")
                return
            if first:
                fd.rect = (first[0], first[1], first[0], first[1])
                c1, r1, c2, r2 = fd.rect
        else:
            through = next((m for m in sh.merges if not (m[2] < c1 or m[0] > c2 or m[3] < r1 or m[1] > r2)), None)
            if through:
                fd.problem = (f"The range {fd.cells} ({fd.name}) runs through merged cells "
                              f"({cell_ref(through[0], through[1])}:{cell_ref(through[2], through[3])}): "
                              f"unmerge them, or name the one top-left cell {where}.")
                return
        if sh.protected:
            locked = [cell_ref(c, r) for r in range(r1, r2 + 1) for c in range(c1, c2 + 1)
                      if self.locked(sh.style_of(r, c))]
            if locked:
                more = f" and {len(locked) - 1} more" if len(locked) > 1 else ""
                fd.problem = (f"The cell {_a1(fd.sheet, *_parse_rect(locked[0]))}{more} of {fd.name} is locked on a "
                              f"protected sheet, so nothing could be put in it: unlock it (Format Cells, Protection) {where}.")
                return
        fd.kind, fd.text_format = self.kind_of(sh.style_of(r1, c1))
        fd.rows_max = r2 - r1 + 1
        if fd.is_range:
            for c in range(c1, c2 + 1):
                k, tf = self.kind_of(sh.style_of(r1, c))
                header = next((self.cell_text(sh, r, c) for r in range(r1 - 1, 0, -1) if self.cell_text(sh, r, c)), "")
                fd.columns.append({"header": header, "kind": k, "text_format": tf})
        fd.labels = {}
        left = next((self.cell_text(sh, r1, c) for c in range(c1 - 1, 0, -1) if self.cell_text(sh, r1, c)), "")
        above = next((self.cell_text(sh, r, c1) for r in range(r1 - 1, 0, -1) if self.cell_text(sh, r, c1)), "")
        if left:
            fd.labels["left"] = left[:200]
        if above:
            fd.labels["above"] = above[:200]
        fd.guidance = self._guidance(fd.part, c1, r1)

    def _guidance(self, part: str, col: int, row: int) -> str:
        """The input message of the data validation that covers the cell: its title and its prompt."""
        ns = "{%s}" % MAIN_NS
        root = _f().xml_root(self.zf, part)
        for dv in (root.iter(ns + "dataValidation") if root is not None else []):
            for ref in (dv.get("sqref") or "").split():
                rect = _parse_rect(ref)
                if rect and rect[0] <= col <= rect[2] and rect[1] <= row <= rect[3]:
                    title, prompt = (dv.get("promptTitle") or "").strip(), (dv.get("prompt") or "").strip()
                    return (f"{title}: {prompt}" if title and prompt else prompt or title)[:400]
        return ""


# ---------------------------------------------------------------------------------------------- public: reading
def fill_problems(data: bytes) -> list[str]:
    """What is wrong with the fill-in names of a workbook, in words naming the part (the upload check's Excel side)."""
    return [fd.problem for fd in Book(data).fields if fd.problem]


def read_fields(data: bytes) -> dict:
    """What a doer is told of an Excel template: ``fields`` (one for each ``fill_`` name that can be filled: ``name``,
    ``alias`` (the name without ``fill_``), ``sheet``, ``cells`` (as ``Inputs!B2`` or ``Labor!A5:D14``), ``kind``
    (``text``, ``number`` or ``date``), for a rectangle ``columns`` (``header``, ``kind``) and ``rows_max``, ``guidance``
    (the sheet's own input message) and ``labels`` (``left``, the words beside it, and ``above``)), ``skipped`` (a name
    that cannot be filled, in words) and ``text`` (the workbook's own words, cut at :data:`MAX_TEXT`).
    A template type is read as the workbook it makes."""
    data, _ = _f().template_to_document(data, "xltx")
    book = Book(data)
    fields, skipped = [], []
    for fd in book.fields:
        if fd.problem:
            skipped.append(fd.problem)
            continue
        one = {"name": fd.name, "alias": fd.alias, "sheet": fd.sheet, "cells": fd.cells, "kind": fd.kind,
               "guidance": fd.guidance, "labels": dict(fd.labels)}
        if fd.is_range:
            one["columns"] = [{"header": c["header"], "kind": c["kind"]} for c in fd.columns]
            one["rows_max"] = fd.rows_max
        fields.append(one)
    try:
        from nova import filetext
        words = (filetext.text_of(data, "x.xlsx") or "").strip()
    except Exception:  # noqa: BLE001 - the words are a help to the doer, not the fields
        words = ""
    return {"fields": fields, "skipped": list(dict.fromkeys(skipped)),
            "text": words[:MAX_TEXT] + (" ..." if len(words) > MAX_TEXT else "")}


# -------------------------------------------------------------------------------------------------------- values
def _shown(v) -> str:
    s = v if isinstance(v, str) else str(v)
    return f'"{s[:40]}{"..." if len(s) > 40 else ""}"'


def _serial(d: datetime.date | datetime.datetime, date1904: bool) -> str | None:
    """A date as Excel's serial number (the 1900 system, or 1904 when the workbook says so), None before its first day."""
    day = d.date() if isinstance(d, datetime.datetime) else d
    frac = 0.0
    if isinstance(d, datetime.datetime):
        frac = (d.hour * 3600 + d.minute * 60 + d.second + d.microsecond / 1e6) / 86400
    if date1904:
        days = (day - datetime.date(1904, 1, 1)).days
    elif day >= datetime.date(1900, 3, 1):
        days = (day - datetime.date(1899, 12, 30)).days  # Excel counts a 29 February 1900 that never was
    else:
        days = (day - datetime.date(1899, 12, 31)).days
    if days < 0 or (not date1904 and day < datetime.date(1900, 1, 1)):
        return None
    if not frac:
        return str(days)
    return (f"{days + frac:.10f}").rstrip("0").rstrip(".")


def typed_number(s: str) -> str | None:
    """The number a text is when it is typed into a cell of the General format, as a cell holds it: digits, a sign and one decimal
    point. None for any other text, which stays one: a code with a leading zero (``007``), more than :data:`MAX_DIGITS` digits, or
    anything else in it (``1,200``, ``$40``, ``12%``, ``1e5``)."""
    s = s.strip()
    return s.lstrip("+").rstrip(".") if _TYPED.fullmatch(s) and sum(c.isdigit() for c in s) <= MAX_DIGITS else None


def convert_value(v, kind: str, text_format: bool, date1904: bool) -> tuple | None:
    """``(how, text)`` to write for a value: ``("text", s)`` or ``("number", s)``; None leaves the cell as it is (a
    blank value). ``kind`` "text" with ``text_format`` is a cell of the Text format, where a number is written as the text it is;
    without it the cell's format is General, where a number given as text (``"40"``) is written as the number it is when typed
    (:func:`typed_number`), so that a total counts it. A ValueError names, as the end of a sentence, what the cell takes."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool) or isinstance(v, (list, dict)):
        raise ValueError({"text": "text", "number": "a number", "date": "a date (like 2026-12-31)"}[kind])
    if kind == "text":
        if isinstance(v, (int, float)):
            if isinstance(v, float) and not math.isfinite(v):
                raise ValueError("text")
            return ("text", str(v)) if text_format else ("number", repr(v) if isinstance(v, float) else str(v))
        s = _BAD_CHARS.sub("", str(v).replace("\r\n", "\n").replace("\r", "\n"))
        if len(s) > MAX_VALUE_TEXT:
            raise ValueError(f"text of at most {MAX_VALUE_TEXT} characters")
        number = None if text_format else typed_number(s)
        return ("text", s) if number is None else ("number", number)
    if kind == "number":
        if isinstance(v, (int, float)):
            if isinstance(v, float) and not math.isfinite(v):
                raise ValueError("a number")
            return "number", repr(v) if isinstance(v, float) else str(v)
        s = str(v).strip()
        if _NUMBER.fullmatch(s):
            return "number", s.lstrip("+")
        raise ValueError("a number")
    if isinstance(v, (datetime.datetime, datetime.date)):
        d = v
    else:
        try:
            s = str(v).strip()
            d = datetime.datetime.fromisoformat(s) if len(s) > 10 else datetime.date.fromisoformat(s)
        except ValueError:
            raise ValueError("a date (like 2026-12-31)") from None
    s = _serial(d, date1904)
    if s is None:
        raise ValueError("a date (like 2026-12-31) from 1900 on" if not date1904 else "a date from 1904 on")
    return "number", s


def plan(book: Book, values: dict) -> dict[str, dict[tuple[int, int], tuple]]:
    """What to write: ``{sheet part: {(row, column): (how, text)}}``; a ValueError in words, naming every wrong value
    and saying nothing was written, when any value is wrong."""
    if not isinstance(values, dict):
        raise ValueError("The values are an object with a value for each field, keyed by its name; nothing was written.")
    by_name = {}
    for fd in book.fields:
        by_name.setdefault(fd.name.lower(), fd)
        by_name.setdefault(fd.alias.lower(), fd)
    problems, edits = [], {}
    names = ", ".join(sorted({fd.alias for fd in book.fields if not fd.problem}))
    unknown = [str(k) for k in values if str(k).lower() not in by_name]
    if unknown:
        problems.append(f"These are not fields of the workbook: {', '.join(unknown)} (its fields are {names})")
    sheets_read = {}
    for key, v in values.items():
        fd = by_name.get(str(key).lower())
        if fd is None:
            continue
        if fd.problem:
            problems.append(f"{fd.title} cannot be filled: {fd.problem}".rstrip("."))
            continue
        c1, r1, c2, r2 = fd.rect
        sh = sheets_read.setdefault(fd.part, book.sheet(fd.part, (r2, c2)))
        out = edits.setdefault(fd.part, {})
        if not fd.is_range:
            if isinstance(v, (list, dict)):
                problems.append(f"{fd.title} is one cell: it takes one value, not a list")
                continue
            try:
                got = convert_value(v, fd.kind, fd.text_format, book.date1904)
            except ValueError as e:
                problems.append(f"{fd.title} takes {e}, not {_shown(v)}")
                continue
            if got:
                problems += _master(fd, sh, r1, c1)
                out[(r1, c1)] = got
            continue
        ncols = c2 - c1 + 1
        if not isinstance(v, list):
            problems.append(f"{fd.title} is a table of {fd.rows_max} rows and {ncols} columns: it takes a list of rows")
            continue
        if len(v) > fd.rows_max:
            problems.append(f"{fd.title} holds {fd.rows_max} rows; {len(v)} were given")
            continue
        for i, row in enumerate(v):
            row = row if isinstance(row, list) else ([row] if ncols == 1 else None)
            if row is None or len(row) != ncols:
                problems.append(f"{fd.title}, row {i + 1}, needs {ncols} values (one for each column), not "
                                f"{len(row) if row is not None else 'one'}")
                continue
            for j, cell in enumerate(row):
                col = fd.columns[j]
                try:
                    got = convert_value(cell, col["kind"], col["text_format"], book.date1904)
                except ValueError as e:
                    head = f' ("{col["header"]}")' if col["header"] else ""
                    problems.append(f"{fd.title}, row {i + 1}, column {j + 1}{head}, takes {e}, not {_shown(cell)}")
                    continue
                if got:
                    problems += _master(fd, sh, r1 + i, c1 + j)
                    out[(r1 + i, c1 + j)] = got
    if problems:
        done = [p if p.endswith(".") else p + "." for p in problems]
        if len(problems) == 1 and "nothing was written" not in problems[0]:
            raise ValueError(problems[0].rstrip(".") + "; nothing was written.")
        raise ValueError(" ".join(done) + " Nothing was written.")
    return {part: e for part, e in edits.items() if e}


def _master(fd: Field, sh: Sheet, row: int, col: int) -> list[str]:
    got = sh.cells.get((row, col))
    if got and got[3]:
        return [f"{cell_ref(col, row)} of {fd.title} holds a formula that other cells share: take the formula out of the "
                f"template, or name another cell"]
    return []


# -------------------------------------------------------------------------------------------------- writing sheets
def _attr(attrs: str, name: str) -> str | None:
    m = re.search(rf"""\s{re.escape(name)}\s*=\s*(?:"([^"]*)"|'([^']*)')""", attrs)
    return (m.group(1) if m.group(1) is not None else m.group(2)) if m else None


def _del_attr(attrs: str, name: str) -> str:
    return re.sub(rf"""\s{re.escape(name)}\s*=\s*(?:"[^"]*"|'[^']*')""", "", attrs)


def _elements(xml: str, tag: str, start: int, stop: int):
    """Each ``<tag ...>...</tag>`` (or ``<tag .../>``) of the text between ``start`` and ``stop``, in order, as
    ``(start, end, attributes, inner start, inner end)``; for a tag that does not nest."""
    rx = re.compile(rf"<{re.escape(tag)}(?=[\s/>])({_ATTRS})>")
    pos = start
    while True:
        m = rx.search(xml, pos, stop)
        if not m:
            return
        attrs = m.group(1)
        if attrs.endswith("/"):
            yield m.start(), m.end(), attrs[:-1], m.end(), m.end()
            pos = m.end()
        else:
            close = xml.find(f"</{tag}>", m.end(), stop)
            if close < 0:
                raise _f().OfficeError("a sheet is not well-formed XML (the file is damaged).")
            yield m.start(), close + len(tag) + 3, attrs, m.end(), close
            pos = close + len(tag) + 3


def _cell_xml(ref: str, attrs: str, how: str, text: str) -> str:
    keep = _del_attr(_del_attr(attrs, "r"), "t")
    if how == "text":
        return (f'<c r="{ref}"{keep} t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>')
    if how == "blank":   # nothing at all: an empty text would be one more thing a formula cannot add
        return f'<c r="{ref}"{keep}/>'
    return f'<c r="{ref}"{keep}><v>{text}</v></c>'


def _drop_cached(cell: str, p: str) -> str:
    """A formula cell without its cached value (and without the type that value had)."""
    if not re.search(rf"<{re.escape(p)}f(?=[\s/>])", cell):
        return cell
    m = re.match(rf"<{re.escape(p)}c({_ATTRS})>", cell)
    if not m or m.group(1).endswith("/"):
        return cell
    attrs = m.group(1)
    if _attr(attrs, "t") in ("str", "b", "e", "n"):
        attrs = _del_attr(attrs, "t")
    body = re.sub(rf"<{re.escape(p)}v(?:\s[^>]*)?/>|<{re.escape(p)}v(?:\s[^>]*)?>.*?</{re.escape(p)}v>", "",
                  cell[m.end():], flags=re.S)
    return f"<{p}c{attrs}>{body}"


def edit_sheet(xml: str, edits: dict[tuple[int, int], tuple], sheet: "Sheet | None", book: "Book | None", cached: bool = False) -> str:
    """The sheet's XML with ``edits`` (``{(row, column): (how, text)}``) written and every formula cell's cached value
    dropped (kept, with ``cached``). Rows and cells that are not touched are copied exactly as they are."""
    root = re.search(r"<(?:([A-Za-z_][\w.-]*):)?worksheet(?=[\s>])", xml)
    p = f"{root.group(1)}:" if root and root.group(1) else ""
    m = re.search(rf"<{re.escape(p)}sheetData(?=[\s/>])({_ATTRS})>", xml)
    if not m:
        if edits:
            raise _f().OfficeError("a sheet has no sheetData to write into.")
        return xml
    selfclosed = m.group(1).endswith("/")
    if selfclosed:
        head, data_start, data_end, tail = xml[:m.start()] + f"<{p}sheetData{m.group(1)[:-1]}>", m.end(), m.end(), \
            f"</{p}sheetData>" + xml[m.end():]
    else:
        close = xml.find(f"</{p}sheetData>", m.end())
        if close < 0:
            raise _f().OfficeError("a sheet is not well-formed XML (the file is damaged).")
        head, data_start, data_end, tail = xml[:m.end()], m.end(), close, xml[close:]
    wanted_rows = sorted({r for r, _ in edits})
    out, cursor, prev_row = [head], data_start, 0
    in_formulas = not cached and f"<{p}f" in xml[data_start:data_end]

    def new_row(r: int) -> str:
        return _row_xml(f"<{p}row r=\"{r}\">", [], {c: e for (rr, c), e in edits.items() if rr == r}, sheet, p, r) \
            + f"</{p}row>"

    for rs, re_, attrs, i0, i1 in (_elements(xml, f"{p}row", data_start, data_end) if data_end > data_start else ()):
        num = int(_attr(attrs, "r") or prev_row + 1)
        prev_row = num
        while wanted_rows and wanted_rows[0] < num:
            out.append(xml[cursor:rs])
            cursor = rs
            out.append(new_row(wanted_rows.pop(0)))
        touched = bool(wanted_rows and wanted_rows[0] == num)
        if touched:
            wanted_rows.pop(0)
        if not touched and not (in_formulas and f"<{p}f" in xml[rs:re_]):
            continue  # left as it is: copied with the text around it
        out.append(xml[cursor:rs])
        cursor = re_
        cells = [(cs, ce, ca, ci0, ci1) for cs, ce, ca, ci0, ci1 in _elements(xml, f"{p}c", i0, i1)] if i1 > i0 else []
        row_edits = {c: e for (rr, c), e in edits.items() if rr == num}
        open_tag = f"<{p}row{attrs.rstrip('/')}>"
        if touched:
            attrs2 = _del_attr(attrs.rstrip("/"), "spans")
            if _attr(attrs2, "r") is None:
                attrs2 = f' r="{num}"' + attrs2
            open_tag = f"<{p}row{attrs2}>"
        out.append(_row_xml(open_tag, [(xml, c) for c in cells], row_edits, sheet, p, num,
                            row_attrs=attrs, untouched=not touched, cached=cached) + f"</{p}row>")
    out.append(xml[cursor:data_end])
    for r in wanted_rows:
        out.append(new_row(r))
    out.append(tail)
    text = "".join(out)
    if edits:
        text = _grow_dimension(text, p, edits)
    return text


def _row_xml(open_tag, existing, row_edits, sheet, p, num, row_attrs: str = "", untouched: bool = False, cached: bool = False) -> str:
    """One row: ``existing`` cells (``(text, element)``), with ``row_edits`` (``{column: (how, text)}``) written into
    them or made in column order. Every cell of a touched row carries its own reference."""
    cells, prev_col = [], 0
    for xml, (cs, ce, ca, ci0, ci1) in existing:
        m = re.fullmatch(r"([A-Za-z]+)\d+", _attr(ca, "r") or "")
        col = col_number(m.group(1)) if m else prev_col + 1
        prev_col = col
        cells.append((col, ca, xml[cs:ce]))
    out, done = [], set()
    for col, ca, text in cells:
        if col in row_edits:
            how, value = row_edits[col]
            out.append((col, _cell_xml(cell_ref(col, num), ca.rstrip("/"), how, value)))
            done.add(col)
        else:
            if not untouched and _attr(ca, "r") is None:
                text = re.sub(rf"^<{re.escape(p)}c", f'<{p}c r="{cell_ref(col, num)}"', text, count=1)
            out.append((col, text if cached else _drop_cached(text, p)))
    for col, (how, value) in row_edits.items():
        if col not in done:
            style = sheet.style_of(num, col) if sheet is not None else 0
            out.append((col, _cell_xml(cell_ref(col, num), f' s="{style}"' if style else "", how, value)))
    out.sort(key=lambda x: x[0])
    return open_tag + "".join(c for _, c in out)


def _grow_dimension(xml: str, p: str, edits: dict) -> str:
    m = re.search(rf'<{re.escape(p)}dimension\s+ref="([^"]+)"', xml)
    got = _parse_rect(m.group(1)) if m else None
    if not got:
        return xml
    c1, r1, c2, r2 = got
    rows, cols = [r for r, _ in edits], [c for _, c in edits]
    c1, r1, c2, r2 = min(c1, *cols), min(r1, *rows), max(c2, *cols), max(r2, *rows)
    new = cell_ref(c1, r1) if (c1, r1) == (c2, r2) else f"{cell_ref(c1, r1)}:{cell_ref(c2, r2)}"
    return xml[:m.start(1)] + new + xml[m.end(1):]


# ----------------------------------------------------------------------------------------------- public: filling
def fill(data: bytes, values: dict, mark=()) -> bytes:
    """The workbook with ``values`` written into its ``fill_`` names (keyed by the full name or the alias): a text as an
    inline string, a number as a number, a date as the serial number Excel keeps (the 1904 system when the workbook says
    so), each in the cell's own style; for a rectangle, ``values`` is a list of rows (each a list with one value for each
    column). A blank value leaves its cell as it is. Only the top-left cell of a merged area is written, and a missing
    cell is made in order. Every formula cell's cached value is dropped, ``fullCalcOnLoad`` is set, and the calculation
    chain (the part, its relationship and its content type) is removed; every other part is copied byte for byte. A
    template (``.xltx``) comes out as the workbook it makes. A ValueError in words, before anything is written: too many
    rows ("Labor holds 10 rows; 12 were given; nothing was written."), the wrong number of columns, the wrong kind of value.

    ``mark``: the names (full, or the alias) of fields given no value whose first cell is to be marked for a person. A cell that takes
    a number or a date, and one a formula reads, is left empty, so that every total still adds up what is there: its note, by Nova,
    begins with :data:`MARK` and what is asked, and it is red for as long as it is empty. Any other cell holds :data:`MARK` itself, in
    red (a new font and cell style, made from the cell's own), and so does one whose note cannot be written. A cell given a value
    loses its mark: the line in its note, or the red, for the style the mark was made from."""
    data, _ = _f().template_to_document(data, "xltx")
    book = Book(data)
    todo = plan(book, values)
    left = _to_mark(book, mark, values)
    lines = _note_lines(book, left)
    given = [(part, cell_ref(c, r)) for part, edits in todo.items() for r, c in edits if (r, c) in book.noted(part)[0]]
    noted: set = set()
    if lines or given:
        data, noted = filecomments.mark_notes(data, lines, given, MARK)   # noqa: F821
        book = Book(data)
    restyle, empty = _marks(book, left, todo, noted)
    return write_cells(data, book, todo, restyle, empty)


def write_cells(data: bytes, book: Book, todo: dict[str, dict[tuple[int, int], tuple]], restyle=None, empty=None) -> bytes:
    """The workbook ``data`` (read as ``book``) with ``todo`` (``{sheet part: {(row, column): (how, text)}}``, ``how`` being
    "text", "number" or "blank") written as :func:`fill` writes it: each cell in its own style, every formula cell's cached value
    dropped, ``fullCalcOnLoad`` set and the calculation chain removed; every other part copied byte for byte. ``restyle``
    (``{sheet part: {(row, column): (style, red)}}``, from :func:`_marks`): cells whose style is made red, or put back. ``empty``
    (``{sheet part: ["B3", ...]}``): cells that are red for as long as nothing is in them."""
    f = _f()
    restyle, empty = restyle or {}, empty or {}
    styles = None
    if restyle or empty:
        text = f.xml_text(book.zf, _styles_part(book))
        styles = _Styles(text) if text is not None else None
    replace, remove = {}, set()
    for _, part in book.sheets:
        raw = f.part_bytes(book.zf, part)
        if raw is None:
            continue
        xml = f.guarded(raw, part).decode("utf-8-sig")
        new = edit_sheet(xml, todo.get(part, {}), book.sheet(part, (0, 0)) if part in todo else None, book)
        for (row, col), (style, red) in (restyle.get(part, {}).items() if styles is not None else ()):
            to = styles.red_of(style) if red else styles.plain_of(style)
            if to is not None and to != style:
                new = _set_style(new, cell_ref(col, row), to)
        for ref in empty.get(part, ()) if styles is not None else ():
            new = _red_while_empty(new, ref, styles)
        if new != xml:
            replace[part] = new.encode("utf-8")
    if styles is not None and styles.changed:
        replace[_styles_part(book)] = styles.xml.encode("utf-8")
    workbook = f.xml_text(book.zf, book.main) or ""
    replace[book.main] = _full_calc(workbook).encode("utf-8")
    chain = [path for t, path in book.rels.values() if t.endswith("/calcChain")] or (
        ["xl/calcChain.xml"] if "xl/calcChain.xml" in book.zf.namelist() else [])
    if chain:
        remove.update(chain)
        rels_part = posixpath.join(posixpath.dirname(book.main), "_rels", posixpath.basename(book.main) + ".rels")
        rels_xml = f.xml_text(book.zf, rels_part)
        if rels_xml is not None:
            replace[rels_part] = re.sub(rf"<(?:\w+:)?Relationship(?=[\s/>])({_ATTRS})/>", lambda m: ""
                                        if (_attr(m.group(1), "Type") or "").endswith("/calcChain") else m.group(0),
                                        rels_xml).encode("utf-8")
        types = f.xml_text(book.zf, "[Content_Types].xml")
        if types is not None:
            replace["[Content_Types].xml"] = re.sub(
                rf"<(?:\w+:)?Override(?=[\s/>])({_ATTRS})/>",
                lambda m: "" if (_attr(m.group(1), "PartName") or "").lstrip("/") in chain else m.group(0),
                types).encode("utf-8")
    return f.rewrite(data, replace, remove)


def _full_calc(xml: str) -> str:
    """The workbook's XML told to calculate everything when it is opened."""
    m = re.search(rf"<((?:\w+:)?)calcPr(?=[\s/>])({_ATTRS})>", xml)
    if m:
        attrs = _del_attr(m.group(2).rstrip("/"), "fullCalcOnLoad")
        closed = m.group(2).endswith("/")
        return xml[:m.start()] + f'<{m.group(1)}calcPr{attrs} fullCalcOnLoad="1"{"/" if closed else ""}>' + xml[m.end():]
    root = re.search(r"<((?:\w+:)?)workbook(?=[\s>])", xml)
    p = root.group(1) if root else ""
    later = re.search(rf"<{re.escape(p)}(?:oleSize|customWorkbookViews|pivotCaches|smartTagPr|smartTagTypes|webPublishing|"
                      rf"fileRecoveryPr|webPublishObjects|extLst)(?=[\s/>])", xml)
    at = later.start() if later else xml.rfind(f"</{p}workbook>")
    if at < 0:
        return xml
    return xml[:at] + f'<{p}calcPr fullCalcOnLoad="1"/>' + xml[at:]


def calculated(data: bytes, timeout: float | None = None) -> bytes | None:
    """The workbook after one pass through Collabora (``convert(data, "xlsx", "xlsx")``), which calculates a workbook
    that has no cached values, so the numbers its formulas make are in the file; None when Collabora is not set up or does not
    answer (in ``timeout`` seconds)."""
    from nova.integrations import convert
    return convert.convert(data, "xlsx", "xlsx", timeout=timeout) if convert.convert_url() else None


def recalculate(hub, data: bytes) -> bytes:
    """:func:`calculated`, or the file as it is when it could not be."""
    return calculated(data) or data


# ------------------------------------------------------------------------------------- what a field holds, and the mark
MARK = "{REQUIRES INPUT}"   # what a field nobody could answer holds, in a red font, or the note on its empty cell, until a person writes it
RED = "FFFF0000"
PINK = "FFFFC7CE"           # behind a cell left empty for a person: a red font shows nothing where there are no words
# the children of a worksheet that come after its ``conditionalFormatting``
_AFTER_FORMATS = {"dataValidations", "hyperlinks", "printOptions", "pageMargins", "pageSetup", "headerFooter", "rowBreaks", "colBreaks",
                  "customProperties", "cellWatches", "ignoredErrors", "smartTags", "drawing", "legacyDrawing", "legacyDrawingHF",
                  "drawingHF", "picture", "oleObjects", "controls", "webPublishItems", "tableParts", "extLst"}


def _words_at(book: Book, sh: Sheet, row: int, col: int) -> str | None:
    got = sh.cells.get((row, col))
    if got is None or got[2] is None:
        return None
    _, t, v, _ = got
    if t == "s" and (v or "").isdigit():
        return book.string(int(v))
    return v or ""


def _state(book: Book, fd: Field) -> str:
    c1, r1, c2, r2 = fd.rect
    sh = book.sheet(fd.part, (r2, c2))
    words = [w for r in range(r1, r2 + 1) for c in range(c1, c2 + 1) if (w := _words_at(book, sh, r, c)) is not None]
    if any(MARK in w for w in words) or any(c1 <= c <= c2 and r1 <= r <= r2 for r, c in book.marked(fd.part)):
        return "marked"
    return "filled" if any(w.strip() for w in words) else "empty"


def field_states(data: bytes) -> list[tuple[Field, str]]:
    """Each ``fill_`` name that can be filled, with what it holds: ``filled`` (a value in any of its cells), ``empty``, or
    ``marked`` (:data:`MARK` in one of its cells, or in the note on one that is empty). A template type is read as the workbook it makes."""
    data, _ = _f().template_to_document(data, "xltx")
    book = Book(data)
    return [(fd, _state(book, fd)) for fd in book.fields if not fd.problem and fd.rect]


def field_words(data: bytes) -> dict[str, str]:
    """What each ``fill_`` name of a workbook holds now, by its alias (the name without ``fill_``): the words of its cells, a
    rectangle's cells separated by a bar. A name that holds nothing, or is marked, is left out."""
    data, _ = _f().template_to_document(data, "xltx")
    book = Book(data)
    out = {}
    for fd in book.fields:
        if fd.problem or not fd.rect or _state(book, fd) != "filled":
            continue
        c1, r1, c2, r2 = fd.rect
        sh = book.sheet(fd.part, (r2, c2))
        words = [w.strip() for r in range(r1, r2 + 1) for c in range(c1, c2 + 1) if (w := _words_at(book, sh, r, c)) is not None]
        out.setdefault(fd.alias, " | ".join(w for w in words if w))
    return out


def marks_shown(data: bytes) -> bytes:
    """A copy of a workbook for a reader of its words, never kept: :data:`MARK` in each empty cell whose note holds it, and all the rest
    as it is, with what its formulas were last worked out to."""
    f, book = _f(), Book(data)
    replace = {part: edit_sheet(f.xml_text(book.zf, part) or "", {at: ("text", MARK) for at in book.marked(part)}, None, book, cached=True).encode("utf-8")
               for _, part in book.sheets if book.marked(part)}
    return f.rewrite(data, replace) if replace else data


def _to_mark(book: Book, mark, values: dict) -> list[Field]:
    """The fields of ``mark`` that are given no value."""
    given = {str(k).lower() for k, v in (values or {}).items() if v not in (None, "", [])}
    wanted = {str(n).lower() for n in mark or ()}
    return [fd for fd in book.fields if not fd.problem and fd.rect
            and (names := {fd.name.lower(), fd.alias.lower()}) & wanted and not names & given]


def _note_lines(book: Book, fields: list[Field]) -> dict[tuple[str, str], str]:
    """``{(sheet part, "B3"): line}``: of ``fields``, those whose first cell is left empty with its mark in a note (it takes a number or a
    date, or a formula of the workbook reads it), and the note's line: :data:`MARK`, then what is asked, in the sheet's own words where it has some."""
    out, found = {}, None
    for fd in fields:
        c1, r1 = fd.rect[:2]
        if fd.kind == "text":
            if found is None:
                try:
                    found = lib.xlsx_formulas.cells_read(book)   # noqa: F821
                except _f().OfficeError:   # a part that no fill reads is damaged
                    found = {}
            if not lib.xlsx_formulas.reads(found, fd.part, r1, c1):   # noqa: F821
                continue
        asks = fd.guidance or fd.labels.get("left") or fd.labels.get("above") or ""
        asks = asks if asks.casefold().startswith(fd.title.casefold()) else f"{fd.title}: {asks}" if asks else fd.title
        out[(fd.part, cell_ref(c1, r1))] = " ".join(f"{MARK} {asks}".replace("@", "").split())
    return out


def _marks(book: Book, left: list[Field], todo: dict, noted: set) -> tuple[dict[str, dict[tuple[int, int], tuple[int, bool]]], dict[str, list[str]]]:
    """``({sheet part: {(row, column): (its style now, red)}}, {sheet part: ["B3", ...]})``. The first: the first cell of each field of
    ``left``, made to hold :data:`MARK` in ``todo``, to be made red; and each cell ``todo`` writes a value into that holds the mark now, to
    have its red taken off. The second: the cells of ``left`` whose mark is in their note (``noted``), made empty in ``todo``."""
    out: dict = {}
    empty: dict = {}
    marked = {fd.name for fd in left}
    for fd in book.fields:
        if fd.problem or not fd.rect:
            continue
        c1, r1, c2, r2 = fd.rect
        sh = book.sheet(fd.part, (r2, c2))
        if fd.name in marked:
            if (fd.part, cell_ref(c1, r1)) in noted:
                todo.setdefault(fd.part, {})[(r1, c1)] = ("blank", "")
                empty.setdefault(fd.part, []).append(cell_ref(c1, r1))
                continue
            todo.setdefault(fd.part, {})[(r1, c1)] = ("text", MARK)
            out.setdefault(fd.part, {})[(r1, c1)] = (sh.style_of(r1, c1), True)
            continue
        for (row, col) in todo.get(fd.part, {}):
            if c1 <= col <= c2 and r1 <= row <= r2 and MARK in (_words_at(book, sh, row, col) or ""):
                out.setdefault(fd.part, {})[(row, col)] = (sh.style_of(row, col), False)
    return out, empty


def _styles_part(book: Book) -> str:
    return next((p for t, p in book.rels.values() if t.endswith("/styles")), "xl/styles.xml")


def _set_style(xml: str, ref: str, style: int) -> str:
    """The sheet's XML with the cell ``ref`` (as :func:`edit_sheet` wrote it) in the cell style ``style``."""
    rx = re.compile(rf'<((?:[A-Za-z_][\w.-]*:)?)c\s+r="{re.escape(ref)}"(?=[\s>/])({_ATTRS})>')
    return rx.sub(lambda m: f'<{m.group(1)}c r="{ref}" s="{style}"{_del_attr(m.group(2), "s")}>', xml, count=1)


def _red_while_empty(xml: str, ref: str, styles: "_Styles") -> str:
    """The sheet's XML with a rule that shows the cell ``ref`` in red while it is empty: a rule of the sheet, not a style of the cell, so
    whatever is typed there has the look the template gave it."""
    test = f"LEN({ref})=0"
    if f">{test}</" in xml:   # marked before, and emptied again
        return xml
    at, p, _ = filecomments.place_in_sheet(xml, _AFTER_FORMATS)   # noqa: F821
    last = max([int(n) for n in re.findall(r'\spriority="(\d+)"', xml)] + [0])
    return (f'{xml[:at]}<{p}conditionalFormatting sqref="{ref}"><{p}cfRule type="expression" dxfId="{styles.empty_look()}" priority="{last + 1}">'
            f"<{p}formula>{test}</{p}formula></{p}cfRule></{p}conditionalFormatting>{xml[at:]}")


class _Styles:
    """The workbook's styles part as text: a red cell style made from a cell's own (a copy of its font in red, and a copy of
    its style with that font), each made once; and the style a red one was made from, found again. (A plain class: a module's
    lib/ code is not an importable module.)"""

    def __init__(self, xml: str):
        self.xml, self.changed = xml, False
        root = re.search(r"<(?:([A-Za-z_][\w.-]*):)?styleSheet(?=[\s>])", xml)
        self.p = f"{root.group(1)}:" if root and root.group(1) else ""
        self._red: dict[int, int] = {}

    def _block(self, name: str):
        m = re.search(rf"<{re.escape(self.p)}{name}(?=[\s>/])({_ATTRS})>", self.xml)
        if not m or m.group(1).endswith("/"):
            return None
        close = self.xml.find(f"</{self.p}{name}>", m.end())
        return (m.start(), m.end(), close) if close >= 0 else None

    def _items(self, block: str, tag: str) -> list[tuple]:
        b = self._block(block)
        return list(_elements(self.xml, f"{self.p}{tag}", b[1], b[2])) if b else []

    def _append(self, block: str, item: str, count: int) -> None:
        b = self._block(block)
        opening = self.xml[b[0]:b[1]]
        opening = (re.sub(r'\scount="\d*"', f' count="{count}"', opening) if re.search(r'\scount="', opening)
                   else opening[:-1] + f' count="{count}">')
        self.xml = self.xml[:b[0]] + opening + self.xml[b[1]:b[2]] + item + self.xml[b[2]:]
        self.changed = True

    def empty_look(self) -> int:
        """The index of the look (a ``dxf``) of a cell left empty for a person, made the first time."""
        p = self.p
        look = (f'<{p}dxf><{p}font><{p}color rgb="{RED}"/></{p}font><{p}fill><{p}patternFill patternType="solid"><{p}fgColor rgb="{PINK}"/>'
                f'<{p}bgColor rgb="{PINK}"/></{p}patternFill></{p}fill></{p}dxf>')
        if self._block("dxfs") is None:
            self.xml, found = re.subn(rf"<{re.escape(p)}dxfs(?=[\s/])({_ATTRS})/>", f'<{p}dxfs count="0"></{p}dxfs>', self.xml, count=1)
            if not found:
                later = re.search(rf"<{re.escape(p)}(?:tableStyles|colors|extLst)(?=[\s/>])", self.xml)
                at = later.start() if later else self.xml.rfind(f"</{p}styleSheet>")
                self.xml = f'{self.xml[:at]}<{p}dxfs count="0"></{p}dxfs>{self.xml[at:]}'
        looks = [self.xml[s:e] for s, e, *_ in self._items("dxfs", "dxf")]
        if look not in looks:
            self._append("dxfs", look, len(looks) + 1)
            looks.append(look)
        return looks.index(look)

    def _font(self, font_id: int) -> str:
        fonts = self._items("fonts", "font")
        if 0 <= font_id < len(fonts):
            s, e = fonts[font_id][0], fonts[font_id][1]
            return self.xml[s:e]
        return f"<{self.p}font/>"

    def _no_color(self, font: str) -> str:
        font = re.sub(rf"<{re.escape(self.p)}color(?=[\s/>])({_ATTRS})/>", "", font)
        return re.sub(rf"<{re.escape(self.p)}font(?=[\s>])({_ATTRS})>\s*</{re.escape(self.p)}font>", f"<{self.p}font/>", font)

    def _is_red(self, font: str) -> bool:
        return bool(re.search(rf'<{re.escape(self.p)}color\s+rgb="{RED}"', font, re.I))

    def red_of(self, style: int) -> int | None:
        """The index of the red copy of the cell style ``style`` (made the first time), or None where the styles part cannot
        hold one."""
        if style in self._red:
            return self._red[style]
        xfs, fonts = self._items("cellXfs", "xf"), self._items("fonts", "font")
        if not xfs or not fonts:
            return None
        xs, xe, xattrs = xfs[style if 0 <= style < len(xfs) else 0][:3]
        font = self._no_color(self._font(int(_attr(xattrs, "fontId") or 0)))
        red = f'<{self.p}color rgb="{RED}"/>'
        font = (f"<{self.p}font>{red}</{self.p}font>" if re.fullmatch(rf"<{re.escape(self.p)}font\s*/>", font)
                else font.replace(f"</{self.p}font>", f"{red}</{self.p}font>"))
        same = next((i for i, (s, e, *_) in enumerate(fonts) if self.xml[s:e] == font), None)
        if same is None:   # a red font like it is made once, and used by every red style made from it
            self._append("fonts", font, len(fonts) + 1)
            same = len(fonts)
        xfs = self._items("cellXfs", "xf")   # the fonts block may have grown: read the styles again
        xs, xe, xattrs = xfs[style if 0 <= style < len(xfs) else 0][:3]
        xf = self.xml[xs:xe]
        attrs = _del_attr(_del_attr(xattrs, "fontId"), "applyFont")
        xf = re.sub(rf"^<{re.escape(self.p)}xf{re.escape(xattrs)}", f'<{self.p}xf{attrs} fontId="{same}" applyFont="1"', xf, count=1)
        self._append("cellXfs", xf, len(xfs) + 1)
        self._red[style] = len(xfs)
        return len(xfs)

    def plain_of(self, style: int) -> int | None:
        """The cell style a red one (:meth:`red_of`) was made from: the first style that is the same but for a font that is the
        same but for its colour, and not red; None when ``style`` is not red or none is found."""
        xfs = self._items("cellXfs", "xf")
        if not 0 <= style < len(xfs):
            return None
        xs, xe, xattrs = xfs[style][:3]
        font = self._font(int(_attr(xattrs, "fontId") or 0))
        if not self._is_red(font):
            return None
        bare = self._no_color(font)
        rest = (_del_attr(_del_attr(xattrs, "fontId"), "applyFont"), self.xml[xfs[style][3]:xfs[style][4]])
        for j, (s, e, attrs, i0, i1) in enumerate(xfs):
            if j == style or (_del_attr(_del_attr(attrs, "fontId"), "applyFont"), self.xml[i0:i1]) != rest:
                continue
            other = self._font(int(_attr(attrs, "fontId") or 0))
            if not self._is_red(other) and self._no_color(other) == bare:
                return j
        return None
