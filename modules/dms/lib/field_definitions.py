"""A template's field definitions (dms 64): what each fill-in field of a template is, kept with the template after it is filled.

A template (a folder of documents released as one) holds one **definitions workbook**, its ``field_definitions`` file, edited in
the office suite while the template is a draft and released with it under the same signature. It has one row per field **tag**,
so a field used in several of the template's documents is defined once. The header row names the columns, in any order (a
column the sheet has not is left blank; one it has that is not listed is ignored):

========================  =====================================================================================================
Tag                       the field's tag in the Word documents, or its ``fill_`` name in a workbook or a presentation without
                          ``fill_`` (case and a leading ``fill_`` are ignored, as filling ignores them)
Title                     what the field is called to a person
What goes in it           what a good answer contains
Example                   an answer to learn from
Kind                      short text, narrative, number, date or choice (left blank: any text)
Limit                     text: ``500`` or ``500 characters`` or ``300 words``; a number: ``0 to 100``, ``at least 0``, ``at most 100``;
                          for a field in a table of items, alone or after a semicolon: ``6 rows``, the most rows the table may have
Choices                   the choices of a choice, divided by ``;``, ``|`` or a new line
Required                  yes or no (left blank: yes, as every field is without a definition)
Answered by               agent or person (left blank: agent)
Source                    where the answer comes from, in words: "the topic", "company documents"
Used in                   the documents that hold the field, written by Nova
Remark                    a note for the people who keep the template
========================  =====================================================================================================

:func:`read` reads the workbook by its header row, with :class:`lib.xlsx_fill.Book` and no other library, and says each bad row in
words (an unknown kind, a limit that is not a number, a tag given twice) while keeping the good ones. :func:`of_package` is the
definitions a document package reads: those of the template **at the revision the package was made from**, never a later one,
read once for each file (the cache is the file's hash). :func:`value_problems` says in words why an answer does not fit its
definition. Standard library only.

:func:`refresh` keeps the workbook in step with the template's documents (the action ``dms.template-definitions``, Refresh the field
list, on a draft template), and :func:`report` and :func:`warning` say what is wrong with it (the provider
``dms-template-undefined``, which Send for review shows as a warning and never refuses on)."""

import copy
import datetime
import re
import zipfile
from html import unescape

from nova import schema
from nova.store import DESC

KINDS = {"short text": "text", "text": "text", "narrative": "narrative", "number": "number", "date": "date", "choice": "choice"}
KIND_WORDS = "short text, narrative, number, date or choice"
WHO = ("agent", "person")
HEADERS = {"tag": "tag", "title": "title", "what goes in it": "what", "example": "example", "kind": "kind", "limit": "limit",
           "choices": "choices", "required": "required", "answered by": "by", "source": "source", "used in": "used_in",
           "remark": "remark"}
MAX_ROWS = 20000     # rows of the sheet read
MAX_COLS = 30        # columns of the sheet read
HEADER_WITHIN = 30   # the header row is among the first rows
CACHE_SIZE = 32      # files whose definitions are kept
_NUMBER = r"[+-]?(?:\d+\.?\d*|\.\d+)"
_COUNT = re.compile(r"(\d+)\s*(characters?|chars?|words?)?", re.I)
_TABLE_ROWS = re.compile(r"(?:^|[,;])\s*(?:at\s+most\s+)?(\d+)\s*rows?\s*(?=$|[,;])", re.I)
_RANGE = re.compile(rf"({_NUMBER})\s*(?:to|\.\.|\u2013|\u2014|-)\s*({_NUMBER})", re.I)
_LEAST = re.compile(rf"(?:at\s+least|min(?:imum)?)\s*({_NUMBER})", re.I)
_MOST = re.compile(rf"(?:at\s+most|max(?:imum)?)\s*({_NUMBER})", re.I)
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")
_CACHE: dict[str, tuple[dict, list[str]]] = {}


def _folded(tag) -> str:
    """A tag as filling compares it (``package_fields.definition_of``): case ignored, a leading ``fill_`` left off."""
    return lib.package_fields._folded(tag)   # noqa: F821 - lib/package_fields.py


def _words(text) -> str:
    return " ".join(str(text or "").lower().replace("_", " ").replace("-", " ").split())


def _plain(v: float) -> str:
    """A number as a person writes it: ``5`` for 5.0."""
    return str(int(v)) if float(v).is_integer() else str(v)


# ------------------------------------------------------------------------------------------------ the workbook, read
def _cell(book, sheet, row: int, col: int) -> str:
    """The words of a cell: its text, or the number or yes/no it holds, written as a person would; blank when it is empty."""
    got = sheet.cells.get((row, col))
    if got is None or got[2] is None:
        return ""
    _, kind, value, _ = got
    if kind == "b":
        return "yes" if value == "1" else "no"
    if kind in ("", "n"):
        try:
            return _plain(float(value))
        except ValueError:
            return (value or "").strip()
    return book.cell_text(sheet, row, col)


def _header(book, sheet) -> tuple[int, dict[str, int]] | None:
    """``(row, {column key: column})`` of the first row of the sheet that has a Tag column, or None."""
    for r in sorted({r for r, _ in sheet.cells if r <= HEADER_WITHIN}):
        cols = {}
        for c in range(1, MAX_COLS + 1):
            key = HEADERS.get(_words(_cell(book, sheet, r, c)))
            if key and key not in cols:
                cols[key] = c
        if "tag" in cols:
            return r, cols
    return None


def _limit(kind: str, text: str) -> tuple[dict | None, str]:
    """``(limit, "")`` for a limit's words, or ``(None, why)``: for text ``{"characters": n}`` or ``{"words": n}``, for a number
    ``{"min": a, "max": b}`` (either may be None); of any kind, ``rows`` too when it says how many the field's table may have."""
    if (m := _TABLE_ROWS.search(text)):
        if int(m.group(1)) < 1:
            return None, f"its limit {text!r} leaves its table no row"
        rest = _TABLE_ROWS.sub("", text).strip(" ,;")
        limit, why = _limit(kind, rest) if rest else ({}, "")
        return (None, why) if why else ({**limit, "rows": int(m.group(1))}, "")
    if kind in ("date", "choice"):
        return None, f"a {kind} takes no limit"
    if kind == "number":
        if (m := _RANGE.fullmatch(text)):
            low, high = float(m.group(1)), float(m.group(2))
            if low > high:
                return None, f"its limit {text!r} starts above where it ends"
            return {"min": low, "max": high}, ""
        if (m := _LEAST.fullmatch(text)):
            return {"min": float(m.group(1)), "max": None}, ""
        if (m := _MOST.fullmatch(text)):
            return {"min": None, "max": float(m.group(1))}, ""
        return None, f"its limit {text!r} is not a range of numbers (write 0 to 100, at least 0 or at most 100)"
    m = _COUNT.fullmatch(text)
    if not m or int(m.group(1)) < 1:
        return None, f"its limit {text!r} is not a number of characters or words (write 500, 500 characters or 300 words)"
    return {("words" if (m.group(2) or "").lower().startswith("w") else "characters"): int(m.group(1))}, ""


def _list(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"[;|\n]", text) if s.strip()]


def _row(book, sheet, row: int, cols: dict[str, int]) -> tuple[dict, list[str]]:
    """One row's definition and what is wrong with it, in words."""
    got = {k: _cell(book, sheet, row, c) for k, c in cols.items()}
    tag, problems = got["tag"], []
    name = f"Row {row} ({tag})"
    d = {"tag": tag, "title": got.get("title", ""), "what": got.get("what", ""), "example": got.get("example", ""), "kind": "",
         "limit": None, "limit_text": got.get("limit", ""), "choices": _list(got.get("choices", "")), "required": True,
         "by": "agent", "source": got.get("source", ""), "used_in": _list(got.get("used_in", "")),
         "remark": got.get("remark", ""), "row": row}
    if (k := got.get("kind", "")):
        if _words(k) in KINDS:
            d["kind"] = KINDS[_words(k)]
        else:
            problems.append(f"{name}: the kind {k!r} is not one of {KIND_WORDS}.")
    if (text := got.get("limit", "")) and not problems:
        d["limit"], why = _limit(d["kind"], text)
        if why:
            problems.append(f"{name}: {why}.")
    if d["kind"] == "choice" and not d["choices"]:
        problems.append(f"{name}: a choice lists its choices, and this lists none.")
    elif d["choices"] and d["kind"] != "choice":
        problems.append(f"{name}: it lists choices but its kind is not choice.")
    if (r := _words(got.get("required", ""))):
        if r in ("yes", "y", "true", "1", "required"):
            d["required"] = True
        elif r in ("no", "n", "false", "0", "optional"):
            d["required"] = False
        else:
            problems.append(f"{name}: Required is {got['required']!r}, which is not yes or no.")
    if (w := _words(got.get("by", ""))):
        if w in WHO:
            d["by"] = w
        else:
            problems.append(f"{name}: Answered by is {got['by']!r}, which is not agent or person.")
    return d, problems


def read(data: bytes) -> tuple[dict[str, dict], list[str]]:
    """The definitions in a workbook: ``({tag: definition}, problems)``. A definition is ``{tag, title, what, example, kind
    ("" when the sheet gives none), limit (None, ``{"characters": n}``, ``{"words": n}`` or ``{"min": a, "max": b}``, with ``rows`` when
    it says how many rows the field's table may have),
    limit_text, choices, required, by ("agent" or "person"), source, used_in, remark, row}``. Each problem is a sentence naming
    the row and its tag; a row with a problem is left out, and a tag given twice (``rate`` and ``Fill_Rate`` are one) keeps its
    first row. Nothing is raised for a file that is no workbook or has no Tag column: that is a problem too."""
    flat = lib.office_flip   # noqa: F821 - lib/office_flip.py
    try:
        book = lib.xlsx_fill.Book(data)   # noqa: F821 - lib/xlsx_fill.py
        found = None
        for _, part in book.sheets:
            sheet = book.sheet(part, (MAX_ROWS, MAX_COLS))
            if (found := _header(book, sheet)):
                break
        if not found:
            return {}, ["The definitions workbook has no header row with a Tag column: a row names the columns "
                        "(Tag, Title, What goes in it, Example, Kind, Limit, Choices, Required, Answered by, Source)."]
        header, cols = found
        out, problems, seen = {}, [], {}
        for r in sorted({r for r, _ in sheet.cells if r > header}):
            tag = _cell(book, sheet, r, cols["tag"])
            if not tag:
                if any(_cell(book, sheet, r, c) for c in cols.values()):
                    problems.append(f"Row {r}: it has no tag, so it defines no field.")
                continue
            if (first := seen.setdefault(_folded(tag), r)) != r:
                problems.append(f"Row {r} ({tag}): the tag is defined again, as it is in row {first}: each tag is "
                                f"defined once, so this row is left out.")
                continue
            definition, bad = _row(book, sheet, r, cols)
            problems += bad
            if not bad:
                out[tag] = definition
        return out, problems
    except (flat.OfficeError, zipfile.BadZipFile, OSError, ValueError, KeyError) as e:
        return {}, [f"The definitions file could not be read as a workbook: {str(e)[:200]}"]


# ------------------------------------------------------------------------------------------------ a package's definitions
def _released(hub, template: str, revision) -> dict | None:
    """The template as it was released at ``revision``: the data of the last of its versions that was in use and numbered so."""
    rtype, rid = template.split("/", 1)
    rt = hub.record_type(rtype)
    if rt is None or not rt.package or not rt.lifecycle:
        return None
    live = rt.lifecycle.get("in_use")
    for v in hub.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", DESC)]):
        if schema.first(v["data"], rt.lifecycle["path"]) == live and v["data"].get("revision") == revision:
            return v["data"]
    return None


def of_package(hub, pkg) -> tuple[dict[str, dict], list[str]]:
    """The definitions a document package reads, ``({tag: definition}, problems)`` as :func:`read` gives them: those of the
    template it was made from (``made_from``) as that template was at the revision it was made from (``made_from_revision``),
    then the workbook it held, whatever the template says now. ``pkg`` is the package's reference or its record. A package with
    no template, no revision, or a template that held no workbook has none (``({}, [])``). A workbook is read once: what it
    says is kept by the file's hash, so a package's definitions are not read again for each field."""
    rec = pkg if isinstance(pkg, dict) else hub.records.read(*str(pkg).split("/", 1))
    made = (rec or {}).get("made_from")
    template = str(made.get("reference") or "") if isinstance(made, dict) else str(made or "")
    revision = (rec or {}).get("made_from_revision")
    if "/" not in template or revision is None:
        return {}, []
    att = (_released(hub, template, revision) or {}).get("field_definitions")
    blob = att.get("blob") if isinstance(att, dict) else None
    if not blob:
        return {}, []
    got = _CACHE.get(blob)
    if got is None:
        file = hub.db.get_file(blob)
        if file is None:
            return {}, ["The template's definitions file is not there."]
        got = read(file[0])
        while len(_CACHE) >= CACHE_SIZE:
            _CACHE.pop(next(iter(_CACHE), None), None)   # another thread may have taken it out already
        _CACHE[blob] = got
    return copy.deepcopy(got)


# ------------------------------------------------------------------------------------------------ an answer, against it
def value_problems(definition: dict, words) -> list[str]:
    """Why ``words`` (the answer given for a field) does not fit its ``definition``, each in words naming the tag; none when it
    fits. An empty answer fits: it leaves the field to fill, and whether that may be is the definition's ``required``. A
    short text is one line and a narrative is any text, both within the limit in characters or words; a number is a number
    within its range, a date is written 2026-12-31, and a choice is one of its choices. A line end counts as one
    character, though a browser sends a box's as two."""
    text = "" if words is None else lib.word_controls.plain_words(words).replace("\r\n", "\n").strip()   # noqa: F821 - no marks
    if not text:
        return []
    tag, kind = definition.get("tag") or "This field", definition.get("kind") or ""
    limit = definition.get("limit") or {}
    if kind == "number":
        cleaned = _THOUSANDS.sub("", text)
        if not re.fullmatch(_NUMBER, cleaned):
            return [f"{tag} takes a number, not {text[:60]!r}."]
        value, low, high = float(cleaned), limit.get("min"), limit.get("max")
        if low is not None and value < low:
            return [f"{tag} takes a number of at least {_plain(low)}, not {text[:60]}."]
        if high is not None and value > high:
            return [f"{tag} takes a number of at most {_plain(high)}, not {text[:60]}."]
        return []
    if kind == "date":
        try:
            if len(text) == 10:
                datetime.date.fromisoformat(text)
            else:
                datetime.datetime.fromisoformat(text)
        except ValueError:
            return [f"{tag} takes a date written like 2026-12-31, not {text[:60]!r}."]
        return []
    if kind == "choice":
        choices = definition.get("choices") or []
        if text.lower() not in [c.lower() for c in choices]:
            return [f"{tag} takes one of {'; '.join(choices)}, not {text[:60]!r}."]
        return []
    if kind == "text" and ("\n" in text or "\r" in text):
        return [f"{tag} is short text, which is one line, and this runs over several."]
    if "characters" in limit and len(text) > limit["characters"]:
        return [f"{tag} takes at most {limit['characters']} characters, and this is {len(text)}."]
    if "words" in limit and len(text.split()) > limit["words"]:
        return [f"{tag} takes at most {limit['words']} words, and this is {len(text.split())}."]
    return []


# ------------------------------------------------------------------------------------------------ the template's own fields
# what a control is, in words, the kind its tag is guessed to be, and the kinds it can take (what is written into it is text).
# ``cell`` and ``shape`` in a name say it is a workbook's or a presentation's: the others are Word's
CONTROLS = {
    "plain-text": ("a plain text field", "text", {"text", "narrative", "number", "date"}),
    "rich-text": ("a rich text field", "narrative", {"text", "narrative", "number", "date"}),
    "date": ("a date field", "date", {"date"}),
    "drop-down-list": ("a drop-down list", "choice", {"choice"}),
    "combo-box": ("a combo box", "choice", {"choice", "text"}),
    "text cell": ("a text cell", "text", {"text", "narrative", "number", "date", "choice"}),
    "number cell": ("a number cell", "number", {"number"}),
    "date cell": ("a date cell", "date", {"date"}),
    "cell range": ("a table of cells", "narrative", {"text", "narrative"}),
    "text shape": ("a text shape", "narrative", {"text", "narrative", "number", "date", "choice"}),   # each line a paragraph
}
SHOWN_KINDS = {"text": "short text", "narrative": "narrative", "number": "number", "date": "date", "choice": "choice"}
UNUSED = "Unused: no document of the template holds this field."
FILE_NAME = "Field definitions.xlsx"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
LISTED = 30   # problems a warning lists before it says how many more there are
# what Word itself shows in a new control: nobody wrote it, so it says nothing of what goes in the field
_STOCK = re.compile(r"(?:click(?: or tap)?(?: here)? to enter (?:text|a date)|choose an item)\.?", re.I)
_ITEM = re.compile(r'<w:listItem\b[^>]*?w:(?:displayText|value)="([^"]*)"')
_COLUMNS = [("tag", "Tag", 22), ("title", "Title", 26), ("what", "What goes in it", 50), ("example", "Example", 30),
            ("kind", "Kind", 14), ("limit", "Limit", 14), ("choices", "Choices", 24), ("required", "Required", 11),
            ("by", "Answered by", 14), ("source", "Source", 24), ("used_in", "Used in", 30), ("remark", "Remark", 34)]


def _scan(data: bytes, ext: str) -> list[dict]:
    """The fill-in fields of one file, in order: ``{tag, title, kind (a key of CONTROLS), guidance, choices}``."""
    flat, wc = lib.office_flip, lib.word_controls   # noqa: F821
    out = []
    if ext in ("docx", "dotx"):
        zf = flat.open_zip(data)
        for part in lib.package_fields._word_parts(zf):   # noqa: F821
            xml = flat.xml_text(zf, part) or ""
            for c in wc.scan(xml):
                if wc.is_field(c):
                    shown = lib.package_fields.trimmed(unescape(c.shown)) if wc.state(c) == "guidance" else ""   # noqa: F821
                    out.append({"tag": c.tag, "title": (c.alias or c.tag).strip(), "kind": c.kind,
                                "guidance": "" if _STOCK.fullmatch(shown) else shown,
                                "choices": [unescape(i).strip() for i in _ITEM.findall(c.props)
                                            if i.strip() and i != "Choose an item."]})
    elif ext in ("pptx", "potx"):
        for fd, _ in lib.pptx_fill.field_states(data):   # noqa: F821
            out.append({"tag": fd["key"], "title": lib.templates.field_title(fd["key"]), "kind": "text shape",   # noqa: F821
                        "guidance": lib.package_fields.trimmed(fd["guidance"]), "choices": []})   # noqa: F821
    else:
        for fd, _ in lib.xlsx_fill.field_states(data):   # noqa: F821
            out.append({"tag": fd.alias, "title": fd.title, "kind": "cell range" if fd.is_range else f"{fd.kind} cell",
                        "guidance": lib.package_fields.trimmed(fd.guidance), "choices": []})   # noqa: F821
    return out


def template_fields(hub, tpl: str) -> tuple[dict[str, dict], list[str]]:
    """The fill-in fields of every document of the template ``tpl`` as it stands now, by tag, in the order the documents hold them:
    ``{tag: {title, guidance, choices, docs: [name], keys: [key], seen: [(control, name)]}}``, and the notes for a file that
    could not be read. A Word field is a content control with a tag, a workbook's a ``fill_`` name, a presentation's a text shape
    with such a name; a tag that is in several documents is one field."""
    out, notes, spelled = {}, [], {}
    for ref, doc in lib.package_fields.shared_documents(hub, tpl):   # noqa: F821 - what is found is written on the template
        att = doc.get("file") if isinstance(doc.get("file"), dict) else None
        ext = lib.templates._ext(att) if att else ""   # noqa: F821
        if ext not in ("docx", "dotx", "xlsx", "xltx", "pptx", "potx") or not att.get("blob"):
            continue
        name, key = lib.package_fields._named(hub, ref, doc), hub.key_of(ref) or ref   # noqa: F821
        got = hub.db.get_file(att["blob"])
        try:
            found = _scan(got[0], ext) if got else None
        except (lib.office_flip.OfficeError, zipfile.BadZipFile, OSError, ValueError, KeyError):   # noqa: F821
            found = None
        if found is None:
            notes.append(f"{name} could not be read, so its fields are not listed.")
            continue
        for f in found:
            tag = spelled.setdefault(_folded(f["tag"]), f["tag"])   # as the first document spells it
            one = out.setdefault(tag, {"title": f["title"], "guidance": "", "choices": [], "docs": [], "keys": [], "seen": []})
            one["guidance"] = one["guidance"] or f["guidance"]
            one["choices"] = one["choices"] or f["choices"]
            if name not in one["docs"]:
                one["docs"].append(name)
                one["keys"].append(key)
            if (f["kind"], name) not in one["seen"]:
                one["seen"].append((f["kind"], name))
    return out, notes


def _kinds(f: dict) -> list[str]:
    """The kinds of control a field is, once each, in the order its documents hold them (keys of :data:`CONTROLS`)."""
    return list(dict.fromkeys(k for k, _ in f["seen"]))


def _fits_all(kinds: list[str]) -> set[str]:
    """The kinds of answer that every one of these controls can take."""
    return set.intersection(*(CONTROLS[k][2] for k in kinds))


def _disagree(kinds: list[str]) -> bool:
    """Whether these controls of one tag are no one field: two kinds of them in files of one sort (a plain text field and a date
    field in two Word documents), or no kind of answer that all of them take. A field shared by a Word document, a workbook and a
    presentation is a control, a cell and a shape, so between files of different sorts only what they take is compared."""
    sorts = {"workbook" if "cell" in k else "presentation" if "shape" in k else "Word" for k in kinds}
    return len(kinds) > len(sorts) or not _fits_all(kinds)


def _where(f: dict, kinds: list[str]) -> str:
    """Which documents hold a field as each of these controls, in words: ``a date field in DOC-6 Plan and a date cell in DOC-8 Costs``."""
    return " and ".join(f"{CONTROLS[k][0]} in {', '.join(n for kk, n in f['seen'] if kk == k)}" for k in kinds)


def _raw(data: bytes | None) -> tuple[dict[str, str], dict[str, tuple[int, dict]], int]:
    """The workbook's headers (``{column key: header as written}``), its rows by tag as written (the first of a tag): ``{tag:
    (row, {column key: text})}``, bad rows too, and the number of its last row that holds anything (one with no tag or a tag given
    again too). Nothing for a file with no Tag in its first row."""
    if not data:
        return {}, {}, 1
    try:
        headers, rows = lib.xlsx_write.read_rows(data)   # noqa: F821
    except (lib.office_flip.OfficeError, zipfile.BadZipFile, OSError, ValueError, KeyError):   # noqa: F821
        return {}, {}, 1
    keys = {h: HEADERS[_words(h)] for h in headers if _words(h) in HEADERS}
    if "tag" not in keys.values():
        return {}, {}, 1
    out, seen = {}, set()
    for n, cells in rows:
        row = {keys[h]: v for h, v in cells.items() if h in keys}
        if row.get("tag") and _folded(row["tag"]) not in seen:
            seen.add(_folded(row["tag"]))
            out[row["tag"]] = (n, row)
    return {k: h for h, k in keys.items()}, out, max([n for n, _ in rows] + [1])


def _definitions_file(hub, rec: dict) -> bytes | None:
    att = rec.get("field_definitions") if isinstance(rec.get("field_definitions"), dict) else None
    got = hub.db.get_file(att["blob"]) if att and att.get("blob") else None
    return got[0] if got else None


def report(hub, tpl: str, data: bytes | None = None) -> dict:
    """What is wrong with a template's field list now. ``data``: the workbook to read (the template's own as it stands when none).
    ``{fields, notes, undefined, unused, conflicts, bad, rows}``: ``fields`` the template's fields (:func:`template_fields`),
    ``undefined`` the tags with no row or a row that says nothing of what goes in it, ``unused`` the rows no document holds,
    ``conflicts`` each in words (a tag that is no one field in its documents, :func:`_disagree`, or defined as a kind a field
    of it cannot take), ``bad`` the rows :func:`read` refused, in words."""
    fields, notes = template_fields(hub, tpl)
    if data is None:
        data = _definitions_file(hub, hub.records.read(*tpl.split("/", 1)) or {})
    defined, bad = read(data) if data else ({}, [])
    _, rows, _ = _raw(data)
    says_what = {_folded(t) for t, (_, row) in rows.items() if row.get("what")}
    undefined = [t for t in fields if _folded(t) not in says_what]
    held = {_folded(t) for t in fields}
    unused = [t for t in rows if _folded(t) not in held]
    kind_of = {_folded(t): d["kind"] for t, d in defined.items()}
    conflicts = []
    for tag, f in fields.items():
        kinds = _kinds(f)
        want = kind_of.get(_folded(tag))
        if _disagree(kinds):   # said once: a tag that is no one field is that conflict, whatever its row says
            conflicts.append(f"{tag} is {_where(f, kinds)}: one tag is one kind of field, so give each its own tag.")
        elif want and (cannot := [k for k in kinds if want not in CONTROLS[k][2]]):
            conflicts.append(f"{tag} is defined as {SHOWN_KINDS[want]}, which {_where(f, cannot)} cannot take.")
    return {"fields": fields, "notes": notes, "undefined": undefined, "unused": unused, "conflicts": conflicts, "bad": bad,
            "rows": rows, "has_file": data is not None}


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def counts(rep: dict) -> str:
    """A report as one sentence: how many fields, and how many of them lack a definition, are unused or conflict."""
    return (f"{_plural(len(rep['fields']), 'field')}; {len(rep['undefined'])} without a definition, "
            f"{len(rep['unused'])} unused, {_plural(len(rep['conflicts']), 'conflict')}"
            + (f", {_plural(len(rep['bad']), 'row')} that could not be read" if rep["bad"] else ""))


def warning(hub, tpl: str) -> list[str]:
    """The lines the work of sending a template for review warns with (the provider ``dms-template-undefined``): a first line
    saying what is wrong, then each problem, at most :data:`LISTED` (then how many more). It refuses nothing: a template is
    reviewed while its definitions are still being written. Nothing when every field is defined, used and agrees."""
    rep = report(hub, tpl)
    if not (rep["undefined"] or rep["unused"] or rep["conflicts"] or rep["bad"] or rep["notes"]):
        return []
    lines = [f"The template's field list: {counts(rep)}. Refresh the field list (on the template's page) adds a row for each "
             f"new field and marks the unused ones; sending it for review goes on either way."]
    lines += [f"{t} has no definition (in {', '.join(rep['fields'][t]['docs'])})." for t in rep["undefined"]]
    lines += [f"{t} is in the field list, but no document holds it." for t in rep["unused"]]
    lines += rep["conflicts"] + rep["bad"] + rep["notes"]
    return lines[:LISTED + 1] + ([f"and {len(lines) - LISTED - 1} more."] if len(lines) > LISTED + 1 else [])


def _row_for(tag: str, f: dict) -> dict:
    kinds = _kinds(f)
    fits = _fits_all(kinds)   # a field shared with a workbook's number cell is a number, though a Word field takes any text
    kind = next((k for k in (CONTROLS[c][1] for c in kinds) if k in fits), CONTROLS[kinds[0]][1])
    return {"tag": tag, "title": f["title"], "what": f["guidance"], "kind": SHOWN_KINDS[kind],
            "choices": "; ".join(f["choices"]) if kind == "choice" else "", "required": "yes", "by": "agent",
            "used_in": "; ".join(f["keys"])}


def refresh(hub, tpl: str) -> tuple[bytes | None, dict, int]:
    """The template's field list brought in step with its documents: ``(workbook, report, rows added)``; the workbook is None when
    it needs no change. A row that is there is kept as it is, every cell a person wrote, except Used in (written from the documents) and
    the mark in Remark that says a row is unused; a tag no row has gets one, with its title, a kind guessed from its control, the
    guidance it shows as what goes in it, and it required and answered by the agent. A template with no list gets a new
    workbook of these rows (Kind, Required and Answered by are drop-downs). A ValueError in words for a list whose first row
    does not name its columns."""
    rec = hub.records.read(*tpl.split("/", 1)) or {}
    data = _definitions_file(hub, rec)
    fields, _ = template_fields(hub, tpl)
    if data is None:
        rows = [_row_for(t, f) for t, f in fields.items()]
        made = lib.xlsx_write.workbook(   # noqa: F821
            [{"header": h, "width": w, "wrap": k in ("what", "example", "remark", "source", "used_in"),
              **({"choices": {"kind": list(SHOWN_KINDS.values()), "required": ["yes", "no"], "by": ["agent", "person"]}[k]}
                 if k in ("kind", "required", "by") else {})} for k, h, w in _COLUMNS],
            [[r.get(k, "") for k, _, _ in _COLUMNS] for r in rows])
        return made, report(hub, tpl, made), len(rows)
    headers, rows, last = _raw(data)
    if "tag" not in headers:
        raise ValueError("The field list's first row does not name its columns (Tag, Title, What goes in it, ...): put them back "
                         "there, then refresh it.")
    mine, have = {_folded(t): f for t, f in fields.items()}, {_folded(t) for t in rows}
    edits, nxt = {}, last + 1

    def put(row: int, key: str, value: str) -> None:
        if key in headers:
            edits[(row, headers[key])] = value
    for tag, (n, cells) in rows.items():
        if (f := mine.get(_folded(tag))):
            if "used_in" in headers and cells.get("used_in", "") != "; ".join(f["keys"]):
                put(n, "used_in", "; ".join(f["keys"]))
            if cells.get("remark", "").startswith(UNUSED):
                put(n, "remark", cells["remark"][len(UNUSED):].strip())
        else:
            if cells.get("used_in"):
                put(n, "used_in", "")
            if "remark" in headers and not cells.get("remark", "").startswith(UNUSED):
                put(n, "remark", f"{UNUSED} {cells.get('remark', '')}".strip())
    for tag, f in fields.items():
        if _folded(tag) not in have:
            for key, value in _row_for(tag, f).items():
                put(nxt, key, value)
            nxt += 1
    made = lib.xlsx_write.set_cells(data, edits) if edits else None   # noqa: F821
    return made, report(hub, tpl, made or data), nxt - last - 1


def act_refresh(engine, run, step, params, actor):
    """``dms.template-definitions``: bring the field list of a draft template (the run's record, or ``template``) in step with its
    documents (:func:`refresh`), keeping it as a new version of its Field definitions file, and leave a comment that says how many
    fields there are, how many lack a definition, are unused or conflict. A template that is not a draft is refused in words."""
    hub = engine.hub
    ref = lib.folders._ref(params.get("template") or run.get("record"))   # noqa: F821
    rec = hub.records.read(*ref.split("/", 1)) if "/" in ref else None
    if rec is None or not hub.is_a(ref.split("/", 1)[0], "Template"):
        raise ValueError("Only a template has a field list.")
    name = hub.short_title(rec)
    if not hub.at_start(rec):
        raise ValueError(f"{name} is not a draft, so its field list is not changed: revise it first.")
    made, rep, added = refresh(hub, ref)
    if made is not None:
        att = (rec.get("field_definitions") or {}).get("name") or FILE_NAME
        new = hub.add_file(actor, rec["resourceType"], made, att, XLSX)
        hub.update_record(actor, ref, {"field_definitions": new}, run_id=run.get("id"), comment="Refreshed the field list")
    said = (f"Refreshed the field list of {name}: {counts(rep)}" + (f"; {_plural(added, 'row')} added" if added else "") + "."
            if made is not None else f"The field list of {name} is up to date: {counts(rep)}.")
    for line in rep["conflicts"] + rep["bad"] + rep["notes"]:
        said += f" {line}"
    try:
        from nova.live import live_of
        live_of(hub).comment(actor, ref, said, run=run.get("id") or "")
    except Exception:   # noqa: BLE001 - a comment is a note, never what stops the refresh
        pass
    return {"reference": ref, "summary": said, "fields": len(rep["fields"]), "added": added, "undefined": len(rep["undefined"]),
            "unused": len(rep["unused"]), "conflicts": len(rep["conflicts"]), "changed": made is not None}


def provide_undefined(engine, run, step, member) -> list[str]:
    """``dms-template-undefined``: the warn of the work of sending a template for review, for whoever sends it (:func:`warning`).
    The template is the run's record. Nothing for a record that is no template."""
    ref = str(run.get("record") or "")
    if "/" not in ref or not engine.hub.is_a(ref.split("/", 1)[0], "Template") or engine.hub.records.read(*ref.split("/", 1)) is None:
        return []
    return warning(engine.hub, ref)


ACTIONS = {"dms.template-definitions": act_refresh}
PROVIDERS = {"dms-template-undefined": provide_undefined}
