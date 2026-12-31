"""Word (``.docx``) and Excel (``.xlsx``) files the core writes, with the standard library only.

What Nova makes for a person to open as an export (of a record or a list) is a Word or Excel file unless the organization
chose OpenDocument (``Hub.office_format``, "Exports are made as" under Settings > Organization). Blank files follow
``Hub.blank_kinds``:

* :func:`docx` a document of blocks: ``("h1" | "h2" | "p" | "note", words)``, ``("kv", [(label, words)])`` and
  ``("table", header, rows)``, the same blocks the OpenDocument and print writers take (``nova/export.py``).
* :func:`xlsx` a one-sheet workbook of a header and rows. Every text is a text cell, never a formula; numbers are numbers.
* :func:`blank` an empty ``docx`` or ``xlsx``, for New document.

The same input is the same bytes: every date in the package is fixed. This is the small writer the core needs for
its own exports; the document control module's richer writers (``modules/dms/lib/word_write.py``) are the module's own."""

import io
import re
import zipfile
from xml.sax.saxutils import escape as _escape

from . import decimals

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ZIP_DATE = (2026, 1, 1, 0, 0, 0)
DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_S = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_ODOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_CT = "http://schemas.openxmlformats.org/package/2006/content-types"
_BAD = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿\ud800-\udfff]")
MAX_CELL = 32000   # characters a cell holds (Excel's own limit)


def _x(text) -> str:
    """Text for XML: escaped, without the control characters XML does not allow."""
    return _escape(_BAD.sub("", str(text if text is not None else "")), {'"': "&quot;"})


def _zip(parts: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(zipfile.ZipInfo(name, ZIP_DATE), DECL + text, compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


# ------------------------------------------------------------------------------------------------ Word
_STYLES = (f'<w:styles xmlns:w="{_W}"><w:docDefaults><w:rPrDefault><w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" '
           'w:cs="Calibri"/><w:sz w:val="22"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr><w:spacing w:after="120"/>'
           '</w:pPr></w:pPrDefault></w:docDefaults>'
           '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
           '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/><w:basedOn w:val="Normal"/>'
           '<w:next w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="240" w:after="120"/><w:outlineLvl w:val="0"/>'
           '</w:pPr><w:rPr><w:b/><w:color w:val="1F3A5F"/><w:sz w:val="36"/></w:rPr></w:style>'
           '<w:style w:type="paragraph" w:styleId="Heading2"><w:name w:val="heading 2"/><w:basedOn w:val="Normal"/>'
           '<w:next w:val="Normal"/><w:pPr><w:keepNext/><w:spacing w:before="240" w:after="80"/><w:outlineLvl w:val="1"/>'
           '</w:pPr><w:rPr><w:b/><w:color w:val="1F3A5F"/><w:sz w:val="28"/></w:rPr></w:style>'
           '<w:style w:type="paragraph" w:styleId="Note"><w:name w:val="Note"/><w:basedOn w:val="Normal"/>'
           '<w:rPr><w:color w:val="5A5A61"/><w:sz w:val="18"/></w:rPr></w:style></w:styles>')
_BORDERS = "".join(f'<w:{s} w:val="single" w:sz="4" w:space="0" w:color="B7B7BB"/>'
                   for s in ("top", "left", "bottom", "right", "insideH", "insideV"))


def _paras(text, style: str = "", bold: bool = False) -> str:
    pr = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    rpr = "<w:rPr><w:b/></w:rPr>" if bold else ""
    return "".join(f'<w:p>{pr}<w:r>{rpr}<w:t xml:space="preserve">{_x(line)}</w:t></w:r></w:p>'
                   for line in (str(text if text is not None else "").split("\n") or [""]))


def _tc(text, width: int, bold: bool = False, fill: str = "") -> str:
    shade = f'<w:shd w:val="clear" w:color="auto" w:fill="{fill}"/>' if fill else ""
    return f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{shade}</w:tcPr>{_paras(text, "", bold)}</w:tc>'


def _table(rows: list[list[tuple]], widths: list[int]) -> str:
    grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)
    body = "".join("<w:tr>" + "".join(_tc(t, widths[i], b, f) for i, (t, b, f) in enumerate(r)) + "</w:tr>"
                   for r in rows)
    return (f'<w:tbl><w:tblPr><w:tblW w:w="{sum(widths)}" w:type="dxa"/><w:tblBorders>{_BORDERS}</w:tblBorders>'
            f'<w:tblLayout w:type="fixed"/></w:tblPr><w:tblGrid>{grid}</w:tblGrid>{body}</w:tbl><w:p/>')


def docx(title: str, blocks: list[tuple]) -> bytes:
    """A Word document: headings, paragraphs, notes, and each record's fields as a two-column labelled table."""
    page = 9360   # US Letter with one inch margins, in twips
    out = []
    for b in blocks:
        kind = b[0]
        if kind in ("h1", "h2"):
            out.append(_paras(b[1], "Heading1" if kind == "h1" else "Heading2"))
        elif kind in ("p", "note"):
            out.append(_paras(b[1], "Note" if kind == "note" else ""))
        elif kind == "kv":
            out.append(_table([[(k, True, "EEEEEF"), (v, False, "")] for k, v in b[1]], [page * 3 // 10, page * 7 // 10]))
        elif kind == "table":
            head, rows = b[1], b[2]
            n = max(len(head), 1)
            w = [page // n] * n
            out.append(_table([[(h, True, "EEEEEF") for h in head]] + [[(v, False, "") for v in r] for r in rows], w))
    sect = ('<w:sectPr><w:pgSz w:w="12240" w:h="15840"/><w:pgMar w:top="1440" w:right="1440" w:bottom="1440" '
            'w:left="1440" w:header="720" w:footer="720" w:gutter="0"/></w:sectPr>')
    return _zip({
        "[Content_Types].xml": f'<Types xmlns="{_CT}"><Default Extension="rels" ContentType="application/'
            'vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/><Override PartName="/word/styles.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/><Override PartName="/docProps/core.xml" '
            'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{_REL}"><Relationship Id="rId1" Type="{_ODOC}/officeDocument" '
            'Target="word/document.xml"/><Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/'
            'relationships/metadata/core-properties" Target="docProps/core.xml"/></Relationships>',
        "docProps/core.xml": '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/'
            'core-properties" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:title>' + _x(title) + '</dc:title>'
            '<dc:creator>Nova</dc:creator></cp:coreProperties>',
        "word/_rels/document.xml.rels": f'<Relationships xmlns="{_REL}"><Relationship Id="rId1" Type="{_ODOC}/styles" '
            'Target="styles.xml"/></Relationships>',
        "word/styles.xml": _STYLES,
        "word/document.xml": f'<w:document xmlns:w="{_W}"><w:body>{"".join(out) or "<w:p/>"}{sect}</w:body></w:document>',
    })


# ------------------------------------------------------------------------------------------------ Excel
def _col(i: int) -> str:
    """The letters of the zero-based column ``i``: A, B ... Z, AA."""
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(ref: str, v, head: bool = False) -> str:
    style = ' s="1"' if head else ""
    if isinstance(v, bool) or v is None:
        v = "" if v is None else ("Yes" if v else "No")
    if isinstance(v, decimals.Decimal):   # its exact text: 12.30, never 12.3
        return f'<c r="{ref}"{style}><v>{_x(decimals.text(v))}</v></c>'
    if isinstance(v, (int, float)):
        return f'<c r="{ref}"{style}><v>{_x(v)}</v></c>'
    text = _BAD.sub("", str(v))[:MAX_CELL]
    if not text:
        return f'<c r="{ref}"{style}/>'
    return f'<c r="{ref}"{style} t="inlineStr"><is><t xml:space="preserve">{_x(text)}</t></is></c>'


def xlsx(sheet: str, header: list[str], rows: list[list]) -> bytes:
    """An Excel workbook of one sheet: its first row the headers (bold, shaded, kept in view), one row for each item."""
    name = re.sub(r"[\[\]*?:/\\']", " ", sheet).strip()[:31] or "Sheet1"
    lines = []
    for n, r in enumerate([list(header), *rows], 1):
        lines.append(f'<row r="{n}">' + "".join(_cell(f"{_col(i)}{n}", v, n == 1) for i, v in enumerate(r)) + "</row>")
    cols = "".join(f'<col min="{i}" max="{i}" width="22" customWidth="1"/>' for i in range(1, max(len(header), 1) + 1))
    return _zip({
        "[Content_Types].xml": f'<Types xmlns="{_CT}"><Default Extension="rels" ContentType="application/'
            'vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.'
            'spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/'
            'vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/><Override PartName="/xl/styles.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{_REL}"><Relationship Id="rId1" Type="{_ODOC}/officeDocument" '
            'Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{_S}" xmlns:r="{_ODOC}"><sheets><sheet name="{_x(name)}" sheetId="1" '
            'r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{_REL}"><Relationship Id="rId1" Type="{_ODOC}/worksheet" '
            f'Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Type="{_ODOC}/styles" Target="styles.xml"/>'
            '</Relationships>',
        "xl/styles.xml": f'<styleSheet xmlns="{_S}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
            '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts><fills count="3"><fill><patternFill '
            'patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill '
            'patternType="solid"><fgColor rgb="FFE3E8EF"/><bgColor indexed="64"/></patternFill></fill></fills>'
            '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
            '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
            '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" '
            'fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs></styleSheet>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{_S}"><sheetViews><sheetView workbookViewId="0">'
            + ('<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>' if header else "")
            + '</sheetView></sheetViews>'
            f'<cols>{cols}</cols><sheetData>{"".join(lines)}</sheetData></worksheet>',
    })


def blank(kind: str) -> bytes:
    """An empty Word document (``docx``) or workbook (``xlsx``), to be opened and written in the office suite."""
    if kind == "docx":
        return docx("", [])
    if kind == "xlsx":
        return xlsx("Sheet1", [], [])
    raise ValueError(f"no blank {kind!r} document")
