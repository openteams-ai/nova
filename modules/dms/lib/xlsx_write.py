"""A table as an Excel workbook, and read back, with the standard library only.

:func:`workbook` makes a new ``.xlsx`` from columns and rows: one sheet, its first row the headers (bold, shaded, kept in
view while the rows scroll), one row under it for each item, each column its own width, its words wrapped or not. A column
given ``choices`` is a drop-down: a list data validation on its rows, so Excel and Collabora offer the choices, take a blank
and refuse anything else (with the column's own prompt and error words); the choices are kept on a hidden sheet, named by a
defined name, so the list is not bound by the 255 characters a list written inline may hold. A column with no choices given
has no drop-down. Every value is a text, a number, or True and False (written as Yes and No); a blank leaves its cell empty.
The file is the same bytes for the same table.

:func:`read_rows` reads a workbook's first sheet (or the one named) back as its headers and its rows by header, as a person
left them (shared strings, inline strings, numbers, true and false); :func:`set_cells` writes values into cells found by
their row and their column's header, keeping every other cell and part as it was (``xlsx_fill.write_cells``). What a person
typed in a workbook is data: nothing in one is run, and parts are read as ``office_flip`` reads them (a size bound, no DTD,
no entity).

:func:`read_tables` reads every sheet as a table: the header row names the columns and each later row is one record, by
column, with the sheet's name. It refuses a workbook past its bounds (sheets, rows, columns, cells) in words rather than
reading part of it. No formula is evaluated: a formula cell is the value Excel last saved in it."""

import datetime
import io
import math
import re
import zipfile
from xml.sax.saxutils import escape

ZIP_DATE = (2026, 1, 1, 0, 0, 0)   # every part's date, so the same table is the same file
MAX_ROWS = 10000
MAX_COLUMNS = 200
MAX_CHOICES = 2000
MAX_TEXT = 32000                   # characters of one cell's text (Excel's own limit)
TABLE_SHEETS = 40                  # sheets of a workbook read as tables
TABLE_ROWS = 5000                  # rows of one table (its header row not counted)
TABLE_COLUMNS = 60                 # columns of one table
TABLE_CELLS = 100000               # cells that hold something, in every table of one workbook
_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")
_SHEET_BAD = re.compile(r"[\[\]:*?/\\]")
X = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"
CT = "application/vnd.openxmlformats-officedocument.spreadsheetml"

# cellXfs: 0 plain, 1 a header (bold, shaded, ruled below, wrapped), 2 a wrapped cell, 3 a cell that is not wrapped
STYLES = (X + f'<styleSheet xmlns="{MAIN}">'
          '<fonts count="2"><font><sz val="11"/><name val="Calibri"/><family val="2"/></font>'
          '<font><b/><sz val="11"/><name val="Calibri"/><family val="2"/></font></fonts>'
          '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
          '<fill><patternFill patternType="solid"><fgColor rgb="FFE3E8EF"/><bgColor indexed="64"/></patternFill></fill></fills>'
          '<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>'
          '<border><left/><right/><top/><bottom style="thin"><color rgb="FF8A94A6"/></bottom><diagonal/></border></borders>'
          '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
          '<cellXfs count="4"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
          '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" '
          'applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
          '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
          '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment vertical="top"/></xf>'
          '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
HEADER, WRAPPED, PLAIN = 1, 2, 3


def _x():
    return lib.xlsx_fill   # noqa: F821 - the module's lib/xlsx_fill.py, run first


def esc(text: str) -> str:
    return escape(_BAD.sub("", text), {'"': "&quot;"})


def _words(v) -> str:
    return _BAD.sub("", str(v).replace("\r\n", "\n").replace("\r", "\n"))


def _value(v) -> tuple[str, str] | None:
    """``("text", s)`` or ``("number", s)`` for a value; None for a blank. A ValueError, in words, for a text too long."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        return "text", "Yes" if v else "No"
    if isinstance(v, (int, float)) and math.isfinite(v):
        return "number", repr(v) if isinstance(v, float) else str(v)
    s = _words(v)
    if len(s) > MAX_TEXT:
        raise ValueError(f"a cell holds at most {MAX_TEXT} characters; one was given {len(s)}.")
    return "text", s


def sheet_name(name: str, default: str = "Sheet1") -> str:
    """A name Excel takes for a sheet: at most 31 characters, none of ``[]:*?/\\``, not starting or ending with ``'``."""
    s = " ".join(_SHEET_BAD.sub(" ", _BAD.sub("", str(name or ""))).split()).strip("'")[:31].strip()
    return s or default


def _quoted(sheet: str) -> str:
    return sheet if re.fullmatch(r"[A-Za-z_][\w.]*", sheet) else "'" + sheet.replace("'", "''") + "'"


def _cell(ref: str, v, style: int) -> str:
    got = _value(v)
    s = f' s="{style}"' if style else ""
    if got is None:
        return ""
    how, text = got
    if how == "number":
        return f'<c r="{ref}"{s}><v>{text}</v></c>'
    return f'<c r="{ref}"{s} t="inlineStr"><is><t xml:space="preserve">{esc(text)}</t></is></c>'


def workbook(columns: list[dict], rows: list[list], *, sheet: str = "Sheet1", lists: str = "Lists") -> bytes:
    """An ``.xlsx`` of ``rows`` under ``columns``. Each column is a dict: ``header`` (its words in the first row, required),
    ``width`` (in characters, 14 when not given), ``wrap`` (its words wrapped: True or False), ``choices`` (the texts its
    drop-down offers; a column without them has none), ``prompt`` (what Excel shows when one of its cells is picked, at most
    255 characters) and ``error`` (what it says of a value not in the list). Each row is a list with one value for each
    column, in order (fewer leave the rest blank). ``sheet`` names the sheet; ``lists`` the hidden sheet of choices. A
    ValueError in words: no columns, a header missing or repeated, too many rows or columns, a row longer than the columns."""
    cf = _x()
    if not columns:
        raise ValueError("A workbook needs at least one column.")
    if len(columns) > MAX_COLUMNS or len(rows) > MAX_ROWS:
        raise ValueError(f"A workbook is written with at most {MAX_COLUMNS} columns and {MAX_ROWS} rows.")
    headers = [" ".join(_words(c.get("header") or "").split()) for c in columns]
    if not all(headers):
        raise ValueError("Every column needs a header.")
    seen = {h.casefold() for h in headers}
    if len(seen) != len(headers):
        raise ValueError("Two columns have the same header: each column's header names it.")
    for k, row in enumerate(rows, start=2):
        if len(row) > len(columns):
            raise ValueError(f"Row {k} has {len(row)} values for {len(columns)} columns.")
    sheet, lists = sheet_name(sheet), sheet_name(lists, "Lists")
    if lists.casefold() == sheet.casefold():
        lists = sheet_name(sheet[:25] + " lists")
    last_row = max(len(rows) + 1, 2)
    wraps = [WRAPPED if c.get("wrap") else PLAIN for c in columns]

    # the sheet of rows
    cols = "".join(f'<col min="{i}" max="{i}" width="{float(c.get("width") or 14):g}" customWidth="1" style="{wraps[i - 1]}"/>'
                   for i, c in enumerate(columns, start=1))
    body = ['<row r="1">' + "".join(_cell(cf.cell_ref(i, 1), h, HEADER) for i, h in enumerate(headers, start=1)) + "</row>"]
    for r, row in enumerate(rows, start=2):
        cells = "".join(_cell(cf.cell_ref(i, r), v, wraps[i - 1]) for i, v in enumerate(row, start=1))
        body.append(f'<row r="{r}">{cells}</row>' if cells else f'<row r="{r}"/>')
    names, checks, choice_cols = [], [], []
    for i, c in enumerate(columns, start=1):
        picks = list(dict.fromkeys(" ".join(_words(v).split()) for v in (c.get("choices") or []) if str(v or "").strip()))
        if not picks:
            continue
        if len(picks) > MAX_CHOICES:
            raise ValueError(f"A drop-down offers at most {MAX_CHOICES} choices; {headers[i - 1]} was given {len(picks)}.")
        n = len(choice_cols) + 1
        choice_cols.append(picks)
        name = f"choices_{n}"
        names.append(f'<definedName name="{name}">{esc(_quoted(lists))}!${cf.col_letters(n)}$1:${cf.col_letters(n)}${len(picks)}</definedName>')
        prompt = " ".join(_words(c.get("prompt") or "").split())[:255]
        error = " ".join(_words(c.get("error") or f"Pick one of the choices offered for {headers[i - 1]}, or leave it blank.").split())[:225]
        letter = cf.col_letters(i)
        checks.append(f'<dataValidation type="list" allowBlank="1" showInputMessage="1" showErrorMessage="1" '
                      f'errorTitle="{esc(headers[i - 1][:32])}" error="{esc(error)}"'
                      + (f' promptTitle="{esc(headers[i - 1][:32])}" prompt="{esc(prompt)}"' if prompt else "")
                      + f' sqref="{letter}2:{letter}{last_row}"><formula1>{name}</formula1></dataValidation>')
    dim = f"A1:{cf.cell_ref(len(columns), last_row)}"
    main = (X + f'<worksheet xmlns="{MAIN}" xmlns:r="{R}"><dimension ref="{dim}"/>'
            '<sheetViews><sheetView tabSelected="1" workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" '
            'state="frozen"/><selection pane="bottomLeft" activeCell="A2" sqref="A2"/></sheetView></sheetViews>'
            f'<sheetFormatPr defaultRowHeight="15"/><cols>{cols}</cols><sheetData>{"".join(body)}</sheetData>'
            + (f'<dataValidations count="{len(checks)}">{"".join(checks)}</dataValidations>' if checks else "")
            + '<pageMargins left="0.7" right="0.7" top="0.75" bottom="0.75" header="0.3" footer="0.3"/></worksheet>')

    # the hidden sheet of choices, one column for each drop-down
    parts = {"xl/worksheets/sheet1.xml": main}
    sheets = [f'<sheet name="{esc(sheet)}" sheetId="1" r:id="rId1"/>']
    if choice_cols:
        tall = max(len(p) for p in choice_cols)
        rws = []
        for r in range(1, tall + 1):
            cells = "".join(_cell(cf.cell_ref(n, r), p[r - 1], 0) for n, p in enumerate(choice_cols, start=1) if r <= len(p))
            rws.append(f'<row r="{r}">{cells}</row>')
        parts["xl/worksheets/sheet2.xml"] = (X + f'<worksheet xmlns="{MAIN}" xmlns:r="{R}">'
                                             f'<dimension ref="A1:{cf.cell_ref(len(choice_cols), tall)}"/>'
                                             f'<sheetData>{"".join(rws)}</sheetData></worksheet>')
        sheets.append(f'<sheet name="{esc(lists)}" sheetId="2" state="hidden" r:id="rId2"/>')
    count = len(sheets)
    parts["xl/workbook.xml"] = (X + f'<workbook xmlns="{MAIN}" xmlns:r="{R}"><workbookPr/>'
                                '<bookViews><workbookView activeTab="0"/></bookViews>'
                                f'<sheets>{"".join(sheets)}</sheets>'
                                + (f'<definedNames>{"".join(names)}</definedNames>' if names else "")
                                + '<calcPr calcId="191029"/></workbook>')
    parts["xl/_rels/workbook.xml.rels"] = (X + f'<Relationships xmlns="{PKG}">'
                                           + "".join(f'<Relationship Id="rId{n}" Type="{R}/worksheet" Target="worksheets/sheet{n}.xml"/>'
                                                     for n in range(1, count + 1))
                                           + f'<Relationship Id="rId{count + 1}" Type="{R}/styles" Target="styles.xml"/></Relationships>')
    parts["xl/styles.xml"] = STYLES
    parts["_rels/.rels"] = (X + f'<Relationships xmlns="{PKG}"><Relationship Id="rId1" Type="{R}/officeDocument" '
                            'Target="xl/workbook.xml"/></Relationships>')
    parts["[Content_Types].xml"] = (
        X + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        f'<Override PartName="/xl/workbook.xml" ContentType="{CT}.sheet.main+xml"/>'
        + "".join(f'<Override PartName="/xl/worksheets/sheet{n}.xml" ContentType="{CT}.worksheet+xml"/>' for n in range(1, count + 1))
        + f'<Override PartName="/xl/styles.xml" ContentType="{CT}.styles+xml"/></Types>')
    order = ["[Content_Types].xml", "_rels/.rels", "xl/workbook.xml", "xl/_rels/workbook.xml.rels", "xl/styles.xml",
             "xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"]
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name in order:
            if name in parts:
                zf.writestr(zipfile.ZipInfo(name, ZIP_DATE), parts[name].encode("utf-8"),
                            compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    return out.getvalue()


# ---------------------------------------------------------------------------------------------------- reading back
def _sheet(book, sheet: str):
    """The sheet named ``sheet`` (case aside), else the first; a ValueError naming a sheet that is not there."""
    if not book.sheets:
        raise ValueError("The workbook has no sheet.")
    if not sheet:
        return book.sheets[0][1]
    want = " ".join(sheet.split()).casefold()
    for name, part in book.sheets:
        if " ".join(name.split()).casefold() == want:
            return part
    raise ValueError(f"The workbook has no sheet called {sheet}.")


def _text(book, sh, row: int, col: int) -> str:
    got = sh.cells.get((row, col))
    if got is None or got[2] is None:
        return ""
    t, v = got[1], got[2]
    if t in ("s", "str", "inlineStr"):
        return book.cell_text(sh, row, col)
    if t == "b":
        return "TRUE" if v.strip() in ("1", "true") else "FALSE"
    if t == "e":
        return ""
    s = (v or "").strip()
    try:
        n = float(s)
    except ValueError:
        return s
    return str(int(n)) if math.isfinite(n) and n.is_integer() and abs(n) < 1e15 else s


def _read(data: bytes, sheet: str):
    cf = _x()
    book = cf.Book(data)
    sh = book.sheet(_sheet(book, sheet), (MAX_ROWS + 1, MAX_COLUMNS))
    heads = {}
    for (r, c) in sorted(sh.cells):
        if r == 1:
            h = " ".join(_text(book, sh, r, c).split())
            if h and h.casefold() not in {x.casefold() for x in heads.values()}:
                heads[c] = h
    return book, sh, heads


def read_rows(data: bytes, sheet: str = "") -> tuple[list[str], list[tuple[int, dict[str, str]]]]:
    """``(headers, rows)`` of a workbook's sheet (the one named ``sheet``, case aside, else the first): the headers are the
    words of its first row in column order (a header repeated is read once, at its first column); each row is
    ``(its row number, {header: the cell's text})`` for every later row with any text under a header, in order. A cell's
    text is as a person left it, trimmed: a number as its digits (a whole number without ``.0``), true and false as TRUE
    and FALSE. An :class:`office_flip.OfficeError` (a ValueError) in words for a file that is not a workbook."""
    book, sh, heads = _read(data, sheet)
    out = []
    for r in sorted({r for (r, _) in sh.cells if r > 1}):
        cells = {h: _text(book, sh, r, c) for c, h in heads.items()}
        if any(cells.values()):
            out.append((r, cells))
    return list(heads.values()), out


def set_cells(data: bytes, edits: dict[tuple[int, str], object], sheet: str = "") -> bytes:
    """The workbook with ``edits`` written: ``{(row number, header): value}``, the cell in that row under the column with that
    header (case aside) on the sheet named ``sheet`` (else the first); a value is a text, a number, True or False (Yes and
    No), and a blank empties its cell. Each cell keeps its own style (a new one takes its column's), and every other cell
    and part stays as it was. A ValueError in words, before anything is written: a header that is not on the sheet, the
    header row itself, a text too long."""
    if not edits:
        return data
    book, sh, heads = _read(data, sheet)
    by = {h.casefold(): c for c, h in heads.items()}
    missing = sorted({h for _, h in edits if " ".join(str(h).split()).casefold() not in by})
    if missing:
        raise ValueError(f"The sheet has no column headed {', '.join(missing)}; nothing was written.")
    todo = {}
    for (row, header), v in edits.items():
        if not isinstance(row, int) or row < 2 or row > MAX_ROWS + 1:
            raise ValueError(f"Row {row} is not a row of values (row 1 holds the headers); nothing was written.")
        todo[(row, by[" ".join(str(header).split()).casefold()])] = _value(v) or ("text", "")
    return _x().write_cells(data, book, {sh.part: todo})


# ---------------------------------------------------------------------------------------------------- reading as tables
def _table_text(book, sh, row: int, col: int) -> str:
    """:func:`_text`, except that a number in a date's format is read as the date, ``2027-01-31``."""
    got = sh.cells.get((row, col))
    if got is not None and got[2] is not None and got[1] in ("", "n") and book.kind_of(got[0])[0] == "date":
        try:
            n = float(got[2])
            if math.isfinite(n) and 0 <= n < 3000000:
                day = datetime.date(1904, 1, 1) if book.date1904 else datetime.date(1899, 12, 30)
                return (day + datetime.timedelta(days=int(n))).isoformat()
        except (ValueError, OverflowError):
            pass
    return _text(book, sh, row, col)


def read_tables(data: bytes, *, sheets: int = TABLE_SHEETS, rows: int = TABLE_ROWS, columns: int = TABLE_COLUMNS,
                cells: int = TABLE_CELLS, numbered: bool = False) -> list[dict]:
    """Every sheet of a workbook as a table, in the workbook's order: ``{"sheet": its name, "headers": [the words of its first
    row, in column order, a header repeated read once at its first column], "rows": [{header: the cell's text}, ...]}``. A row
    is one record for each later row that has any text under a header, in order (a row with none is skipped); a cell's text is
    as :func:`read_rows` gives it, except that a number in a date's format is the date, ``2027-01-31``. A sheet with a header row
    and no more has no rows; a sheet with nothing in it has no headers. Formulas are not evaluated. ``numbered``: each table also
    says where it is on the sheet, ``numbers`` (the row number of each of ``rows``) and ``columns`` (``{header: column number}``).

    A workbook past ``sheets``, ``rows`` (under the header row), ``columns`` or ``cells`` (every cell that holds something) is
    refused in words, never read in part. A ValueError in words (an :class:`office_flip.OfficeError` for a file that is no
    workbook)."""
    cf = _x()
    book = cf.Book(data)
    if len(book.sheets) > sheets:
        raise ValueError(f"The workbook has {len(book.sheets)} sheets, and at most {sheets} are read as tables.")
    out, total = [], 0
    for name, part in book.sheets:
        sh = book.sheet(part, (rows + 2, columns + 1))   # one row and one column more than are allowed, to tell it is too big
        full = {k: v for k, v in sh.cells.items() if v[2] not in (None, "")}
        if any(r > rows + 1 for r, _ in full):
            raise ValueError(f"The sheet {name} has more than {rows} rows under its headers, which is more than is read as a table.")
        if any(c > columns for _, c in full):
            raise ValueError(f"The sheet {name} has more than {columns} columns, which is more than is read as a table.")
        total += len(full)
        if total > cells:
            raise ValueError(f"The workbook holds more than {cells} cells, which is more than is read as tables.")
        heads: dict[int, str] = {}
        for c in sorted(c for r, c in full if r == 1):
            h = " ".join(_table_text(book, sh, 1, c).split())
            if h and h.casefold() not in {x.casefold() for x in heads.values()}:
                heads[c] = h
        records, numbers = [], []
        for r in sorted({r for r, _ in full if r > 1}):
            record = {h: _table_text(book, sh, r, c) for c, h in heads.items()}
            if any(record.values()):
                records.append(record)
                numbers.append(r)
        out.append({"sheet": name, "headers": list(heads.values()), "rows": records,
                    **({"numbers": numbers, "columns": {h: c for c, h in heads.items()}} if numbered else {})})
    return out
