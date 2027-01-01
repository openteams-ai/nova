"""A person a record names, and what their own record says of them: ``reporter.manager``, ``assignee.location``, ``keeper.manager``.

Read wherever a record's fields are: in a workflow's conditions and placeholders (``{{record.reporter.manager}}``), in a gate, in a
search and in a view. The first name is the person: a member field of the record's type, or one of the two every record has,
``assignee`` and ``reporter`` (``nova/assignees.py``, ``nova/reporters.py``); a type's own field of that name is the one meant. What
follows is a field of the record Nova keeps of them (``nova/people.py``), and where that names a person, a field of theirs.

What a workflow or a gate says holds for whoever comes to it, so neither reads a field of a person that has an access list of its
own: it is refused where it is written (``steps``), and is not read when the field got its list since. A search and a view are one
reader's, and read what that person may see.

Where nobody is there to be named (they have no manager, or the manager is switched off), whatever asked for them says so
(``People.who``), and never waits for nobody.
"""
from __future__ import annotations

import difflib

from . import expr, field_lines, schema
from .people import MEMBER_TYPE, is_member_type
from .workflows import TEMPLATE

MOST = 3   # how many fields may follow the first person: more than anyone reads
# whom every record names, whatever its type, kept beside what it says
EVERY = tuple({"name": n, "path": f"meta.{n}", "type": "member", "label": n.capitalize()} for n in ("assignee", "reporter"))
BY_NAME = {f["name"]: f for f in EVERY}
PLAIN = ("string", "choice", "boolean", "number", "decimal", "date", "datetime", "member", "reference")


def person_field(rt, name: str) -> dict | None:
    """The field that names one person of a record of ``rt`` as ``name``: a member field of its own, else ``assignee`` or
    ``reporter``. None when that is something else, or a list of people."""
    own = next((f for f in rt.fields if name in (f["name"], f["path"])), None)
    if own is None:
        return None if name in {f["path"].split(".")[0] for f in rt.fields} else BY_NAME.get(name)
    return own if own["type"] == "member" and not own.get("list") and "*" not in own["path"] else None


def every(rt) -> list[dict]:
    """Whom a record of ``rt`` names beside the fields of its type: its assignee and its reporter, but for a name the type has a
    field by."""
    return [f for f in EVERY if person_field(rt, f["name"]) is f]


def known(type_of) -> list[dict]:
    """What a search or a view may read of a person a record names: the fields of the members' records that hold one plain value."""
    members = members_type(type_of)
    return [f for f in (members.fields if members else ()) if f["type"] in PLAIN and not f.get("list") and "*" not in f["path"]
            and f.get("show", True) is not False]


def reaches(rt, path: str) -> bool:
    """Whether ``path`` (after ``record.``) is read here: the record's assignee or reporter, or a field of a person it names. A
    member field of its own, alone, is a field like any other."""
    head, _, rest = path.partition(".")
    f = person_field(rt, head)
    return f is not None and (bool(rest) or f is BY_NAME.get(head))


def members_type(type_of):
    """The type of the members' records, whose fields a path goes on to: the core's part of it while an organization is being
    installed, and None where it has a type of its own by that name (no records are kept then). ``type_of``: a type by its id."""
    rt = type_of(MEMBER_TYPE)
    return schema.bases()[schema.MEMBER_BASE] if rt is None else rt if is_member_type(rt) else None


def steps(hub, rt, path: str, *, apart: bool = False) -> list[dict]:
    """The fields ``path`` goes through: the record's, that names a person, then those of the members' records. ValueError, in
    words, for one that can't be read. ``apart``: a field that not everyone may read is read too, by who may see it."""
    head, *rest = path.split(".")
    first = person_field(rt, head)
    if first is None:
        raise ValueError(f"{schema.a_an(schema.mid_sentence(rt.label))} names no one person as {head!r}")
    out, members = [first], members_type(hub.record_type)
    if rest and members is None:
        raise ValueError("there are no records of the members here, so nothing more is known of a person")
    if len(rest) > MOST:
        raise ValueError(f"{path!r} goes too far: at most {MOST} names follow the first person")
    for name in rest:
        if out[-1]["type"] != "member":
            raise ValueError(f"{said(out)} is not a person, so it has no {name!r}")
        f = members.field(name)
        if f is None:
            near = difflib.get_close_matches(name, [g["name"] for g in members.fields], n=1)
            raise ValueError(f"a member has no field {name!r}" + (f' (did you mean "{near[0]}"?)' if near else ""))
        if f.get("list") or "*" in f["path"] or f["type"] in ("table", "list"):
            raise ValueError(f"{said([*out, f])} may be several values, and this reads one")
        if not apart and f["name"] in _not_everyones(hub, members):
            raise ValueError(f"only some may see {said([*out, f])}, and what is written here holds for everyone")
        out.append(f)
    return out


def _not_everyones(hub, members) -> set[str]:
    """The names of the members' fields that not everyone who reads a record may read (``field_lines.guarded``)."""
    return {f["name"] for f in field_lines.guarded(hub, members)}


def in_database(type_of, rt, path: str) -> tuple[dict, dict | None, object]:
    """``path`` as a search and a view read it, in the database: the field that names the person, the field of theirs it goes on to
    (None: the person alone) and the type of the members' records. One name follows the person: each is a record looked up for every
    record read. ValueError, in words. Who may read either is for the caller to ask."""
    head, _, rest = path.partition(".")
    who, members = person_field(rt, head), members_type(type_of)
    if not rest:
        return who, None, members
    if members is None:
        raise ValueError("there are no records of the members here, so nothing more is known of a person")
    f = next((g for g in members.fields if rest in (g["name"], g["path"])), None)
    if f is None and members.field(rest.partition(".")[0]):
        raise ValueError(f"{path!r}: one name follows the person here, not two")
    if f is None or f.get("show", True) is False:
        near = difflib.get_close_matches(rest, [g["name"] for g in members.fields], n=1)
        raise ValueError(f"a member has no field {rest!r}" + (f" (did you mean {near[0]!r}?)" if near else ""))
    if f.get("list") or "*" in f["path"] or f["type"] in ("table", "list"):
        raise ValueError(f"{said([who, f])} may be several values, and this reads one")
    return who, f, members


def said(fields: list[dict]) -> str:
    """A path in words: "the reporter's manager"."""
    return "the " + "'s ".join(schema.mid_sentence(f["label"]) for f in fields)


def problem(hub, rt, path: str, *, person: bool = False) -> str | None:
    """What is wrong with ``path`` where it is read here (``reaches``), or None. ``person``: it is to name someone."""
    if not reaches(rt, path):
        return None
    try:
        fields = steps(hub, rt, path)
    except ValueError as exc:
        return str(exc)
    return f"{said(fields)} is not a person" if person and fields[-1]["type"] != "member" else None


def words(rt, path: str, type_of) -> str | None:
    """``path`` as a sentence says it ("the reporter's manager"), or None where it isn't read here. It checks nothing: what is
    written about a type may have been written for an earlier version of it. ``type_of``: a record type by its id."""
    if not reaches(rt, path):
        return None
    head, *rest = path.split(".")
    members = members_type(type_of)
    return said([person_field(rt, head), *((members.field(n) if members else None) or {"label": n.replace("_", " ")} for n in rest)])


def offered(hub) -> list[list[str]]:
    """The people a workflow about any record may name, for its editor: ``[path, words]``, whom every record names and whom their
    own record names (their manager)."""
    members = members_type(hub.record_type)
    kept = _not_everyones(hub, members) if members else set()
    theirs = [f for f in (members.fields if members else ()) if f["type"] == "member" and not f.get("list") and f.get("by") != "account"
              and f["name"] not in kept]
    return [[f"record.{f['name']}", said([f])] for f in EVERY] + [[f"record.{f['name']}.{g['name']}", said([f, g])] for f in EVERY for g in theirs]


def workflow_problems(hub, wf) -> list[str]:
    """What is wrong with the people a workflow reaches through its record, wherever it reads one: a condition or a placeholder."""
    out: list[str] = []

    def read(rt, where: str, paths, person: bool = False) -> None:
        for p in dict.fromkeys(paths):
            if rt is not None and p.startswith("record.") and (why := problem(hub, rt, p[7:], person=person)):
                out.append(f"{where}: {p}: {why}")

    def condition(rt, where: str, cond) -> None:
        try:
            read(rt, where, expr.paths(cond) if cond else [])
        except expr.ExprError:
            pass   # said when the workflow is read

    rt = hub.record_type(wf.record) if wf.record else None
    change, _, tid = (wf.event or "").partition(":")
    condition(hub.record_type(wf.for_each or (tid if change.startswith("record.") else "") or wf.record or ""), "trigger.where", wf.where)
    condition(rt, "one_open_while", wf.one_open_while)
    for s in (*wf.steps, *wf.on_cancel):
        at = f"step {s.id}"
        for name, cond in (("when", s.when), ("agent_criteria", s.agent_criteria), ("until", s.until),
                           *((f"edge {o}: when", c) for o, c in s.outcome_when.items()),
                           *((f"edge {r[0]}: when", r[1]) for r in s.route if len(r) == 2)):
            condition(rt, f"{at}: {name}", cond)
        params = dict(s.params or {})
        gives = params.pop("to", None) if s.action == "record.assign" else None
        for name, value, person in (("assign_to", s.assign_to, True), ("default_to", s.default_to, True), ("to", gives, True),
                                    ("params", params, False),
                                    ("due", s.due, False), ("at", s.at, False), ("for_each", s.for_each, False),
                                    ("fields", s.fields, False)):
            read(rt, f"{at}: {name}", (m.group(1) for m in TEMPLATE.finditer(str(value or ""))), person)
    return list(dict.fromkeys(out))


def _id(v) -> str:
    return str(v or "").removeprefix("member:")


class People:
    """The members' records, each read once: as Nova reads them for a workflow or a gate, or as ``reader`` may see them."""

    def __init__(self, hub, reader: dict | None = None):
        self.hub, self.reader, self._had = hub, reader, {}

    def load(self, ids) -> None:
        """Read these at once, before a condition is asked of many records."""
        want = sorted({_id(i) for i in ids if i} - set(self._had))
        if want and (self.reader is None or self.hub.may_read(self.reader, MEMBER_TYPE)):
            got = self.hub.records.read_many([f"{MEMBER_TYPE}/{i}" for i in want])
            for i in want:
                rec = got.get(f"{MEMBER_TYPE}/{i}")
                self._had[i] = (self.hub.redact(self.reader, rec) if self.reader else rec) or {}
        for i in want:
            self._had.setdefault(i, {})

    def ahead(self, rt, recs, paths) -> None:
        """Read at once whom ``paths`` reach in all of ``recs``, before each is asked for: one read for every name in a path, however
        many records there are."""
        for p in paths:
            try:
                fields = steps(self.hub, rt, p, apart=self.reader is not None)
            except ValueError:
                continue
            at = {_id(schema.first(r, fields[0]["path"])) for r in recs} if len(fields) > 1 else ()
            for f in fields[1:]:
                self.load(at)
                at = {_id(schema.first(self._had.get(i) or {}, f["path"])) for i in at if i} if f["type"] == "member" else ()

    def _of(self, mid: str) -> dict:
        self.load([mid])
        return self._had[mid]

    def value(self, rt, rec: dict, path: str):
        """What ``path`` holds in ``rec``; None where it names nobody on the way. ValueError as ``steps`` has it."""
        return self._walk(rt, rec, path)[0]

    def _walk(self, rt, rec: dict, path: str) -> tuple[object, list[dict], int]:
        fields = steps(self.hub, rt, path, apart=self.reader is not None)
        v = schema.first(rec or {}, fields[0]["path"])
        for i, f in enumerate(fields):
            if i:
                v = schema.first(self._of(v), f["path"])
            if f["type"] == "member":
                v = _id(v) or None
            if v is None:
                return None, fields, i
        return v, fields, len(fields) - 1

    def who(self, rt, rec: dict, path: str) -> tuple[str | None, str | None]:
        """The person ``path`` names in ``rec``, and why that is nobody who can do anything, in words (they are not there, or are
        switched off), or None. It names fields, never a person."""
        v, fields, at = self._walk(rt, rec, path)
        if v is None:
            return None, f"{said(fields[:at])} has no {schema.mid_sentence(fields[at]['label'])}" if at else \
                f"it has no {schema.mid_sentence(fields[0]['label'])}"
        row = self.hub.db.members.get(v)
        return v, None if row and row["status"] == "active" else f"{said(fields)} is switched off"

    def reading(self, rec: dict, rt=None) -> dict:
        """``rec`` as a condition or a placeholder reads it: what it holds, and past that who it names and what is known of them."""
        rt = rt or self.hub.record_type_for_reading((rec or {}).get("resourceType") or "")
        if rt is None:
            return rec

        def beyond(path: str):
            if not reaches(rt, path):
                return None
            try:
                return self.value(rt, rec, path)
            except ValueError as exc:
                if self.reader is not None:   # to them it is no field
                    return None
                raise expr.ExprError(f"record.{path}: {exc}") from None
        return expr.Reaching(rec, beyond)
