"""Records brought in from a file (CSV or NDJSON), as a mapping says: which record type, which column fills which
field, and how a row finds a record already there.

A mapping is TOML or JSON (or the same as a dict)::

    type = "Contact"
    format = "csv"            # or "ndjson": a JSON object a line, whose keys are its columns
    match = "email"           # a unique key of the type (a field, or a list of them), or "id" (the record's own):
                              # a row whose values it already has is for that record
    on_match = "update"       # skip | update | refuse (the default): what a row for a record already there does
    group = "Entry"           # rows with the same value in this column are one record; the columns of a table
                              # (lines.*.amount) give one row of it from each of them
    [set]                     # the same value in every record (a reference as Type/id, or a record's key)
    source = "imported"
    [columns]                 # field = the column it comes from
    name = "Name"
    email = "E-mail"
    "lines.*.amount" = "Amount"
    "lines.*.item" = { column = "Item", by = "code", scope = "owner" }
                              # a reference found by a field of the records it may name (their code is the cell),
                              # among those whose owner is this record's owner
    status = { column = "Stage", words = { "Closed won" = "Won" } }
                              # what a cell says, for a choice, a member or the state: the word in the file = what it means

The state (the lifecycle's field; ``status`` where the states are a workflow's) is said by its label or id, upper and lower case
alike, in the workflow the record will follow where it is kept; a blank cell is the first. A record brought in further on is asked all
the way there asks (``brought_in``), and is taken up in that state with its work; nothing on the way runs.

A reference cell without ``by`` names its record as ``Type/id``, as an export words it (``Title (Type/id)``), or by
the record's key (ENG-12). A member cell is a member's id or their name; a list field's cell is its values with
``;`` between them; a yes/no cell is yes, no, true, false, 1 or 0; a decimal's unit after it is dropped. A blank
cell leaves its field as it is: an import fills fields and changes them, and clears none.

What holds:

* Every write is the hub's own ``create_record`` or ``update_record``, made as the person or service importing: the
  type's checks, its unique keys, its lifecycle's starting states and its numbers all hold, and
  the workflow a new record starts is started. A row that makes a record asks the type's Create list, and one that changes a
  record its Edit list: whoever is on one of the two imports what that one allows, and is told of every other row. An agent
  does not import.
* What the hub sets is never mapped: a type's own number, a field a move stamps, a field the workflow sets, a file,
  a table as a whole (its columns are). The mapping is refused for that before the file is read.
* The whole file is one transaction and each record is written in a block of its own inside it, so every row's
  problem is found and reported. If any row has one, nothing is written; a dry run is the same run, undone. A file
  has at most ``MAX_ROWS`` rows, so the transaction stays within the database's limits.
* A row for a record already there (``match``) updates it as it was when the import read it (``expected_version``);
  a row that would change nothing writes nothing.
* The file is kept (``Hub.add_file``) and one ``records.imported`` event names it, with the counts; the event of
  each record it made or changed names the import and the row (``{"import": n, "row": "2"}``).
* An exported list imports back as it was: a cell that starts with ``'`` and then ``=``, ``+``, ``-``, ``@``, a tab
  or a return (which ``export.csv_cell`` adds so a spreadsheet does not read the cell as a formula) loses the ``'``, and
  the row that says whether limited records may be missing (``export.limits_line``) is no record.
* An NDJSON row's ``meta.unread`` and ``meta.kept`` (an export's) are put on the record the row writes: a mark is added, never
  taken off, and a record nobody has read is not brought in as one in force (``agent_writes.restore_marks``). CSV carries none.
"""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import re

from . import agent_writes, decimals, gates, remarks, schema
from .export import LIMITS_LINES
from .hub import Conflict, Denied, HubError, Invalid, MoveAsks, NotFound, _unique_value
from .records import fold
from .view_records import is_view_type
from .views_access import NOT_SHOWN

MAX_ROWS = 2000
FORMATS = ("csv", "ndjson")
ON_MATCH = ("skip", "update", "refuse")
KEYS = {"type", "format", "match", "on_match", "group", "set", "columns"}
COLUMN_KEYS = {"column", "by", "scope", "words"}
_FORMULA = ("=", "+", "-", "@", "\t", "\r")
_IN_WORDS = re.compile(r"\(([A-Za-z][A-Za-z0-9_]*/[A-Za-z0-9_.-]+)\)\s*$")  # "Title (Type/id)", as an export has it
_YES = {"yes": True, "y": True, "true": True, "1": True, "no": False, "n": False, "false": False, "0": False}
MAX_PROBLEMS = 200


class Mapping:
    """A mapping, checked: the type, the fields each column fills and how a row finds its record."""

    def __init__(self, rt, fmt: str, match: list[str] | None, on_match: str, group: str | None, fixed: dict,
                 columns: list[dict]):
        self.rt, self.format, self.match, self.on_match, self.group = rt, fmt, match, on_match, group
        self.fixed = fixed        # {path: (field, value)}: [set]
        self.columns = columns    # [{path, field, column, by, scope, cell, words, state}]
        self.state: str | None = None   # where the record's state is kept, when the mapping says it (by a column, or set)

    @property
    def header(self) -> list[str]:
        """The columns the file must have."""
        return sorted({c["column"] for c in self.columns} | ({self.group} if self.group else set()))


def _field(rt, key: str) -> dict | None:
    """The field a mapping names: a field by its name or its path, a table's column at its path (lines.*.amount),
    or ``id``, the record's own."""
    if key == "id":
        return {"name": "id", "path": "id", "type": "string", "label": "id"}
    return next((f for f in rt.fields if key in (f["name"], f["path"])), None) or \
        next((c for c in rt.cells() if c["path"] == key), None)


def _unmappable(rt, f: dict) -> str | None:
    """Why the hub, not an import, writes this field; None when an import may."""
    n = rt.number
    if n and f["name"] == n["field"] and not f.get("table"):
        return f"{f['label']} is the {schema.mid_sentence(rt.label)}'s own number, which Nova gives"
    if not f.get("table") and f["name"] in schema.stamped(rt):
        return f"{f['label']} is set by the move that stamps it"
    if f.get("by") == "workflow":
        return f"{f['label']} is set by the workflow"
    if f["type"] == "table":
        return f"{f['label']} is a table: map its columns ({f['path']}.*.<column>)"
    if f["type"] == "attachment":
        return f"{f['label']} holds a file, which does not come in a cell"
    if "*" in f["path"] and not f.get("table"):
        return f"{f['label']} is one of a list's values; map a field of its own"
    return None


def state_path(hub, rt) -> str | None:
    """Where a record of ``rt`` keeps the state an import may say: its lifecycle's field, else the one a workflow written as
    states gives its records in some space; None for a type whose records have no states."""
    if rt.lifecycle:
        return rt.lifecycle["path"]
    if any(f["path"].split(".")[0] == schema.STATE_KEY for f in rt.fields):
        return None
    given = any(w["workflow"].record and rt.is_a(w["workflow"].record) and (w["workflow"].shape or {}).get("states")
                for w in hub.workflows())
    return schema.STATE_KEY if given else None


def _state_field(rt, path: str) -> dict:
    return _field(rt, path) or {"name": path, "path": path, "type": "choice", "label": "Status", "choices": []}


def parse_mapping(hub, spec, of: str | None = None) -> Mapping:
    """``spec`` (TOML text, or the same as a dict) checked against this hub's types: every problem, or the mapping.
    ``of``: the type the import is for where it says (a page's, a route's): the mapping's, when it names none."""
    if isinstance(spec, (bytes, str)):
        try:
            spec = remarks.raw(spec.decode() if isinstance(spec, bytes) else spec)
        except (remarks.TextError, UnicodeDecodeError) as exc:
            raise Invalid(f"the mapping is not TOML or JSON: {exc}")
    if not isinstance(spec, dict):
        raise Invalid("the mapping is a table of type, format, match, on_match, group, [set] and [columns]")
    if of is not None and spec.get("type") in (None, ""):
        spec = {**spec, "type": of}
    elif of is not None and spec.get("type") != of:
        raise Invalid(f"the mapping is for {spec.get('type')} records, and this import is of {of} records")
    problems = [f"{k}: not a key of a mapping (it has {', '.join(sorted(KEYS))})" for k in sorted(set(spec) - KEYS)]
    tid = spec.get("type")
    rt = hub.record_type(tid) if isinstance(tid, str) and tid not in hub.member_types() else None
    if rt is None:
        raise Invalid("the mapping is not sound",
                      problems + [f"type: {tid!r} is not a record type of this organization" if tid else
                                  "type: the record type the rows are (\"type\": \"Contact\")"])
    if rt.abstract:
        problems.append(f"type: {rt.label} is abstract; its records are of the types under it")
    if why := hub.kept_record_refusal(rt):
        problems.append(f"type: {why}")
    fmt = spec.get("format", "csv")
    if fmt not in FORMATS:
        problems.append(f"format: {fmt!r} is not csv or ndjson")
    on_match = spec.get("on_match", "refuse")
    if on_match not in ON_MATCH:
        problems.append(f"on_match: {on_match!r} is not skip, update or refuse")
    group = spec.get("group")
    if group is not None and (not isinstance(group, str) or not group.strip()):
        problems.append("group: the column whose value rows of one record share")
        group = None

    columns: list[dict] = []
    raw = spec.get("columns")
    if not isinstance(raw, dict) or not raw:
        problems.append("columns: each field and the column it comes from ([columns] name = \"Name\")")
        raw = {}
    spath = state_path(hub, rt)
    for key, v in raw.items():
        f = _state_field(rt, spath) if spath and key == spath else _field(rt, key)
        if f is None:
            problems.append(f"columns: {key!r} is not a field of {rt.label}")
            continue
        why = _unmappable(rt, f) if key != "id" else None
        if why:
            problems.append(f"columns: {why}")
            continue
        if isinstance(v, str):
            v = {"column": v}
        if not isinstance(v, dict) or not isinstance(v.get("column"), str) or not v["column"].strip():
            problems.append(f"columns: {key} = the column it comes from, or {{ column, by, scope }}")
            continue
        extra = sorted(set(v) - COLUMN_KEYS)
        if extra:
            problems.append(f"columns: {key}: {', '.join(extra)} is not column, by, scope or words")
        col = {"path": f["path"], "field": f, "column": v["column"].strip(), "by": None, "scope": None,
               "cell": bool(f.get("table")), "state": bool(spath) and f["path"] == spath, "words": {}}
        words = v.get("words")
        if words is not None:
            if not (col["state"] or f["type"] in ("choice", "member")) or not isinstance(words, dict) \
                    or not all(isinstance(x, str) for x in words.values()):
                problems.append(f"columns: {key}: words = what a word in the file means, for a choice, a member or the state")
            else:
                col["words"] = {fold(str(k)).strip(): x for k, x in words.items()}
        if v.get("by") is not None or v.get("scope") is not None:
            problems += _check_lookup(hub, rt, f, v, col)
        columns.append(col)

    fixed: dict = {}
    sets = spec.get("set") or {}
    if not isinstance(sets, dict):
        problems.append("set: a table of field = value")
        sets = {}
    for key, v in sets.items():
        f = _state_field(rt, spath) if spath and key == spath else _field(rt, key)
        if f is None or key == "id" or f.get("table"):
            problems.append(f"set: {key!r} is not a field of {rt.label} (a table's column comes from a column)")
            continue
        why = _unmappable(rt, f)
        if why:
            problems.append(f"set: {why}")
        elif any(c["path"] == f["path"] for c in columns):
            problems.append(f"set: {f['label']} comes from a column as well")
        else:
            fixed[f["path"]] = (f, v)

    match = spec.get("match")
    if match is not None:
        names = [match] if isinstance(match, str) else match
        if not isinstance(names, list) or not names or not all(isinstance(n, str) for n in names):
            problems.append("match: a unique key of the type (a field, or a list of them), or \"id\"")
            match = None
        elif names == ["id"]:
            match = names
            if not any(c["path"] == "id" for c in columns):
                problems.append("match: id needs a column for it ([columns] id = \"id\")")
        else:
            keys = [list(k) for k in rt.unique or ()]
            got = sorted(names)
            key = next((k for k in keys if sorted(k) == got), None)
            if key is None:
                said = "; ".join(" and ".join(k) for k in keys) or "none"
                problems.append(f"match: {' and '.join(names)} is not a unique key of {rt.label} (its keys: {said})")
                match = None
            else:
                match = key
                paths = {c["path"] for c in columns} | set(fixed)
                for n in key:
                    if rt.field(n)["path"] not in paths:
                        problems.append(f"match: {rt.field(n)['label']} comes from no column and is not set")
    elif spec.get("on_match") not in (None, "refuse"):
        problems.append("on_match: needs match, the key a row finds its record by")
    if group and not any(c["cell"] for c in columns):
        problems.append("group: rows are grouped into one record to fill a table: map a table's columns")
    if any(c["cell"] for c in columns) and len({c["field"]["table"] for c in columns if c["cell"]}) > 1:
        problems.append("columns: one table's columns come from the rows of a group; map the columns of one table")
    if problems:
        raise Invalid("the mapping is not sound", problems)
    m = Mapping(rt, fmt, match, on_match, group, fixed, columns)
    m.state = spath if spath in fixed or any(c["state"] for c in columns) else None
    return m


def template(rt, hub=None, own_states: bool = False) -> str:
    """A mapping to start from: each field a person fills, from a column named as a list's export names it (its
    label); its tables' columns, and how a row finds a record already there, as lines to keep or take out. ``own_states``: the column
    of the state for a type with states of its own too, as the page's table offers it (the text a person starts from leaves it out)."""
    def q(s):
        return json.dumps(s, ensure_ascii=False)
    out = [f"type = {q(rt.id)}", 'format = "csv"']
    keys = [list(k) for k in rt.unique or ()]
    if keys:
        k = keys[0]
        out.append(f"match = {q(k[0]) if len(k) == 1 else json.dumps(k)}  # a row with these values is for the "
                   "record that has them")
    else:
        out.append('# match = "id"  # a column of the records\' ids (an exported list has one) finds each')
    out.append(f'on_match = "{"skip" if keys else "refuse"}"  # skip, update or refuse')
    out.append("[columns]")
    for f in schema.form_fields(rt, moves=True):  # an import brings a record in as it was, decisions and all
        if _unmappable(rt, f) is None:
            out.append(f"{f['name'] if f['path'] == f['name'] else q(f['path'])} = {q(f['label'])}")
    if hub is not None and (own_states or not rt.lifecycle) and (path := state_path(hub, rt)) and _unmappable(rt, field := _state_field(rt, path)) is None:
        out.append(f'{q(path) if "." in path else path} = {q(field["label"])}  # the state, by its name; a blank cell is the first')
    cells = [c for c in rt.cells() if _unmappable(rt, c) is None]
    if cells:
        out.append("# a table's rows: one a row, the rows of one record sharing a column named by group")
        out.append('# group = "Ref"')
        out += [f"# {q(c['path'])} = {q(c['label'])}" for c in cells]
    return "\n".join(out) + "\n"


def _place_column(m: Mapping) -> str:
    """The column that says where a row's record is kept: the mapping's, else the one the place is called by."""
    op = m.rt.owner["path"]
    return next((c["column"] for c in m.columns if c["path"] == op), m.rt.field(m.rt.owner["field"])["label"])


def _place_takes(hub, rt) -> str:
    """What a place's cell holds: ``the key of a space or a task``."""
    return "the key of " + " or ".join(schema.a_an(schema.mid_sentence(hub.record_type(t).label)) for t in rt.owner["target"])


def _unread_note(hub, m: Mapping, rows: list[tuple[str, dict]]) -> tuple[list[str], str]:
    """The headings of a CSV nothing is read from, and the words that say so: which there are for the type, and what the one
    for the place takes."""
    if m.format != "csv":
        return [], ""
    heads = list(dict.fromkeys(h for _, row in rows for h in row))
    unread = [h for h in heads if h not in m.header]
    if not unread:
        return [], ""
    there = list(remarks.raw(template(m.rt, hub, own_states=True))["columns"].values())
    note = (f"Nothing is read from the heading{'' if len(unread) == 1 else 's'} {', '.join(map(repr, unread[:12]))}. The headings "
            f"{schema.a_an(schema.mid_sentence(m.rt.label))} takes are {', '.join(map(repr, there))}.")
    if m.rt.owner:
        note += f" The column {_place_column(m)!r} takes {_place_takes(hub, m.rt)}."
    return unread, note


def no_heading(hub, rt, text: str) -> str:
    """The words for a list given with no mapping whose headings are none of the type's."""
    header = [h.strip() for h in next(csv.reader(io.StringIO(text.lstrip("\ufeff"))), []) if h.strip()]
    if not header:
        return "the file is empty: a CSV starts with a row of its columns' names"
    return _unread_note(hub, Mapping(rt, "csv", None, "refuse", None, {}, []), [("2", dict.fromkeys(header))])[1]


def _check_lookup(hub, rt, f: dict, v: dict, col: dict) -> list[str]:
    """``by`` and ``scope`` of a reference column: a field of the one type it names, and a reference field both
    types have."""
    where = f"columns: {f['path']}"
    if f["type"] != "reference":
        return [f"{where}: by and scope are for a reference: finding the record it names"]
    targets = [t for t in f.get("target") or [] if t != "*"]
    target = hub.record_type(targets[0]) if len(targets) == 1 and len(f.get("target") or []) == 1 else None
    if target is None:
        return [f"{where}: by finds a record of the one type it names; {f['label']} names "
                f"{' or '.join(f.get('target') or ['any type'])}"]
    by = v.get("by")
    bf = target.field(by) if isinstance(by, str) else None
    if bf is None or bf["type"] not in schema.SCALAR or bf.get("list") or "*" in bf["path"]:
        return [f"{where}: by = a field of {target.label} holding one value ({by!r} is not one)"]
    out = []
    col.update(target=target, by=bf)
    sc = v.get("scope")
    if sc is not None:
        mine, theirs = rt.field(sc) if isinstance(sc, str) else None, target.field(sc) if isinstance(sc, str) else None
        if not (mine and theirs and mine["type"] == theirs["type"] == "reference" and "*" not in mine["path"]
                and "*" not in theirs["path"]):
            out.append(f"{where}: scope = a reference field both {rt.label} and {target.label} have ({sc!r} is not)")
        else:
            col["scope"] = (mine, theirs)
    return out


# --------------------------------------------------------------------------------------------- reading the file
def read_rows(m: Mapping, data: bytes) -> list[tuple[str, dict]]:
    """The file's rows, each ``(its number, {column: value})``: a CSV's numbered as a spreadsheet numbers them (its
    header is row 1), an NDJSON file's by line. Refused whole: a file that is not the format, lacks a column the
    mapping reads, or has more than ``MAX_ROWS`` rows."""
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Invalid("the file is not UTF-8 text")
    rows: list[tuple[str, dict]] = []
    if m.format == "csv":
        reader = csv.reader(io.StringIO(text, newline=""))
        try:
            header = [h.strip() for h in next(reader, [])]
            if not any(header):
                raise Invalid("the file is empty: a CSV starts with a row of its columns' names")
            twice = sorted({h for h in header if h and header.count(h) > 1})
            if twice:
                raise Invalid(f"the file names {', '.join(map(repr, twice))} twice in its header")
            for n, cells in enumerate(reader, 2):
                said = [c.strip() for c in cells if c.strip()]
                if not said or len(said) == 1 and said[0] in LIMITS_LINES:
                    continue
                if len(rows) >= MAX_ROWS:
                    raise Invalid(f"the file has more than {MAX_ROWS} rows; import it in parts")
                rows.append((str(n), {h: _unquoted(c) for h, c in zip(header, cells) if h}))
        except csv.Error as exc:
            raise Invalid(f"the file is not CSV: {exc}")
    else:
        header = set()
        for n, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                obj = json.loads(line, parse_float=str, parse_int=str)  # a number keeps its text: exact
            except ValueError as exc:
                raise Invalid(f"line {n} is not JSON: {exc}")
            if not isinstance(obj, dict):
                raise Invalid(f"line {n} is not a JSON object")
            if len(rows) >= MAX_ROWS:
                raise Invalid(f"the file has more than {MAX_ROWS} rows; import it in parts")
            header |= set(obj)
            rows.append((str(n), obj))
        if not rows:
            raise Invalid("the file has no rows")
    missing = [c for c in m.header if c not in header]
    if missing:
        raise Invalid(f"the file has no column {', '.join(map(repr, missing))}"
                      f" (it has {', '.join(map(repr, [h for h in header if h][:12]))})")
    return rows


def _unquoted(cell: str) -> str:
    """A CSV cell as it was before an export kept a spreadsheet from reading it as a formula."""
    return cell[1:] if cell[:1] == "'" and cell[1:2] in _FORMULA and cell[1:2] else cell


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip()) or v in ([], {})


def _not_shown(f: dict, raw) -> bool:
    """Whether a reference cell, or one of a list of them, is an export's words for a record its reader can't open: it names
    nothing, so the field stays as it is (a blank cell's rule), and the exported list imports back as it was."""
    return f["type"] == "reference" and isinstance(raw, str) and NOT_SHOWN in (x.strip() for x in raw.split(";"))


# ---------------------------------------------------------------------------------------------- values
class _Cells:
    """Turns cells into field values for one import, finding the records and members they name (each once)."""

    def __init__(self, hub, member):
        self.hub, self.member = hub, member
        self.found: dict = {}
        self._members: tuple[dict, dict] | None = None

    def value(self, f: dict, raw, rec: dict | None = None, col: dict | None = None):
        if col and col.get("words") and isinstance(raw, str):
            raw = col["words"].get(fold(raw).strip(), raw)
        if f.get("list") and not f.get("table"):
            items = raw if isinstance(raw, list) else [x for x in str(raw).split(";") if x.strip()]
            return [self.one(f, x, rec, col) for x in items if not _blank(x)]
        return self.one(f, raw, rec, col)

    def one(self, f: dict, raw, rec, col):
        t, label = f["type"], f["label"]
        text = raw.strip() if isinstance(raw, str) else raw
        if t in ("string", "text", "markdown", "date", "datetime"):
            return text if isinstance(text, str) else json.dumps(text) if isinstance(text, (dict, list)) else str(text)
        if t == "number":
            try:
                n = float(str(text).replace(",", ""))
            except ValueError:
                raise Invalid(f"{label}: {str(raw)[:30]!r} is not a number")
            return int(n) if n.is_integer() and re.fullmatch(r"-?[\d,]+", str(text)) else n
        if t == "decimal":
            s = str(text)
            if f.get("unit") and s.endswith(" " + f["unit"]):
                s = s[:-len(f["unit"]) - 1]
            return decimals.to_decimal(s, f["scale"]) if _is_decimal(s, f["scale"]) else s  # else the check says why
        if t == "boolean":
            if isinstance(text, bool):
                return text
            got = _YES.get(str(text).casefold())
            if got is None:
                raise Invalid(f"{label}: {str(raw)[:30]!r} is not yes or no")
            return got
        if t == "choice":
            return next((c for c in f["choices"] if str(c) == str(text)), str(text))
        if t == "member":
            return self.member_id(f, str(text))
        if t == "reference":
            if isinstance(text, dict):
                text = schema.ref_of(text) or ""
            return {"reference": self.lookup(f, str(text), rec, col) if col and col.get("by") else
                    self.ref(f, str(text))}
        return text  # json, object, list: an NDJSON value as it is

    def member_id(self, f: dict, text: str) -> str:
        if self._members is None:
            people = self.hub.members()
            names: dict = {}
            for p in people:
                names.setdefault(fold(p.get("name") or "").strip(), []).append(p["id"])
            self._members = ({p["id"] for p in people}, names)
        ids, names = self._members
        mid = text.removeprefix("member:")
        if mid in ids:
            return mid
        got = names.get(fold(text).strip()) or []
        if len(got) == 1:
            return got[0]
        raise Invalid(f"{f['label']}: {text[:40]!r} is " +
                      ("the name of several members; give the member's id" if got else "no member's id or name"))

    def ref(self, f: dict, text: str) -> str:
        """A record named as Type/id, as an export words it, or by its key."""
        m = _IN_WORDS.search(text)
        cand = m.group(1) if m else text
        if schema.REF_TEXT.fullmatch(cand):
            got = self.hub.resolve_ref(cand)
            if got is None:
                raise Invalid(f"{f['label']}: there is no {cand}")
            return got
        key = self.hub.find_key(self.member, text)
        if key and key.get("ref"):
            return key["ref"]
        raise Invalid(f"{f['label']}: {text[:40]!r} names no record (give it as Type/id, or by its key)")

    def lookup(self, f: dict, text: str, rec: dict | None, col: dict) -> str:
        """The record of the column's type whose ``by`` field is the cell, within the record's ``scope``."""
        target, bf = col["target"], col["by"]
        want = self.one(bf, text, None, None) if bf["type"] != "reference" else text
        within = None
        if col.get("scope"):
            mine, theirs = col["scope"]
            within = self.hub.resolve_ref(schema.ref_of(schema.first(rec or {}, mine["path"])))
            if within is None:
                raise Invalid(f"{f['label']}: {schema.a_an(schema.mid_sentence(target.label))} is found within the record's "
                              f"{mine['label'].lower()}, and it has none")
        k = (target.id, bf["name"], within, _unique_value(want, bf))
        if k not in self.found:
            words = str(want) if isinstance(want, (str, int, float)) and not isinstance(want, bool) and bf not in target.unsearched else None
            hits = [r for r in self.hub.search_records(self.member, target.id, text=words, limit=None)
                    if _unique_value(schema.first(r, bf["path"]), bf) == _unique_value(want, bf)
                    and (within is None or self.hub.resolve_ref(schema.ref_of(schema.first(r, theirs["path"])))
                         == within)]
            self.found[k] = [f"{r.get('resourceType') or target.id}/{r['id']}" for r in hits]
        hits = self.found[k]
        inside = f" within its {col['scope'][0]['label'].lower()}" if col.get("scope") else ""
        if not hits:
            raise Invalid(f"{f['label']}: no {schema.mid_sentence(target.label)} has {bf['label'].lower()} {text[:40]!r}{inside}")
        if len(hits) > 1:
            raise Invalid(f"{f['label']}: {len(hits)} {schema.mid_sentence(target.plural)} have {bf['label'].lower()} "
                          f"{text[:40]!r}{inside} ({', '.join(hits[:3])})")
        return hits[0]


def _is_decimal(s: str, scale: int) -> bool:
    try:
        decimals.to_decimal(s, scale)
        return True
    except ValueError:
        return False


def _norm(v):
    """A value as two writes of it are compared: a reference by the record it names (not its display or pin)."""
    if isinstance(v, dict):
        ref = v.get("reference")
        if isinstance(ref, str):
            return ("ref", ref)
        return {k: _norm(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_norm(x) for x in v]
    return v


def _rows_words(nos: list[str]) -> str:
    if len(nos) == 1:
        return f"row {nos[0]}"
    if len(nos) <= 3:
        return f"rows {', '.join(nos[:-1])} and {nos[-1]}"
    return f"rows {nos[0]}-{nos[-1]} ({len(nos)} rows)"


# ------------------------------------------------------------------------------------------------ the import
def _records(m: Mapping, rows: list[tuple[str, dict]], problems: list) -> list[tuple[list[str], list[dict]]]:
    """The rows each record is made from: one each, or, with ``group``, those sharing its column's value."""
    if not m.group:
        return [([n], [r]) for n, r in rows]
    groups: dict = {}
    for n, r in rows:
        g = r.get(m.group)
        if _blank(g):
            problems.append(f"row {n}: no {m.group} (the column rows are grouped by)")
            continue
        groups.setdefault(str(g).strip(), ([], []))
        groups[str(g).strip()][0].append(n)
        groups[str(g).strip()][1].append(r)
    return list(groups.values())


def _build(m: Mapping, cells: _Cells, nos: list[str], rows: list[dict]) -> dict:
    """The fields one record's rows give it (``id`` among them, when mapped). Fields outside the table must agree
    across the rows of a group."""
    rt = m.rt
    data: dict = {}
    for path, (f, v) in m.fixed.items():
        if path == m.state:   # (read once the rest says which workflow it follows: ``_state``)
            continue
        v = cells.value(f, v)
        data = schema.set_in(data, schema.locate(data, path, f.get("with")).split("."), v, f.get("with"))
    late = [c for c in m.columns if c["scope"] and not c["cell"]]  # found within a field the others fill
    table: list[dict] = []
    for c in [c for c in m.columns if not c["cell"] and not c["scope"] and not c["state"]] + late:
        f, got = c["field"], None
        for n, r in zip(nos, rows):
            raw = r.get(c["column"])
            if _blank(raw) or _not_shown(f, raw):
                continue
            v = cells.value(f, raw, data, c)
            if got is None:
                got = (n, v)
            elif _norm(v) != _norm(got[1]):
                raise Invalid(f"{f['label']}: {str(raw)[:40]!r} in row {n}, but {got[1]!r} in row {got[0]} of the "
                              f"same {m.group}")
        if got is not None:
            v = got[1]
            if c["path"] == "id":
                data["id"] = str(v)
            else:
                data = schema.set_in(data, schema.locate(data, c["path"], f.get("with")).split("."), v,
                                     f.get("with"))
    cols = [c for c in m.columns if c["cell"]]
    if cols:
        tpath = cols[0]["path"].split(".*.", 1)[0]
        for r in rows:
            row = {}
            for c in cols:
                raw = r.get(c["column"])
                if not _blank(raw):
                    row[c["field"]["name"]] = cells.value(c["field"], raw, data, c)
            if row:
                table.append(row)
        if table:
            data = schema.set_in(data, tpath.split("."), table)
    return schema.exact(rt, data)


def _state(hub, member: dict, m: Mapping, data: dict, there: dict | None, rows: list[dict]) -> tuple[dict, str | None]:
    """``data`` with the state its rows say, and its words; unchanged and None where they say none. It is read by the states of
    the workflow the record follows, or will follow where ``data`` keeps it."""
    col = next((c for c in m.columns if c["state"]), None)
    if col is None:
        said = [str(m.fixed[m.state][1]).strip()]
    else:
        said = [str(x).strip() for x in (r.get(col["column"]) for r in rows) if not _blank(x)]
        said = [col["words"].get(fold(x).strip(), x) for x in said]
    if not said or not said[0]:
        return data, None
    if len({fold(x) for x in said}) > 1:
        raise Invalid(f"status: the rows of the same {m.group} say {said[0][:40]!r} and {next(x for x in said if x != said[0])[:40]!r}")
    if there is not None:
        rt = hub.type_for(m.rt, there)
        flow = (there.get("meta") or {}).get("workflow")
    else:   # (only what its importer may open says which workflow, and so which states, a refusal may name)
        data = hub.references_held(m.rt, data)
        rec = {"resourceType": m.rt.id, **hub.owner_follows_parent(m.rt, None, data)}
        hub._check_refs_readable(member, m.rt, rec, None)
        flow = hub._chosen_workflow(m.rt, rec)
        rt = hub.type_for(m.rt, {**rec, "meta": {"workflow": flow}})
    if not rt.lifecycle:
        raise Invalid(f"status: {schema.a_an(schema.mid_sentence(rt.label))} has no states here")
    want = fold(said[0])
    if flow := flow or (rt.workflow or {}).get("id"):   # ``<workflow>/<state>``: a state of the workflow the record follows
        want = want.removeprefix(fold(f"{flow}/"))
    states = rt.states()
    got = next((s for s in states if fold(s) == want), None) or next((s for s in states if fold(rt.state_label(s)) == want), None)
    if got is None:
        raise Invalid(f"status: {said[0][:40]!r} is no state of {schema.a_an(schema.mid_sentence(rt.label))} here; the states are "
                      f"{', '.join(rt.state_label(s) for s in states)}")
    return schema.put(data, rt.lifecycle["path"], got), rt.state_label(got)


def _existing(hub, m: Mapping, data: dict) -> dict | None:
    if not m.match:
        return None
    if m.match == ["id"]:
        ref = hub.resolve_ref(f"{m.rt.id}/{data['id']}") if data.get("id") else None
        rtype, _, rid = (ref or "/").partition("/")
        return hub.records.read(rtype, rid) if ref else None
    return hub.unique_match(m.rt, data, m.match)


def _changes(m: Mapping, before: dict, data: dict) -> dict:
    """The top-level fields ``data`` changes in ``before``: each mapped value put in it, a table replaced whole."""
    after = copy.deepcopy({k: v for k, v in before.items() if k != "meta"})
    for k, v in data.items():
        if k not in ("id", "resourceType"):
            after[k] = v
    after = schema.exact(m.rt, after)
    return {k: after[k] for k in data if k not in ("id", "resourceType") and _norm(after[k]) != _norm(before.get(k))}


def _marked(hub, ref: str, marks: list, unread: bool = False) -> str:
    """``ref``, as a row's write has left it, with the marks its rows carry. Refused where it is then in force and holds words nobody
    has read: by the rows' word, or because it did before the write (``unread``)."""
    for meta in marks:
        agent_writes.restore_marks(hub, ref, meta)
    if (unread or agent_writes.mark_of(hub.records.read(*ref.split("/", 1)))) and (why := agent_writes.unread_in_force(hub, ref)):
        raise Invalid(why)
    return ref


class _Undone(Exception):
    """The import's transaction is undone: a row had a problem, or it was a dry run."""

    def __init__(self, report: dict):
        self.report = report


def run(hub, member: dict, spec, data: bytes, *, name: str = "", dry_run: bool = False,
        of: str | None = None, agreed: str | None = None, into: str | None = None) -> dict:
    """Import ``data`` (the file's bytes) as ``spec`` maps it, as ``member``. Returns what it did, or would have:
    ``{type, rows, records, created, updated, unchanged, skipped, problems, dry_run, written, import, file}`` (refs
    in the lists, of what the rows did or would have done; ``problems`` each row's, in the hub's words). ``written``
    is whether it stands: with any problem nothing was written, nor in a dry run. ``of``: as for
    :func:`parse_mapping`. ``asks``: the question of each row that moves its record to another space (``Hub.place``), with ``confirm``, the
    mark of them all: nothing is written either until it is given back as ``agreed``. ``into``: an import opened from a place (a
    space's list): a row that would make or change a record anywhere else is that row's problem, so nothing is written. A mapping that is not sound, a file that cannot be read, or a member who may not import
    is refused at once."""
    if member.get("kind") == "agent":
        hub.db.surviving(lambda: hub.track.append(member, "access.denied", "records:import",
                                                  data={"what": "import records", "why": "an agent"}))
        raise Denied(f"{member['name']} may not import records: an agent changes records through the work it is "
                     f"given, and a person or a service imports them")
    m = parse_mapping(hub, spec, of)
    if is_view_type(m.rt) or not hub.may_create(member, m.rt.id):   # (who makes none may still change some)
        hub.require_writer(member, m.rt.id, f"import {hub.records_words(m.rt.id)}")
    if not data:
        raise Invalid("the file is empty")
    if len(data) > hub.MAX_FILE:
        raise Invalid(f"a file is at most {hub.MAX_FILE // (1024 * 1024)} MB")
    rows = read_rows(m, data)
    not_read, note = _unread_note(hub, m, rows)
    refused: dict[tuple, str | None] = {}

    def ask(action: str, does: str, what: str, at: dict | None = None) -> None:
        """The list for what a row does (``what``: the record it changes, or the type of ``at``, the one it makes), asked once for
        all the rows it holds for: a refusal is one line of the track, and said of each row."""
        rtype = what.split("/", 1)[0]
        key = rtype, action, hub.lists_for(rtype, at or what)
        if key not in refused and rtype != hub.view_type():   # (a view: its own rule, by the write)
            try:
                hub.require_writer(member, what, f"{does} {hub.records_words(rtype)}", action=action, at=at)
                refused[key] = None
            except Denied as exc:
                refused[key] = str(exc)
        if said := refused.get(key):
            raise Denied(said)

    def lands(ref: str) -> None:
        """Refused where the record a row has just written is not kept in ``into``, in the same space."""
        if into is None:
            return
        places, up = hub.places(), hub.owner_chain(hub.records.read(*ref.split("/", 1)), m.rt)
        if into not in up or places.space(up[0]) != places.space(into):
            raise Invalid(f"this import is into {hub.title(hub.face_of(member, hub.resolve_record(into)[1]))}, and this row would "
                          f"write outside it")

    def body() -> dict:
        report = {"type": m.rt.id, "rows": len(rows), "records": 0, "created": [], "updated": [], "unchanged": [],
                  "skipped": [], "problems": [], "asks": [], "confirm": None, "unread": not_read, "note": note, "dry_run": dry_run, "written": False, "import": None,
                  "file": None}
        problems = report["problems"]
        groups = _records(m, rows, problems)
        report["records"] = len(groups)
        n = hub.db.next_seq("imports")
        cells = _Cells(hub, member)
        reach = hub.reach(member)  # a row matches only what the importer reaches under scopes
        for nos, grp in groups:
            where = _rows_words(nos)
            prov = {"import": n, "row": nos[0] if len(nos) == 1 else f"{nos[0]}-{nos[-1]}"}
            try:
                with hub.db:  # a block of its own: a row refused leaves nothing, and the next row is still tried
                    rec = _build(m, cells, nos, grp)
                    # an NDJSON export's marks (``meta.unread``, ``meta.kept``), of each row; a CSV cell is never one
                    marks = [r.get("meta") for r in grp] if m.format == "ndjson" else []
                    there = _existing(hub, m, rec)
                    if there is not None and reach.keeps_from(f"{there.get('resourceType') or m.rt.id}/{there['id']}"):
                        there = None  # not theirs to see, so not a match: the row is a new record, and the write's
                        # checks say what they say to anyone who types it ("already taken"), not that it exists
                    word = None
                    if m.state:
                        rec, word = _state(hub, member, m, rec, there, grp)
                    if there is None:
                        if m.rt.owner and not schema.ref_of(schema.first(hub.owner_follows_parent(m.rt, None, rec), m.rt.owner["path"])):
                            # (said before who may make one is asked: a record with no place is on nobody's list)
                            raise Invalid(f"it names no place, which {schema.a_an(schema.mid_sentence(m.rt.label))} needs: the column "
                                          f"{_place_column(m)!r} takes {_place_takes(hub, m.rt)}")
                        ask("create", "make", m.rt.id, {"resourceType": m.rt.id, **hub.owner_follows_parent(m.rt, None, rec)})   # (where the write keeps it)
                        made = hub.create_record(member, m.rt.id, rec, imported=prov,
                                                 comment=f"Brought in as {word} from {name or 'a file'}" if word else None)
                        new = f"{made.get('resourceType') or m.rt.id}/{made['id']}"
                        lands(new)
                        report["created"].append(_marked(hub, new, marks))
                        continue
                    ref = f"{there.get('resourceType') or m.rt.id}/{there['id']}"
                    if m.on_match == "refuse":
                        raise Invalid(f"there is {schema.a_an(schema.mid_sentence(m.rt.label))} with that "
                                      f"{' and '.join(m.rt.field(k)['label'] if k != 'id' else 'id' for k in m.match)}"
                                      f" already ({hub.title(there) or ref}); on_match says skip or update for it")
                    if m.on_match == "skip":
                        report["skipped"].append(ref)
                        continue
                    change = _changes(m, there, rec)
                    if not change:
                        report["unchanged"].append(ref)
                        continue
                    ask("edit", "change", ref)
                    unread = bool(agent_writes.mark_of(there))   # (the write, a person's own, would take it off: not a load's to do)
                    write = {"imported": prov, "expected_version": str((there.get("meta") or {}).get("versionId", ""))}
                    try:
                        hub.update_record(member, ref, change, **write)
                    except MoveAsks as asks:   # asked with those of the other rows, which are checked as if it had been agreed to
                        hub.update_record(member, ref, change, **write, agreed=asks.ask["mark"])
                        report["asks"].append({"rows": where, **{k: asks.ask[k] for k in ("title", "says", "mark")}})
                    lands(ref)
                    report["updated"].append(_marked(hub, ref, marks, unread))
            except (Denied, NotFound, Conflict, Invalid) as exc:
                said = [p for p in getattr(exc, "problems", None) or [str(exc)]]
                lead = str(exc) if said != [str(exc)] else None
                problems.append(f"{where}: " + "; ".join(([lead] if lead else []) + said))
            except (HubError, ValueError) as exc:
                problems.append(f"{where}: {exc}")
        if len(problems) > MAX_PROBLEMS:
            report["problems"] = problems[:MAX_PROBLEMS] + [f"and {len(problems) - MAX_PROBLEMS} more"]
        if report["asks"]:
            report["confirm"] = hashlib.sha256(" ".join(a["mark"] for a in report["asks"]).encode()).hexdigest()[:24]
        if problems or dry_run or report["confirm"] != agreed and report["asks"]:
            raise _Undone(report)
        f = hub.add_file(member, m.rt.id, data, name or f"import-{n}.{m.format}",
                         "text/csv" if m.format == "csv" else "application/x-ndjson")
        report["import"], report["file"], report["written"] = n, f, True
        hub.track.append(member, "records.imported", f"records:{m.rt.id}",
                         data={"import": n, "type": m.rt.id, "file": f["blob"], "name": f["name"],
                               "rows": len(rows), "records": len(groups),
                               **{k: len(report[k]) for k in ("created", "updated", "unchanged", "skipped")}})
        return report

    try:
        with gates.quietly(not_asked=dry_run):   # a dry run is a preview: it runs no action; what it reports is kept
            return hub.db.atomic(body)
    except _Undone as done:
        return done.report
