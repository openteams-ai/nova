"""What an agent is given of a file a module gives agents only in part (``AGENT_READS`` in the module's pack.py, ``nova/hooks.py``;
core contract 1.169).

A file may hold rows a module never gives an agent, whatever it is asked. The module says so in one function, ``fn(hub,
record, file, data)``: ``record`` as it is stored, ``file`` the attachment (``blob``, ``name``, ``contentType``), ``data()`` its
bytes, read only when asked for. It answers None for a file that is not its business (asked of every file an agent might read,
so it says that from the record alone), else, for a workbook, the sheets agents are given in part::

    {sheet: {row number: {column number: words}}}      {"Log": {1: {}, 2: {}, 5: {3: "BK-1"}}}

A sheet it names is given with those rows and no other (a row it did not think of is left out, not shown), a cell with the
words given for it instead of its own; a sheet it does not name is given whole. Rows and columns count from 1. A function that
raises, or answers anything else, leaves the whole file out: what cannot be told apart is not given.

:func:`of` is the one question, asked wherever a file's words reach an agent: the search, the reading and the list of a step's,
a mention's or its own documents (``nova/sources.py``, which keeps an index of its own for them, so no count, score, place or
passage is made of what is left out), the file a mention is on and what an answer to it may name (``nova/mentions.py``), and a
step's ``file:<field>`` (``nova/engine.py``). The bytes themselves hold everything, so an agent is not given them
(``Hub.read_file``), and it edits no such file, which it cannot see whole (``Mentions.edit_refusal``). A person, and a model
acting for one, reads the whole file as ever.

**An organization's own rule** is an action whose definition says ``"agent_reads": "<file field>"`` of its ``record``
(:func:`own_rules`), one for a type and a field. It only answers: ``run(input)`` is given ``file`` (``name``,
``content_type``), ``record`` (the fields its ``reads`` names), ``organization`` (the settings it names), and
``sheets``, a visible sheet of an Excel file each ``{"name", "rows": [[row number, [cells]]]}`` (None for a file that is no Excel one; one
whose sheets cannot be read is given to no agent, and the code is not asked), and answers ``{"sheets": None}``, not its business, or ``{"sheets": {sheet: {"row":
{"column": words}}}}`` as above. It asks Nova nothing. Where it fails, answers anything else, or names a field the agent
may not read, none of the file is given. A module's rule for the same file holds too, and its words for a cell win.
An agent that may not open the file itself
(``Hub.may_read_file``) is given nothing of the answer. An action that asks for the file's words or rows for an agent is given the same part, where
own rules alone have a say (``nova/asks.py``). A version in force counts until another is approved.

A sheet given in part says so in the same words whatever is in it (:data:`NOTE`), and its rows carry no numbers: a gap in them
would count the rows left out, and new numbers would send a person to the wrong ones."""

from __future__ import annotations

import functools
import hashlib
import json
import logging

from . import actions, filetext, remarks, schema, visibility
from . import replaced
from .fields import coerce

log = logging.getLogger(__name__)

NOTE = "(agents are given this sheet by a rule: some of its rows may be left out, and the rows are not numbered)"
NONE_GIVEN = "this file is given to agents only in part, and which part could not be told, so none of it is"
NOT_WHOLE = "this file is given to agents only in part, so an agent neither changes it nor is given the file itself"


class Part:
    """The part of one file agents are given. ``sheets``: what each module that has a say answered; all of them hold.
    ``nothing``: none of the file."""

    def __init__(self, sheets: list[dict], nothing: bool = False, own: bool = False):
        """``own``: the organization's own actions alone said what it holds."""
        self.sheets, self.nothing, self.own = sheets, nothing, own
        self.digest = hashlib.sha256(json.dumps([nothing, sheets], sort_keys=True).encode()).hexdigest()

    def partly(self, sheet: str) -> bool:
        """Whether ``sheet`` is one agents are given only rows of."""
        return any(sheet in sheets for sheets in self.sheets)

    def rows(self, sheet: str, rows: list[tuple[int, list[str]]]) -> tuple[list[tuple[int, list[str]]], str]:
        """The rows of ``sheet`` agents are given, as ``(number, cells)``, and :data:`NOTE` for a sheet not given whole."""
        was = dict(rows)   # the file's own words: a rule that gives a cell's own words takes no other rule's change back
        for given in (sheets[sheet] for sheets in self.sheets if sheet in sheets):
            rows = [(n, [text if (new := given[n].get(i, own)) == own else new for i, (text, own) in enumerate(zip(cells, was[n]), 1)])
                    for n, cells in rows if n in given]
        return rows, NOTE if self.partly(sheet) else ""


CACHED = 256   # answers of own rules kept, each by all that it was made from


def own_rules(hub) -> list[tuple]:
    """``(action id, record type, field, action or None, version)`` of each own action in force that stands for a file where agents are
    concerned; ``action`` None: it cannot be read as it was approved, and agents are given none of such a file. Worked out once where
    definitions are read once (a request, a walk over many files)."""
    return hub._row_once(("own agent reads",), functools.partial(_own_rules, hub))


def _own_rules(hub) -> list[tuple]:
    out = []
    for row in hub.db.action_versions.find({"status": "active"}):
        source = row.get("source")
        try:   # by what the definition says once read, never by how its text spells it
            a = hub._worked_out(("parsed action", hub._sha(source)), functools.partial(actions.parse, source))
        except Exception:  # noqa: BLE001 - no longer read as an action: what it kept back stays kept back
            try:
                said = remarks.loads(source)
                if said.get("agent_reads"):
                    out.append((row["action_id"], str(said["record"]), str(said["agent_reads"]), None, row.get("version")))
            except Exception:  # noqa: BLE001
                log.warning("the action %s cannot be read, and what it kept from agents cannot be told", row["action_id"])
            continue
        if not a.agent_reads:
            continue
        try:
            hub._require_sealed("action", row)
            out.append((a.id, a.record, a.agent_reads, a, row["version"]))
        except Exception:  # noqa: BLE001 - changed behind Nova
            out.append((a.id, a.record, a.agent_reads, None, row.get("version")))
    # the organization's own first, then what came with a module (its id has a dot): where two reword one cell, the module's words are given
    return sorted(out, key=lambda r: ("." in r[0], r[0]))


def whole_again(hub, aid: str, new=None) -> str:
    """For whoever approves ``new`` in place of the action ``aid`` in force (None: its retirement): that agents get its file whole again, and
    which of them may open one today; "" where ``aid`` stands for no file, or ``new`` still stands for the same one."""
    rule = next((r for r in own_rules(hub) if r[0] == aid), None)
    if rule is None or (new is not None and (new.record, new.agent_reads) == (rule[1], rule[2])):
        return ""
    _, record, field, _, _ = rule
    rt = hub.record_type(record)
    f = rt.field(field) if rt is not None else None
    if f is None:
        return ""
    asked = [hub.member(m["_id"]) for m in hub.db.members.find({"kind": "agent", "status": "active"}, sort="_id")]
    may = []
    for t in hub.record_types():
        if not hub.is_a(t, record):
            continue
        for rec in hub.records.search(t, limit=None):
            if not asked:
                break
            for a in [x for v in schema.get(rec, f["path"]) for x in (v if isinstance(v, list) else [v]) if isinstance(x, dict) and x.get("blob")]:
                got = [m for m in asked if hub.may_read_file(m, f"{t}/{rec['id']}", a["blob"])]
                may += got
                asked = [m for m in asked if m not in got]
    who = ", ".join(sorted(m["name"] for m in may))
    stays = any(r[0] != aid and r[2] == field and (hub.is_a(r[1], record) or hub.is_a(record, r[1])) for r in own_rules(hub))
    return (f"agents get {f['label']} of {schema.mid_sentence(rt.plural)} whole again"
            + (", but for what another rule for that file keeps back of it" if stays else
               ", but for what a module's own rule keeps back of it" if getattr(hub.pack, "agent_reads", None) else "")
            + (f" (today {who} may open one, and will read all of it there)" if may else " (no agent may open one today)"))


def removal_words(hub, mid: str) -> list[str]:
    """For whoever asks for or approves the removal of the module ``mid``: :func:`whole_again` of each file one of its actions, or the
    organization's version of one, stands for."""
    part = next((m for m in (*hub.pack.modules, *hub.pack.connectors) if m.id == mid), None)
    return [said for r in own_rules(hub) if part is not None and replaced.brings(part, r[0]) and (said := whole_again(hub, r[0]))]


def filled_problems(hub, rt) -> list[str]:
    """Why a version of the type ``rt`` is refused: a text field of it, or of a type under it, would be filled with the words of a file that an
    action stands for (``from_file``), and an agent would read them whole there."""
    out = []
    for aid, record, field, a, _ in own_rules(hub):
        if not (rt.id == record or rt.is_a(record) or hub.is_a(record, rt.id)) or (f := rt.field(field)) is None:
            continue
        out += [f"field {g['name']}: from_file would write the words of {f['label']} here, and the action “{a.title if a else aid}” stands for "
                f"that file where agents are concerned" for g in rt.fields if g.get("from_file") == field]
    return out


def any_rules(hub) -> bool:
    """Whether any module or own action has a say in what agents are given of a file."""
    return bool(getattr(hub.pack, "agent_reads", None)) or bool(own_rules(hub))


def _holds(hub, rtype: str, rid: str, rec: dict, path: str, blob: str) -> bool:
    """Whether the field has the file, now or in an earlier version of the record."""
    def has(data):
        return any(isinstance(a, dict) and a.get("blob") == blob for v in schema.get(data, path) for a in (v if isinstance(v, list) else [v]))
    return has(rec) or any(has(v["data"]) for v in hub.db.record_versions.find({"type": rtype, "id": rid}, fields=["data"]))


def _own(hub, member: dict, ref: str, file: dict, data, rec: dict | None, rule: tuple) -> dict | None:
    """What one own rule says of ``file``: the sheets as a module's rule gives them, or None where it is not its business. Raises where
    that cannot be told."""
    aid, _, field, a, version = rule
    rtype, _, rid = ref.partition("/")
    rt = hub.record_type(rtype)
    f = rt.field(field) if rt is not None else None
    if a is None or rec is None or f is None:
        raise ValueError("the rule or its record cannot be read")
    if not _holds(hub, rtype, rid, rec, f["path"], file.get("blob")):
        return None
    if not hub.may_read_file(member, ref, file.get("blob")):   # asked as for the file itself: what is answered of it is the file's words
        raise ValueError("the agent may not open the file")
    face = hub.face_of(member, rec)
    read = {g["path"] for name in a.reads if (g := rt.field(name)) is not None}
    if visibility.withheld(face) or any(h["path"] in read for h in visibility.hidden_fields(hub, member, rt, where=rec)):
        raise ValueError("the agent may not read what the rule goes by")
    given = {"record": actions.given_as(hub, rt, ref, rec, a.reads), "params": coerce(a.params, {}), "settings": coerce(a.settings, {}),
             "organization": actions.organization_values(hub, a) if a.organization else {},
             "file": {"name": file.get("name") or "", "content_type": file.get("contentType") or ""}}
    given_bytes = data() if data else None   # (an open copy: other bytes than the kept file's, and another answer)
    key = hashlib.sha256(json.dumps([aid, version, hashlib.sha256(given_bytes).hexdigest() if data else file.get("blob"), given],
                                    sort_keys=True, default=str).encode()).hexdigest()
    kept = hub.__dict__.setdefault("_agent_reads", {})
    if key not in kept:
        sheets = None
        if filetext.is_workbook(given["file"]["name"], given["file"]["content_type"]):
            # (sheets that cannot be read raise: none of the file is given, whatever the code would answer)
            sheets = [{"name": name, "rows": [[n, cells] for n, cells in rows]}
                      for name, rows in filetext.numbered_sheets(given_bytes if data else hub.db.get_file(file["blob"])[0])]
        got = actions.run_sandboxed(a.code, {**given, "sheets": sheets})["output"]
        if not isinstance(got, dict) or set(got) != {"sheets"}:
            raise TypeError("an answer that is not {\"sheets\": ...}")
        out = got["sheets"]
        if out is not None:   # (the numbers are texts as they leave the sandbox)
            out = _checked({sheet: {int(n): {int(c): w for c, w in cells.items()} for n, cells in rows.items()} for sheet, rows in out.items()})
        if len(kept) >= CACHED:
            kept.clear()
        kept[key] = out
    return kept[key]


def of(hub, member: dict | None, ref: str, file: dict, data=None, rec: dict | None = None) -> Part | None:
    """The part of ``file``, held by the record ``ref``, that ``member`` is given: None, all of it, for anyone but an agent
    and for a file no module has a say in. ``data``: gives the bytes that are to be read, when they are not the kept file's; ``rec``: the
    record as it is stored, when the caller has it."""
    if (member or {}).get("kind") != "agent":
        return None
    asked = getattr(hub.pack, "agent_reads", None) or {}
    rtype = ref.partition("/")[0]
    own = [r for r in own_rules(hub) if hub.is_a(rtype, r[1])]
    if not asked and not own:
        return None
    rec = rec if rec is not None else hub.records.read(*ref.split("/", 1))
    # own rules first: where a module's has words for the same cell, its words are the ones given
    rules = [(actions.key_of(r[0]), functools.partial(_own, hub, member, ref, file, data, rec, r)) for r in own]
    rules += [(key, functools.partial(fn, hub, rec, file, data or (lambda: hub.db.get_file(file["blob"])[0]))) for key, fn in sorted(asked.items())]
    said, modules = [], False
    for key, ask in rules:
        try:
            got = ask()
            if got is not None:
                said.append(_checked(got))
                modules = modules or not key.startswith("own.")
        except Exception as exc:  # noqa: BLE001 - code of a module or of the organization: what it could not tell apart is not given
            log.warning("%s could not say what agents are given of a file of %s, so they are given none of it: %s", key, ref, type(exc).__name__)
            return Part([], nothing=True)
    return Part(said, own=not modules) if said else None


def _checked(got) -> dict:
    def number(n) -> bool:
        return isinstance(n, int) and not isinstance(n, bool) and n > 0
    if not isinstance(got, dict) or not all(
            isinstance(sheet, str) and isinstance(rows, dict) and all(
                number(n) and isinstance(cells, dict) and all(number(c) and isinstance(w, str) for c, w in cells.items())
                for n, cells in rows.items()) for sheet, rows in got.items()):
        raise TypeError("an answer that is not {sheet: {row number: {column number: words}}}")
    return got


def words(hub, part: Part | None, blob: str, data: bytes, name: str, content_type: str, read):
    """``Hub.file_words`` of a kept file for a reader who is given ``part`` of it (None: all): what ``read``
    (``filetext.text_of`` or ``blocks_of``) makes of that part, None when none of it is given."""
    if part is not None and part.nothing:
        return None
    return hub.file_words(blob, data, name, content_type, read if part is None else functools.partial(read, part=part))
