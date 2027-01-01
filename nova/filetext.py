"""The words of a stored file, as plain text.

A file's text is what a member is shown about a file without opening it: an agent asked about a document reads it
here, and a field ``from_file`` an attachment is filled with it. OpenDocument (``.odt``, ``.ods``, ``.odp``) and Word
(``.docx``, ``.xlsx``, ``.pptx``) files are zip archives of XML, read with ``zipfile`` and ``xml.etree`` (a workbook's
cached cell values, never its formulas; a deck's slides in presentation order, with their notes); a plain text file (``.txt``,
``.csv``, ``.md``, any ``text/*``) is its own text, and so is a bank's OFX export (:func:`csv_type` and
:func:`ofx_type` say a file is one by its bytes); a PDF's words are its text layer, read with pypdf (the one place
the hub uses it), from at most :data:`MAX_PAGES` pages. A PDF with no text layer (a scan) and a picture have no text
here: :func:`text_of` returns None and the caller says "text not available". A picture is for a model that can see
(:func:`picture_type`), and so are a scan's pages (:func:`page_pictures`): each page's picture taken out of the PDF as
it is kept there (a JPEG as it is, other pixels made into a PNG here), for a model on the premises to read. Nothing
here renders a page: a picture in an encoding read nowhere here (a fax's, JBIG2, JPEG 2000) is a page no model reads,
and the caller says so.

Nothing here runs or follows what a file says: no entities, no external references (a file declaring a DTD is not
read), and no more than :data:`MAX_XML` bytes of XML are inflated, so a small archive cannot grow without end. A PDF
is only read for its text and its pages' pictures: no scripts, forms or attachments in it are opened, and any error
reading it is "no text" (or "no pages"). One thing is written: :func:`stamp_pdf` draws a word (OBSOLETE) across each page
of a PDF a record that is out of use hands out, and says None for a file it cannot rewrite.
"""

from __future__ import annotations

import io
import posixpath
import re
import struct
import zipfile
import zlib
import xml.etree.ElementTree as ET
from datetime import date, datetime, time, timedelta
from itertools import islice

MAX_XML = 20 * 1024 * 1024  # bytes of XML inflated from one archive
MAX_TEXT = 200_000  # characters handed on; the rest is cut, and said to be
MAX_PAGES = 50  # pages of a PDF read for their words
_DEFAULT = object()  # a limit the caller did not pass: the module's value when the call is made
MAX_PICTURE = 10 * 1024 * 1024  # bytes of a picture shown to a model
MAX_PIXELS = 40_000_000  # pixels of one page's picture made into a PNG here (a page scanned at 600 dpi is 34 million)
PDF = "application/pdf"
PICTURES = (("image/png", b"\x89PNG\r\n\x1a\n"), ("image/jpeg", b"\xff\xd8\xff"))
PLAIN = {"txt", "csv", "tsv", "md", "markdown", "text"}
ODF = {"odt", "ods", "odp", "odg"}
XLSX = {"xlsx", "xlsm", "xltx", "xltm"}
PPTX = {"pptx", "pptm", "potx", "potm", "ppsx", "ppsm"}
MAX_SHEETS = 100  # sheets of one workbook read
MAX_SHEET_ROWS = 5000  # non-empty rows of one sheet read
MAX_SHEET_COLS = 256  # columns of one sheet read (a cell further right is left out)
MAX_SLIDES = 500  # slides of one deck read
MAX_OFFICE_CHARS = 1_000_000  # characters of one workbook or deck read; the rest is cut, and said to be

_ODF_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_ODF_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_ODF_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
_ODF_DRAW = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
_ODF_PRES = "urn:oasis:names:tc:opendocument:xmlns:presentation:1.0"
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_P = "http://schemas.openxmlformats.org/presentationml/2006/main"
_R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_XLSX_TYPES = ("spreadsheetml", "ms-excel.sheet.macroenabled", "ms-excel.template.macroenabled")
_PPTX_TYPES = ("presentationml", "ms-powerpoint.presentation.macroenabled", "ms-powerpoint.slideshow.macroenabled",
               "ms-powerpoint.template.macroenabled")


def kind_words(ctype: str, name: str = "") -> str:
    """A file's kind in words a person reads (Word document, Excel workbook, PDF, picture), from its content type
    (its name's ending when the type says nothing); never the raw type."""
    ct = (ctype or "").split(";", 1)[0].strip().lower()
    ext = extension(name) if name else ""
    if "wordprocessingml" in ct or ct == "application/msword" or ext in ("docx", "doc"):
        return "Word document"
    if "spreadsheetml" in ct or ct == "application/vnd.ms-excel" or ext in ("xlsx", "xls"):
        return "Excel workbook"
    if "presentationml" in ct or ct == "application/vnd.ms-powerpoint" or ext in ("pptx", "ppt"):
        return "PowerPoint presentation"
    if ct == "application/vnd.oasis.opendocument.text" or ext == "odt":
        return "Text document"
    if ct == "application/vnd.oasis.opendocument.spreadsheet" or ext == "ods":
        return "Spreadsheet"
    if ct == "application/vnd.oasis.opendocument.presentation" or ext == "odp":
        return "Presentation"
    if ct == "application/pdf" or ext == "pdf":
        return "PDF"
    if ct.startswith("image/"):
        return "Picture"
    if ct == "text/csv" or ext == "csv":
        return "CSV file"
    if ct.startswith("text/") or ext in ("txt", "md"):
        return "Text file"
    return "File"


def extension(name: str) -> str:
    n = (name or "").rsplit("/", 1)[-1]
    return n.rsplit(".", 1)[-1].lower() if "." in n else ""


def part(zf: zipfile.ZipFile, member: str) -> bytes | None:
    """One XML part of an archive, or None: not there, over :data:`MAX_XML`, or with a DTD or an entity of its own."""
    try:
        info = zf.getinfo(member)
    except KeyError:
        return None
    if info.file_size > MAX_XML:
        return None
    with zf.open(info) as fh:
        raw = fh.read(MAX_XML + 1)
    return None if len(raw) > MAX_XML or b"<!DOCTYPE" in raw[:4096] or b"<!ENTITY" in raw else raw


def _xml(zf: zipfile.ZipFile, member: str):
    raw = part(zf, member)
    try:
        return ET.fromstring(raw) if raw is not None else None
    except ET.ParseError:
        return None


def _odf_inline(el) -> str:
    T = "{%s}" % _ODF_TEXT
    s = [el.text or ""]
    for c in el:
        if c.tag == T + "s":
            s.append(" " * int(c.get(T + "c", "1") or 1))
        elif c.tag == T + "tab":
            s.append("\t")
        elif c.tag == T + "line-break":
            s.append("\n")
        elif c.tag in (T + "note", "{%s}annotation" % _ODF_OFFICE):
            pass  # footnotes and comments in the file are not its text
        else:
            s.append(_odf_inline(c))
        s.append(c.tail or "")
    return "".join(s)


def _odf_text(root, marks: list | None = None, part=None) -> str:
    """Paragraphs and headings, in order; a table's cells on one line, separated by tabs. ``marks``: when given, each
    line is also appended to it as ``(heading level, text)``, level 0 for a paragraph or a table row. A spreadsheet or
    a presentation is read as :func:`_odf_office` reads it."""
    T = "{%s}" % _ODF_TEXT
    got = _odf_office(root, part)
    if got is not None:
        if marks is not None:
            marks.extend(got.marks)
        return "\n".join(t for _, t in got.marks)
    inline = _odf_inline
    out: list[str] = []

    def walk(el) -> None:
        for c in el:
            if c.tag in (T + "p", T + "h"):
                out.append(inline(c))
                if marks is not None:
                    level = c.get(T + "outline-level") if c.tag == T + "h" else None
                    marks.append((int(level) if level and level.isdigit() else 1 if c.tag == T + "h" else 0, out[-1]))
            elif c.tag == "{%s}table-row" % _ODF_TABLE:
                cells = ["\n".join(inline(p) for p in cell.iter() if p.tag in (T + "p", T + "h"))
                         for cell in c if cell.tag.endswith("}table-cell")]
                while cells and not cells[-1]:
                    cells.pop()
                if cells:
                    out.append("\t".join(cells))
                    if marks is not None:
                        marks.append((0, out[-1]))
            else:
                walk(c)

    walk(root)
    return "\n".join(out)


def _docx_text(root, marks: list | None = None) -> str:
    """Paragraphs in order. ``marks``: when given, each paragraph is also appended to it as ``(heading level, text)``
    (level 0 for a paragraph that is not a heading: its style says)."""
    W = "{%s}" % _W
    out: list[str] = []
    for p in root.iter(W + "p"):
        s = []
        for el in p.iter():
            if el.tag == W + "t":
                s.append(el.text or "")
            elif el.tag == W + "tab":
                s.append("\t")
            elif el.tag in (W + "br", W + "cr"):
                s.append("\n")
        out.append("".join(s))
        if marks is not None:
            style = p.find(f"{W}pPr/{W}pStyle")
            name = (style.get(W + "val") if style is not None else "") or ""
            m = re.fullmatch(r"(?i)(?:heading|titre)\s*([1-9])", name)
            marks.append((int(m.group(1)) if m else 1 if name.lower() == "title" else 0, out[-1]))
    return "\n".join(out)


MAX_CONTROLS = 2000  # fill-in fields of one Word file read
MAX_AROUND = 300  # characters of the words around one field kept


def docx_controls(data: bytes) -> list[dict]:
    """The fill-in fields (content controls, ``<w:sdt>``) in the body of a Word file, in document order, read here
    with the guarded XML reading above and no help from a converter: ``[{tag, alias, placeholder, around}]``. ``around``
    is the table row (cells joined by `` | ``) or the paragraph the field sits in, with each field written as
    ``[tag]``: the template's own words about it, e.g. ``Theme: [theme]``. Anything that is not a readable Word file
    gives none."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            root = _xml(zf, "word/document.xml")
    except (zipfile.BadZipFile, OSError, ValueError):
        return []
    if root is None:
        return []
    W = "{%s}" % _W
    parent = {c: p for p in root.iter() for c in p}

    def val(el, name):
        pr = el.find(W + "sdtPr")
        t = pr.find(W + name) if pr is not None else None
        return (t.get(W + "val") if t is not None else "") or ""

    def words(el) -> str:  # the text of an element, a field in it written as [tag]
        out = []
        for c in el:
            if c.tag == W + "sdt":
                out.append(f"[{val(c, 'tag') or val(c, 'alias') or 'field'}]")
            elif c.tag == W + "t":
                out.append(c.text or "")
            elif c.tag == W + "tab":
                out.append(" ")
            elif c.tag == W + "tc":
                out.append(" " + words(c).strip() + " |")
            elif c.tag in (W + "sdtPr", W + "pPr", W + "rPr", W + "tcPr", W + "trPr"):
                continue
            else:
                out.append(words(c))
            if c.tag in (W + "p", W + "br"):
                out.append(" ")
        return "".join(out)

    found = []
    for sdt in root.iter(W + "sdt"):
        if len(found) >= MAX_CONTROLS:
            break
        at, row, up = None, None, parent.get(sdt)
        while up is not None:  # the row it is in, else the paragraph: a field's label is often in the cell beside it
            if up.tag == W + "tr":
                row = up
                break
            if up.tag == W + "p" and at is None:
                at = up
            up = parent.get(up)
        at = row if row is not None else at
        around = " ".join(words(at).split()).strip(" |") if at is not None else ""
        content = sdt.find(W + "sdtContent")
        holds = " ".join("".join(t.text or "" for t in content.iter(W + "t")).split()) if content is not None else ""
        found.append({"tag": val(sdt, "tag"), "alias": val(sdt, "alias"), "placeholder": holds[:MAX_AROUND],
                      "around": around[:MAX_AROUND] or f"[{val(sdt, 'tag')}]"})
    return found


def docx_control_colours(data: bytes) -> dict[tuple[str, str], int]:
    """The text colour (``0xRRGGBB``) of the first words of each fill-in field in the body of a Word file, by ``(tag, id)``,
    read with the guarded XML reading above. A field whose words have no colour of their own is left out."""
    W = "{%s}" % _W
    found: dict[tuple[str, str], int] = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            root = _xml(zf, "word/document.xml") if "word/document.xml" in zf.namelist() else None
            for sdt in root.iter(W + "sdt") if root is not None else ():
                pr, content = sdt.find(W + "sdtPr"), sdt.find(W + "sdtContent")
                if pr is None or content is None:
                    continue
                run = next((r for r in content.iter(W + "r") if any(t.text for t in r.findall(W + "t"))), None)
                colour = run.find(f"{W}rPr/{W}color") if run is not None else None
                value = colour.get(W + "val") or "" if colour is not None else ""
                if re.fullmatch(r"[0-9A-Fa-f]{6}", value):
                    said = [pr.find(W + name) for name in ("tag", "id")]
                    found[tuple((el.get(W + "val") or "") if el is not None else "" for el in said)] = int(value, 16)
    except Exception:  # noqa: BLE001 - an unreadable file has none
        return {}
    return found


def docx_outside_controls(data: bytes) -> list[tuple[str, str, str]]:
    """The fill-in fields of a Word file that are not in its body, each as ``(where, tag, id)``, ``where`` being ``header``,
    ``footer``, ``footnotes`` or ``endnotes``, read with the guarded XML reading above. Anything that is not a readable Word
    file gives none."""
    W = "{%s}" % _W
    found: list[tuple[str, str, str]] = []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for part in sorted(zf.namelist()):
                where = re.fullmatch(r"word/(header|footer|footnotes|endnotes)\d*\.xml", part)
                root = _xml(zf, part) if where else None
                for pr in root.iter(W + "sdtPr") if root is not None else ():
                    said = [pr.find(W + name) for name in ("tag", "id")]
                    found.append((where.group(1), *((el.get(W + "val") or "") if el is not None else "" for el in said)))
    except (zipfile.BadZipFile, OSError, ValueError):
        return []
    return found[:MAX_CONTROLS]


# ------------------------------------------------------------------------------------- Excel and PowerPoint (OOXML)
def _is_xlsx(ext: str, ctype: str) -> bool:
    return ext in XLSX or any(t in ctype for t in _XLSX_TYPES)


def _is_pptx(ext: str, ctype: str) -> bool:
    return ext in PPTX or any(t in ctype for t in _PPTX_TYPES)


def _rels(zf: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str]]:
    """The relationships of a package part: ``{id: (type, path of the target in the archive)}``."""
    folder, name = posixpath.split(part)
    root = _xml(zf, posixpath.join(folder, "_rels", name + ".rels"))
    out = {}
    for r in root.iter("{%s}Relationship" % _REL) if root is not None else ():
        if r.get("TargetMode") == "External" or not r.get("Id") or not r.get("Target"):
            continue
        t = r.get("Target")
        path = posixpath.normpath(t[1:] if t.startswith("/") else posixpath.join(folder, t))
        out[r.get("Id")] = (r.get("Type") or "", path)
    return out


class _Budget:
    """Blocks ``(level, text)`` of one workbook or deck, up to :data:`MAX_OFFICE_CHARS` characters in all."""

    def __init__(self) -> None:
        self.marks: list[tuple[int, str]] = []
        self.size = 0
        self.cut = False  # a limit left something out
        self.content = False  # something besides headings was written

    def add(self, level: int, text: str) -> bool:
        if self.size + len(text) > MAX_OFFICE_CHARS:
            if not self.cut:
                self.marks.append((0, f"(cut at {MAX_OFFICE_CHARS} characters)"))
            self.cut = True
            return False
        self.marks.append((level, text))
        self.size += len(text) + 1
        self.content = self.content or level == 0
        return True

    def note(self, text: str) -> None:
        self.cut = True
        self.marks.append((0, text))


def _col(ref: str) -> int:
    """The column of a cell reference (``AB12`` is 27, from 0); -1 when it has none."""
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + ord(ch.upper()) - 64
    return n - 1


def _rich_text(el) -> str:
    """The text of a shared string (``si``) or an inline one (``is``): its runs joined, its phonetic guides left out."""
    S = "{%s}" % _S
    return "".join(t.text or "" for c in el if c.tag in (S + "t", S + "r")
                   for t in ([c] if c.tag == S + "t" else c.iter(S + "t")))


def _shared_strings(zf: zipfile.ZipFile, path: str) -> list[str]:
    root = _xml(zf, path)
    return [_rich_text(si) for si in root.iter("{%s}si" % _S)] if root is not None else []


# the numbers of Excel's own formats that show a date, a time or both; any other format says so in its code
_DATE_FORMATS = frozenset([*range(14, 18), 22, *range(27, 32), 36, *range(50, 59)])
_TIME_FORMATS = frozenset([18, 19, 20, 21, 32, 33, 34, 35, 45, 46, 47])
_NOT_CODE = re.compile(r'"[^"]*"|\\.|_.|\*.|\[(?!h+\]|m+\]|s+\])[^\]]*\]', re.I)


def _date_styles(zf: zipfile.ZipFile) -> tuple[frozenset[int], date]:
    """The cell styles of a workbook that show a number as a date, and the day its numbers count from. A style that shows a
    time only, or a length of time, is not among them."""
    S = "{%s}" % _S
    book, styles = _xml(zf, "xl/workbook.xml"), _xml(zf, "xl/styles.xml")
    pr = book.find(S + "workbookPr") if book is not None else None
    start = date(1904, 1, 1) if pr is not None and pr.get("date1904") in ("1", "true") else date(1899, 12, 30)
    if styles is None:
        return frozenset(), start
    codes = {f.get("numFmtId"): _NOT_CODE.sub("", (f.get("formatCode") or "").split(";")[0]) for f in styles.iter(S + "numFmt")}
    def dated(n: str) -> bool:
        if n in codes:
            return bool(re.search("[yd]", codes[n], re.I)) and "general" not in codes[n].lower()
        return n.isdigit() and int(n) in _DATE_FORMATS
    xfs = styles.find(S + "cellXfs")
    return frozenset(i for i, x in enumerate(xfs if xfs is not None else ()) if dated(x.get("numFmtId") or "0")), start


def _as_date(value: str, start: date) -> str:
    """The number of a cell shown as a date, written as a date (``2026-07-08``, with its time when it has one); the number
    itself when it is no day Excel knows."""
    try:
        days = float(value)
        if not 1 <= days < 2958466:                 # the days Excel shows: to the end of the year 9999
            return value
        at = datetime.combine(start, time()) + timedelta(minutes=round(days * 1440))
    except (ValueError, OverflowError):
        return value
    return at.date().isoformat() if at.time() == time() else at.strftime("%Y-%m-%d %H:%M")


def _cell_text(c, shared: list[str], dated: frozenset[int] = frozenset(), start: date = date(1899, 12, 30)) -> str:
    """What a cell shows: its string, number or boolean, or the value its formula last had (the formula itself is
    never read). A number in a style of ``dated`` is written as the date it shows (:func:`_date_styles`)."""
    S = "{%s}" % _S
    kind = c.get("t") or "n"
    if kind == "inlineStr":
        el = c.find(S + "is")
        v = _rich_text(el) if el is not None else ""
    else:
        el = c.find(S + "v")
        v = (el.text or "") if el is not None else ""
        if kind == "s":
            try:
                v = shared[int(v)]
            except (ValueError, IndexError):
                v = ""
        elif kind == "b":
            v = {"1": "TRUE", "0": "FALSE"}.get(v.strip(), v)
        elif kind == "n" and v and (c.get("s") or "").isdigit() and int(c.get("s")) in dated:
            v = _as_date(v, start)
    return re.sub(r"\s*[\r\n]+\s*", " ", v).strip()


def _col_letters(i: int) -> str:
    """The letters of a column from 0 (``0`` is A, ``26`` is AA)."""
    out = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(65 + r) + out
    return out


def _sheet_lines(rows: list[tuple[int, list[str]]], sheet: str = "", part=None) -> list[str]:
    """A sheet's kept rows as lines: first the column letters (a blank where a row's number goes), as wide as the widest
    row, then each row led by its real 1-based row number, so a skipped empty row never shifts the numbers. ``part``: what of
    ``sheet`` an agent is given (``agent_reads.Part``); a sheet not given whole starts with a note and has no row numbers."""
    rows, note = part.rows(sheet, rows) if part is not None else (rows, "")
    if not rows:
        return [note]
    width = max(len(cells) for _, cells in rows)
    return [*([note] if note else []), "   | " + " | ".join(_col_letters(i) for i in range(width))] + [
        f"{'  ' if note else num} | " + " | ".join(cells) for num, cells in rows]


def _sheet_rows(root, shared: list[str], dated: frozenset[int], start: date) -> tuple[list[tuple[int, list[str]]], bool]:
    """A sheet's non-empty rows, each ``(its number, its cells)``, and whether :data:`MAX_SHEET_ROWS` left some out."""
    S = "{%s}" % _S
    kept: list[tuple[int, list[str]]] = []
    number = 0  # the row's own number; a row with no ``r`` is the one after the last
    for row in root.iter(S + "row"):
        r = row.get("r") or ""
        number = int(r) if r.isdigit() and int(r) > 0 else number + 1
        cells: dict[int, str] = {}
        nxt = 0  # the column of a cell with no reference: the one after the last
        for c in row.iter(S + "c"):
            col = _col(c.get("r") or "")
            col = col if col >= 0 else nxt
            nxt = col + 1
            text = _cell_text(c, shared, dated, start) if col < MAX_SHEET_COLS else ""
            if text:
                cells[col] = text
        if not cells:
            continue
        if len(kept) >= MAX_SHEET_ROWS:
            return kept, True
        kept.append((number, [cells.get(i, "") for i in range(max(cells) + 1)]))
    return kept, False


def table_of(data: bytes, name: str, n: int) -> list[list[str]] | None:
    """The rows, each its cells' words, of the ``n``-th table of a Word file (``.docx``; one inside another is counted after it) or of the
    ``n``-th visible sheet of an Excel one, from 1; None when it has fewer. An empty row of a sheet is left out, as in its words. ValueError, in
    words: another kind of file, one that cannot be read, or more than is read of one."""
    ext = extension(name)
    if ext != "docx" and ext not in XLSX:
        raise ValueError("a table is read from a .docx or an Excel file")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            rows = _docx_table(zf, n) if ext == "docx" else _xlsx_table(zf, n)
    except (zipfile.BadZipFile, KeyError, NotImplementedError, OSError, zlib.error, RuntimeError):
        raise ValueError("the file cannot be read") from None
    if rows and (len(rows) > MAX_SHEET_ROWS or sum(len(c) for r in rows for c in r) > MAX_OFFICE_CHARS):
        raise ValueError(f"the table is over {MAX_SHEET_ROWS} rows or {MAX_OFFICE_CHARS} characters, more than is read of one")
    return rows


def is_workbook(name: str, content_type: str = "") -> bool:
    """Whether the words of such a file are read as an Excel workbook's."""
    return _kind_for_words(extension(name), (content_type or "").split(";", 1)[0].strip().lower()) == "xlsx"


def numbered_sheets(data: bytes) -> list[tuple[str, list[tuple[int, list[str]]]]]:
    """``(name, [(row number, its cells' words)])`` of each visible sheet of an Excel file, as its words have them. ValueError, in words:
    one that cannot be read, or more than is read of one."""
    S = "{%s}" % _S
    out, size = [], 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            book = _xml(zf, "xl/workbook.xml")
            if book is None:
                raise ValueError("the file cannot be read")
            rels = _rels(zf, "xl/workbook.xml")
            shared = _shared_strings(zf, next((p for t, p in rels.values() if t.endswith("/sharedStrings")), "xl/sharedStrings.xml"))
            dated, start = _date_styles(zf)
            for n, sheet in enumerate(s for s in book.iter(S + "sheet") if (s.get("state") or "visible") == "visible"):
                target = rels.get(sheet.get("{%s}id" % _R) or "")
                root = _xml(zf, target[1]) if target else None
                if root is None:
                    raise ValueError("the file cannot be read")
                rows, cut = _sheet_rows(root, shared, dated, start)
                size += sum(len(c) for _, cells in rows for c in cells)
                if cut or n >= MAX_SHEETS or size > MAX_OFFICE_CHARS:
                    raise ValueError("the workbook is more than is read of one")
                out.append((sheet.get("name") or f"Sheet {n + 1}", rows))
    except (zipfile.BadZipFile, KeyError, NotImplementedError, OSError, zlib.error, RuntimeError):
        raise ValueError("the file cannot be read") from None
    return out


_NAMED_AT = re.compile(r"(?:'((?:[^']|'')+)'|([^'!]+))!\$?([A-Za-z]{1,3})\$?(\d+)(?::\$?([A-Za-z]{1,3})\$?(\d+))?")   # 'Cost sheet'!$B$12
MAX_NAMED = 2000   # the names of one workbook read


def named_cells(data: bytes) -> dict[str, dict] | None:
    """What the cells a workbook (or its template) names hold, as the workbook itself last worked them out: ``{name: {"sheet", "cell",
    "kind": "number" | "text" | "error" | "empty", "value": the words stored, "note": the note on the cell}}``. A name that points to
    a merged cell points to one cell; any other that points to several, or to none of this workbook, gives ``{"problem": words}``.
    None for what is not a workbook."""
    S = "{%s}" % _S
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            book = _xml(zf, "xl/workbook.xml")
            if book is None:
                return None
            rels = _rels(zf, "xl/workbook.xml")
            shared = _shared_strings(zf, next((p for t, p in rels.values() if t.endswith("/sharedStrings")), "xl/sharedStrings.xml"))
            sheets = {}
            for s in book.iter(S + "sheet"):
                if target := rels.get(s.get("{%s}id" % _R) or ""):
                    sheets[(s.get("name") or "").casefold()] = (s.get("name") or "", target[1])
            read: dict = {}
            out: dict[str, dict] = {}
            for d in islice(book.iter(S + "definedName"), MAX_NAMED):
                name = d.get("name") or ""
                if not name or name.startswith("_xlnm.") or name in out:
                    continue
                at = _NAMED_AT.fullmatch((d.text or "").strip())
                sheet = sheets.get((at.group(1).replace("''", "'") if at.group(1) else at.group(2)).casefold()) if at else None
                if sheet is None:
                    out[name] = {"problem": "names no cell of the workbook"}
                    continue
                if sheet[1] not in read:
                    read[sheet[1]] = _cells_of(zf, sheet[1], shared)
                cells, merged, notes = read[sheet[1]]
                first = (at.group(3).upper() + at.group(4))
                if at.group(5) and f"{first}:{at.group(5).upper()}{at.group(6)}" not in merged:
                    out[name] = {"problem": "names more than one cell"}
                    continue
                kind, value = cells.get(first, ("empty", ""))
                out[name] = {"sheet": sheet[0], "cell": first, "kind": kind, "value": value, "note": notes.get(first, "")}
            return out
    except (zipfile.BadZipFile, OSError, ValueError, KeyError):
        return None


def _cells_of(zf: zipfile.ZipFile, path: str, shared: list[str]) -> tuple[dict, set, dict]:
    """A sheet's ``({cell: (kind, words)}, merged ranges, {cell: note})``."""
    S = "{%s}" % _S
    root = _xml(zf, path)
    if root is None:
        return {}, set(), {}
    cells = {}
    for c in root.iter(S + "c"):
        t, v = c.get("t") or "n", c.find(S + "v")
        raw = (v.text or "") if v is not None else ""
        if t == "inlineStr":
            words = _rich_text(c.find(S + "is")) if c.find(S + "is") is not None else ""
        elif t == "s":
            words = shared[int(raw)] if raw.isdigit() and int(raw) < len(shared) else ""
        else:
            words = raw
        words = words.strip()
        kind = "empty" if not words else "error" if t == "e" else "number" if t == "n" else "text"
        cells[c.get("r") or ""] = (kind, words)
    merged = {(m.get("ref") or "").upper() for m in root.iter(S + "mergeCell")}
    notes = {}
    for target in (p for t, p in _rels(zf, path).values() if t.endswith("/comments")):
        got = _xml(zf, target)
        for c in got.iter(S + "comment") if got is not None else ():
            notes[c.get("ref") or ""] = "".join(t.text or "" for t in c.iter(S + "t")).strip()
    return cells, merged, notes


def csv_table(data: bytes) -> list[list[str]]:
    """The rows of a CSV file, each its cells' words: UTF-8 with or without its mark, commas, a quoted cell may hold line breaks. An empty
    line is left out. ValueError, in words: not UTF-8, or not CSV."""
    import csv
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError("the file is not text in UTF-8") from None
    if "\x00" in text:
        raise ValueError("the file is not text")
    try:
        return [row for row in csv.reader(io.StringIO(text, newline=""), strict=True) if row]
    except csv.Error as exc:
        raise ValueError(f"the file does not read as CSV ({str(exc)[:100]})") from None


def _docx_table(zf: zipfile.ZipFile, n: int) -> list[list[str]] | None:
    W = "{%s}" % _W
    root = _xml(zf, "word/document.xml")
    if root is None:
        raise ValueError("the file cannot be read")
    table = next(islice(root.iter(W + "tbl"), n - 1, None), None)
    if table is None:
        return None

    def own(el, tag):   # its rows or cells, through what wraps them (a content control), not those of a table inside
        for c in el:
            if c.tag == W + tag:
                yield c
            elif c.tag != W + "tbl":
                yield from own(c, tag)
    return [["\n".join(_docx_text(p) for p in own(cell, "p")) for cell in own(row, "tc")] for row in own(table, "tr")]


def _xlsx_table(zf: zipfile.ZipFile, n: int) -> list[list[str]] | None:
    S = "{%s}" % _S
    book = _xml(zf, "xl/workbook.xml")
    if book is None:
        raise ValueError("the file cannot be read")
    rels = _rels(zf, "xl/workbook.xml")
    sheets = [s for s in book.iter(S + "sheet") if (s.get("state") or "visible") == "visible"]
    target = rels.get(sheets[n - 1].get("{%s}id" % _R) or "") if n <= len(sheets) else None
    root = _xml(zf, target[1]) if target else None
    if root is None:
        return None
    shared = _shared_strings(zf, next((p for t, p in rels.values() if t.endswith("/sharedStrings")), "xl/sharedStrings.xml"))
    kept, cut = _sheet_rows(root, shared, *_date_styles(zf))
    if cut:
        raise ValueError(f"the sheet is over {MAX_SHEET_ROWS} rows, more than is read of one")
    return [cells for _, cells in kept]


def _xlsx_marks(zf: zipfile.ZipFile, part=None) -> _Budget | None:
    """The sheets of a workbook in its order, each a heading (level 1) of its name and its non-empty rows (level 0), a
    row's cells separated by `` | `` with the empty ones kept so that the columns line up. A line of column letters
    leads each sheet's rows and each row starts with its own number (:func:`_sheet_lines`). A hidden sheet is not read."""
    S = "{%s}" % _S
    book = _xml(zf, "xl/workbook.xml")
    if book is None:
        return None
    rels = _rels(zf, "xl/workbook.xml")
    shared_path = next((p for t, p in rels.values() if t.endswith("/sharedStrings")), "xl/sharedStrings.xml")
    shared = _shared_strings(zf, shared_path)
    dated, start = _date_styles(zf)
    out = _Budget()
    sheets = [s for s in book.iter(S + "sheet") if (s.get("state") or "visible") == "visible"]
    for n, sheet in enumerate(sheets):
        if n >= MAX_SHEETS:
            out.note(f"(workbook cut at {MAX_SHEETS} sheets)")
            break
        target = rels.get(sheet.get("{%s}id" % _R) or "")
        root = _xml(zf, target[1]) if target else None
        if root is None:
            continue
        title = sheet.get("name") or f"Sheet {n + 1}"
        if not out.add(1, title):
            break
        kept, cut = _sheet_rows(root, shared, dated, start)
        if kept and not all(out.add(0, line) for line in _sheet_lines(kept, title, part)):
            return out
        if cut and not (part is not None and part.partly(title)):   # how many rows it has is not said of one given in part
            out.note(f"(sheet cut at {MAX_SHEET_ROWS} rows)")
    return out if out.content else None


def _shape_paragraphs(body, A: str) -> list[str]:
    """The paragraphs of a ``txBody``: its runs and fields joined, a line break as a space; empty ones left out."""
    out = []
    for p in body.iter(A + "p"):
        s = []
        for el in p.iter():
            if el.tag == A + "t":
                s.append(el.text or "")
            elif el.tag == A + "br":
                s.append(" ")
        t = re.sub(r"\s+", " ", "".join(s)).strip()
        if t:
            out.append(t)
    return out


def _slide_text(root) -> tuple[str, list[str]]:
    """``(title, paragraphs)`` of a slide or its notes: the text of its shapes in the order of the file (a group's
    shapes in place, a table's rows as lines of cells separated by `` | ``). The title is that of the title
    placeholder, which is not repeated in the paragraphs. A notes page gives only its notes placeholder: not the
    picture of the slide or the number of the page."""
    A, P = "{%s}" % _A, "{%s}" % _P
    title: list[str] = []
    out: list[str] = []
    notes = root.tag == "{%s}notes" % _P

    def walk(el) -> None:
        for c in el:
            if c.tag == P + "sp":
                ph = c.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
                kind = (ph.get("type") or "") if ph is not None else ""
                body = c.find(P + "txBody")
                if body is None or (notes and kind != "body"):
                    continue
                paras = _shape_paragraphs(body, A)
                if kind in ("title", "ctrTitle") and not notes:
                    title.extend(paras)
                elif kind not in ("sldNum", "dt", "ftr"):
                    out.extend(paras)
            elif c.tag == P + "graphicFrame":
                for tr in c.iter(A + "tr"):
                    cells = [" ".join(_shape_paragraphs(tc, A)) for tc in tr if tc.tag == A + "tc"]
                    while cells and not cells[-1]:
                        cells.pop()
                    if cells:
                        out.append(" | ".join(cells))
            elif c.tag == P + "grpSp":
                walk(c)

    tree = root.find(f"{P}cSld/{P}spTree")
    if tree is not None:
        walk(tree)
    return " ".join(title), out


def _pptx_marks(zf: zipfile.ZipFile) -> _Budget | None:
    """The slides of a deck in presentation order (not the order of their file names), each a heading (level 1)
    ``Slide N`` and its title, then the text of its shapes, then its speaker notes under ``Notes`` (level 2). A hidden
    slide is read like another."""
    P = "{%s}" % _P
    pres = _xml(zf, "ppt/presentation.xml")
    if pres is None:
        return None
    rels = _rels(zf, "ppt/presentation.xml")
    ids = [i.get("{%s}id" % _R) for i in pres.iter(P + "sldId")]
    out = _Budget()
    for n, rid in enumerate(ids, 1):
        if n > MAX_SLIDES:
            out.note(f"(deck cut at {MAX_SLIDES} slides)")
            break
        target = rels.get(rid or "")
        root = _xml(zf, target[1]) if target else None
        if root is None:
            continue
        title, paras = _slide_text(root)
        notes: list[str] = []
        note_part = next((p for t, p in _rels(zf, target[1]).values() if t.endswith("/notesSlide")), None)
        nroot = _xml(zf, note_part) if note_part else None
        if nroot is not None:
            notes = _slide_text(nroot)[1]
        if not out.add(1, f"Slide {n}: {title}" if title else f"Slide {n}"):
            break
        if title:
            out.content = True
        if not all(out.add(0, t) for t in paras):
            break
        if notes and (not out.add(2, "Notes") or not all(out.add(0, t) for t in notes)):
            break
    return out if out.content else None


def _target(ext: str, ctype: str) -> tuple[str, str] | None:
    """What the document converter is asked to make of this kind of file so that its words are read, and the extension it is
    sent under; None for a kind Nova reads itself, and where no converter is set up."""
    if ext in ODF or ext == "docx":
        return None
    from .integrations import convert
    return convert.convert_target(ext, ctype) if convert.convert_url() else None


def converted_to(name: str, content_type: str = "") -> str:
    """The format the document converter is asked for so that this kind of file's words are read ("ods"), or ""."""
    return (_target(extension(name), content_type) or ("",))[0]


def _converted(data: bytes, ext: str, ctype: str) -> tuple[bytes, str] | None:
    """The file made OpenDocument (or a PDF) by the document converter, as ``(bytes, extension)``, when one is configured
    and the file is a kind it reads and Nova does not read itself (or reads less well: a spreadsheet or a
    deck); None otherwise, and when the conversion fails (it is logged there): the caller then reads the file itself."""
    target = _target(ext, ctype) if data[:5] != b"%PDF-" else None
    if target is None:
        return None
    from .integrations import convert
    out = convert.convert(data, target[1], target[0])
    return (out, target[0]) if out is not None else None


def _office_marks(zf: zipfile.ZipFile, ext: str, ctype: str, part=None) -> _Budget | None:
    return _xlsx_marks(zf, part) if _is_xlsx(ext, ctype) else _pptx_marks(zf)

def _odf_rows(table):
    """The rows of an OpenDocument table, those in its header and row groups too."""
    T = "{%s}" % _ODF_TABLE
    for c in table:
        if c.tag == T + "table-row":
            yield c
        elif c.tag in (T + "table-row-group", T + "table-header-rows", T + "table-rows"):
            yield from _odf_rows(c)


def _odf_row_cells(row) -> list[str]:
    """A row's cells as text, in column order, the empty ones kept (a repeated empty cell is as many); the last empty
    ones left off. At most :data:`MAX_SHEET_COLS` columns."""
    T = "{%s}" % _ODF_TABLE
    P = "{%s}" % _ODF_TEXT
    cells: list[str] = []
    for c in row:
        if c.tag not in (T + "table-cell", T + "covered-table-cell"):
            continue
        n = c.get(T + "number-columns-repeated") or "1"
        n = min(int(n), MAX_SHEET_COLS) if n.isdigit() else 1
        text = " ".join(_odf_inline(p) for p in c if p.tag in (P + "p", P + "h"))
        if not text and c.get("{%s}value" % _ODF_OFFICE) is not None:
            text = c.get("{%s}value" % _ODF_OFFICE)
        text = re.sub(r"\s*[\r\n]+\s*", " ", text).strip()
        cells.extend([text] * n)
        del cells[MAX_SHEET_COLS:]
    while cells and not cells[-1]:
        cells.pop()
    return cells


def _odp_page(page) -> tuple[str, list[str], list[str]]:
    """``(title, paragraphs, notes)`` of one slide of an OpenDocument presentation: its frames' text in order (a
    group's in place, a table's rows as lines of cells separated by `` | ``), the title frame apart, and the page,
    date and footer frames left out."""
    T, D, PR, TB = "{%s}" % _ODF_TEXT, "{%s}" % _ODF_DRAW, "{%s}" % _ODF_PRES, "{%s}" % _ODF_TABLE

    def words(frame) -> list[str]:
        out = []
        for tbl in frame.iter(TB + "table"):
            for row in _odf_rows(tbl):
                cells = _odf_row_cells(row)
                if cells:
                    out.append(" | ".join(cells))
        if not out:
            out = [re.sub(r"\s+", " ", _odf_inline(p)).strip() for p in frame.iter() if p.tag in (T + "p", T + "h")]
        return [t for t in out if t]

    title: list[str] = []
    body: list[str] = []

    def walk(el, into: list[str]) -> None:
        for c in el:
            kind = c.get(PR + "class") or ""
            if c.tag == D + "g":
                walk(c, into)
            elif c.tag.startswith(D) and c.tag != D + "page-thumbnail":  # a frame, or a shape with words in it
                if kind in ("page-number", "footer", "date-time", "header", "page"):
                    continue
                (title if kind == "title" else into).extend(words(c))

    walk(page, body)
    notes: list[str] = []
    for n in page.findall(PR + "notes"):
        for frame in n.iter(D + "frame"):
            if (frame.get(PR + "class") or "") == "notes":
                notes.extend(words(frame))
    return " ".join(title), body, notes


def _odf_office(body, part=None) -> "_Budget | None":
    """A spreadsheet or a presentation, as :func:`_xlsx_marks` and :func:`_pptx_marks` write theirs: a heading for each
    sheet (its name) or slide (``Slide N``, and its title), the sheet's non-empty rows with `` | `` between cells (column letters above them, each row's number first),
    the slide's paragraphs, its notes under ``Notes``. A hidden sheet is read like another. None for any other
    OpenDocument body, or one with no words in it."""
    T = "{%s}" % _ODF_TABLE
    sheets = body.find("{%s}spreadsheet" % _ODF_OFFICE)
    deck = body.find("{%s}presentation" % _ODF_OFFICE)
    if sheets is None and deck is None:
        return None
    out = _Budget()
    if sheets is not None:
        for n, table in enumerate(t for t in sheets if t.tag == T + "table"):
            if n >= MAX_SHEETS:
                out.note(f"(workbook cut at {MAX_SHEETS} sheets)")
                break
            title = table.get(T + "name") or f"Sheet {n + 1}"
            if not out.add(1, title):
                break
            kept: list[tuple[int, list[str]]] = []
            cut = False
            number = 0
            for row in _odf_rows(table):
                number += 1
                again = row.get(T + "number-rows-repeated") or "1"
                cells = _odf_row_cells(row)
                first = number
                number += (int(again) - 1) if again.isdigit() and int(again) > 0 else 0
                if not any(cells):
                    continue
                if len(kept) >= MAX_SHEET_ROWS:
                    cut = True
                    break
                kept.append((first, cells))
            if kept and not all(out.add(0, line) for line in _sheet_lines(kept, title, part)):
                return out
            if cut and not (part is not None and part.partly(title)):
                out.note(f"(sheet cut at {MAX_SHEET_ROWS} rows)")
    else:
        pages = [p for p in deck if p.tag == "{%s}page" % _ODF_DRAW]
        for n, page in enumerate(pages, 1):
            if n > MAX_SLIDES:
                out.note(f"(deck cut at {MAX_SLIDES} slides)")
                break
            title, paras, notes = _odp_page(page)
            if not out.add(1, f"Slide {n}: {title}" if title else f"Slide {n}"):
                break
            if title:
                out.content = True
            if not all(out.add(0, t) for t in paras):
                break
            if notes and (not out.add(2, "Notes") or not all(out.add(0, t) for t in notes)):
                break
    return out if out.content else None


def _pdf_text(data: bytes, max_pages: int | None = _DEFAULT, page_breaks: bool = False) -> str | None:
    """The text layer of the first ``max_pages`` pages (None: every page), page after page; None for a scan or a file pypdf
    cannot read (a password, a broken file). ``page_breaks``: every page, a blank one too, is followed by the next after a
    form feed, so that a place in the text can be told by its page. ``max_pages`` not passed: :data:`MAX_PAGES`."""
    if max_pages is _DEFAULT:
        max_pages = MAX_PAGES
    reader = _pdf(data)  # a malformed file is "no text", not a log of warnings
    if reader is None:
        return None
    try:
        pages = [p.extract_text() or "" for p in reader.pages[:max_pages]]
    except Exception:  # pypdf raises many kinds for a file it cannot read: each is "this file has no text here"
        return None
    if page_breaks:
        text = "\n\f\n".join(p.replace("\f", " ").strip() for p in pages)
    else:
        text = "\n\n".join(p.strip() for p in pages if p.strip())
    return text if text.strip() else None


CSV = "text/csv"
OFX = "application/x-ofx"
MAX_TABLE = 2 * 1024 * 1024  # bytes of an exported table (a CSV, an OFX file) taken as one


def _plain_text(data: bytes) -> str | None:
    """The bytes as text, when they are text: UTF-8 (with or without its mark), else Windows-1252, as a bank's export
    in Canada is; None for anything with a NUL or a control character in it, or over :data:`MAX_TABLE`."""
    if not data or len(data) > MAX_TABLE or b"\x00" in data:
        return None
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252", errors="replace")
    return None if re.search(r"[\x01-\x08\x0b\x0c\x0e-\x1f\x7f]", text) else text


def ofx_type(data: bytes) -> str | None:
    """:data:`OFX` when the bytes are an OFX (or QFX) file, as a bank exports one: its SGML header (``OFXHEADER:``)
    or an XML one with an ``<OFX>`` in it. Nothing in it is followed or run."""
    text = _plain_text(data)
    if text is None:
        return None
    head = text.lstrip()[:4096]
    return OFX if head.upper().startswith("OFXHEADER:") or (head.startswith("<?") and "<OFX>" in head.upper()) \
        else None


def csv_type(data: bytes) -> str | None:
    """:data:`CSV` when the bytes are a table of values, as a bank or a spreadsheet exports one: text, at least two
    rows of at least two values, separated by commas (or semicolons, or tabs), with most rows as wide as the first.
    Anything else (a PDF, a picture, an OFX file, a page of words) is not."""
    import csv
    text = _plain_text(data)
    if text is None or data[:5] == b"%PDF-" or ofx_type(data):
        return None
    rows = [r for r in text.splitlines() if r.strip()]
    if len(rows) < 2:
        return None
    for sep in (",", ";", "\t"):
        try:
            widths = [len(r) for r in csv.reader(rows[:200], delimiter=sep)]
        except csv.Error:
            continue
        if widths[0] >= 2 and sum(w == widths[0] for w in widths) >= 0.8 * len(widths):
            return CSV
    return None


def picture_type(data: bytes, content_type: str = "") -> str | None:
    """The picture's type (PNG, JPEG or WebP, by its first bytes, not its name) when it may be shown to a model that
    can see; None for anything else, or a picture over :data:`MAX_PICTURE`."""
    if not data or len(data) > MAX_PICTURE:
        return None
    for ctype, magic in PICTURES:
        if data.startswith(magic):
            return ctype
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def stamp_pdf(data: bytes, word: str) -> bytes | None:
    """The PDF with ``word`` (OBSOLETE) written large and red across the middle of every page, drawn over what is there
    and left in the text layer, or None when it cannot be done (a password, a broken file, not a PDF): the caller
    then marks the file in its name alone. Nothing in the file is run or followed."""
    reader = _pdf(data)
    if reader is None or len(reader.pages) > MAX_STAMPED:  # a longer file is never stamped in part: it is named alone
        return None
    try:
        from pypdf import PdfWriter
        from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, FloatObject, NameObject, NumberObject
        writer = PdfWriter()
        for page in reader.pages:
            width, height = float(page.mediabox.width), float(page.mediabox.height)
            size = max(24.0, min(width, height) / 5)
            safe = "".join(c for c in word if c.isalnum() or c == " ")[:30]
            # 0.7 (cos 45) rotates the word along the page's diagonal; the width of Helvetica-Bold is about 0.72 of its size
            x, y = width / 2 - len(safe) * size * 0.36 * 0.7071, height / 2 - len(safe) * size * 0.36 * 0.7071
            ops = (f"q 0.75 0 0 rg 0.75 0 0 RG /GS0 gs BT /F0 {size:.1f} Tf 0.7071 0.7071 -0.7071 0.7071 {x:.1f} {y:.1f} Tm "
                   f"({safe}) Tj ET Q").encode("latin-1")
            stream = DecodedStreamObject()
            stream.set_data(ops)
            resources = page.get("/Resources")
            resources = resources.get_object() if resources is not None else DictionaryObject()
            font = DictionaryObject({NameObject("/F0"): DictionaryObject({
                NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica-Bold")})})
            gs = DictionaryObject({NameObject("/GS0"): DictionaryObject({
                NameObject("/Type"): NameObject("/ExtGState"), NameObject("/ca"): FloatObject(0.35),
                NameObject("/CA"): FloatObject(0.35)})})
            fonts = resources.get("/Font")
            states = resources.get("/ExtGState")
            resources[NameObject("/Font")] = DictionaryObject({**(fonts.get_object() if fonts is not None else {}),
                                                               **font})
            resources[NameObject("/ExtGState")] = DictionaryObject({**(states.get_object() if states is not None else {}),
                                                                    **gs})
            page[NameObject("/Resources")] = resources
            new = writer.add_page(page)
            added = writer._add_object(stream)
            kept = new.get("/Contents")
            kept = kept.get_object() if kept is not None else None
            parts = list(kept) if isinstance(kept, ArrayObject) else ([new["/Contents"]] if kept is not None else [])
            new[NameObject("/Contents")] = ArrayObject([*parts, added])
        out = io.BytesIO()
        writer.write(out)
        return out.getvalue()
    except Exception:  # noqa: BLE001 - pypdf raises many kinds for a file it cannot rewrite: the name alone then says it
        return None


MAX_STAMPED = 2000   # pages stamped; a longer file is marked in its name alone


def _pdf(data: bytes):
    """A pypdf reader for the file, or None for one it cannot open (a password, a broken file, not a PDF)."""
    import logging
    from pypdf import PdfReader

    logging.getLogger("pypdf").setLevel(logging.ERROR)
    if not data or data[:5] != b"%PDF-":
        return None
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            return None
        return reader
    except Exception:
        return None


def _png(width: int, height: int, depth: int, color: int, pixels: bytes, palette: bytes = b"") -> bytes:
    """A PNG of rows of pixels as a PDF keeps them (each row whole bytes, no filter): gray (0), RGB (2) or a palette
    (3)."""
    row = (width * {0: 1, 2: 3, 3: 1}[color] * depth + 7) // 8
    raw = b"".join(b"\x00" + pixels[i * row:(i + 1) * row] for i in range(height))

    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

    return (PICTURES[0][1] + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, color, 0, 0, 0))
            + (chunk(b"PLTE", palette) if palette else b"") + chunk(b"IDAT", zlib.compress(raw, 6))
            + chunk(b"IEND", b""))


def _space(cs):
    """``(color type, palette)`` for a PNG of pixels in this colour space: gray, RGB, or a palette of either; None for
    another (CMYK, Lab, a separation)."""
    cs = cs.get_object() if hasattr(cs, "get_object") else cs
    if cs in ("/DeviceGray", "/CalGray"):
        return 0, b""
    if cs in ("/DeviceRGB", "/CalRGB"):
        return 2, b""
    if isinstance(cs, list) and cs:
        kind = cs[0]
        if kind == "/ICCBased" and len(cs) > 1:
            n = int(cs[1].get_object().get("/N", 0))
            return {1: (0, b""), 3: (2, b"")}.get(n)
        if kind in ("/CalGray", "/CalRGB"):
            return _space(kind)
        if kind == "/Indexed" and len(cs) == 4:
            base = _space(cs[1])
            table = cs[3].get_object()
            # a stream, or a string kept as its bytes (pypdf may have read a string as words)
            table = table.get_data() if hasattr(table, "get_data") else getattr(table, "original_bytes", None) \
                or (bytes(table) if isinstance(table, bytes) else b"")
            n = int(cs[2]) + 1
            if base == (2, b"") and len(table) >= 3 * n:
                return 3, table[:3 * n]
            if base == (0, b"") and len(table) >= n:
                return 3, b"".join(bytes((b, b, b)) for b in table[:n])
    return None


def _picture_of(x) -> tuple[str, bytes] | None:
    """``(content type, bytes)`` of one image of a PDF, as a model is shown a picture; None for one no model is shown
    from here."""
    filters = x.get("/Filter")
    filters = [str(f) for f in (filters if isinstance(filters, list) else [filters] if filters else [])]
    width, height = int(x.get("/Width", 0)), int(x.get("/Height", 0))
    if width <= 0 or height <= 0:
        return None
    if filters and filters[-1] == "/DCTDecode":
        data = x.get_data()  # a JPEG, as it was scanned
        return ("image/jpeg", data) if data[:3] == b"\xff\xd8\xff" else None
    if any(f in ("/CCITTFaxDecode", "/JBIG2Decode", "/JPXDecode") for f in filters) or width * height > MAX_PIXELS:
        return None
    depth = 1 if x.get("/ImageMask") else int(x.get("/BitsPerComponent", 8))
    space = (0, b"") if x.get("/ImageMask") else _space(x.get("/ColorSpace", "/DeviceGray"))
    if space is None or depth not in (1, 2, 4, 8, 16) or (space[0] == 2 and depth < 8) or (space[0] == 3 and depth > 8):
        return None
    color, palette = space
    pixels = x.get_data()
    row = (width * (3 if color == 2 else 1) * depth + 7) // 8
    if len(pixels) < row * height:
        return None
    decode = [float(v) for v in x.get("/Decode") or []]
    if color == 0 and decode[:2] == [1.0, 0.0]:  # drawn the other way round: white is 0
        pixels = bytes(255 - b for b in pixels[:row * height]) if depth == 8 else bytes(
            b ^ 0xFF for b in pixels[:row * height])
    return "image/png", _png(width, height, depth, color, pixels, palette)


def _images(resources, seen: set, depth: int = 0) -> list:
    """The images a page draws, and those in the forms it draws (a scanner may wrap its page in one)."""
    out = []
    xobjects = (resources or {}).get("/XObject") if resources else None
    for ref in (xobjects.get_object() if xobjects is not None else {}).values():
        x = ref.get_object()
        if id(x) in seen:
            continue
        seen.add(id(x))
        if x.get("/Subtype") == "/Image":
            out.append(x)
        elif x.get("/Subtype") == "/Form" and depth < 3:
            out += _images(x.get("/Resources"), seen, depth + 1)
    return out


def pdf_pages(data: bytes) -> list[str] | None:
    """Each page's words (its text layer; ``""`` for a scan's page or a blank one), of a PDF's first
    :data:`MAX_PAGES` pages: as many as it has, up to that. None for a file that is not a PDF, or one pypdf cannot
    read (a password, a broken file)."""
    reader = _pdf(data) if data[:5] == b"%PDF-" else None
    if reader is None:
        return None
    try:
        return [(p.extract_text() or "").strip() for p in reader.pages[:MAX_PAGES]]
    except Exception:  # pypdf raises many kinds for a file it cannot read
        return None


def pdf_layout_pages(data: bytes) -> list[str] | None:
    """:func:`pdf_pages`, keeping each line where it is printed: spaces stand for the gaps between columns, so that a
    table (a bank statement's) keeps what each number is under."""
    reader = _pdf(data) if data[:5] == b"%PDF-" else None
    if reader is None:
        return None
    try:
        return [(p.extract_text(extraction_mode="layout") or "").rstrip() for p in reader.pages[:MAX_PAGES]]
    except Exception:  # pypdf raises many kinds for a file it cannot read
        return None


def pdf_page_count(data: bytes) -> int | None:
    """How many pages a PDF has (all of them, not only those read here); None for another file, or one pypdf cannot
    read."""
    reader = _pdf(data) if data[:5] == b"%PDF-" else None
    try:
        return len(reader.pages) if reader is not None else None
    except Exception:
        return None


def pdf_part(data: bytes, first: int, last: int) -> bytes:
    """A PDF of pages ``first`` to ``last`` (from 1) of this one, as they are: their words and pictures are not
    changed. A range the file does not have raises ValueError."""
    from pypdf import PdfWriter
    reader = _pdf(data)
    if reader is None or not 1 <= first <= last <= len(reader.pages):
        raise ValueError(f"the file has no pages {first} to {last}")
    writer = PdfWriter()
    for page in reader.pages[first - 1:last]:
        writer.add_page(page)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def scanned_pages(data: bytes) -> int:
    """How many of a PDF's first :data:`MAX_PAGES` pages are pictures with no words (a scan's); 0 for a file that is
    not a PDF or cannot be read. Nothing is decoded: :func:`page_pictures` takes the pictures out."""
    reader = _pdf(data)
    n = 0
    try:
        for page in (reader.pages[:MAX_PAGES] if reader is not None else ()):
            if not (page.extract_text() or "").strip() and _images(page.get("/Resources"), set()):
                n += 1
    except Exception:
        pass
    return n


def page_pictures(data: bytes) -> tuple[list[dict], list[int]]:
    """``(pictures, unread)``: the pages of a PDF that have no words of their own (a scan's), each as the picture it
    is (the largest on the page): ``{"page", "contentType", "data"}``, for a model on the premises that reads
    pictures; ``unread``, the numbers of those pages whose picture cannot be shown from here (an encoding read nowhere
    here, a colour space other than gray or RGB, over :data:`MAX_PICTURE`). Pages from 1, of the first
    :data:`MAX_PAGES`. A file that is not a PDF, or one pypdf cannot read, has none."""
    reader = _pdf(data)
    if reader is None:
        return [], []
    pictures, unread = [], []
    try:
        for n, page in enumerate(reader.pages[:MAX_PAGES], 1):
            if (page.extract_text() or "").strip():
                continue  # a page of words is read as words
            images = _images(page.get("/Resources"), set())
            if not images:
                continue  # a blank page
            x = max(images, key=lambda i: int(i.get("/Width", 0)) * int(i.get("/Height", 0)))
            try:
                got = _picture_of(x)
            except Exception:
                got = None
            if got is None or len(got[1]) > MAX_PICTURE:
                unread.append(n)
            else:
                pictures.append({"page": n, "contentType": got[0], "data": got[1]})
    except Exception:  # a page pypdf cannot read: what was read so far stands
        pass
    return pictures, unread


def text_of(data: bytes, name: str = "", content_type: str = "", *, max_chars: int | None = _DEFAULT,
            max_pages: int | None = _DEFAULT, page_breaks: bool = False, part=None) -> str | None:
    """The file's words, or None when this kind of file has no text here (or it cannot be read). Words past ``max_chars``
    are cut, and said to be (None: nothing is cut). ``max_pages`` and ``page_breaks`` are for a PDF (:func:`_pdf_text`).
    A limit not passed is :data:`MAX_TEXT` or :data:`MAX_PAGES` as it is when the call is made. ``part``: the part of a workbook an
    agent is given (``agent_reads.Part``); any other file with one has no words here."""
    if max_chars is _DEFAULT:
        max_chars = MAX_TEXT
    ext = extension(name)
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    text = None
    if part is not None and _kind_for_words(ext, ctype) not in ("xlsx", "ods"):
        return None
    conv = _converted(data, ext, ctype)
    if conv is not None:
        text = text_of(conv[0], "converted." + conv[1], max_chars=max_chars, max_pages=max_pages, page_breaks=page_breaks, part=part)
        if text is not None:
            return text
    office = _is_xlsx(ext, ctype) or _is_pptx(ext, ctype)
    if office or ext in ODF or ext == "docx" or ctype.startswith("application/vnd.oasis.opendocument") or \
            ctype == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
        except (zipfile.BadZipFile, ValueError):
            return None
        with zf:
            if office:
                got = _office_marks(zf, ext, ctype, part)
                text = "\n".join(t for _, t in got.marks) if got is not None else None
            elif ext == "docx" or "wordprocessingml" in ctype:
                root = _xml(zf, "word/document.xml")
                text = _docx_text(root) if root is not None else None
            else:
                root = _xml(zf, "content.xml")
                body = root.find("{urn:oasis:names:tc:opendocument:xmlns:office:1.0}body") if root is not None else None
                text = _odf_text(body, part=part) if body is not None else None
    elif data[:5] == b"%PDF-":  # by its first bytes, whatever it is called
        text = _pdf_text(data, max_pages, page_breaks)
    elif ext in PLAIN or ext in ("ofx", "qfx") or ctype.startswith("text/") or ctype == OFX:
        if b"\x00" in data[:8192]:
            return None
        text = data.decode("utf-8-sig", errors="replace")
    if text is None:
        return None
    text = re.sub(r"\n{3,}", "\n\n", text.replace("\r\n", "\n")).strip(" \t\n\r" if page_breaks else None)
    if max_chars is not None and len(text) > max_chars:
        text = text[:max_chars] + "\n[the rest of the file is not shown]"
    return text


# ---------------------------------------------------------------------------------------------- the words, to compare
def _kind_for_words(ext: str, ctype: str) -> str | None:
    """The kind of file :func:`document_words` reads: ``docx``, ``odt`` (OpenDocument text), ``xlsx``, ``pptx``, ``ods`` or
    ``odp``; None for any other."""
    if _is_xlsx(ext, ctype):
        return "xlsx"
    if _is_pptx(ext, ctype):
        return "pptx"
    if ext == "docx" or "wordprocessingml" in ctype:
        return "docx"
    for k, t in (("odt", "text"), ("ods", "spreadsheet"), ("odp", "presentation")):
        if ext == k or ctype == f"application/vnd.oasis.opendocument.{t}":
            return k
    return None


def words_comparable(name: str = "", content_type: str = "") -> bool:
    """Whether :func:`document_words` can read this kind of file (Word, Excel, PowerPoint and the OpenDocument text,
    spreadsheet and presentation): a save of any other kind cannot be told to have changed no words."""
    return _kind_for_words(extension(name), (content_type or "").split(";", 1)[0].strip().lower()) is not None


def _odf_all(el) -> str:
    """The text of an OpenDocument element, a footnote's too, a comment (``office:annotation``) never."""
    T = "{%s}" % _ODF_TEXT
    out = [el.text or ""]
    for c in el:
        if c.tag == "{%s}annotation" % _ODF_OFFICE:
            pass
        elif c.tag == T + "s":
            out.append(" " * int(c.get(T + "c", "1") or 1))
        elif c.tag == T + "tab":
            out.append("\t")
        elif c.tag == T + "line-break":
            out.append("\n")
        else:
            out.append(_odf_all(c))
        out.append(c.tail or "")
    return "".join(out)


def _odf_paragraphs(root) -> list[str]:
    T = "{%s}" % _ODF_TEXT
    out: list[str] = []

    def walk(el) -> None:
        for c in el:
            if c.tag in (T + "p", T + "h"):
                out.append(_odf_all(c))
            elif c.tag != "{%s}annotation" % _ODF_OFFICE:
                walk(c)
    walk(root)
    return out


def _squash(text: str) -> str:
    return " ".join(text.split())


def _xlsx_formulas(zf: zipfile.ZipFile) -> list[str]:
    """The formulas of the visible sheets of a workbook, in order (a formula changed to give the same value is a change)."""
    S = "{%s}" % _S
    book = _xml(zf, "xl/workbook.xml")
    if book is None:
        return []
    rels = _rels(zf, "xl/workbook.xml")
    out: list[str] = []
    for sheet in book.iter(S + "sheet"):
        if (sheet.get("state") or "visible") != "visible":
            continue
        target = rels.get(sheet.get("{%s}id" % _R) or "")
        root = _xml(zf, target[1]) if target else None
        for f in root.iter(S + "f") if root is not None else ():
            out.append(_squash(f.text or ""))
    return out


def xlsx_entered(data: bytes) -> dict[tuple[str, str], str] | None:
    """What was entered in each cell of a workbook, ``{(sheet, cell): value or =formula}``, for telling which cells a save
    changed: a formula's cell is its formula, whatever value it gave. None when the workbook cannot be read."""
    S = "{%s}" % _S
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            book = _xml(zf, "xl/workbook.xml")
            if book is None:
                return None
            rels = _rels(zf, "xl/workbook.xml")
            shared = _shared_strings(zf, next((p for t, p in rels.values() if t.endswith("/sharedStrings")),
                                              "xl/sharedStrings.xml"))
            out = {}
            for sheet in book.iter(S + "sheet"):
                target = rels.get(sheet.get("{%s}id" % _R) or "")
                root = _xml(zf, target[1]) if target else None
                for c in root.iter(S + "c") if root is not None else ():
                    f = c.find(S + "f")
                    entered = "=" + _squash(f.text or "") if f is not None else _cell_text(c, shared)
                    if entered:
                        out[(sheet.get("name") or "", c.get("r") or "")] = entered
            return out
    except (zipfile.BadZipFile, ValueError, OSError):
        return None


def document_words(data: bytes, name: str = "", content_type: str = "") -> str | None:
    """The words a document says, for telling whether a save changed them: its body and tables, its headers and footers
    (each distinct one once: an editor may write them again under other part names), footnotes and endnotes, and, of a
    workbook, its formulas; never a comment or the anchor of one. Whitespace is squashed, so a line broken
    in another place, or an empty paragraph, is no change. A workbook's and a deck's words are what :func:`text_of` reads
    of them. None when the file is not one of :func:`words_comparable`'s kinds or cannot be read."""
    ext = extension(name)
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    kind = _kind_for_words(ext, ctype)
    if kind is None:
        return None
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except (zipfile.BadZipFile, ValueError, OSError):
        return None
    with zf:
        names = set(zf.namelist())
        if kind == "docx":
            body = _xml(zf, "word/document.xml")
            if body is None:
                return None
            parts, edge = [_squash(_docx_text(body))], set()
            for n in sorted(names):
                if re.fullmatch(r"word/(header|footer)\d*\.xml", n):
                    root = _xml(zf, n)
                    edge.add(_squash(_docx_text(root)) if root is not None else "")
            for n in ("word/footnotes.xml", "word/endnotes.xml"):
                root = _xml(zf, n) if n in names else None
                parts.append(_squash(_docx_text(root)) if root is not None else "")
            return "\n".join([parts[0], *sorted(e for e in edge if e), *parts[1:]])
        if kind in ("xlsx", "pptx"):
            got = _office_marks(zf, ext, ctype)
            if got is None:
                return None
            text = "\n".join(_squash(t) for _, t in got.marks)
            return text + ("\n" + "\n".join(_xlsx_formulas(zf)) if kind == "xlsx" else "")
        root = _xml(zf, "content.xml")
        body = root.find("{%s}body" % _ODF_OFFICE) if root is not None else None
        if body is None:
            return None
        if kind != "odt":  # a spreadsheet or a presentation: read as it is for the search
            got = _odf_office(body)
            return "\n".join(_squash(t) for _, t in got.marks) if got is not None else None
        styles = _xml(zf, "styles.xml") if "styles.xml" in names else None
        edge = set()
        masters = styles.find("{%s}master-styles" % _ODF_OFFICE) if styles is not None else None
        for p in masters.iter() if masters is not None else ():  # headers, footers (and their left and first forms)
            if p.tag.rsplit("}", 1)[-1] in ("header", "footer", "header-left", "footer-left", "header-first", "footer-first"):
                edge.add(_squash("\n".join(_odf_paragraphs(p))))
        return "\n".join([_squash("\n".join(_odf_paragraphs(body))), *sorted(e for e in edge if e)])


# ---------------------------------------------------------------------------------------------- words with their place
MAX_INDEX_PAGES = 400  # pages of a PDF read for an index of its words (``text_of`` reads :data:`MAX_PAGES`)
MAX_INDEX_CHARS = 2_000_000  # characters of one file taken for an index; the rest is cut, and said to be
_MD_HEADING = re.compile(r"^ {0,3}(#{1,6})[ \t]+(.+?)[ \t#]*$")


def markdown_blocks(text: str) -> list[dict]:
    """Text with ``#`` headings as blocks, in order: ``{"text", "level"}``, level 0 for a paragraph (a run of lines
    with no blank line between them) and 1 to 6 for a heading. A line inside a fenced block is a paragraph's."""
    out, para, fenced = [], [], False

    def flush():
        if para:
            out.append({"text": "\n".join(para).strip(), "level": 0})
            para.clear()
    for line in str(text or "").replace("\r\n", "\n").split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        m = None if fenced else _MD_HEADING.match(line)
        if m:
            flush()
            out.append({"text": m.group(2).strip(), "level": len(m.group(1))})
        elif not line.strip() and not fenced:
            flush()
        else:
            para.append(line.rstrip())
    flush()
    return [b for b in out if b["text"]]


def blocks_of(data: bytes, name: str = "", content_type: str = "", part=None) -> dict | None:
    """A file's words in the order of the file, with their place: ``{"blocks": [{"text", "level", "page"}], "pages":
    n or None, "cut": whether the end was left out}``. ``level`` is 0 for a paragraph and 1 to 9 for a heading (a Word
    heading style, an OpenDocument heading, a ``#`` line); ``page`` is a PDF's page (from 1), None for a file that has
    none. A PDF is read to :data:`MAX_INDEX_PAGES` pages, any file to :data:`MAX_INDEX_CHARS` characters. None when
    the file has no text here (a picture, a scan, a kind not read), as :func:`text_of`, which says what ``part`` is. What is in the file is only
    read: nothing is run or followed (see the top of this module)."""
    ext = extension(name)
    ctype = (content_type or "").split(";", 1)[0].strip().lower()
    blocks: list[dict] = []
    pages = None
    cut = False
    if part is not None and _kind_for_words(ext, ctype) not in ("xlsx", "ods"):
        return None
    conv = _converted(data, ext, ctype)
    if conv is not None:
        got = blocks_of(conv[0], "converted." + conv[1], part=part)
        if got is not None:
            return got
    office = _is_xlsx(ext, ctype) or _is_pptx(ext, ctype)
    if office or ext in ODF or ext == "docx" or ctype.startswith("application/vnd.oasis.opendocument") or \
            ctype == "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
        try:
            zf = zipfile.ZipFile(io.BytesIO(data))
        except (zipfile.BadZipFile, ValueError):
            return None
        marks: list = []
        with zf:
            if office:
                got = _office_marks(zf, ext, ctype, part)
                if got is None:
                    return None
                marks, cut = got.marks, got.cut
            elif ext == "docx" or "wordprocessingml" in ctype:
                root = _xml(zf, "word/document.xml")
                if root is None:
                    return None
                _docx_text(root, marks)
            else:
                root = _xml(zf, "content.xml")
                body = root.find("{urn:oasis:names:tc:opendocument:xmlns:office:1.0}body") if root is not None else None
                if body is None:
                    return None
                got = _odf_office(body, part)
                if got is not None:
                    marks, cut = got.marks, got.cut
                else:
                    _odf_text(body, marks)
        blocks = [{"text": t.strip(), "level": lv, "page": None} for lv, t in marks if t.strip()]
    elif data[:5] == b"%PDF-":
        reader = _pdf(data)
        if reader is None:
            return None
        try:
            pages = len(reader.pages)
            for n, page in enumerate(reader.pages[:MAX_INDEX_PAGES], 1):
                text = (page.extract_text() or "").strip()
                for para in re.split(r"\n[ \t]*\n", text):
                    if para.strip():
                        blocks.append({"text": para.strip(), "level": 0, "page": n})
            cut = pages > MAX_INDEX_PAGES
        except Exception:  # pypdf raises many kinds for a file it cannot read: each is "this file has no text here"
            return None
    elif ext in PLAIN or ctype.startswith("text/"):
        if b"\x00" in data[:8192]:
            return None
        text = data.decode("utf-8-sig", errors="replace")
        blocks = [{**b, "page": None} for b in markdown_blocks(text)]
    else:
        return None
    if not blocks:
        return None
    total = 0
    for i, b in enumerate(blocks):
        total += len(b["text"])
        if total > MAX_INDEX_CHARS:
            blocks, cut = blocks[:i], True
            break
    return {"blocks": blocks, "pages": pages, "cut": cut}
