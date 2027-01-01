"""Records out of the hub, in standard formats: what another system, a spreadsheet or a word processor reads.

    one record      JSON in the hub's own shape; a Word document (.docx; OpenDocument text, .odt, when the
                    organization chose it) of its fields as a labelled table; its own file, as it is kept, when it
                    holds one; a print view (the browser saves PDF), marked "Uncontrolled copy" for a record that is
                    revised (its type numbers its revisions)
    a list          CSV and an Excel spreadsheet (.xlsx; OpenDocument, .ods, when chosen) of the columns the list
                    shows; a print view
    a subject's     JSON of the subject, its parts and the records linked to it: the access-request and transfer
    file            export; the same as a document (.docx or .odt) or a print view

Which kind of office file is made is the organization's setting ``office_format`` (``Hub.office_format``: ``word``, the
default, or ``opendocument``); both kinds are always taken by name (``accepted``).

The rules are the hub's, whatever the format:

- Every record that goes into an export is a read on the track (``record.viewed``, ``how = "export"``, the format),
  each time: an export is never folded into an earlier view.
- What the member may not read is left out, never named, and it is said that something was, not how much (the track has how much). Of what a
  limit keeps from them (``nova/limits.py``) nothing says that there is any: a file they are given is that of an organization without it. Only the manifest
  of a whole organization, a policy owner's, has numbers.
- A list, a file and the whole organization say one line about limits (``limits_line``), which goes by who asks and never by what is
  asked for: that records may be missing, or, to whoever is on every limit, that none is. In a list it is the last row.
- Exporting a list or a file is itself an event (``records.exported``: who, what, the format, how many).
- A bulk export (every record of a type, or the whole hub) is for a policy owner: ``nova export --as <owner>``.

Only the standard library: zipfile and XML text for OpenDocument, json and csv for the rest.
"""

from __future__ import annotations

import csv
import html
import io
import json
import re
import urllib.parse
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from xml.sax.saxutils import escape as _xml_escape

from . import agent_writes, limits, office_write, schema, state_keys, views_access, visibility
from .db import utcnow
from .hub import Invalid, NotFound
from . import decimals

ODT = "application/vnd.oasis.opendocument.text"
ODS = "application/vnd.oasis.opendocument.spreadsheet"

# format -> (its name in plain words, Content-Type, file extension, what it is for)
FORMATS = {
    "json": ("JSON (for another system)", "application/json", "json", "The record as Nova keeps it"),
    "csv": ("CSV", "text/csv; charset=utf-8", "csv", "Plain rows and columns, for any spreadsheet"),
    "ods": ("Spreadsheet (.ods)", ODS, "ods", "Opens in LibreOffice, Excel or Google Sheets"),
    "odt": ("Document (.odt)", ODT, "odt", "Opens in LibreOffice, Word or Google Docs"),
    "xlsx": ("Spreadsheet (.xlsx)", office_write.XLSX, "xlsx", "Opens in Excel, LibreOffice or Google Sheets"),
    "docx": ("Document (.docx)", office_write.DOCX, "docx", "Opens in Word, LibreOffice or Google Docs"),
    "file": ("The document's own file", "application/octet-stream", "", "The file as it is kept, to open in its own program"),
    "print": ("Print / save as PDF", "text/html; charset=utf-8", "html",
              "A page to print; choose Save as PDF in the print dialog"),
}


# the document and the spreadsheet format of each choice of the organization's (``Hub.office_format``): U3
DOCUMENT = {"word": "docx", "opendocument": "odt"}
SHEET = {"word": "xlsx", "opendocument": "ods"}


def offered(hub, rtype: str, scope: str, rec: dict | None = None) -> list[str]:
    """The formats a record (``record``), a list (``list``) or a subject's file (``file``) of this type exports to, in the
    kind of office file the organization works in (Word and Excel, unless it chose OpenDocument). ``rec``: the record
    itself, which adds its own file (``own_file``) when it holds one."""
    mode = hub.office_format()
    if scope == "record":
        own = ["file"] if rec is not None and own_file_of(hub.record_type_for_reading(rtype), rec) else []
        return own + ["json", DOCUMENT[mode], "print"]
    if scope == "list":
        return ["csv", SHEET[mode], "print"]
    if scope == "file":
        return ["json", DOCUMENT[mode], "print"]
    raise ValueError(scope)


def accepted(hub, rtype: str, scope: str) -> list[str]:
    """What an export of this scope takes when it is asked for by name (a link, the API, the command line): what is
    offered, and the other kind of office file too, so an address written for one never stops working."""
    got = offered(hub, rtype, scope)
    other = SHEET if scope == "list" else DOCUMENT
    return got + [f for f in other.values() if f not in got] + (["file"] if scope == "record" and "file" not in got else [])


def own_file_of(rt, rec: dict) -> dict | None:
    """The attachment of a record's main file: its first attachment field that holds a file (and is shown), or None."""
    for f in (rt.fields if rt else []):
        if f["type"] != "attachment" or f.get("show", True) is False:
            continue
        for v in schema.get(rec, schema.locate(rec, f["path"], f.get("with"))):
            for a in (v if isinstance(v, list) else [v]):
                if isinstance(a, dict) and re.fullmatch(r"[0-9a-f]{64}", str(a.get("blob") or "")):
                    return a
    return None


@dataclass
class Export:
    body: bytes
    format: str
    filename: str
    count: int        # records in it
    left_out: int     # records the member may not read, left out
    ctype: str = ""   # the file's own type, for a document's own file

    @property
    def content_type(self) -> str:
        return self.ctype or FORMATS[self.format][1]

    def headers(self) -> dict:
        how = "inline" if self.format == "print" else "attachment"
        ascii_name = re.sub(r'[^A-Za-z0-9._ -]', "_", self.filename)[:100] or "file"
        h = {"Content-Type": self.content_type,
             "Content-Disposition": f'{how}; filename="{ascii_name}"' + (
                 f"; filename*=UTF-8''{urllib.parse.quote(self.filename)}" if ascii_name != self.filename else ""),
             "X-Records": str(self.count), "X-Left-Out": str(int(self.left_out > 0))}   # whether, not how many
        if self.format == "print":  # the record's words, escaped; a style and the Print button, nothing fetched
            h["Content-Security-Policy"] = ("default-src 'none'; style-src 'unsafe-inline'; "
                                            "script-src 'unsafe-inline'; img-src data:")
        return h


def left_out_words(n: int) -> str:
    """What a file, and the page that offers it, says of the ``n`` records left out of it: that there are some."""
    return "Records you may not read were left out." if n else ""


MAY_BE_MISSING = "Records limited to other people may be missing from this {}."
NONE_MISSING = "As far as limits go, this {} is complete: no record is missing because it is limited to other people."
LIMITS_LINES = frozenset(x.format("export") for x in (MAY_BE_MISSING, NONE_MISSING))   # a row an import leaves out (``nova/importer.py``)


def limits_line(hub, member, what: str = "export") -> str:
    """What an export, or a report, says of limits to ``member``: that records may be missing, never that one is and the same whatever they
    asked for; to somebody who is on every limit, that none is missing. "" where nobody has ever set one."""
    if not limits.was_set(hub):
        return ""
    return (NONE_MISSING if hub.reach(member).on_every_limit() else MAY_BE_MISSING).format(what)


def safe_filename(base: str, ext: str) -> str:
    """A file name any system takes: letters, digits, dot, dash and underscore. Exports are named by type and id,
    never by whose record it is: a name in a file name is personal information in a downloads folder."""
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", base).strip("-.")[:80] or "export"
    return f"{stem}.{ext}"


def csv_cell(v) -> str:
    """A value for a CSV cell that a spreadsheet must not read as a formula (=, +, -, @, tab, return first)."""
    if isinstance(v, decimals.Decimal):  # its exact text: 12.30, never 12.3 or 1.23E+1
        return decimals.text(v)
    v = str(v if v is not None else "")
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


# ================================================================================================ JSON
def plain_json(hub, member, rec: dict, reach=None) -> dict:
    """A record as the hub keeps it (its type, id and version too), but for what names a record the member may not open. Its marks
    (``meta.unread``, ``meta.kept``) go with it (``agent_writes.marks_told``), and an import of the file puts them back."""
    rec = visibility.told(hub, member, rec, reach)
    meta = {k: v for k, v in (rec.get("meta") or {}).items() if k not in ("kept", "unread")}
    meta.update(agent_writes.marks_told(hub, member, rec, reach))
    return {"resourceType": rec.get("resourceType"), "id": rec.get("id"),
            **({"meta": {k: meta[k] for k in ("versionId", "lastUpdated", "withheld", "rows_left_out", "kept", "unread") if k in meta}} if meta else {}),
            **{k: v for k, v in rec.items() if k not in schema.RESERVED and not k.startswith("_")}}


def _instant(at: str) -> str:
    return at if "T" in at else at + "T00:00:00Z"


# ================================================================================================ words
def _item_words(hub, member, f, item, reach=None) -> str:
    """A value as plain words for a cell: a record by its title (when the member may read it), a member by name."""
    if item in (None, "", [], {}):
        return ""
    if f and f["type"] == "table" and isinstance(item, list):  # a cell holds its count; the record shows the rows
        return f"{len(item)} row" + ("" if len(item) == 1 else "s")
    if isinstance(item, decimals.Decimal):
        return decimals.words(item, f and f.get("unit")) + (f" {f['unit']}" if f and f.get("unit") else "")
    if isinstance(item, list):
        return "; ".join(views_access.once([w for w in (_item_words(hub, member, f, x, reach) for x in item) if w]))
    if f and f["type"] == "member" and isinstance(item, str):
        mid = item.removeprefix("member:")
        try:
            return hub.member(mid)["name"]
        except (NotFound, KeyError):
            return mid
    if f and f["type"] == "attachment" and isinstance(item, dict):
        return str(item.get("name") or item.get("title") or "file")
    if f and f.get("people") and isinstance(item, str):  # a role or a member, by name
        kind, words = hub.named_by(item)
        return f"{words} (group)" if kind == "role" else words
    ref = schema.ref_of(item)
    if ref and (not isinstance(item, dict) or set(item) <= {"reference", "display", "type"} or not views_access.may_open(hub, member, ref, reach)):
        return ref_words(hub, member, ref, reach)
    if isinstance(item, bool):
        return "yes" if item else "no"
    if isinstance(item, dict):
        return schema.words(visibility.told(hub, member, item, reach) or {})
    return str(item)


def ref_words(hub, member, ref: str, reach=None) -> str:
    """A reference in a cell: a member by name; a record by its title and ``Type/id`` when the member may open it, else "Not
    shown", as a view's cell says it (``views_access.may_open``); one that is gone as it is."""
    t, _, rid = ref.partition("/")
    if t in hub.member_types():
        try:
            return hub.member(rid)["name"]
        except NotFound:
            return ref
    if not views_access.may_open(hub, member, ref, reach):
        return views_access.NOT_SHOWN
    rec = hub.records.read(t, rid) if hub.record_type_for_reading(t) else None
    return f"{hub.title(rec)} ({ref})" if rec else ref


def value_words(hub, member, f, rec, reach=None) -> str:
    vals = [v for v in schema.get(rec, schema.locate(rec, f["path"], f.get("with"))) if v not in (None, "", [], {})]
    left = f["name"] in schema.rows_left_out(rec)   # never silently fewer rows
    if f["type"] == "table":
        shown = [visibility.rows_shown(hub, member, f.get("columns") or [], v, reach) for v in vals if isinstance(v, list)]
        vals, left = [rows for rows, _ in shown if rows], left or any(some for _, some in shown)
    elif f["type"] == "markdown":
        rt, shut = hub.record_type_for_reading(rec.get("resourceType") or ""), visibility.shut_to(hub, member, reach)
        vals = [visibility.text_told(hub, rt, v, shut) if isinstance(v, str) else v for v in vals]
    return "; ".join([*views_access.once([w for w in (_item_words(hub, member, f, v, reach) for v in vals) if w]),
                      *(["some not shown: about records you may not open"] if left else [])])


def record_rows(hub, member, rt, rec) -> list[tuple[str, str]]:
    """A record's fields as (label, words), in the order its page shows them, with a value; then what it is."""
    lc = rt.lifecycle
    view = hub.screen_for(rt, "view", rec)
    if view is not None:
        fields = [rt.field(n) for n in view.fields if rt.field(n)]
    else:
        fields = [f for f in rt.fields if f.get("show", True) is not False and not f.get("advanced")
                  and not (lc and f["path"] == lc["path"])
                  and not (f["type"] == "list" and any(g["path"] == f["path"] + ".*" for g in rt.fields))]
    fields = visibility.shown(hub, member, rt, fields, rec)
    reach = hub.reach(member)
    rows = []
    gone = visibility.withheld(rec)
    if gone:  # never silently incomplete
        rows.append(("Withheld", gone["note"] + ("" if gone.get("whole") else f": {', '.join(gone.get('fields') or [])}")))
        if gone.get("whole"):
            return rows
    if lc:
        rows.append(("Status", str(schema.first(rec, lc["path"]) or "")))
    for f in fields:
        w = value_words(hub, member, f, rec, reach)
        if w:
            rows.append((f["label"], w))
    meta = rec.get("meta") or {}
    rows.append(("Record", f"{rec.get('resourceType')}/{rec.get('id')} · version "
                           f"{meta.get('versionId', '')} · {str(meta.get('lastUpdated', ''))[:16].replace('T', ' ')}"))
    return rows


def _state_of(hub, rt, rec: dict) -> str:
    """A record's state as a list's file says it: its code; one of its workflow's own as ``<workflow>/<state>``, as a search names it."""
    own = hub.as_held(rt, rec) if rt is not None else None
    if own is None or not own.lifecycle:
        return ""
    st = str(schema.first(rec, own.lifecycle["path"]) or "")
    return state_keys.key_of(hub, rt, own, st)


def list_table(hub, member, rt, recs, columns=None) -> tuple[list[str], list[list]]:
    """The list's columns (its title, status and the fields the list shows, or ``columns``, ``nova.query.Column``), then id
    and dates: header and rows. ``rt``: the type the records are listed as, or None for records of any type."""
    from . import query
    columns = query.columns_of(hub, member, rt) if columns is None else columns
    reach = hub.reach(member)  # once for the whole list: what each reference is asked of
    own = {t: hub.record_type_for_reading(t) or rt for t in {r.get("resourceType") or rt.id for r in recs}}
    kinds = rt is None or any(r.get("resourceType", rt.id) != rt.id for r in recs)  # a family's list says each one's own type
    staged = any(hub.as_held(own[r.get("resourceType") or rt.id], r).lifecycle for r in recs if own[r.get("resourceType") or rt.id]) \
        or (rt.lifecycle if rt is not None else any(t is not None and t.lifecycle for t in own.values()))
    header = ([rt.label if rt is not None else "Record"] + (["Type"] if kinds else []) + (["Status"] if staged else [])
              + [c.label for c in columns] + ["id", "Date", "Last updated", "Version"])
    rows = []
    for r in recs:
        meta = r.get("meta") or {}
        mine = own[r.get("resourceType") or rt.id]
        row = ([hub.title(r)] + ([mine.label if mine is not None else r.get("resourceType")] if kinds else [])
               + ([_state_of(hub, mine, r)] if staged else []))
        for c in columns:
            f = c.field_of(hub, r)
            if f is None:
                row.append("")
                continue
            v = schema.first(r, f["path"]) if f["type"] in ("number", "decimal") and "*" not in f["path"] else None
            row.append(v if isinstance(v, (int, float, decimals.Decimal)) and not isinstance(v, bool)
                       else value_words(hub, member, f, r, reach))
        row += [r.get("id", ""), schema.record_date(rt or mine, r), meta.get("lastUpdated", ""), meta.get("versionId", "")]
        rows.append(row)
    return header, rows


# ================================================================================================ documents
# A document is a list of blocks, drawn as OpenDocument text or as a print page:
#   ("h1" | "h2" | "p" | "note", words), ("kv", [(label, words)]), ("table", header, rows)
def _x(text) -> str:
    """Text for XML: escaped, and without the control characters XML does not allow."""
    return _xml_escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]", "", str(text)), {'"': "&quot;"})


NS = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
      'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
      'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
      'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
      'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
      'xmlns:meta="urn:oasis:names:tc:opendocument:xmlns:meta:1.0" '
      'xmlns:dc="http://purl.org/dc/elements/1.1/"')


def _paras(text, style: str = "") -> str:
    st = f' text:style-name="{style}"' if style else ""
    return "".join(f"<text:p{st}>{_x(line)}</text:p>" for line in (str(text).split("\n") or [""]))


def _cell(v, style: str = "C", bold: bool = False) -> str:
    if isinstance(v, (int, float, decimals.Decimal)) and not isinstance(v, bool):
        t = decimals.text(v) if isinstance(v, decimals.Decimal) else v  # exact, as written: 12.30
        return (f'<table:table-cell table:style-name="{style}" office:value-type="float" office:value="{t}">'
                f"<text:p>{t}</text:p></table:table-cell>")
    return (f'<table:table-cell table:style-name="{style}" office:value-type="string">'
            + _paras(v, "B" if bold else "") + "</table:table-cell>")


def _odf(mimetype: str, content: str, title: str) -> bytes:
    """An OpenDocument package: ``mimetype`` first and stored (not compressed), so a reader knows it from its first
    bytes; then the content, styles, meta and the manifest that lists them."""
    styles = f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-styles {NS} office:version="1.3"/>'
    meta = (f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-meta {NS} office:version="1.3"><office:meta>'
            f"<meta:generator>Nova</meta:generator><dc:title>{_x(title)}</dc:title>"
            f"<dc:date>{_x(utcnow())}</dc:date></office:meta></office:document-meta>")
    manifest = ('<?xml version="1.0" encoding="UTF-8"?>\n<manifest:manifest '
                'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" manifest:version="1.3">'
                f'<manifest:file-entry manifest:full-path="/" manifest:version="1.3" manifest:media-type="{mimetype}"/>'
                + "".join(f'<manifest:file-entry manifest:full-path="{p}" manifest:media-type="text/xml"/>'
                          for p in ("content.xml", "styles.xml", "meta.xml")) + "</manifest:manifest>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype", (1980, 1, 1, 0, 0, 0)), mimetype, compress_type=zipfile.ZIP_STORED)
        for name, text in (("content.xml", content), ("styles.xml", styles), ("meta.xml", meta),
                           ("META-INF/manifest.xml", manifest)):
            z.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), text.encode(), compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


ODT_STYLES = ('<office:automatic-styles>'
              '<style:style style:name="B" style:family="paragraph"><style:text-properties fo:font-weight="bold"/>'
              '</style:style>'
              '<style:style style:name="N" style:family="paragraph"><style:text-properties fo:color="#5a5a61" '
              'fo:font-size="9pt"/></style:style>'
              '<style:style style:name="T" style:family="table"><style:table-properties style:width="17cm" '
              'table:align="left" fo:margin-bottom="0.4cm"/></style:style>'
              '<style:style style:name="K" style:family="table-column"><style:table-column-properties '
              'style:column-width="5cm"/></style:style>'
              '<style:style style:name="V" style:family="table-column"><style:table-column-properties '
              'style:column-width="12cm"/></style:style>'
              '<style:style style:name="C" style:family="table-cell"><style:table-cell-properties fo:padding="0.1cm" '
              'fo:border="0.5pt solid #b7b7bb"/></style:style>'
              '<style:style style:name="H" style:family="table-cell"><style:table-cell-properties fo:padding="0.1cm" '
              'fo:background-color="#eeeeef" fo:border="0.5pt solid #b7b7bb"/></style:style>'
              '</office:automatic-styles>')


def odt(title: str, blocks: list[tuple]) -> bytes:
    """An OpenDocument text: headings, paragraphs, and each record's fields as a two-column labelled table."""
    out, n = [], 0
    for b in blocks:
        kind = b[0]
        if kind in ("h1", "h2"):
            out.append(f'<text:h text:outline-level="{kind[1]}">{_x(b[1])}</text:h>')
        elif kind in ("p", "note"):
            out.append(_paras(b[1], "N" if kind == "note" else ""))
        elif kind == "kv":
            n += 1
            out.append(f'<table:table table:name="Table{n}" table:style-name="T">'
                       '<table:table-column table:style-name="K"/><table:table-column table:style-name="V"/>'
                       + "".join(f"<table:table-row>{_cell(k, 'H', True)}{_cell(v)}</table:table-row>" for k, v in b[1])
                       + "</table:table>")
        elif kind == "table":
            n += 1
            head, rows = b[1], b[2]
            out.append(f'<table:table table:name="Table{n}" table:style-name="T">'
                       f'<table:table-column table:number-columns-repeated="{len(head)}"/>'
                       f'<table:table-header-rows><table:table-row>{"".join(_cell(h, "H", True) for h in head)}'
                       f'</table:table-row></table:table-header-rows>'
                       + "".join(f"<table:table-row>{''.join(_cell(v) for v in r)}</table:table-row>" for r in rows)
                       + "</table:table>")
    content = (f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-content {NS} office:version="1.3">'
               f'{ODT_STYLES}<office:body><office:text>{"".join(out)}</office:text></office:body>'
               f'</office:document-content>')
    return _odf(ODT, content, title)


def ods(sheet: str, header: list[str], rows: list[list]) -> bytes:
    """An OpenDocument spreadsheet of one sheet. Every text is a text cell, never a formula; numbers are numbers."""
    name = re.sub(r"[\[\]*?:/\\']", " ", sheet).strip()[:31] or "Sheet1"
    body = (f'<table:table table:name="{_x(name)}"><table:table-column table:number-columns-repeated="{len(header)}"/>'
            f'<table:table-header-rows><table:table-row>{"".join(_cell(h, "H", True) for h in header)}'
            f'</table:table-row></table:table-header-rows>'
            + "".join(f"<table:table-row>{''.join(_cell(v) for v in r)}</table:table-row>" for r in rows)
            + "</table:table>")
    content = (f'<?xml version="1.0" encoding="UTF-8"?>\n<office:document-content {NS} office:version="1.3">'
               f'{ODT_STYLES}<office:body><office:spreadsheet>{body}</office:spreadsheet></office:body>'
               f'</office:document-content>')
    return _odf(ODS, content, sheet)


def csv_bytes(header: list[str], rows: list[list]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([csv_cell(h) for h in header])
    for r in rows:
        w.writerow([csv_cell(v) for v in r])
    return buf.getvalue().encode("utf-8")


PRINT_CSS = """
:root{color-scheme:light;--fg:#262628;--muted:#5a5a61;--line:#b7b7bb;--head:#eeeeef}
body{font:14px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;color:var(--fg);
background:#fff;margin:0 auto;max-width:900px;padding:24px 16px}
h1{font-size:24px;margin:0 0 4px}h2{font-size:17px;margin:24px 0 8px;break-after:avoid}
p.note{color:var(--muted);font-size:12px;margin:4px 0}
table{border-collapse:collapse;width:100%;margin:0 0 12px;break-inside:auto}
th,td{border:1px solid var(--line);padding:4px 8px;text-align:left;vertical-align:top;white-space:pre-wrap;
overflow-wrap:anywhere}
th{background:var(--head);font-weight:600}table.kv th{width:30%}
tr{break-inside:avoid}.bar{display:flex;gap:8px;justify-content:flex-end;margin-bottom:16px}
.bar button{font:inherit;padding:6px 12px;border-radius:8px;border:1px solid var(--line);background:#375bfa;
color:#fff;cursor:pointer}
.uncontrolled{border:2px solid #b3261e;color:#b3261e;padding:6px 10px;margin:0 0 12px;border-radius:6px}
.uncontrolled-foot{display:none}
@media print{.uncontrolled-foot{display:block;position:fixed;bottom:0;left:0;right:0;text-align:center;
color:#b3261e;font-weight:700;letter-spacing:.08em;text-transform:uppercase;font-size:9pt}
.bar{display:none}body{padding:0;max-width:none;font-size:11pt}@page{margin:18mm 15mm}
thead{display:table-header-group}}
"""


def word_document(fmt: str, title: str, blocks: list[tuple]) -> bytes:
    """The blocks as the kind of document asked for: Word (``docx``) or OpenDocument text (``odt``)."""
    return office_write.docx(title, blocks) if fmt == "docx" else odt(title, blocks)


def _uncontrolled(rt, hub, member) -> str:
    """The words marking a printed copy of a controlled record (one whose type numbers its revisions) as uncontrolled: a
    paper copy is not the one in force, and does not change when it does. Empty for a record that is not controlled."""
    if not getattr(rt, "version", None):
        return ""
    return (f"Uncontrolled copy: printed {utcnow()[:10]} by {member.get('name') or member['id']}. Check "
            f"{hub.organization.get('name') or 'Nova'} for the revision in force before relying on it.")


def print_html(title: str, blocks: list[tuple], uncontrolled: str = "") -> str:
    """A page made to print: the browser's print dialog saves it as a PDF. No script but the Print button's.
    ``uncontrolled``: the words marking it an uncontrolled copy (``_uncontrolled``), at the top and on the foot of every
    printed page."""
    e = html.escape
    out = []
    for b in blocks:
        kind = b[0]
        if kind in ("h1", "h2"):
            out.append(f"<{kind}>{e(str(b[1]))}</{kind}>")
        elif kind == "p":
            out.append(f"<p>{e(str(b[1]))}</p>")
        elif kind == "note":
            out.append(f'<p class="note">{e(str(b[1]))}</p>')
        elif kind == "kv":
            out.append('<table class="kv">' + "".join(f'<tr><th scope="row">{e(str(k))}</th><td>{e(str(v))}</td></tr>'
                                                     for k, v in b[1]) + "</table>")
        elif kind == "table":
            out.append("<table><thead><tr>" + "".join(f'<th scope="col">{e(str(h))}</th>' for h in b[1])
                       + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{e(str(v))}</td>" for v in r)
                                                          + "</tr>" for r in b[2]) + "</tbody></table>")
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" '
            f'content="width=device-width,initial-scale=1"><title>{e(title)}</title><style>{PRINT_CSS}</style>'
            f'</head><body><div class="bar"><button type="button" onclick="window.print()">Print or save as PDF'
            f'</button></div>'
            + (f'<p class="uncontrolled" role="note"><b>Uncontrolled copy</b>{e(uncontrolled.removeprefix("Uncontrolled copy"))}'
               f'</p><p class="uncontrolled-foot" aria-hidden="true">Uncontrolled copy</p>' if uncontrolled else "")
            + f'{"".join(out)}</body></html>')


# ================================================================================================ the rules
LOG_BATCH = 500  # record.viewed events written per transaction by an export (about a second's work)


def _log(hub, member, refs: list[str], fmt: str, *, what: str | None = None, data: dict | None = None) -> None:
    """Each record exported is a read on the track, every time (an export is not folded into an earlier view); an
    export of a list or a file is an event of its own.

    The reads are written LOG_BATCH at a time, each batch a transaction of its own (run again if another writer got
    in first), so an export of the whole hub never becomes one transaction past MongoDB's time limit, and other work
    goes on between batches. Every read is on the track before the export is handed out; an export that stops part
    way leaves the reads it wrote (more recorded than was seen, never less), and the event for the export, written
    last, says it was whole. Each read is an event of its own, as any other read is, so a patient's access report
    finds it by the record."""
    for i in range(0, len(refs), LOG_BATCH):
        batch = refs[i:i + LOG_BATCH]

        def write(batch=batch):
            for ref in batch:
                hub.track.append(member, "record.viewed", ref, data={"how": "export", "format": fmt})
        hub.db.atomic(write)
    if what is not None:
        hub.track.append(member, "records.exported", what,
                         data={"how": "export", "format": fmt, "count": len(refs), **(data or {})})


def _check_format(fmt: str, allowed: list[str], what: str) -> None:
    if fmt not in allowed:
        names = ", ".join(allowed)
        raise Invalid(f"{what} exports to {names}, not {fmt!r}")


def _stamp(hub, member) -> str:
    return (f"Exported by {member.get('name') or member['id']} on {utcnow()[:16].replace('T', ' ')} UTC from "
            f"{hub.organization.get('name') or 'the hub'}. Every record in it was recorded as read.")


def record(hub, member, ref: str, fmt: str) -> Export:
    """One record. The member must be able to read it (else Denied, as opening it is). A reference naming a type
    above the record's own (``Party/<id>`` for a person) finds it."""
    ref = hub.resolve_ref(ref) or ref
    rtype, _, rid = ref.partition("/")
    rt = hub.record_type_for_reading(rtype)
    if rt is None or hub.accounts_only(rtype):
        raise NotFound(f"there is no {ref}")
    _check_format(fmt, accepted(hub, rtype, "record"), f"{a_label(rt)}")
    hub.require_allowed(member, "view", ("type", rt.id), f"read {hub.records_words(rtype)}")
    rec = hub.read_record(member, ref)  # without the fields they may not read; refused when out of their reach
    rec = _framed(hub, member, [rec])[0]
    base = f"{rtype}-{rid}"
    if fmt == "file":  # the document's own file, as it is kept (and marked OBSOLETE when it is out of use)
        att = own_file_of(rt, rec)
        if att is None:
            raise Invalid(f"{hub.title(rec)} holds no file to export: choose another format")
        body, meta = hub.read_file(member, ref, att["blob"])
        body, meta = hub.mark_obsolete(ref, body, meta)
        _log(hub, member, [ref], fmt)
        return Export(body, fmt, meta.get("name") or safe_filename(base, "bin"), 1, 0,
                      ctype=meta.get("contentType") or "application/octet-stream")
    if fmt == "json":
        body = json.dumps(plain_json(hub, member, rec), indent=1, ensure_ascii=False, default=decimals.jsonable).encode()
    else:
        title = hub.title(rec)
        blocks = [("h1", title), ("note", f"{rt.label} · {_stamp(hub, member)}"), ("kv", record_rows(hub, member, rt, rec))]
        body = (word_document(fmt, title, blocks) if fmt in DOCUMENT.values()
                else print_html(title, blocks, uncontrolled=_uncontrolled(rt, hub, member)).encode())
    _log(hub, member, [ref], fmt)
    return Export(body, fmt, safe_filename(base, FORMATS[fmt][2]), 1, 0)


def _framed(hub, member: dict, recs: list[dict]) -> list[dict]:
    """The records as the member is given them in a file: an agent's kept words, written after the agent read outside
    ones, framed as content to read (``keep.framed_for``); for a person, the records themselves, so their files are
    byte for byte as before. The frame is text, so it goes into every format that carries the field (json, csv,
    ods, print and document alike)."""
    if member.get("kind") != "agent":
        return recs
    from . import keep
    return keep.framed_all(hub, member, recs)


TRACE_ROWS = 20000  # rows a trace export holds at most: a recall's whole reach, past what a page shows


def trace(hub, member, ref: str, graph: str, way: str) -> Export:
    """Where one of a record's graphs leads from it, every level (``hub.reach``), as CSV: a row per record reached,
    with its level, what it was reached from and by which reference, and the row's other values where the graph is a
    table's column (how many). ``graph``: the path (or name) of a graph field of the record's type, a table's column
    among them (``bom.*.part``; the group it shares words with is walked whole); ``way``: down or up. Records the member may not read are left out and counted; each one in the
    file is a read on the track, and the trace an export of its own."""
    rtype, _, rid = ref.partition("/")
    rt = hub.record_type_for_reading(rtype)
    if rt is None or hub.accounts_only(rtype):
        raise NotFound(f"there is no {ref}")
    hub.require_allowed(member, "view", ("type", rt.id), f"read {hub.records_words(rtype)}")
    hub.read_record(member, ref)  # refused when it is out of their reach, as opening it is
    group = next((g for g in rt.graph_groups if any(graph in (f["path"], f["name"]) for f in g["fields"])), None)
    if group is None or way not in ("down", "up"):
        raise NotFound(f"{a_label(rt)} has no graph {graph!r} to trace {way}")
    got = hub.graph_reach(member, ref, group["rels"], way, limit=TRACE_ROWS)
    label = {f["rel"]: f["label"] for f in group["fields"]}
    header = ["level", "record", "title", "status", "reached from", "by", "with"]
    rows, refs = [], []
    for depth, r, x, came, rel in got["rows"]:
        holder = hub.face_of(member, hub.records.read(*came.split("/", 1))) if way == "down" else x  # as they see it
        target = r if way == "down" else came
        words = []
        for f in group["fields"]:
            if f.get("table") and f["rel"] == rel and holder:
                words += schema.row_words(rt, f, holder, target)
        of = hub.record_type(r.split("/", 1)[0]) or rt
        flag = of.flag or (of.lifecycle or {}).get("path")   # (its state, where it names no other flag)
        rows.append([depth, r, hub.title(x), x.get(flag, "") if flag else "", came, label.get(rel, rel),
                     " · ".join(words)])
        refs.append(r)
    if got["more"]:
        rows.append(["", "", f"and more: only the first {TRACE_ROWS} are in this file", "", "", "", ""])
    if line := limits_line(hub, member):
        rows.append([line])
    _log(hub, member, refs, "csv", what=ref, data={"trace": graph, "way": way, "left_out": got["hidden"]})
    name = safe_filename(f"{rtype}-{rid}-{group[way]}", FORMATS["csv"][2])
    return Export(csv_bytes(header, rows), "csv", name, len(refs), got["hidden"])


HISTORY_COLUMNS = ["Date", "Actor", "Actor kind", "Kind", "Change", "Initial value", "End value", "Group", "Note"]


def history(hub, member, ref: str, query: dict | None = None) -> Export:
    """One record's history as CSV, the rows its History tab tells (``Hub.history_rows``: so only what the member may read, a
    field they may not as "Hidden") with the tab's filters (``actor``, ``kind``, ``from``, ``to``, ``order``) and its order,
    each row's whole values (no short form, no difference). The record is out of reach as it is when it is opened. Each
    export is on the track, as a read of the record and an event of its own."""
    from . import history as hist
    rtype, _, rid = ref.partition("/")
    rows = hub.history_rows(member, ref)  # refused when it is out of their reach, or the type is not theirs to read
    zone = hub.engine.zone()
    asked = {k: str((query or {}).get(k) or "").strip() for k in hist.FILTERS}

    def when(at: str) -> str:
        t = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(zone).replace(microsecond=0).isoformat()

    def whole(r: dict, side: str) -> str:
        return r[f"full_{side}"] or ("" if r[side] == hist.NONE else r[side])

    def change(r: dict) -> str:
        """The change; of the record's making, with the work that made it, as the tab says under it."""
        made = "; ".join(x["said"] for x in r.get("ran") or [] if x.get("said")) if r["kind"] == "created" else ""
        return r["change"] + (f": {made}" if made else "")
    out = [[when(r["at"]), hist.actor_line(r["actor"]), r["actor"]["kind"], r["kind"], change(r), whole(r, "before"), whole(r, "after"),
            r["group"], r["note"]] for g in hist.arrange(rows, asked, zone) for r in g]
    _log(hub, member, [ref], "csv", what=ref, data={"history": True, "rows": len(out), **{k: v for k, v in asked.items() if v}})
    return Export(csv_bytes(HISTORY_COLUMNS, out), "csv", safe_filename(f"{rtype}-{rid}-history", FORMATS["csv"][2]), 1, 0)


def a_label(rt) -> str:
    return f"{rt.label} ({rt.id})" if rt.label != rt.id else rt.id


def records_list(hub, member, rtype: str, fmt: str, *, text: str | None = None, limit: int | None = 200,
                 every: bool = False) -> Export:
    """A list of a type's records, as its list page finds them (``text``, the ``limit`` most recently changed): of
    the type and every type under it. ``every``: every record of them, a bulk export, for a policy owner only."""
    rt = hub.record_type_for_reading(rtype)
    if rt is None or hub.accounts_only(rtype):
        raise NotFound(f"there is no record type {rtype}")
    _check_format(fmt, accepted(hub, rtype, "list"), a_label(rt))
    if every:
        hub.require(member, "policy_owner", "organization:main", f"export every {schema.mid_sentence(rt.label)} record (a bulk export)")
    hub.require_allowed(member, "view", ("type", rt.id), f"read {hub.records_words(rtype)}")
    recs = hub.search_records(member, rtype, limit=None if every else limit, text=None if every else (text or None))
    # (not one put aside: what was deleted is in no list, so in no file of one)
    recs = _framed(hub, member, recs)
    # a bulk export says how many it left out for want of reach (a list's own page says nothing of them)
    left = hub.count_there(member, hub.family(rtype)) - hub.count_records(member, rtype) if every else 0
    refs = [f"{r.get('resourceType') or rtype}/{r['id']}" for r in recs]
    stamp = utcnow()[:10]
    body = _list_file(hub, member, fmt, rt.plural, rt.plural + (f' matching "{text}"' if text and not every else ""),
                      list_table(hub, member, rt, recs), _uncontrolled(rt, hub, member))
    _log(hub, member, refs, fmt, what=f"records:{rtype}",
         data={"type": rtype, "bulk": every, **({"search": text} if text and not every else {}), "left_out": left})
    return Export(body, fmt, safe_filename(f"{rtype}-{'all' if every else 'list'}-{stamp}", FORMATS[fmt][2]),
                  len(recs), left)


def _list_file(hub, member, fmt: str, name: str, what: str, table: tuple[list[str], list[list]], uncontrolled: str) -> bytes:
    """A list as a file: its header and rows (``list_table``) as csv, a spreadsheet, or a page to print headed ``what``. What it says of
    limits (``limits_line``) is the last row, in a spreadsheet after an empty one, so that sorting the rows leaves it where it is."""
    header, rows = table
    line = limits_line(hub, member)
    if fmt == "csv":
        return csv_bytes(header, [*rows, *([[line]] if line else [])])
    if fmt in SHEET.values():
        return (ods if fmt == "ods" else office_write.xlsx)(name, header, [*rows, *([[""], [line]] if line else [])])
    return print_html(name, [("h1", what), ("note", f"{len(rows)} records. {_stamp(hub, member)}"), *([("note", line)] if line else []),
                             ("table", header, rows)], uncontrolled=uncontrolled).encode()


def query_formats(hub) -> list[str]:
    """What the records a query finds export to: as a list does (``offered``)."""
    return ["csv", SHEET[hub.office_format()], "print"]


def query_list(hub, member, src: str, fmt: str, columns: list[str] | None = None) -> Export:
    """What the query ``src`` finds (``nova/query.py``), as its page lists it for the member: the same records in the same
    order, with the columns named, at most ``query.MAX_LIMIT`` of them from the first. (Every record of a type is a bulk
    export, which is a policy owner's: ``records_list``.) Raises ``query.QueryError`` and ``TooCostly`` as the page's search."""
    from . import query
    _check_format(fmt, query_formats(hub) + [f for f in SHEET.values() if f not in query_formats(hub)], "a search")
    found = query.run(hub, member, src, limit=query.MAX_LIMIT)
    recs = _framed(hub, member, found.rows)
    rt = found.types[0] if len(found.types) == 1 else None
    cols, _ = query.choose(hub, member, found.types, columns or [])
    kept = next((t for t in (hub.record_type_for_reading(r["resourceType"]) for r in recs) if t is not None and t.version), rt)
    body = _list_file(hub, member, fmt, rt.plural if rt is not None else "Records", f"Search: {src}",
                      list_table(hub, member, rt, recs, cols), _uncontrolled(kept, hub, member))
    _log(hub, member, [f"{r['resourceType']}/{r['id']}" for r in recs], fmt, what="records",
         data={"type": rt.id if rt is not None else "", "bulk": False, "query": src, "left_out": 0})
    return Export(body, fmt, safe_filename(f"search-{utcnow()[:10]}", FORMATS[fmt][2]), len(recs), 0)


def gather(hub, member, ref: str) -> tuple[list[dict], int]:
    """A subject's whole file, as the member may read it: the subject, every record about it (its ``subject``), the
    records that link to it, and the parts of each of those (a visit's notes). The records the member may not read
    are counted, once each, but for those a limit keeps from them, of which nothing is said (``visibility.not_there``). Nothing is
    logged here: the export that uses it logs what it holds."""
    rtype, _, rid = ref.partition("/")
    if rtype not in hub.subject_types():
        raise Invalid(f"{rtype} is not what the organization's work is about; export one record instead")
    hub.require_allowed(member, "view", ("type", rtype), f"read {hub.records_words(rtype)}")
    subject = hub.read_record(member, ref)  # refused when out of their reach, as opening it is
    members, reach = hub.member_types(), hub.reach(member)
    limited = reach.limited_somewhere()
    got: dict[str, dict] = {ref: subject}
    hidden: set[str] = set()
    readable: dict[str, bool] = {}

    def may(t: str) -> bool:
        if t not in readable:
            rt = hub.record_type_for_reading(t)
            readable[t] = bool(rt) and hub.may_read(member, t)
        return readable[t]

    def take(r: str, rec: dict | None = None) -> bool:
        t = r.split("/", 1)[0]
        if r in got or r in hidden or t in members or not hub.record_type_for_reading(t):
            return False
        if limited and visibility.not_there(reach, r):
            return False
        if not may(t):
            hidden.add(r)
            return False
        rec = rec or hub.records.read(*r.split("/", 1))
        if rec and not hub.is_gone(rec):   # one put aside is not in the file
            shown = hub.face_of(member, rec)
            if not hub.reachable([shown]):  # out of their reach under scopes: left out, and counted with the rest
                hidden.add(r)
                return False
            got[r] = shown
            return True
        return False
    for rec in hub.records.search(subject=ref, limit=None):
        take(f"{rec['resourceType']}/{rec['id']}", rec)
    for x in hub.db.links.find({"to_ref": ref}, fields=["from_ref"]):
        take(x["from_ref"])
    todo, depth = list(got), 0
    while todo and depth < 4:  # the parts of what is in the file (a visit's notes, a note's addenda)
        nxt = []
        for owner in todo:
            for pt in hub.part_types(owner.split("/", 1)[0]):
                for x in hub.db.links.find({"to_ref": owner, "from_ref": {"$regex": f"^{re.escape(pt.id)}/"}},
                                           fields=["from_ref"]):
                    if take(x["from_ref"]):
                        nxt.append(x["from_ref"])
        todo, depth = nxt, depth + 1

    def kind(t: str):  # the subject first, then each kind by where it sits on the subject's page
        rt = hub.record_type_for_reading(t)
        return (t != rtype, rt.order if rt else 100, t)
    out: list[dict] = [subject]
    for t in sorted({r.split("/", 1)[0] for r in got if r != ref}, key=kind):  # newest first within a kind
        rt = hub.record_type_for_reading(t)
        out += sorted((got[r] for r in got if r != ref and r.split("/", 1)[0] == t),
                      key=lambda x: schema.record_date(rt, x), reverse=True)
    return out, len(hidden)


def subject_file(hub, member, ref: str, fmt: str) -> Export:
    """A subject's whole file (``gather``): JSON, or a document or print view of every record in it."""
    rtype, _, rid = ref.partition("/")
    rt = hub.record_type_for_reading(rtype)
    if rt is None:
        raise NotFound(f"there is no {ref}")
    _check_format(fmt, accepted(hub, rtype, "file"), f"{a_label(rt)}'s file")
    recs, hidden = gather(hub, member, ref)
    recs = _framed(hub, member, recs)
    line = limits_line(hub, member)
    if fmt == "json":
        kept, reach = [f"{r['resourceType']}/{r['id']}" for r in recs], hub.reach(member)
        body = json.dumps({"subject": ref, **({"note": line} if line else {}), "records": [plain_json(hub, member, r, reach) for r in recs]}, indent=1,
                          ensure_ascii=False, default=decimals.jsonable).encode()
    else:
        kept = [f"{r['resourceType']}/{r['id']}" for r in recs]
        title = hub.title(recs[0])
        blocks = [("h1", title), ("note", f"The {schema.mid_sentence(rt.label)}'s file: {len(recs)} records. {_stamp(hub, member)}")]
        if hidden:
            blocks.append(("note", left_out_words(hidden)))
        if line:
            blocks.append(("note", line))
        gap = sum(1 for r in recs if visibility.withheld(r))
        if gap:
            blocks.append(("note", f"Incomplete: {hub.restrictions.note(ref).lower()} "
                                   f"({gap} record{'s' if gap != 1 else ''} shown without what is withheld)."))
        for r in recs:
            t = hub.record_type_for_reading(r["resourceType"])
            blocks += [("h2", f"{t.label}: {hub.title(r)}" if r is not recs[0] else f"{t.label}"),
                       ("kv", record_rows(hub, member, t, r))]
        body = word_document(fmt, title, blocks) if fmt in DOCUMENT.values() else print_html(title, blocks).encode()
    _log(hub, member, kept, fmt, what=ref, data={"type": rtype, "scope": "file", "left_out": hidden,
                                                 "withheld": sum(1 for r in recs if visibility.withheld(r))})
    return Export(body, fmt, safe_filename(f"{rtype}-{rid}-file", FORMATS[fmt][2]), len(kept), hidden)


def everything(hub, member, fmt: str = "ndjson") -> tuple[dict[str, bytes], dict]:
    """The whole hub, for a policy owner: one file per record type the owner may read (JSON lines in the hub's own
    shape, or ``csv``), and a manifest, whose ``note`` is the line about limits. Types the owner may not read are left out and counted."""
    hub.require(member, "policy_owner", "organization:main", "export the whole organization (a bulk export)")
    if fmt not in ("ndjson", "csv"):
        raise Invalid("the whole organization exports as ndjson or csv")
    files: dict[str, bytes] = {}
    reach = hub.reach(member)
    output, left_out, refs = [], [], []
    for t, rt in hub.record_types().items():
        if hub.accounts_only(t) or t in hub.fixed_types():   # (accounts and definitions are no records of the work)
            continue
        n = hub.count_there(member, [t])  # each type's own records
        if rt.abstract and not hub.db.records.count({"type": t}):  # (an abstract type's, kept from before)
            continue
        if not hub.may_read(member, t):
            if n:
                left_out.append({"type": t, "count": n})
            continue
        # what was put aside is in no export of the records, and that is said, of what they may reach (a backup or a seed has it all)
        gone = hub.db.records.count({"$and": [{"type": t}, hub.reach_filter(member, [t]) or {}]}) \
            - hub.db.records.count({"$and": [{"type": t}, hub.there_filter(member, [t])]})
        if gone:
            left_out.append({"type": t, "count": gone, "reason": "deleted"})
        recs = _framed(hub, member, hub.redact_all(member, hub.records.search(t, limit=None, **hub._reach_arg(member, [t]))))
        if n > len(recs):  # what is outside the scopes they are in: said by how many, never which
            left_out.append({"type": t, "count": n - len(recs), "reason": "outside what you may reach"})
        if not recs:
            continue
        if fmt == "csv":
            header, rows = list_table(hub, member, rt, recs)
            name, body = f"{t}.csv", csv_bytes(header, rows)
        else:
            name = f"{t}.ndjson"
            body = "".join(json.dumps(plain_json(hub, member, r, reach), ensure_ascii=False, default=decimals.jsonable) + "\n"
                           for r in recs).encode()
        files[safe_filename(name.rsplit(".", 1)[0], name.rsplit(".", 1)[1])] = body
        output.append({"type": t, "url": name, "count": len(recs)})
        refs += [f"{t}/{r['id']}" for r in recs]
    line = limits_line(hub, member)
    manifest = {"transactionTime": _instant(utcnow()), "requiresAccessToken": False, "output": output,
                "error": [], "left_out": left_out, **({"note": line} if line else {}), "exported_by": member["id"],
                "organization": hub.organization.get("name")}
    _log(hub, member, refs, fmt, what="records:*", data={"bulk": True, "scope": "hub",
                                                        "left_out": sum(x["count"] for x in left_out)})
    files["manifest.json"] = json.dumps(manifest, indent=1, default=decimals.jsonable).encode()
    return files, manifest


__all__ = ["FORMATS", "Export", "offered", "record", "records_list",
           "subject_file", "gather", "everything", "csv_cell", "safe_filename", "odt", "ods", "print_html",
           "left_out_words", "limits_line"]
