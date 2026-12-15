"""Own actions: an action an organization writes in Nova, reviewed and approved like a Python block.

An own action is a JSON document (``kind`` "action" in ``Hub.KINDS``): an id, a title, the record type it works on, the
parameters it takes, the fields it ``reads`` and what it may ``writes``, and Python code, ``def run(input) -> dict``, that
runs in the sandbox (``nova/sandbox.py``). The code is given its parameters and the declared fields of the record as data
and *returns* the writes it wants; it never writes anything itself. A workflow step names it as ``own.<id>``.

    {"id": "flag-overdue", "title": "Flag an overdue story", "record": "Story",
     "params": [{"name": "by", "type": "member", "required": true}],
     "reads": ["due", "priority"],
     "writes": {"set": ["priority"], "create": ["Subtask"], "comment": true},
     "output": [{"name": "flagged", "type": "boolean"}],
     "code": "def run(input):\\n    return {\\"set\\": {}, \\"comment\\": None}\\n"}

Only a person proposes one and a different policy owner approves it (``Hub.propose_action``, ``approve_action``); what the
approver signs names the version, the code's hash and the writes it declares. This module holds what is checked when it
is proposed (``check_definition``). Running one is in the engine (``run_sandboxed`` and ``check_writes`` here are the
one seam it goes through, so another runner can stand behind it).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

from . import remarks, schema
from .fields import check_spec, normalize
from .sandbox import check_code
from .workflows import DefinitionError

ID = re.compile(r"[a-z][a-z0-9-]{0,47}")
PREFIX = "own."
WRITE_KEYS = ("set", "create", "comment")  # what ``writes`` may say
MAX_CREATES = 20
MAX_COMMENT = 4000
# how long an action's text and its code may be: checking costs grow with them, and any member may ask for a check
MAX_SOURCE = 256 * 1024
MAX_CODE = 64 * 1024


@dataclass
class Action:
    id: str
    title: str
    record: str
    summary: str = ""
    params: list[dict] = field(default_factory=list)
    reads: list[str] = field(default_factory=list)
    set: list[str] = field(default_factory=list)
    create: list[str] = field(default_factory=list)
    comment: bool = False
    output: list[dict] = field(default_factory=list)
    code: str = ""
    source: str = ""

    @property
    def key(self) -> str:
        """What a workflow step names: ``own.<id>``."""
        return PREFIX + self.id

    @property
    def code_sha256(self) -> str:
        return hashlib.sha256(self.code.encode()).hexdigest() if self.code else ""

    def declared_writes(self) -> dict:
        """What it may write, as the approver signs it."""
        return {"set": sorted(self.set), "create": sorted(self.create), "comment": self.comment}

    def writes_in_words(self) -> str:
        said = []
        if self.set:
            said.append("sets " + ", ".join(sorted(self.set)))
        if self.create:
            said.append("creates " + ", ".join(sorted(self.create)))
        if self.comment:
            said.append("comments on the record")
        return "; ".join(said) or "writes nothing"


def _names(value, where: str, problems: list[str]) -> list[str]:
    if value in (None, ""):
        return []
    if not isinstance(value, list) or not all(isinstance(x, str) and x for x in value):
        problems.append(f"{where}: a list of names")
        return []
    return list(dict.fromkeys(value))


def too_long(source: str) -> None:
    """Refuse an action's text that is too long to be read at all. Raises DefinitionError."""
    if len(source) > MAX_SOURCE:
        raise DefinitionError([f"The action is too long: its text is at most {MAX_SOURCE // 1024} KiB"])


def parse(source: str) -> Action:
    """Read an action's text and check it by itself (``check_definition`` also checks it against the organization).
    Raises DefinitionError with every problem."""
    too_long(source)
    try:
        doc = remarks.loads(source)
    except remarks.TextError as exc:
        raise DefinitionError([f"The action is {exc}"]) from None
    problems: list[str] = []
    aid = str(doc.get("id", ""))
    if not ID.fullmatch(aid):
        problems.append("id: give the action an id of lower-case letters, digits and dashes, up to 48 long "
                        "(a workflow step names it own.<id>)")
    if not doc.get("title"):
        problems.append("title: give the action a title")
    if not doc.get("record") or not isinstance(doc.get("record"), str):
        problems.append("record: name the record type the action works on")
    io: dict[str, list] = {}
    for key in ("params", "output"):
        io[key] = []
        specs = doc.get(key) or []
        if not isinstance(specs, list) or not all(isinstance(s, dict) for s in specs):
            problems.append(f'{key}: a list of tables, each {{"name": ..., "type": ...}}')
            continue
        for spec in specs:
            try:
                problems += [f"{key}: {p}" for p in check_spec(spec)]
                if isinstance(spec.get("name"), str) and spec["name"]:
                    io[key].append(normalize(spec))
            except (TypeError, AttributeError, ValueError, KeyError):
                problems.append(f"{key}: a parameter is not written as one")
    writes = doc.get("writes") or {}
    if not isinstance(writes, dict):
        problems.append('writes: a table of what it may write: {"set": [fields], "create": [types], "comment": true}')
        writes = {}
    for k in writes:
        if k not in WRITE_KEYS:
            problems.append(f"writes.{k}: not something an action may write (one of {', '.join(WRITE_KEYS)})")
    if "comment" in writes and not isinstance(writes["comment"], bool):
        problems.append("writes.comment: true or false")
    code = doc.get("code", "")
    if not isinstance(code, str):
        problems.append("code: the action's Python, as text")
        code = ""
    a = Action(id=aid, title=str(doc.get("title", "")), record=str(doc.get("record") or ""),
               summary=str(doc.get("summary", "")).strip(), params=io["params"], output=io["output"],
               reads=_names(doc.get("reads"), "reads", problems), set=_names(writes.get("set"), "writes.set", problems),
               create=_names(writes.get("create"), "writes.create", problems), comment=writes.get("comment") is True,
               code=code, source=source)
    if len(a.code) > MAX_CODE:
        problems.append(f"code: the code is at most {MAX_CODE // 1024} KiB")
    else:
        problems += check_code(a.code, "action")
    if problems:
        raise DefinitionError(problems)
    return a


def unsettable(rt) -> dict[str, str]:
    """The fields of a record type no action sets or reads, with why: the lifecycle (only a move changes it), a move's
    stamps, the number and the key code (the hub writes them) and attachments."""
    out: dict[str, str] = {}
    lc = rt.lifecycle or {}
    for f in rt.fields:
        if lc and f["name"] in (lc.get("field"), lc.get("path")):
            out[f["name"]] = "it is the lifecycle: only a move changes it"
        elif f["name"] in schema.stamped(rt):
            out[f["name"]] = "a move stamps it"
        elif rt.number and f["name"] == rt.number.get("field"):
            out[f["name"]] = "it is the record's number, which Nova writes"
        elif f.get("key_code"):
            out[f["name"]] = "it is the code the record's key starts with"
        elif f["type"] == "attachment":
            out[f["name"]] = "it is a file"
    return out


def check_definition(hub, source: str) -> Action:
    """Parse an action and check it against this organization: its record type, the fields it reads and sets, the types
    it creates, a ``by`` parameter if it comments, and how data flows between access schemes. Raises DefinitionError
    with every problem."""
    a = parse(source)
    problems: list[str] = []
    rt = hub.record_type(a.record)
    if rt is None:
        raise DefinitionError([f"record: there is no record type {a.record!r}"])
    if rt.abstract:
        problems.append(f"record: {rt.label} is a base type with no records of its own; name a type under it")
    banned = unsettable(rt)
    for name in a.reads:
        f = rt.field(name)
        if f is None:
            problems.append(f"reads: {rt.label} has no field {name!r}")
        elif name in banned:
            problems.append(f"reads: {name} is not offered to an action: {banned[name]}")
    for name in a.set:
        f = rt.field(name)
        if f is None:
            problems.append(f"writes.set: {rt.label} has no field {name!r}")
        elif name in banned:
            problems.append(f"writes.set: {name} cannot be set by an action: {banned[name]}")
        elif "*" in f["path"]:
            problems.append(f"writes.set: {name} is inside a list or table; an action sets whole fields")
    for t in a.create:
        ct = hub.record_type(t)
        if ct is None:
            problems.append(f"writes.create: there is no record type {t!r}")
        elif ct.abstract:
            problems.append(f"writes.create: {ct.label} is a base type with no records of its own")
    if a.comment and not any(p["name"] == "by" and p["type"] == "member" for p in a.params):
        problems.append("writes.comment: a comment is written by someone: add a parameter named by of type member")
    names = [p["name"] for p in a.params]
    problems += [f"params: {n!r} is given twice" for n in dict.fromkeys(names) if names.count(n) > 1]
    flows = class_flows(hub, a, rt)
    problems += flows["refused"]
    if problems:
        raise DefinitionError(problems)
    return a


def class_flows(hub, a: Action, rt=None) -> dict:
    """How the action moves data between access schemes, as ``{"refused": [...], "listed": [...]}``.

    A scheme guards a value (a field's own, else its record type's: ``rt.field_class``). What the action may write is
    each field it sets, each type it creates (in that type's scheme), its comment and its declared output (the run's
    context, read by later steps and its page: in the record's scheme). Reading a value in one scheme and writing outside
    that scheme is refused (and a value kept apart from its record is never put in a record made, whatever its scheme): it would carry the value to people who may not read it. The one flow allowed is a value
    from the record's own scheme into a field the record type keeps in a scheme of its own (a narrower audience): it is
    listed, recorded on the approval and part of what the approver signs."""
    rt = rt or hub.record_type(a.record)
    if rt is None:
        return {"refused": [], "listed": []}
    reads = {n: rt.field_class(f) for n in a.reads if (f := rt.field(n))}
    targets = {f"set {n}": (rt.field_class(f), True, False) for n in a.set if (f := rt.field(n))}
    for t in a.create:
        ct = hub.record_type(t)
        if ct is not None:
            targets[f"create {ct.label}"] = (ct.scheme, False, True)
    if a.comment:
        targets["comment"] = (rt.scheme, False, False)
    if a.output:
        targets["output"] = (rt.scheme, False, False)
    refused, listed = [], []
    for name, source in reads.items():
        for what, (scheme, is_field, makes) in targets.items():
            # a record made from a value kept apart from its own record is read by all of its scheme, including people
            # who may not read the record the value is kept on: refused even in the value's own scheme
            if scheme == source and not (makes and source != rt.scheme):
                continue
            said = f"reads {name} (scheme {source}) and would {what} (scheme {scheme})"
            if is_field and source == rt.scheme:  # into a field kept apart: a narrower audience than the record's
                listed.append(f"it {said}")
            else:
                refused.append(f"reads/writes: it {said}: a value kept in scheme {source} goes only to {source}")
    return {"refused": refused, "listed": listed}
