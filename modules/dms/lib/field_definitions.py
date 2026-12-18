"""A template's field definitions (dms 64): what each fill-in field of a template is, kept with the template after it is filled.

A template (a folder of documents released as one) holds one **definitions workbook**, its ``field_definitions`` file, edited in
the office suite while the template is a draft and released with it under the same signature. It has one row per field **tag**,
so a field used in several of the template's documents is defined once. The header row names the columns, in any order (a
column the sheet has not is left blank; one it has that is not listed is ignored):

========================  =====================================================================================================
Tag                       the field's tag in the Word documents, or its ``fill_`` name in a workbook without ``fill_``
Title                     what the field is called to a person
What goes in it           what a good answer contains
Example                   an answer to learn from
Kind                      short text, narrative, number, date or choice (left blank: any text)
Limit                     text: ``500`` or ``500 characters`` or ``300 words``; a number: ``0 to 100``, ``at least 0``, ``at most 100``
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
definition. Standard library only."""

import copy
import datetime
import re
import zipfile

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
_RANGE = re.compile(rf"({_NUMBER})\s*(?:to|\.\.|\u2013|\u2014|-)\s*({_NUMBER})", re.I)
_LEAST = re.compile(rf"(?:at\s+least|min(?:imum)?)\s*({_NUMBER})", re.I)
_MOST = re.compile(rf"(?:at\s+most|max(?:imum)?)\s*({_NUMBER})", re.I)
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")
_CACHE: dict[str, tuple[dict, list[str]]] = {}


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
    ``{"min": a, "max": b}`` (either may be None)."""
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
    ("" when the sheet gives none), limit (None, ``{"characters": n}``, ``{"words": n}`` or ``{"min": a, "max": b}``),
    limit_text, choices, required, by ("agent" or "person"), source, used_in, remark, row}``. Each problem is a sentence naming
    the row and its tag; a row with a problem is left out, and a tag given twice keeps its first row. Nothing is raised for a
    file that is no workbook or has no Tag column: that is a problem too."""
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
            if tag in seen:
                problems.append(f"Row {r} ({tag}): the tag is defined again, as it is in row {seen[tag]}: each tag is "
                                f"defined once, so this row is left out.")
                continue
            seen[tag] = r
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
    if blob not in _CACHE:
        got = hub.db.get_file(blob)
        if got is None:
            return {}, ["The template's definitions file is not there."]
        while len(_CACHE) >= CACHE_SIZE:
            del _CACHE[next(iter(_CACHE))]
        _CACHE[blob] = read(got[0])
    return copy.deepcopy(_CACHE[blob])


# ------------------------------------------------------------------------------------------------ an answer, against it
def value_problems(definition: dict, words) -> list[str]:
    """Why ``words`` (the answer given for a field) does not fit its ``definition``, each in words naming the tag; none when it
    fits. An empty answer fits: it leaves the field to fill, and whether that may be is the definition's ``required``. A
    short text is one line and a narrative is any text, both within the limit in characters or words; a number is a number
    within its range, a date is written 2026-12-31, and a choice is one of its choices."""
    text = "" if words is None else str(words).strip()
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
