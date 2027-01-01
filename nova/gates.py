"""Gates: what has to hold before a record takes a way out of a state, kept as a library that workflows name.

A gate is a definition (``kind`` "gate" in ``Hub.KINDS``), proposed and approved like a skill. An edge of a workflow
lists the ones it asks, each with its settings:

    "gates": [{"gate": "in-group", "groups": ["reviewers"]},
              {"any": [{"gate": "named-in", "fields": ["keeper"]},
                       {"gate": "field-value", "field": "due", "is": "filled"}]}]

Every one of the list has to hold. ``any`` holds when one of its own does, ``all`` when each does, and they nest. (A
decision a person signs is work of the kind ``gate``: that is another thing.)

Work lists gates too: those of ``ON_WORK``, which say who may take it at all, so that nobody is given what they could not finish.

    "gates": [{"gate": "a-person"}, {"gate": "not-earlier", "work": ["write"], "wrote": true}]

Older definitions say the same in other words, and are read as gates (``of_work``, ``of_only_by``): a work's ``persons_only`` and
``not_by``, a move's ``only_by``. Its ``check`` is a condition with a message, as an organization's own gate is, and only there.

A gate is about the ``person`` who makes the move or about the ``record``, and names the record types it is for. What it
asks is a condition (``must``; one about a person says ``me``), code (``code``: a function of a module's ``GATES``, or
the core's own) or one of the organization's own actions (``action``, its id). Nova brings a few (``stock``:
``nova/base/gates/``), a module or an overlay brings its own (``gates/<id>.json``), and an organization proposes its own as a
condition or an action, with a message.

An action named by a gate only answers: ``{"ok": true}`` or ``{"ok": false, "message": "..."}``. It is run in the sandbox
(``nova/sandbox.py``) once as a record is moved, never to draw a page or a list, and writes, asks for and starts nothing
(``unfit``). It is given the record with the fields its ``reads`` names, without those whoever moves the record may not read
(``left_out`` names them). Whatever goes wrong refuses the move.

    {"id": "keeper-only", "title": "The person is the record's keeper", "about": "person", "types": ["Record"],
     "must": "record.keeper == me", "message": "Only its keeper may make this move."}

What is checked when a gate, or a workflow that names one, is proposed is here (``parse``, ``GatesMixin.gate_problems``), and
the one function that asks them (``GatesMixin.edge_refusal``), under every way a record is moved: work that is done and what
Nova goes on to by itself come to it through ``Engine._ask_edge`` and ``Engine._ask_answer``, a move by hand and any other
write of a record's state through ``GatesMixin.move_gates``. A gate only narrows: who may take a way out at all is its access
list's to say.

**A check that became a gate is never lost in between.** A record type's ``check`` is moving onto the ways out as gates. A version
of the type that no longer has it can be in force before the workflow that lists the gate is, and an organization may run a
workflow of its own. How it is known: an earlier version of the type (``type_versions``) had the check, the type no longer does,
and a gate, brought by a module or in the library, says the same code or condition (``GatesMixin.former_checks``). Then every move
whose way out lists no such gate, and every record made without one on the start, is still asked the check
(``GatesMixin.checks_unasked``): the gate or the check, never neither. A rule dropped with no gate to stand for it is gone.
"""

from __future__ import annotations

import contextlib
import contextvars
import copy
import difflib
import json
import re
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from pathlib import Path

from . import actions as actionsmod, context_actions
from . import acting, definitions, expr, person_paths, remarks, schema, visibility
from . import pack as packmod
from .db import utcnow
from .fields import ONCE, coerce
from .people import MEMBER_TYPE
from .states import ARRIVE, marked_states, ways
from .store import ASC, DESC, RUNS_NEWEST
from .workflows import NAMED_EDITORS, NAMED_MEMBERS, DefinitionError

ID = re.compile(r"[a-z][a-z0-9-]{0,47}")
NAME = re.compile(r"[a-z][a-z0-9_]{0,40}")
KEYS = {"id", "title", "summary", "about", "types", "settings", "must", "code", "action", "message"}
ABOUT = ("person", "record")
SETTING_KEYS = {"name", "label", "help", "type", "of", "many", "required", "choices"}
# what a setting names: a field of the record, a group, earlier work of the workflow, a state, a state of what the record is
# under, a plain value, a whole number, one of a list, or a yes or no
SETTING_TYPES = ("field", "group", "work", "state", "state_above", "value", "number", "choice", "yes")
GROUPS = ("any", "all")
ON_WORK = ("a-person", "not-earlier")   # the gates a piece of work lists: who may take it
READS_PEOPLE = ("named-in",)   # Nova's own whose code goes on from the record to whom it names (``people_named``): "reporter.manager"
MAX_DEPTH = 5   # how deep any and all may nest: more than anyone reads
STOCK_DIR = Path(__file__).with_name("base") / "gates"
MAX_SAID = 500   # of an action's words to whoever tries a move
NOT_MADE = "This check could not be made: "
# Nova's own that read what a record being made does not have yet (earlier work, its history, signatures, what is under it, leave to edit it)
NOT_AT_START = ("not-earlier", "been-in", "signed", "may", "only-nova", "under-finished")

_ANSWERED: contextvars.ContextVar[dict | None] = contextvars.ContextVar("gate_answers", default=None)
_QUIET: contextvars.ContextVar[tuple[bool, bool]] = contextvars.ContextVar("gates_quiet", default=(False, False))   # (not asked, untold)


@contextlib.contextmanager
def once():
    """One move: an action asked the same thing again inside it is not run again. Also a decorator."""
    if _ANSWERED.get() is not None:
        yield
        return
    token = _ANSWERED.set({})
    try:
        yield
    finally:
        _ANSWERED.reset(token)


@contextlib.contextmanager
def quietly(*, not_asked: bool = False):
    """What is moved here is reported for others to read (an import): an action's own words are not used. ``not_asked``: it is only
    tried out and undone (a dry run), so no action is run."""
    token = _QUIET.set((not_asked or _QUIET.get()[0], True))
    try:
        yield
    finally:
        _QUIET.reset(token)


def unfit(a, asker: str = "gate") -> str | None:
    """Why the action ``a`` cannot be what ``asker`` (a gate, a check) asks, or None: it only answers, and nothing fills an action's
    parameters. The one asker that may ask Nova while it runs is the note above a start's form (``"note"``): it is worked
    out for whoever opens the form, who alone is shown it."""
    if a.gives:
        return f"it gives a list, and a {asker} answers whether it may"
    if a.writes_any():
        return f"it writes ({a.writes_in_words()}), and a {asker} only answers"
    if a.fetches:
        return f"it fetches from the internet, and a {asker} only answers"
    if (a.asks or actionsmod.takes_nova(a.code)) and asker != "note":
        return f"it asks Nova for other things while it runs, and a {asker} is given only " + ("its record" if asker == "gate" else "what it checks")
    if need := [p["name"] for p in a.params if p.get("required") and p.get("default") is None]:
        return f"it takes {', '.join(need)}, which nothing gives it on a {asker}"
    return None


def answered(a, given: dict, version) -> tuple[bool, str | None]:
    """What an action that only answers said to ``given``: ``(True, None)`` for ``{"ok": true}``, ``(False, its words)`` for
    ``{"ok": false, "message": "..."}``, else :class:`NotAnswered` (why it did not answer). One form for every such action."""
    try:
        done = _ANSWERED.get()
        key = json.dumps([a.id, version, {k: v for k, v in given.items() if k != "now"}], sort_keys=True, default=str)
        answer = (done or {}).get(key)
        if answer is None:
            answer = actionsmod.run_sandboxed(a.code, given)["output"]
            if done is not None:
                done[key] = answer
    except actionsmod.ActionRefused as exc:
        late = any(w in str(exc) for w in ("ran longer than", "CPU or memory"))
        raise NotAnswered("its action ran out of time" if late else "its action failed") from None
    except Exception:  # noqa: BLE001 - what fails has not said yes
        raise NotAnswered("its action failed") from None
    return _yes_or_no(answer)


def _yes_or_no(answer: dict) -> tuple[bool, str | None]:
    if set(answer) == {"ok"} and answer["ok"] is True:
        return True, None
    said = answer.get("message")
    if set(answer) != {"ok", "message"} or answer["ok"] is not False or not isinstance(said, str) or not said.strip():
        raise NotAnswered("its action did not answer yes or no")
    return False, said.strip()


class NotAnswered(Exception):
    """An action asked for yes or no that did not say either."""


def _plain(v):
    """``v`` as an action is given it: what a message to it can hold."""
    if isinstance(v, dict):
        return {str(k): _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return v if v is None or isinstance(v, (str, int, float, bool, Decimal)) else str(v)


# what an action may be asked as a check: an agent's answer (a skill's ``check``), a workflow's start (``trigger.start_check``) and what
# is said above its form (``trigger.start_note_check``)
ANSWER, START, NOTE = "answer", "start", "note"
MAX_CHECK_SAID = 1000   # of a check's words to whoever it refuses


@dataclass
class Gate:
    id: str
    title: str
    about: str
    types: list[str]
    message: str
    summary: str = ""
    settings: list[dict] = field(default_factory=list)
    must: str | None = None
    code: str | None = None
    source: str = ""
    action: str | None = None   # the id of one of the organization's own actions


_STOCK: dict[str, Gate] | None = None


def stock() -> dict[str, Gate]:
    """The gates Nova brings, by id. Their ids are nobody else's to take."""
    global _STOCK
    if _STOCK is None:
        _STOCK = {g.id: g for g in (parse(remarks.read(p)) for p in definitions.files(STOCK_DIR))}
    return _STOCK


def parse(source: str, hub=None) -> Gate:
    """Read a gate's text. ``hub``: also check it against the organization (its types and fields, the code it names).
    Raises DefinitionError with every problem."""
    try:
        doc = remarks.loads(source)
    except remarks.TextError as exc:
        raise DefinitionError([f"The gate is {exc}"]) from None
    problems = _unknown(doc, KEYS, "")
    gid = doc.get("id")
    if not isinstance(gid, str) or not ID.fullmatch(gid) or gid == "new":
        problems.append("id: give the gate an id of lower-case letters, digits and dashes, up to 48 long (not 'new')")
        gid = ""
    elif hub is not None and gid in stock():
        problems.append(f"id: {gid!r} is one of Nova's own gates; give this one another id")
    for key, why in (("title", "say what has to hold, in a few words"),
                     ("message", "say why the move is refused, to whoever tries it")):
        if not isinstance(doc.get(key), str) or not doc[key].strip():
            problems.append(f"{key}: {why}")
    about = doc.get("about")
    if about not in ABOUT:
        problems.append("about: \"person\" (who makes the move) or \"record\" (what is moved)")
    types = doc.get("types")
    if not isinstance(types, list) or not types or not all(isinstance(t, str) and t for t in types):
        problems.append(f"types: the list of record types the gate is for (\"{schema.ROOT}\" for any)")
        types = []
    settings = _settings(doc.get("settings"), problems)
    must, code, action = doc.get("must"), doc.get("code"), doc.get("action")
    if sum(v is not None for v in (must, code, action)) != 1:
        problems.append("must, code or action: a gate asks a condition (must), names a module's function (code) or names one of the "
                        "organization's own actions (action), one of the three")
    if action is not None and (not isinstance(action, str) or not actionsmod.ID.fullmatch(action)):
        problems.append("action: the id of one of the organization's own actions")
    if must is not None:
        problems += _must_problems(must, about)
        if settings:
            problems.append("settings: a condition takes none; what differs from one workflow to another needs code, or a gate "
                            "for each")
    if code is not None and (not isinstance(code, str) or not code):
        problems.append("code: the name of a function in a module's GATES")
    g = Gate(id=gid, title=str(doc.get("title") or "").strip(), about=str(about), types=list(types),
             message=str(doc.get("message") or "").strip(), summary=str(doc.get("summary") or "").strip(), settings=settings,
             must=must if isinstance(must, str) else None, code=code if isinstance(code, str) else None, source=source,
             action=action if isinstance(action, str) else None)
    if hub is not None and not problems:
        for t in g.types:
            rt = schema.bases().get(t) or hub.record_type(t)
            if rt is None:
                near = difflib.get_close_matches(t, sorted(hub.type_ids()), n=1)
                problems.append(f"types: there is no record type {t!r}" + (f' (did you mean "{near[0]}"?)' if near else ""))
            else:
                problems += _reads_problems(hub, g, rt)
        if g.code and g.code not in {**(hub.pack.gates if hub.pack else {}), **(hub.pack.checks if hub.pack else {})}:
            problems.append(f"code: no module here brings {g.code!r} (GATES in its pack.py); an organization's own gate says a "
                            f"condition (must) or names an action of its own (action)")
        if g.action:
            problems += [f"action: {p}" for p in hub.gate_action_problems(g.action, g.types)]
    if problems:
        raise DefinitionError(problems)
    return g


def _unknown(table: dict, keys: set, where: str) -> list[str]:
    out = []
    for k in table:
        if k not in keys:
            near = difflib.get_close_matches(str(k), sorted(keys), n=1)
            out.append(f'{where}unknown key "{k}"' + (f' (did you mean "{near[0]}"?)' if near else ""))
    return out


def _settings(raw, problems: list[str]) -> list[dict]:
    """What an edge fills in for a gate that is code."""
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(s, dict) for s in raw):
        problems.append("settings: a list of tables, each with its name and type")
        return []
    out = []
    for s in raw:
        name = s.get("name")
        where = f"settings {name or len(out) + 1}: "
        problems += _unknown(s, SETTING_KEYS, where)
        if not isinstance(name, str) or not NAME.fullmatch(name) or name in ("gate", *GROUPS):
            problems.append(f"{where}name is lower-case letters, digits and _ (not gate, any or all)")
        elif name in [x["name"] for x in out]:
            problems.append(f"{where}named twice")
        if s.get("type") not in SETTING_TYPES:
            problems.append(f"{where}type is one of {', '.join(SETTING_TYPES)}")
        if s.get("type") == "choice" and not (isinstance(s.get("choices"), list) and s["choices"]):
            problems.append(f"{where}choices lists what a choice may be")
        of = s.get("of")
        if of is not None and not (s.get("type") == "field" and isinstance(of, list) and of and set(map(str, of)) <= schema.FIELD_TYPES):
            problems.append(f"{where}of is for a field: the list of kinds of field it may name")
        for k in ("many", "required"):
            if s.get(k) not in (None, True, False):
                problems.append(f"{where}{k} is true or false")
        out.append({**s, "name": str(name)})
    return out


def _must_problems(must, about) -> list[str]:
    """A gate's condition, by itself: it reads the record, today's date and, when it is about a person, ``me``."""
    if not isinstance(must, str) or not must.strip():
        return ["must: a condition over record, as record.keeper == me"]
    try:
        expr.check(must, reader=True)   # (it may say me; what lies anywhere under a place is for a view to ask)
        paths = expr.paths(must)
    except expr.ExprError as exc:
        return [f"must: {exc}"]
    problems = [f"must: it reads {p!r}; a gate reads record.<field>, run.today" + (", me and me.groups" if about == "person" else "")
                for p in dict.fromkeys(paths) if not (p.startswith("record.") or p in ("run.today", "me", "me.groups"))]
    says_me = any(p in ("me", "me.groups") for p in paths)
    if about == "record" and says_me:
        problems.append("must: me is who makes the move, and this gate is about the record: say \"about\": \"person\"")
    if about == "person" and not says_me:
        problems.append("must: it says nothing of the person (me, me.groups): say \"about\": \"record\"")
    return problems


def _reads_problems(hub, g: Gate, rt) -> list[str]:
    """The fields a gate's condition reads that records of ``rt``, or of the people they name, do not have."""
    if not g.must:
        return []
    have = {f["name"] for f in rt.fields} | rt.top_keys()
    read = [p[7:] for p in expr.paths(g.must) if p.startswith("record.")]
    return [f"must: {schema.a_an(rt.label)} has no field {n!r}"
            + (f' (did you mean "{near[0]}"?)' if (near := difflib.get_close_matches(n, sorted(have), n=1)) else "")
            for n in dict.fromkeys(p.split(".")[0] for p in read if not person_paths.reaches(rt, p)) if n not in have] + \
        [f"must: record.{p}: {why}" for p in dict.fromkeys(read) if (why := person_paths.problem(hub, rt, p))]


# ------------------------------------------------------------------------------------------------ the gates of an edge
def shape_problems(raw, where: str, depth: int = 0) -> list[str]:
    """What is wrong with how an edge's ``gates`` are written, whatever gates there are."""
    if not isinstance(raw, list) or not raw or not all(isinstance(x, dict) for x in raw):
        return [f"{where}: a list of gates, each as {{\"gate\": \"<id>\"}} with its settings, or as {{\"any\": [...]}} or "
                f"{{\"all\": [...]}}"]
    if depth > MAX_DEPTH:
        return [f"{where}: any and all nest at most {MAX_DEPTH} deep"]
    out = []
    for x in raw:
        group = [k for k in GROUPS if k in x]
        if group:
            if len(x) > 1:
                out.append(f"{where}: {group[0]} stands alone: {{\"{group[0]}\": [...]}}")
            for k in group:
                out += shape_problems(x[k], f"{where}: {k}", depth + 1)
        elif not isinstance(x.get("gate"), str) or not x["gate"]:
            out.append(f"{where}: each names its gate ({{\"gate\": \"<id>\"}}), or is an any or an all")
    return out


def each(raw):
    """Every gate an edge names (``{"gate": id, <settings>}``), however deep in its groups."""
    for x in raw or []:
        inner = next((x[k] for k in GROUPS if k in x), None)
        if inner is None:
            yield x
        else:
            yield from each(inner)


def together(raw, all_hold: bool = True):
    """Every list in an edge's gates of which all must hold: the edge's own, and each ``all``, however deep."""
    if all_hold:
        yield raw
    for x in raw:
        for k in GROUPS:
            if k in x:
                yield from together(x[k], k == "all")


def entered(shape: dict) -> list[dict]:
    """Everywhere a workflow lists gates on a way: its start and its ways out."""
    return [*([shape["start"]] if shape.get("start") else []), *ways(shape)]


def named_in(wf) -> set[str]:
    """The ids of the gates a workflow names, on its start, on its ways out and on its work."""
    return {x["gate"] for e in entered(wf.shape or {}) for x in each(e.get("gates"))} | {x["gate"] for s in wf.steps for x in s.gates}


# ------------------------------------------------------------------------------ work's gates, and what says the same in older words
def work_problems(w: dict, where: str) -> list[str]:
    """What is wrong with how a piece of work lists its ``gates``."""
    if w.get("kind", "task") not in ("task", "gate"):
        return [f"{where}: gates say who may take a piece of work, and nobody takes this one: Nova does it"]
    wrong = shape_problems(w["gates"], f"{where}: gates") or [
        f"{where}: gates: not-earlier: fields: {_not_its_own(n, 'the record')}" for x in w["gates"] if x.get("gate") == "not-earlier"
        for n in (x["fields"] if isinstance(x.get("fields"), list) else []) if isinstance(n, str) and "." in n]
    return wrong or [f"{where}: gates: work lists {' and '.join(ON_WORK)}, which say who may take it; put "
                     f"{'any and all' if 'gate' not in x else x['gate']} on its ways out" for x in w["gates"] if x.get("gate") not in ON_WORK]


def of_work(w: dict) -> list[dict]:
    """The gates of a piece of work as written, its older keys read as gates: ``persons_only`` is a-person, ``not_by`` not-earlier."""
    out = [x for x in w.get("gates") or [] if isinstance(x, dict)]
    did: dict = {}
    for n in w.get("not_by") or []:
        n = str(n)
        if n == "run":
            did["started"] = True
        elif n == "record.editors":
            did["wrote"] = True
        elif m := NAMED_EDITORS.fullmatch(n):
            did.setdefault("wrote_in", []).append(m.group(1))
        elif m := NAMED_MEMBERS.fullmatch(n):
            did.setdefault("fields", []).append(m.group(1))
        else:
            did.setdefault("work", []).append(n)
    return ([{"gate": "a-person"}] if w.get("persons_only") else []) + out + ([{"gate": "not-earlier", **did}] if did else [])


def kept_off(x: dict) -> list[str]:
    """Who a not-earlier gate keeps back, by the names ``Hub.not_by_refusal`` and ``Engine.not_by_bar`` judge."""
    many = lambda k: [str(n) for n in x.get(k) or []] if isinstance(x.get(k), list) else []  # noqa: E731
    return [*(["run"] if x.get("started") is True else []), *(["record.editors"] if x.get("wrote") is True else []),
            *(f"record.{f}" for f in many("fields")), *(f"record.{f}.editors" for f in many("wrote_in")), *many("work")]


def who_takes(w: dict) -> dict:
    """What a work's gates say of its step, for the engine: whether only a person takes it, and who is kept off it."""
    listed = [x for x in w.get("gates") or [] if isinstance(x, dict)]
    off = [n for x in listed if x.get("gate") == "not-earlier" for n in kept_off(x)]
    return {**({"persons_only": True} if any(x.get("gate") == "a-person" for x in listed) else {}),
            **({"not_by": list(dict.fromkeys([*(w.get("not_by") or []), *off]))} if off else {})}


def of_only_by(by: dict, *late: str) -> dict:
    """A move's ``only_by`` as gates: named in one of its fields, or in one of its groups. ``late``: the escalation group, where it
    names that."""
    groups = list(dict.fromkeys([*by["roles"], *late]))
    return {"any": [*([{"gate": "named-in", "fields": list(by["fields"])}] if by["fields"] else []),
                    *([{"gate": "in-group", "groups": groups}] if groups else [])]}


class GatesMixin:
    """The library, on the Hub."""

    def gate(self, gid: str) -> Gate | None:
        """The gate in force, Nova's own or one here."""
        return stock().get(gid) or self._def_get("gate", gid)

    def gates_now(self) -> dict[str, Gate]:
        """Every gate a workflow may name, by id."""
        return {**{g: d for g in self._def_ids("gate") if (d := self._def_get("gate", g))}, **stock()}

    # -------------------------------------------------------------------------------------------- a module's gate, and one's own
    def module_gate(self, gid: str) -> Gate | None:
        """The gate a module ships under ``gid``, where it asks a function of the module's: an organization's version of it (a condition,
        or an action of its own) stands in for that function. None for any other gate."""
        parts = (*self.pack.modules, *self.pack.connectors) if self.pack else ()
        source = next((s for part in parts if (s := part.gate_sources.get(gid)) is not None), None)
        if source is None:
            return None
        try:
            g = parse(source)
        except DefinitionError:
            return None
        return g if g.code else None

    def module_gate_code(self, gid: str):
        """The module's function :meth:`module_gate` names, or None where it is not running."""
        g = self.module_gate(gid)
        return (self.pack.gates.get(g.code) or self.pack.checks.get(g.code)) if g else None

    def try_gate(self, member: dict, gid: str, version: int, record: str) -> dict:
        """What the module's gate and the proposed version ``version`` of it each say of a record ``member`` may open: ``{"ref",
        "theirs", "yours"}``, each the words it refuses with, or None where it lets. Where the version asks about a field ``member``
        may not read there, it isn't asked: ``unseen`` says so, in the place of ``yours``. Nothing is written. A policy owner's, as
        trying an action is."""
        from . import replaced
        from .hub import Denied, Invalid
        if not replaced.may_try(self, member):
            raise Denied("trying what nobody has approved yet is for a policy owner")
        row = self.db.gate_versions.find_one({"gate_id": gid, "version": version, "status": "proposed"})
        shipped = self.module_gate(gid)
        if row is None or shipped is None:
            raise Invalid("there is no version of a module's gate waiting to try here")
        yours = parse(row["source"])
        ref, shown = replaced.record_of(self, member, record, yours.types)
        rec = self.records.read(*ref.split("/", 1))   # (as a move reads it: each gate is given what it would be then)
        rt = self.record_type(ref.split("/", 1)[0])
        q = _Asked(self, member, None, ref, rt, rec, rec, None, frozenset(), person_paths.People(self))
        said = lambda g: (r := self._ask_gate(q, g, {"gate": gid})) and r.words  # noqa: E731
        if unseen := self._not_theirs_to_try(member, rt, yours, rec, shown):
            return {"ref": ref, "theirs": said(shipped), "unseen": unseen}
        return {"ref": ref, "theirs": said(shipped), "yours": said(yours)}

    def _not_theirs_to_try(self, member: dict, rt, g: Gate, rec: dict, shown: dict) -> str | None:
        """Why ``member`` does not get to ask ``g`` of this record: it asks about a field they may not read there, on the record
        (``shown``: as they read it) or on a person it names, so its answer would tell them of it. In doubt it does."""
        read = [p.removeprefix("record.") for p in expr.paths(g.must or "true") if p == "record" or p.startswith("record.")]
        if g.action:
            try:
                read += self.action(g.action)[0].reads
            except Exception:  # noqa: BLE001 - none to read: asking it says it isn't running
                pass
        sees, members = visibility.sees(self, member, rt, where=rec), person_paths.members_type(self.record_type)
        kept = lambda t: {f["name"] for f in self.fields_not_named(member, t)}  # noqa: E731
        no = lambda what: f"It asks about {what}, which you may not read here: somebody who may read it can try it."  # noqa: E731
        unnamed = "It asks about a field you may not read here: somebody who may read it can try it."
        for p in dict.fromkeys(read):
            head = p.split(".")[0]
            if person_paths.reaches(rt, p):
                try:
                    through = person_paths.steps(self, rt, p, apart=True)
                except ValueError:
                    return unnamed
                own, beyond = [f for f in through[:1] if f not in person_paths.EVERY], through[1:]
            else:
                f = rt.field(head)
                own, beyond = visibility.fields_at(rt, f["path"] if f else head), []
                if not own and head not in rt.top_keys():
                    return unnamed
            for f in own:
                if not sees(f) or list(schema.get(rec, f["path"])) != list(schema.get(shown, f["path"])):
                    return unnamed if f["name"] in kept(rt) else no(f"the {schema.mid_sentence(f['label'])}")
            theirs = visibility.sees(self, member, members) if beyond else None
            for n, f in enumerate(beyond, 2):
                if not theirs(f):
                    return unnamed if f["name"] in kept(members) else no(person_paths.said(through[:n]))
        return None

    def gate_problems(self, wf) -> list[str]:
        """What is wrong with the gates a workflow's edges name: each is in force and is for its record type, its settings
        say what the workflow has, and one about a person is on a way out that a person takes. Each says which edge."""
        shape = wf.shape or {}
        edges = [e for e in entered(shape) if e.get("gates")]
        works = [s for s in wf.steps if s.own_gates]
        if not edges and not works:
            return []
        rt = self.record_type(wf.record) if wf.record else None
        if rt is None:
            return []   # refused already: a state of a workflow is a state of its record
        # nobody makes the move out of a state Nova works alone, or whose last piece, of those done in order, is Nova's
        automated = {s["id"] for s in shape.get("states") or [] if s.get("automated") or
                     s.get("in_order") and s["work"] and getattr(wf.step(s["work"][-1]), "kind", "") in ("automation", "wait")}
        out = []
        for s in works:   # which gates they may be is checked as the workflow is read (``work_problems``)
            out += [f"step {s.id}: gate {x['gate']}: {p}" for x in s.own_gates
                    for p in self._setting_problems(self.gate(x["gate"]), x, wf, rt, {"from": None, "work": s.id})]
        for e in edges:
            for listed in together(e["gates"]):   # what keeps everybody's hands off never holds beside what asks who makes the move
                about = {x["gate"]: self.gate(x["gate"]) for x in listed if "gate" in x}
                person = next((gid for gid, g in about.items() if g is not None and g.about == "person"), None)
                if ONLY_NOVA in about and person:
                    out.append(f"edge {e['id']}: gates: {ONLY_NOVA} leaves the move to nobody, and {person} asks who makes it: the two never "
                               f"hold together")
            for x in each(e["gates"]):
                start = e["from"] is None
                where = f"{'start' if start else 'edge ' + e['id']}: gate {x['gate']}"
                g = self.gate(x["gate"])
                if g is None:
                    near = difflib.get_close_matches(x["gate"], sorted(self.gates_now()), n=1)
                    out.append(f"edge {e['id']}: there is no gate {x['gate']!r}" + (f' (did you mean "{near[0]}"?)' if near else ""))
                    continue
                if not any(self.is_a(wf.record, t) for t in g.types):
                    out.append(f"{where}: it is for {', '.join(g.types)}, and this workflow is about {wf.record}")
                    continue
                if g.about == "person" and e["from"] in automated:
                    out.append(f"{where}: it asks about the person who makes the move, and nobody does: Nova takes this way out by itself")
                if start and g.id in NOT_AT_START:
                    out.append(f"{where}: it reads what a record being made does not have yet")
                    continue
                if start and g.code == "field-value" and x.get("is") == "changed":
                    out.append(f"{where}: a record being made has changed nothing")
                if start and g.about == "person" and (wf.makes or wf.new_record or rt.made_by):
                    out.append(f"{where}: it asks about the person who makes the record, and here Nova makes it")
                out += [f"{where}: {p}" for p in [*_reads_problems(self, g, rt), *self._setting_problems(g, x, wf, rt, e)]]
        return list(dict.fromkeys(out))

    def after_gate_notes(self, wf) -> list[str]:
        """For whoever approves a workflow: where what a gate has checked of the record can still be changed, a line for each way in
        whose state after it lets the record be edited."""
        rt = self.record_type(wf.record) if wf.record else None
        if rt is None:
            return []
        shape, notes = wf.shape or {}, []
        labels = {s["id"]: s.get("label") or s["id"] for s in shape.get("states") or []}
        kept = {(rt.lifecycle or {}).get("path"), (rt.number or {}).get("field")}
        for e in entered(shape):
            to = e.get("to")
            if not to or not editable(rt, to, shape):
                continue
            where = f"After “{e['label']}” the record can still be changed in “{labels.get(to, to)}”"
            for x in each(e.get("gates")):
                g = self.gate(x["gate"])
                if g is None or g.about != "record":
                    continue
                if g.id in stock():
                    names = [x[s["name"]] for s in g.settings if s["type"] == "field" and isinstance(x.get(s["name"]), str)]
                elif g.must:
                    names = [p.split(".")[1] for p in expr.paths(g.must) if p.startswith("record.")]
                else:
                    notes.append(f"{where}, and what “{g.title}” reads isn't known.")
                    continue
                fields = [f["label"] for n in dict.fromkeys(names) if (f := rt.field(n.split(".")[0])) and f["path"] not in kept]
                if fields:
                    notes.append(f"{where}, so what “{g.title}” checked there can too: {', '.join(fields)}.")
        return list(dict.fromkeys(notes))

    def gate_action_problems(self, aid: str, types: list[str], a=None) -> list[str]:
        """Why the action ``aid`` cannot be what a gate for the record types ``types`` asks. ``a``: a version of it not in force yet."""
        from .hub import NotFound
        if "." in aid:
            return [f"{aid} is a module's: a module's gate names a function (code)"]
        if a is None:
            try:
                a = self.action(aid)[0]
            except NotFound:
                return [f"there is no action {aid!r} in force: approve it first"]
        why = unfit(a)
        others = [t for t in types if not self.is_a(t, a.record)]
        return ([f"{aid} cannot be a gate: {why}"] if why else []) + \
            ([f"{aid} works on {a.record}, and the gate is for {', '.join(others)}"] if others else [])

    def gates_asking(self, aid: str) -> list[Gate]:
        """The gates in force that name the action ``aid``."""
        return [g for i in self._def_ids("gate") if (g := self._def_get("gate", i)) is not None and g.action == aid]

    def _setting_problems(self, g: Gate, x: dict, wf, rt, edge: dict) -> list[str]:
        known = {s["name"]: s for s in g.settings}
        out = []
        for k in x:
            if k != "gate" and k not in known:
                near = difflib.get_close_matches(str(k), sorted(known), n=1)
                out.append(f"it has no setting {k!r}" + (f' (did you mean "{near[0]}"?)' if near else ""))
        for s in g.settings:
            v = x.get(s["name"])
            if v in (None, "", []):
                if s.get("required"):
                    out.append(f"{s['name']}: say {_asked_for(s)}")
                continue
            if s.get("many") and not isinstance(v, list):
                out.append(f"{s['name']}: a list ({_asked_for(s)})")
                continue
            for one in v if s.get("many") else [v]:
                why = self._setting_problem(s, one, wf, rt, edge, reach=g.id in READS_PEOPLE)
                if why:
                    out.append(f"{s['name']}: {why}")
        return out or (_CROSS[g.code](x, rt, edge, wf) if g.id in stock() and g.code in _CROSS else [])

    def _setting_problem(self, s: dict, v, wf, rt, edge: dict, reach: bool = False) -> str | None:
        """``reach``: where a person is asked for, one reached through the record may be named (``reporter.manager``): only for a gate
        whose code reads one. Any other is given the name as it is written, and reads the record's own fields."""
        kind = s["type"]
        if kind == "yes":
            return None if isinstance(v, bool) else "true or false"
        if kind == "choice":
            return None if v in s["choices"] else f"one of {', '.join(map(str, s['choices']))}, not {v!r}"
        if kind == "value":
            return None if isinstance(v, (str, int, float)) else "one plain value: text, a number, or yes or no"
        if kind == "number":
            return None if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else f"a whole number, not {v!r}"
        if not isinstance(v, str):
            return f"{_asked_for(s)}, not {v!r}"
        if kind == "field":
            f = rt.field(v)
            if f is None and "member" in (s.get("of") or ()) and person_paths.reaches(rt, v):
                return person_paths.problem(self, rt, v, person=True) if reach else _not_its_own(v, schema.a_an(rt.label))
            if f is None:
                near = difflib.get_close_matches(v, [y["name"] for y in rt.fields], n=1)
                return f"{schema.a_an(rt.label)} has no field {v!r}" + (f' (did you mean "{near[0]}"?)' if near else "")
            if "*" in f["path"]:
                return f"{v} is inside a table: name a field of the record itself"
            if s.get("of") and f["type"] not in s["of"]:
                words = " or ".join(schema.FIELD_TYPE_WORDS[t].lower() for t in s["of"])
                return f"{v} holds {schema.FIELD_TYPE_WORDS[f['type']].lower()}, and this asks for {words}"
            return None
        if kind == "group":
            known = self.pack.role_ids() if self.pack else set()
            return None if v in known else f"there is no group {v!r} (groups: {', '.join(sorted(known))})"
        if kind == "state":
            known = [y["id"] for y in (wf.shape or {}).get("states") or []] + rt.states()
            return None if v in known else f"there is no state {v!r} (states: {', '.join(dict.fromkeys(known))})"
        if kind == "state_above":
            known = self.states_above(rt)
            return None if v in known else f"there is no state {v!r} (states: {', '.join(known)})" if known else \
                f"{schema.a_an(rt.label)} is never under another record that goes through states"
        if v == edge.get("work"):
            return f"{v} is this work itself; name earlier work"
        step = next((y for y in wf.steps if y.id == v), None)   # work
        if step is None or not step.at_state or step.kind not in ("task", "gate"):
            people = [y.id for y in wf.steps if y.at_state and y.at_state != edge["from"] and y.kind in ("task", "gate")]
            return f"there is no work {v!r} that someone does (work: {', '.join(people) or 'none before this'})"
        if step.at_state == edge["from"]:
            return f"{v} is the work this way out finishes: whoever does it is who makes the move; name earlier work"
        return None

    def states_above(self, rt) -> dict[str, str]:
        """The states of the types a record of ``rt`` may be directly under (``above``), each with its label."""
        out = {}
        up = rt.field(rt.parent) if rt.parent else None
        for t in dict.fromkeys(self.concrete([*(up["target"] if up else ()), *(rt.owner["target"] if rt.owner else ())])):
            over = self.record_type(t)
            wf = self._own_workflow(over) if over is not None and over.lifecycle else None
            out.update({s["id"]: s.get("label") or s["id"] for s in ((wf.shape or {}).get("states") or [] if wf else ())})
            out.update({s: over.state_label(s) for s in (over.states() if over is not None and over.lifecycle else ())})
        return out

    def above(self, rt, rec: dict) -> tuple[str | None, dict | None]:
        """The record ``rec`` is directly under, as ``(ref, record)``: the one its place in its tree is under, else the one that owns
        it; ``(None, None)`` at the top."""
        up = self.resolve_record(self.parent_of(rt, rec)) if self.parent_of(rt, rec) else (None, None)
        return up if up[1] is not None else self._owner_record(rec, rt)

    # ------------------------------------------------------------------------------------ an organization's own types, at the upgrade
    CHECKS_UPGRADE = "nova-checks-as-gates"
    CHECKS_DONE = "checks_as_gates"   # setting: it has been looked at once, at the first start of a Nova that has it

    def modules_checks(self) -> list[str]:
        """The checks on the type of a module's type in force (one the organization added to it, or the module's own), in words: a
        module's type is not rewritten, so they stay."""
        out = []
        for row in self.db.type_versions.find({"status": "active", "module": {"$nin": ["", None]}}, fields=["type_id", "source"],
                                              sort=[("type_id", ASC)]):
            try:
                out += [f"{row['type_id']}: {c.get('message') or c.get('code')} (a module's type, which stays as it is)"
                        for c in remarks.loads(row["source"]).get("check") or []]
            except (remarks.TextError, AttributeError, TypeError):
                continue
        return out

    def own_checked_types(self) -> list[str]:
        """The types made in this organization (no module's) whose text has a check, on the type or on a move."""
        out = []
        for row in self.db.type_versions.find({"status": "active", "module": {"$in": ["", None]}}, fields=["type_id", "source"]):
            try:
                doc = remarks.loads(row["source"])
                if doc.get("check") or any(t.get("check") for t in (doc.get("lifecycle") or {}).get("transition") or []):
                    out.append(row["type_id"])
            except (remarks.TextError, AttributeError, TypeError):
                continue
        return sorted(out)

    def move_own_checks(self, actor: dict) -> dict:
        """Each check of an organization's own type, as a gate on the start of its workflow and on every way out of a state in which
        a record can be edited (``gates_of_checks``): the gates, then the workflow that lists them, then the type without the check.
        What can't be written so stays as it is and is named: ``{"moved": words, "left": words}``."""
        moved, left = [], self.modules_checks()
        root = None
        for tid in self.own_checked_types():
            rt, row = self.record_type(tid), self._active_row("type", tid)
            if rt is None or row is None:
                continue
            try:
                doc = json.loads(row["source"])
            except ValueError:
                left.append(f"{tid}: its text is written the old way, so its checks stay")
                continue
            left += [f"{tid}: the check of the move to {t.get('to')!r} stays on the move" for t in
                     (doc.get("lifecycle") or {}).get("transition") or [] if t.get("check")]
            own = rt.checks[-len(doc["check"]):] if doc.get("check") else []
            if not own:
                continue
            said = [f"{tid}: {c['message']}" for c in own]
            wf = self._own_workflow(rt) if rt.lifecycle else None
            wrow = self._active_row("workflow", wf.id) if wf is not None else None
            if wrow is None or wrow.get("module") or wf.record != tid:
                left += [f"{m} (it has no workflow of its own to list a gate on)" for m in said]
                continue
            alone = copy.copy(rt)
            alone.checks = own
            made, listed = gates_of_checks(alone, wf)
            number = lambda gid: int(re.search(r"-check-(\d+)", gid).group(1)) - 1  # noqa: E731
            bad = set()
            for gid, g in made.items():
                try:
                    if self.gate(gid) is not None:
                        raise DefinitionError([f"there is a gate {gid} already"])
                    parse(json.dumps(g), self)
                except DefinitionError:
                    bad.add(number(gid))
            bad |= {n for n in range(len(own)) if not any(number(x["gate"]) == n for xs in listed.values() for x in xs)}
            try:
                flow = json.loads(wrow["source"])
                places = {e["id"]: e for e in flow.get("edge") or []}
                places["start"] = flow.get("start")
                for where, xs in listed.items():
                    if xs := [x for x in xs if number(x["gate"]) not in bad]:
                        places[where]["gates"] = [*xs, *(places[where].get("gates") or [])]
            except (ValueError, KeyError, TypeError):
                bad = set(range(len(own)))
            left += [f"{said[n]} (it can't be written as a gate)" for n in sorted(bad)]
            if len(bad) == len(own):
                continue
            if root is None:
                root = self.track.append(actor, "organization.checks_to_gates", f"organization:{self.pack.id}", data={})
            why = "Its record type's checks are gates on its ways out"
            for gid, g in made.items():
                if number(gid) not in bad:
                    self._put_version(actor, "gate", gid, json.dumps(g, indent=2), why, "", root, "gate.upgraded")
            text = json.dumps(flow, indent=2)
            self._put_version(actor, "workflow", wf.id, text, why, "", root, "workflow.upgraded")
            kept = [c for n, c in enumerate(doc["check"]) if n in bad]
            doc.pop("check")
            if kept:
                doc["check"] = kept
            self._put_version(actor, "type", tid, json.dumps(doc, indent=2), "Its checks are gates of its workflow", "", root, "type.upgraded")
            moved += [said[n] for n in range(len(own)) if n not in bad]
        self.db.set_setting(self.CHECKS_DONE, True)
        return {"moved": "; ".join(moved), "left": "; ".join(left)}   # (in words: the track counts a list)

    # -------------------------------------------------------------------------------------------- asking them
    def edge_refusal(self, who: dict | None, wf, edge: dict, ref: str, before: dict, after: dict, run: dict | None = None,
                     given=(), *, offer: bool = False, told: bool = True, signing: str | None = None) -> Refusal | None:
        """Why the gates of ``edge``, a way out in the workflow ``wf``, keep the record ``ref`` from taking it now, or None.
        The one place a gate is asked, whoever moves the record and however. ``who``: the member whose act sets the move
        going; None, or Nova's own automation, when nobody's does: a gate about a person then refuses. ``before``: the record
        as it stands, ``after``: with what the move writes. ``given``: the fields a form still asks for: a gate that reads
        one is not judged before it is answered (what is offered, never the move itself). ``offer``: it is only what a page or a
        list offers, so no action is run: its gate is asked when the move is made. ``told``: the refusal goes to whoever moves the
        record and nowhere it is kept, so an action's own words may be in it."""
        rt = self.record_type(ref.split("/", 1)[0])
        start = edge.get("from", "") is None
        unasked = self.checks_unasked(rt, edge.get("gates"), before, after, start)
        if not edge.get("gates") and not unasked:
            return None
        who = None if (who or {}).get("kind") in (None, "automation") else who
        esc = self.organization.get("escalation_role") if edge.get("escalation") else None
        q = _Asked(self, who, wf, ref, rt, before, after, run, frozenset(given), person_paths.People(self), offer=offer, told=told,
                   start=start, signing=signing, escalated=bool(who and esc and esc in self.roles_of(who["id"])))
        no = [r for r in (self._all_hold(q, edge.get("gates") or []), *(self._ask_gate(q, g, x) for g, x in unasked)) if r is not None]
        return _all_of(no) if no else None

    # -------------------------------------------------------------------------------------------- checks that became gates
    def former_checks(self, rt) -> list[tuple[dict, tuple | None]]:
        """The checks an earlier version of ``rt`` (or of a type above it) had, that it no longer has and a gate stands for: each as
        ``(check, None)`` for one of the type's own, or ``(check, (states it moved from, state it led to))`` for one of a move."""
        if rt is None or getattr(self, "_upgrading", False):
            return []
        key = ("former-checks", rt.id, rt.chain)
        if (got := self._defs.get(key)) is None:
            got = self._defs[key] = self._former_checks(rt)
        return got

    def _former_checks(self, rt) -> list[tuple[dict, tuple | None]]:
        stands = None
        moves = (rt.lifecycle or {}).get("transition") or []
        kept = {(None, _said(c)) for c in rt.checks} | {(t["to"], _said(c)) for t in moves for c in t.get("check") or []}
        found: dict = {}
        for tid in dict.fromkeys((*reversed(rt.ancestors), rt.id)):
            for row in self.db.type_versions.find({"type_id": tid, "status": {"$in": ["active", "retired"]}},
                                                  sort=[("version", DESC)], fields=["source"]):
                try:
                    doc = remarks.loads(row["source"])
                    had = [(c, None) for c in doc.get("check") or []]
                    for t in (doc.get("lifecycle") or {}).get("transition") or []:
                        froms = t.get("from") if isinstance(t.get("from"), list) else [t.get("from")]
                        had += [(c, (tuple(froms), t.get("to"))) for c in t.get("check") or []]
                except (remarks.TextError, AttributeError, TypeError):
                    continue
                for c, move in had:
                    said = _said(c)
                    if (move and move[1], said) in kept or (move and move[1], said) in found:
                        continue
                    stands = self._gate_rules(rt) if stands is None else stands
                    if said in stands:
                        found[move and move[1], said] = (c, move)
        return list(found.values())

    def _gate_rules(self, rt) -> set:
        """What the gates for ``rt``, brought by a module or ever in the library, say: ``("code", name)`` or ``("must", condition)``."""
        texts = [*(self.pack.gate_sources.values() if self.pack else ()),
                 *(row["source"] for row in self.db.gate_versions.find({}, fields=["source"]))]
        out = set()
        for text in texts:
            try:
                doc = remarks.loads(text)
                if any(self.is_a(rt.id, t) for t in doc.get("types") or []):
                    out |= {(k, doc[k]) for k in ("code", "must") if doc.get(k)}
            except (remarks.TextError, AttributeError, TypeError):
                continue
        return out

    def checks_unasked(self, rt, listed: list | None, before: dict, after: dict, start: bool) -> list[tuple[Gate, dict]]:
        """The former checks of ``rt`` that this move (or, ``start``, this new record) has to be asked and that no gate in ``listed``
        asks, each as a gate and its settings."""
        former = self.former_checks(rt)
        if not former:
            return []
        old, new = (None, None) if start or not rt.lifecycle else (rt.state_of(before), rt.state_of(after))
        if not start and old == new:
            return []
        asked = {(k, getattr(g, k)) for x in each(listed) if (g := self._gate_to_ask(x["gate"])) is not None
                 for k in ("code", "must") if getattr(g, k)}
        # the organization's version of a module's gate stands for what the module's does: a former check of that is not asked beside it
        asked |= {("code", g.code) for x in each(listed) if (g := self.module_gate(x["gate"])) is not None}
        # a move's own check that names the same code asks it: not twice
        if not start:
            t = rt.transition(old, new)
            asked |= {_said(c) for c in (t or {}).get("check") or []}
        out = []
        for n, (c, move) in enumerate(former):
            if move and (start or old not in move[0] or new != move[1]) or _said(c) in asked:
                continue
            message = c.get("message") or f"the {schema.mid_sentence(rt.label)} has to pass its check"
            kind, rule = _said(c)
            g = Gate(id=f"former-check-{n}", title=message.rstrip("."), about="record", types=[rt.id], message=message,
                     **{kind: rule})
            out.append((g, {"gate": g.id, **({"when": c["when"]} if kind == "code" and c.get("when") else {})}))
        return out

    def gate_holds(self, member: dict, rt, x: dict, rec: dict) -> bool:
        """Whether a gate about a person, in no workflow (a move's ``only_by``), holds for ``member`` and the record as it stands."""
        return self._holds(_Asked(self, member, None, f"{rt.id}/{rec.get('id')}", rt, rec, rec, None, frozenset(), person_paths.People(self)), x) is None

    def _all_hold(self, q: _Asked, listed: list) -> Refusal | None:
        no = [r for x in listed if (r := self._holds(q, x)) is not None]
        no = [r for r in no if r.never] or no   # what is about the person comes first: the rest is not theirs to mend
        return _all_of(no) if no else None

    def _holds(self, q: _Asked, x: dict) -> Refusal | None:
        if "all" in x:
            return self._all_hold(q, x["all"])
        if "any" in x:
            no = [self._holds(q, y) for y in x["any"]]
            if None in no:
                return None
            words = list(dict.fromkeys(r.words for r in no))
            return _with_records(Refusal(("either " if len(words) > 1 else "") + ", or ".join(words), all(r.never for r in no)), no)
        g = self._gate_to_ask(x["gate"])
        if g is None:   # never a pass: what cannot be asked has not been answered
            return Refusal(f"the gate {x['gate']!r} on it cannot be asked now")
        return self._ask_gate(q, g, x)

    def _ask_gate(self, q: _Asked, g: Gate, x: dict) -> Refusal | None:
        if g.about == "person" and q.who is None:
            return Refusal(f"{schema.mid_sentence(g.title)}: nobody is making this move, so that cannot be asked")
        reads = {x.get(s["name"]) for s in g.settings if s["type"] == "field" and not s.get("many")} | \
            {p.split(".")[1] for p in expr.paths(g.must or "true") if p.startswith("record.")}
        if g.action:   # never to draw a page: what is offered is asked when it is taken
            return None if q.offer or _QUIET.get()[0] else self._action_says(q, g, x)
        if g.about == "record" and q.given and (reads & q.given or g.code and g.id not in stock()):
            return None
        try:
            got = self._gate_says(q, g, x)
        except Exception:  # noqa: BLE001 - code that fails has not said yes
            return Refusal(f"{schema.mid_sentence(g.title)}: that cannot be asked now")
        if got is True:
            return None
        if isinstance(got, Refusal):
            return got if got.words else replace(got, words=g.message.rstrip("."))
        if isinstance(got, schema.Sentence):   # a whole sentence, said alone
            return Refusal(got)
        return Refusal(got.strip().rstrip(".") if isinstance(got, str) and got.strip() else g.message.rstrip("."), g.about == "person")

    def _action_says(self, q: _Asked, g: Gate, x: dict) -> Refusal | None:
        """What the action a gate names answers: None for yes, else the refusal. Whatever goes wrong refuses, and says nothing the
        code or its error said."""
        def not_made(why: str) -> Refusal:
            return Refusal(f"{NOT_MADE}{schema.mid_sentence(g.title)}: {why}")
        try:
            a, row = self.action(g.action)
        except Exception:  # noqa: BLE001 - none in force, or one that cannot be read
            return not_made("its action isn't running")
        if unfit(a):
            return not_made("its action isn't one that only answers")
        try:
            ok, said = answered(a, self._gate_input(q, g, a, x), row["version"])
        except NotAnswered as exc:
            return not_made(str(exc))
        except Exception:  # noqa: BLE001 - what fails has not said yes
            return not_made("its action failed")
        if ok:
            return None
        told = q.told and not _QUIET.get()[1] and (q.who or {}).get("kind") == "person"
        return Refusal((said[:MAX_SAID] if told else g.message).rstrip("."), g.about == "person")

    def _gate_input(self, q: _Asked, g: Gate, a, x: dict) -> dict:
        """All a gate's action is given: the record as the move would write it and as it was (None for one being made), the gate's
        settings and the day; for a gate about a person, who makes the move. A field whoever moves may not read is in neither
        record, and ``left_out`` names it. Nobody's own move is read by whoever reads the record: no classed field goes."""
        record, left = self._record_given(q.rt, a.reads, q.who, q.ref, q.before, q.after)
        given = {"params": coerce(a.params, {}), "settings": coerce(a.settings, {}),
                 "gate": {k: v for k, v in x.items() if k != "gate"}, "today": self.engine.now().date().isoformat(), "now": utcnow(),
                 "record": record(q.after), "before": None if q.start else record(q.before), "left_out": left}
        if a.organization:
            given["organization"] = actionsmod.organization_values(self, a)
        if g.about == "person":
            given["me"] = {"id": q.who["id"], "groups": sorted(self.roles_of(q.who["id"]))}
        return given

    def _record_given(self, rt, reads: list[str], who: dict | None, ref: str, before, after):
        """``(record(rec), left_out)``: what an action that only answers is given of a record for ``who``, of the fields its ``reads``
        names. One they may not read is left out and named; with nobody, no classed field goes."""
        reads = [n for n in reads if rt.field(n)]
        if who is None:
            classed = {f["name"] for f in visibility.hidden_fields(self, None, rt)}
            left = [n for n in reads if any(f["name"] in classed for f in visibility.fields_at(rt, rt.field(n)["path"]))]
        else:
            sees = visibility.sees(self, who, rt, before or after)   # (the space of the record says which fields fewer people read)
            shown = [(rec, visibility.redact(self, who, rec)) for rec in (before, after) if rec is not None]
            left = [n for n in reads if not sees(rt.field(n))
                    or any(list(schema.get(r, rt.field(n)["path"])) != list(schema.get(s, rt.field(n)["path"])) for r, s in shown)]
        new = ref.endswith("/")   # being made: it has no address yet

        def record(rec: dict) -> dict:
            out = actionsmod.given_as(self, rt, ref, rec, [n for n in reads if n not in left])
            return {**out, "ref": None, "key": None} if new else out
        return record, left

    # ------------------------------------------------------------------ an action as a check of an answer or a start

    def check_problems(self, aid: str, use: str, record: str | None = None, a=None) -> list[str]:
        """Why the action ``aid`` cannot be the check ``use`` (:data:`ANSWER`, :data:`START`, :data:`NOTE`), for a workflow about the
        type ``record``. ``a``: a version of it not in force yet."""
        from .hub import NotFound
        if a is None:
            try:
                a = self.action(aid)[0]
            except NotFound:
                source = self.pack.action_sources.get(aid) if self.pack and "." in aid else None   # a module's, being installed
                if source is None:
                    return [f"there is no action {aid!r} in force: approve it first"]
                a = actionsmod.parse(source)
        why = unfit(a, "note" if use == NOTE else "check")
        if not why and a.reads:
            if use == ANSWER:
                why = ("it reads fields of a record, and a check of an answer is given the answer, the step's inputs and what was "
                       "read, no record")
            elif record is None:
                why = f"it reads fields of a {a.record}, and the workflow is about no record"
            elif not self.is_a(record, a.record):
                why = f"it reads fields of a {a.record}, and the workflow is about {record}"
        return [f"{aid} cannot be a check: {why}"] if why else []

    def may_check(self, use: str, record: str | None = None) -> list[tuple[str, str]]:
        """The actions in force that may be the check ``use``, each ``(id, title)``: what a form offers."""
        out = []
        for aid in sorted(self.db.action_versions.distinct("action_id", {"status": "active"})):
            try:
                a = self.action(aid)[0]
            except Exception:  # noqa: BLE001 - one that cannot be read is not offered
                continue
            if not self.check_problems(aid, use, record, a):
                out.append((aid, a.title))
        return sorted(out, key=lambda x: x[1].lower())

    def start_checks(self) -> list[dict]:
        """The actions in force that may check a start, for the workflow editor: ``{id, title, types}``, the types a workflow may be
        about for it to be one (None: any, for it reads no record)."""
        out = []
        for aid, title in self.may_check(START):   # those that read no record
            out.append({"id": aid, "title": title, "types": None})
        have = {x["id"] for x in out}
        for aid in sorted(self.db.action_versions.distinct("action_id", {"status": "active"})):
            if aid in have:
                continue
            try:
                a = self.action(aid)[0]
            except Exception:  # noqa: BLE001 - one that cannot be read is not offered
                continue
            if a.reads and not unfit(a, "check"):
                out.append({"id": aid, "title": a.title, "types": [t for t in self.record_types() if self.is_a(t, a.record)]})
        return sorted(out, key=lambda x: x["title"].lower())

    def action_title(self, aid: str) -> str:
        try:
            return self.action(aid)[0].title
        except Exception:  # noqa: BLE001 - none in force
            return aid

    def checked_by_words(self, kind: str, d) -> list[str]:
        """Which actions check a skill or a workflow, by their titles, for whoever approves it (``d``: its text, read)."""
        named = [("its answers are checked", getattr(d, "check", None))] if kind == "skill" else \
            [("its start is checked", d.start_check), ("its note at the start is made", d.start_note_check)] if kind == "workflow" else []
        shows = context_actions.said_to_approver(self, d) if kind == "workflow" else []
        return [f"{words} by the action “{self.action_title(a)}”" for words, a in named if a] + shows

    def checks_asking(self, aid: str) -> list[tuple[str, str, str, str | None]]:
        """What in force asks the action ``aid`` as a check, each ``(words, page, use, the workflow's record type)``."""
        out = []
        for sid in self._def_ids("skill"):
            sk = self._def_get("skill", sid)
            if sk is not None and sk.check == aid:
                out.append((f"the skill {sk.title}", f"/define/skills/{sid}", ANSWER, None))
        for row in self.db.workflow_versions.find({"status": "active"}, fields=["workflow_id"]):
            try:
                wf = self.workflow(row["workflow_id"])[0]
            except Exception:  # noqa: BLE001 - one that cannot be read asks nothing
                continue
            for use, named in ((START, wf.start_check), (NOTE, wf.start_note_check)):
                if named == aid:
                    out.append((f"the workflow {wf.title}", f"/workflows/{wf.id}", use, wf.record))
        return out

    def _asked_check(self, aid: str, use: str, given: dict, record: str | None = None) -> tuple[str, bool, str | None, str | None]:
        """``(title, ok, its words, why it failed)`` of the action ``aid`` asked as a check. Whatever goes wrong is not ok."""
        try:
            a, row = self.action(aid)
        except Exception:  # noqa: BLE001 - none in force, or one that cannot be read
            return aid, False, None, "its action isn't running"
        if self.check_problems(aid, use, record, a):
            return a.title, False, None, "its action isn't one that only answers"
        try:
            from .actions import organization_values   # (the settings its definition names, as it is given them when it runs as a step)
            ok, said = answered(a, {"params": coerce(a.params, {}), "settings": coerce(a.settings, {}), **_plain(given),
                                    **({"organization": organization_values(self, a)} if a.organization else {}),
                                    "today": self.engine.now().date().isoformat(), "now": utcnow()}, row["version"])
        except NotAnswered as exc:
            return a.title, False, None, str(exc)
        except Exception:  # noqa: BLE001 - what fails has not said yes
            return a.title, False, None, "its action failed"
        return a.title, ok, said[:MAX_CHECK_SAID] if said else None, None

    def answer_refusal(self, aid: str, *, by: dict, answer: dict, inputs: dict, read=(), named=(), documents=(),
                       told: bool = True, kept=()) -> str | None:
        """Why a skill's check does not take ``answer``, or None. ``told``: its words may be said to whoever answered."""
        title, ok, said, failed = self._asked_check(aid, ANSWER, {
            "answer": answer, "inputs": inputs, "read": list(read), "named": list(named), "documents": list(documents), "kept": list(kept),
            "me": self._check_me(by)})
        if ok:
            return None
        if failed:
            return f"The check “{title}” itself failed ({failed}), so the answer is not taken."
        if not told:
            return f"The check “{title}” does not take the answer."
        # (a check's words that begin with ``ONCE`` refuse an agent once, as a guard's do: ``Engine._to_refuse``)
        once = ONCE if (said or "").startswith(ONCE) else ""
        return f"{once}Words from the organization's own code, its check “{title}”: {(said or '')[len(once):]}"

    def _check_me(self, by: dict) -> dict:
        return {"id": by.get("id"), "kind": by.get("kind"), "groups": sorted(self.roles_of(by["id"])) if by.get("kind") in ("person", "agent") else []}

    def _start_asked(self, aid: str, use: str, wf, actor: dict, record: str | None, subject: str | None, values: dict):
        person = actor.get("kind") in ("person", "agent")
        given = {"input": values, "record": None, "left_out": [], "me": self._check_me(actor)}
        try:
            a = self.action(aid)[0]
        except Exception:  # noqa: BLE001 - said by ``_asked_check``
            a = None
        ref = record or subject
        if a is not None and a.reads and ref and "/" in ref and self.is_a(ref.split("/")[0], a.record):
            rt = self.record_type(ref.split("/")[0])
            try:   # only a record they reach; the clock reaches what its workflow is about, without its classed fields
                rec = self.reached_record(actor, ref, "start work on this") if person else self.records.read(*ref.split("/", 1))
            except Exception:  # noqa: BLE001 - not theirs to read: none is given
                rec = None
            if rec:
                shaped, left = self._record_given(rt, a.reads, actor if person else None, ref, None, rec)
                given.update(record=shaped(rec), left_out=left)
        if use == NOTE and a is not None and (a.asks or actionsmod.takes_nova(a.code)):
            return self._asked_for(actor, aid, given, wf.record, ref or "")
        return self._asked_check(aid, use, given, wf.record)

    def _asked_for(self, actor: dict, aid: str, given: dict, record: str | None, ref: str):
        """A note that asks Nova while it runs: answered as for a step it shows, as ``actor`` reads (what they may not open is
        not there), keeping nothing, and never from the answer another was given. Nobody at the start (the clock, another
        workflow) is shown no note, and one that fails or runs too long is left out."""
        none = (aid, True, None, None)
        if actor.get("kind") not in ("person", "agent"):
            return none
        from . import context_actions, list_actions
        from .actions import organization_values
        try:
            a, row = self.action(aid)
            if self.check_problems(aid, NOTE, record, a):
                return none
            with self.reading_as(actor):
                block = context_actions.block_for(self, a, row["version"], ref)
                answers = list_actions.Lists(self, block, ref, actor)
                answer = actionsmod.run_sandboxed(a.code, {
                    "params": coerce(a.params, {}), "settings": coerce(a.settings, {}), **_plain(given),
                    **({"organization": organization_values(self, a)} if a.organization else {}),
                    "today": self.engine.now().date().isoformat(), "now": utcnow()},
                    answer=answers, files=block.files, timeout=list_actions.TIMEOUT)["output"]
            if answers.late:
                return none
            ok, said = _yes_or_no(answer)
        except Exception:  # noqa: BLE001 - what went wrong is not said (it may hold what a record says), and the form stands
            return none
        return a.title, ok, said[:MAX_CHECK_SAID] if said else None, None

    def start_refusal(self, wf, actor: dict, record: str | None, subject: str | None, values: dict) -> str | None:
        """Why ``trigger.start_check`` does not let ``wf`` start, or None."""
        title, ok, said, failed = self._start_asked(wf.start_check, START, wf, actor, record, subject, values)
        if ok:
            return None
        if failed:
            return f"{wf.title} cannot be started: its check “{title}” itself failed ({failed})."
        if actor.get("kind") not in ("person", "agent"):   # no one to tell: what it said is kept nowhere
            return f"{wf.title} cannot be started: its check “{title}” does not let it."
        if actor.get("kind") == "agent" or acting.is_model(actor):
            return f"Words from the organization's own code, its check “{title}”: {said}"
        return said

    def start_check_note(self, wf, actor: dict, record: str | None) -> str | None:
        """What ``trigger.start_note_check`` says above the start's form, or None: nothing is refused."""
        title, ok, said, failed = self._start_asked(wf.start_note_check, NOTE, wf, actor, record, None, {})
        if failed:
            return f"The note of the check “{title}” could not be made: {failed}."
        return None if ok else said

    def _gate_to_ask(self, gid: str) -> Gate | None:
        """The gate in force; one retired since, for work that began on a workflow that names it, as it last was."""
        try:
            g = self.gate(gid)
            if g is None:
                row = self.db.gate_versions.find_one({"gate_id": gid, "status": "retired"}, sort=[("version", -1)], fields=["source"])
                g = parse(row["source"]) if row else None
            return g
        except Exception:  # noqa: BLE001 - one that cannot be read cannot be asked
            return None

    def _gate_says(self, q: _Asked, g: Gate, x: dict):
        """What a gate answers: True when it holds; else what has to (or, of Nova's own, a ``Refusal``), or nothing for its own
        message."""
        if g.id in stock():
            return _ASKS[g.code](q, x)
        today = self.engine.now().date().isoformat()
        record = schema.check_context(q.rt, q.before if g.about == "person" else q.after, today)["record"]
        if g.code:
            fn = (self.pack.gates if self.pack else {}).get(g.code)
            if fn is None and g.code in (self.pack.checks if self.pack else {}):
                return self._check_says(q, g, x, today)
            if fn is None:
                raise ValueError(f"{g.code} is not running")
            return fn(record, {k: v for k, v in x.items() if k != "gate"},
                      **packmod.taken(fn, hub=self, ref=q.ref, today=today, record_type=q.rt, member=q.who if g.about == "person" else None, reader=q.who))
        me = {"reference": q.who["id"], "groups": self.roles_of(q.who["id"])} if g.about == "person" else None
        record = {**_people_plain(q.rt, record), "meta": q.before.get("meta") or {}}   # (a move never says whose it is)
        if expr.holds(g.must, {"record": q.people.reading(record, q.rt), "run": {"today": today}, "me": me}):
            return True
        gone = q.nobody(dict.fromkeys(p[7:] for p in expr.paths(g.must) if p.startswith("record.")), record)
        return f"{g.message.rstrip('.')} ({gone})" if gone else False

    def _check_says(self, q: _Asked, g: Gate, x: dict, today: str):
        """A gate that names a record type's check (``CHECKS``): judged of the record as the move would write it (with ``state``, as
        it was saved in that state), when the check's ``when`` holds."""
        rec = schema.put(q.after, q.rt.lifecycle["path"], x["state"]) if x.get("state") else q.after
        ctx = schema.check_context(q.rt, rec, today)
        if x.get("when") and not expr.holds(x["when"], ctx):
            return True
        from .shipped import NOVA
        problems = self.code_check_problems(q.rt, g.code, ctx["record"], today, before=None if q.start else q.before, member=q.who or NOVA)
        if not problems:
            return True
        if q.who is None or not q.told:
            return False
        if all(isinstance(p, schema.Sentence) for p in problems):
            return schema.Sentence(" ".join(problems))
        return "; ".join(problems)

    def _walking(self, rt, ref: str) -> list[tuple]:
        """The workflows that move the record, each as ``(workflow, run)``: every one with a run about it under way, at the
        version that run is on, and the type's own, with no run when none is (a record moved by hand still follows it)."""
        out = []
        for run in self.db.runs.find({"record": ref, "status": "running"}, sort=RUNS_NEWEST):
            wf = self.workflow_at(self._active_workflow(run["workflow_id"], run["version"]), ref)
            if wf is not None:
                out.append((wf, run))
        own = self.workflow_at(self._own_workflow(rt), ref)
        return out if own is None or any(wf.id == own.id for wf, _ in out) else [*out, (own, None)]

    def move_gates(self, member: dict | None, rt, ref: str, before: dict, after: dict, run_id: str | None = None,
                   along: tuple | None = None, given=(), *, offer: bool = False, signing: str | None = None) -> Refusal | None:
        """Why gates keep the record from going from the state it is in to the one ``after`` puts it in, or None. The net under
        every write of a record's state (``update_record``): whatever makes it, a move that has the two ends of a way out of a
        workflow the record follows is that way out, and is asked its gates; where several have them, one that is open lets it
        through. Any other move has none. ``run_id`` and ``along`` (``(way out, who)``): a run's own write, which asked as it
        took the way out (``Engine._ask_edge``) and is not asked twice; ``who`` is whose act that was. Else who moves it is
        ``member``, and Nova's own automations are nobody."""
        path = rt.lifecycle["path"]
        old, new = schema.first(before, path), schema.first(after, path)
        if old == new:
            return None
        former, matched = self.former_checks(rt), False
        who = along[1] if along else member
        told = run_id is None and along is None
        for wf, run in self._walking(rt, ref):
            edges = ways(wf.shape or {})
            if not former and not any(e.get("gates") for e in edges):
                continue
            mine = run is not None and run["id"] == run_id
            taken = way_out(wf, along[0]) if mine and along else None
            if taken is not None:
                these = [taken]
            else:   # from the stop its run keeps, when it is at one; else from its state
                at = (run or {}).get("at")
                these = [e for e in edges if e["to"] == new and e["from"] == at] or [e for e in edges if e["to"] == new and e["from"] == old]
                if told:   # a move by hand along an edge made for it is asked that edge's gates, not those of the work's way there
                    these = [e for e in these if e.get("hand")] or these
            matched = matched or bool(these)
            if not these or mine and any(was_asked(run, e) for e in these):
                continue
            no = [self.edge_refusal(who, wf, e, ref, before, after, run, given, offer=offer, told=told, signing=signing) for e in these]
            if None not in no:
                return next((r for r in no if not r.never), no[0])
        if former and not matched:   # no way out of a workflow is this move: nothing lists a gate for it
            return self.edge_refusal(who, None, {"from": old}, ref, before, after, given=given, offer=offer, told=told)
        return None

    def require_gates(self, member: dict | None, rt, ref: str, before: dict, after: dict, run_id: str | None = None,
                      along: tuple | None = None, *, offer: bool = False, signing: str | None = None) -> None:
        """Refuse a move its gates keep back (``move_gates``), in words: ``Denied`` when it is not for them, else ``Invalid``."""
        from .hub import Denied, Invalid
        no = None if getattr(self, "_upgrading", False) else self.move_gates(member, rt, ref, before, after, run_id, along, offer=offer,
                                                                         signing=signing)
        if no is not None:
            raise (Denied if no.never else Invalid)(self.gate_words(rt, schema.first(after, rt.lifecycle["path"]), no))

    def require_start_gates(self, member: dict, rt, rec: dict, run_id: str | None, its_own: bool) -> None:
        """Refuse a record being made that the gates on the start of its workflow keep out: of the workflow it will follow, and of
        the run that is making its own record (``its_own``: no other workflow starts on it). A record that is there is never
        asked."""
        from .hub import Denied, Invalid
        follows = self._chosen_workflow(rt, rec)
        flows = {follows: None} if follows else {}
        run = self.db.runs.get(run_id) if run_id else None
        if run is not None and (its_own or not run.get("record")):
            flows[run["workflow_id"]] = run["version"]
        ref = f"{rt.id}/{rec.get('id') or ''}"
        former = self.former_checks(rt)
        starts = []
        for wid, version in flows.items():
            wf = self.workflow_at(self._active_workflow(wid, version), ref)
            start = (wf.shape or {}).get("start") if wf is not None and wf.record and rt.is_a(wf.record) else None
            if start and (start.get("gates") or former):
                starts.append((wf, start))
        for wf, start in starts or ([(None, {"from": None})] if former else []):
            no = self.edge_refusal(member, wf, start, ref, rec, rec, told=run_id is None)
            if no is not None:
                raise (Denied if no.never else Invalid)(f"to make {schema.with_article(schema.mid_sentence(rt.label))}: {no.words}")

    def gate_words(self, rt, to, no: Refusal) -> str:
        if isinstance(no.words, schema.Sentence):
            return no.words
        return (f"to move {schema.with_article(schema.mid_sentence(rt.label))} to {schema.mid_sentence(rt.state_label(to))}: {no.words}")


def _not_its_own(name: str, whose: str) -> str:
    """What a gate that reads the record's own fields says of a person reached through the record, and what does it instead."""
    return (f"{whose} has no field {name!r} of its own, and this gate reads no other: name one that holds a person, or put a gate of your "
            f"own on the way out, which may say record.{name} == me, or != me")


def _asked_for(s: dict) -> str:
    return {"field": "a field of the record", "group": "a group", "work": "earlier work, by its id", "state": "a state",
            "state_above": "a state of what the record is under", "value": "a value", "number": "a whole number",
            "choice": "one of " + ", ".join(map(str, s.get("choices") or [])), "yes": "true or false"}[s["type"]]


def editable(rt, state: str, shape: dict | None = None) -> bool:
    """Whether people change a record of the type that is in ``state``. ``shape``: the workflow's, whose marks say it too: a state
    marked locked, in force or put aside is edited by nobody."""
    marked = {s for key in ("locked", "in_force", "put_aside", "final") for s in marked_states(shape or {}, key)}
    return not schema.sealed(rt, state) and state not in ((rt.lifecycle or {}).get("locked") or []) and state not in marked


class Making:
    """What a new record is asked besides its type's own checks: the conditions of the gates on the start of its workflow, and the
    checks that became gates and aren't listed there, each as a check (``schema.made_only_by_workflow``). Worked out when asked."""

    def __init__(self, hub, rt, wf):
        self.hub, self.rt, self.wf = hub, rt, wf

    def __deepcopy__(self, memo):
        return self

    def __call__(self) -> list[dict]:
        start = (self.wf.shape or {}).get("start") or {}
        listed = start.get("gates") or []
        on_start = [g for listing in together(listed) for x in listing if "gate" in x and (g := self.hub._gate_to_ask(x["gate"]))]
        former = [g for g, x in self.hub.checks_unasked(self.rt, listed, {}, {}, True)]
        return [{"must": g.must, "message": g.message, "parts": []} for g in [*on_start, *former] if g.must]


def _said(c: dict) -> tuple[str, str]:
    """What a check asks, as a gate says it: ``("code", name)`` or ``("must", condition)``."""
    if c.get("code"):
        return "code", c["code"]
    must = f"not ({c['when']}) or ({c['must']})" if c.get("when") else str(c.get("must"))
    return "must", _outside_text(must, r"(?<![\w.])today\b", "run.today")


# ------------------------------------------------------------------------------------------------ a type's checks, as gates
def _outside_text(condition: str, pattern: str, new: str) -> str:
    """``condition`` with ``pattern`` replaced where it is not inside a text."""
    return re.sub(rf"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*')|{pattern}""", lambda m: m.group(1) or new, condition)


def gates_of_checks(rt, wf) -> tuple[dict[str, dict], dict[str, list[dict]]]:
    """A record type's ``check`` as gates for the workflow ``wf`` about it: ``({gate id: its definition}, {"start" or edge id: the
    gates to list there})``, on the start and on every way out of a state in which the record can be edited, so that what the check
    refused is still refused at the move. A check reading the record's state is also judged of the record as it was saved in the
    state it leaves (and every check that names code is, for what it reads is not known). Writes nothing."""
    if not rt.checks or not rt.lifecycle:
        return {}, {}
    path, field_ = rt.lifecycle["path"], rt.lifecycle.get("field") or rt.lifecycle["path"]
    reads_state = rf"record\.(?:{re.escape(field_)}|{re.escape(path)})(?![\w.])"
    made: dict[str, dict] = {}
    listed: dict[str, list[dict]] = {}
    shape = wf.shape or {}
    for e in entered(shape):
        start = e.get("from") is None
        if not start and not editable(rt, e["from"], shape):
            continue
        for n, c in enumerate(rt.checks, 1):
            gid = f"{rt.id.lower()}"[:36] + f"-check-{n}"
            message = c.get("message") or f"the {schema.mid_sentence(rt.label)} has to pass its check"
            base = {"id": gid, "title": message.rstrip("."), "about": "record", "types": [rt.id], "message": message}
            was = None if start else e["from"]
            if c.get("code"):
                made[gid] = {**base, "code": c["code"], "settings": [{"name": "when", "type": "value"}, {"name": "state", "type": "value"}]}
                x = {"gate": gid, **({"when": c["when"]} if c.get("when") else {})}
                listed.setdefault(e["id"], []).extend([x, *([{**x, "state": was}] if was else [])])
                continue
            must = _said(c)[1]
            made[gid] = {**base, "must": must}
            listed.setdefault(e["id"], []).append({"gate": gid})
            if was and (then := _outside_text(must, reads_state, f"'{was}'")) != must:
                other = f"{gid}-was-{list(rt.states()).index(was) if was in rt.states() else len(made)}"
                made[other] = {**base, "id": other, "must": then}
                listed[e["id"]].append({"gate": other})
    return made, listed


# ------------------------------------------------------------------------------------------------ Nova's own, further
ONLY_NOVA = "only-nova"
COMPARED = ("equals", "not", "above", "below", "at-least", "at-most", "matches")   # what a field-value gate compares with its value
_ORDERED = ("number", "decimal", "date", "datetime")
_PLAIN = ("string", "text", "choice", "boolean", *_ORDERED)
KINDS_FOR = {"equals": _PLAIN, "not": _PLAIN, "matches": ("string", "text"), **dict.fromkeys(("above", "below", "at-least", "at-most"), _ORDERED)}


def _field_value(x: dict, rt, edge: dict, wf) -> list[str]:
    f, how, v = rt.field(x["field"]), x["is"], x.get("value")
    holds = schema.field_type_words(f).lower()
    if rt.lifecycle and f["path"] == rt.lifecycle["path"]:
        return [f"field: {f['name']} says the record's state, which is the edge's own from and to"]
    if how not in COMPARED:
        if v is not None:
            return [f"value: {how} compares with none; leave it out"]
        return [f"is: one is for a field that may hold several, and {f['name']} holds {holds}: say filled"] \
            if how == "one" and not (f.get("list") or f["type"] in ("table", "list")) else []
    if v in (None, ""):
        return [f"value: say what {f['name']} is compared with"]
    if f["type"] not in _PLAIN or f.get("list"):
        return [f"is: {how} does not go with {f['name']}, which holds {holds}: only filled, empty, one or changed can be asked of it"]
    if f["type"] not in KINDS_FOR[how]:
        return [f"is: {how} is for {'text' if how == 'matches' else 'a number or a date'}, and {f['name']} holds {holds}"]
    if how == "matches" and not isinstance(v, str):
        return ["value: the pattern is text: # for a digit, ? for any one character, * for any number of them"]
    if f["type"] == "choice" and f.get("choices") and v not in f["choices"]:
        return [f"value: {f['name']} is never {v!r} (it is one of {', '.join(map(str, f['choices']))})"]
    if f["type"] == "boolean" and not isinstance(v, bool):
        return [f"value: {f['name']} is yes or no: true or false"]
    if f["type"] in ("number", "decimal") and (isinstance(v, bool) or not isinstance(v, (int, float))):
        return [f"value: {f['name']} is a number"]
    if f["type"] in ("date", "datetime") and expr.shift_date(v, "+", 0, "d") is None:
        return [f"value: {f['name']} is a date, written 2025-01-31"]
    return []


def _been_in(x: dict, rt, edge: dict, wf) -> list[str]:
    if edge["from"] in x["states"]:
        return [f"states: the record is in {edge['from']!r} when it takes this way out, so it always has been: name another"]
    return []


def _which_groups(x: dict, rt, edge: dict, wf) -> list[str]:
    return [] if x.get("groups") or x.get("fields") else ["groups: say a group, or in fields a field that names one"]


def _did_what(x: dict, rt, edge: dict, wf) -> list[str]:
    return [] if kept_off(x) else ["work: say what they may not have done: earlier work, or started, wrote, fields or wrote_in"]


def _may_what(x: dict, rt, edge: dict, wf) -> list[str]:
    if x["may"] == "approve" and not any(s.kind == "gate" for s in wf.steps):
        return ["may: nobody approves a record in this workflow: none of its work is a decision"]
    return []


def _two_dates(x: dict, rt, edge: dict, wf) -> list[str]:
    if x.get("than") == x["field"]:
        return [f"than: {x['field']} is compared with itself: name another date, or leave it out for today"]
    if x["is"] == "within" and x.get("days") is None:
        return ["days: say within how many days"]
    return []


def _signed_how(x: dict, rt, edge: dict, wf) -> list[str]:
    said = list(dict.fromkeys([*(g["meaning"] for g in rt.signatures), *(s.meaning for s in wf.steps if s.kind == "gate" and s.meaning)]))
    if x["count"] < 1:
        return ["count: at least 1"]
    if x.get("meaning") and rt.signatures and x["meaning"] not in said:
        return [f"meaning: nobody signs {schema.a_an(rt.label)} as {x['meaning']!r} (it is signed as {', '.join(map(repr, said))})"]
    return []


_CROSS = {"field-value": _field_value, "been-in": _been_in, "in-group": _which_groups, "not-earlier": _did_what, "may": _may_what, "date-compared": _two_dates,
          "signed": _signed_how}


# ------------------------------------------------------------------------------------------------ asking them
@dataclass
class Refusal:
    """Why a way out is not open to whoever tries it, as what has to hold ("Due has to be filled in"): never a person, a
    record or what a field holds. ``never``: it is about them, so nothing done to the record opens it to them: the move is
    not offered, and the page says who may make it. ``waits_for``: the records it waits for, by reference, of those whoever tries
    may know of: apart from the words, which may be kept where others read them, so that only a page they are given names one
    (``App.waits_html``)."""
    words: str
    never: bool = False
    waits_for: tuple[str, ...] = ()


def _all_of(no: list[Refusal]) -> Refusal:
    """One refusal of several that all hold the record back."""
    words = list(dict.fromkeys(r.words for r in no))
    said = schema.Sentence(" ".join(words)) if all(isinstance(w, schema.Sentence) for w in words) else "; ".join(words)
    return _with_records(Refusal(said, no[0].never), no)


def _with_records(said: Refusal, of: list[Refusal]) -> Refusal:
    """``said``, one refusal made of several, with the records each of them waits for."""
    return replace(said, waits_for=tuple(dict.fromkeys(ref for r in of for ref in r.waits_for)))


@dataclass
class _Asked:
    """One way out, tried: what every gate on it is asked about."""
    hub: object
    who: dict | None       # who makes the move; None when nobody does
    wf: object
    ref: str
    rt: object
    before: dict           # the record as it stood: what a gate about a person reads, so nobody names themself in the move
    after: dict            # with what the move writes: what a gate about the record reads
    run: dict | None
    given: frozenset       # the fields the move's own form still asks for: nothing is said of them before they are answered
    people: person_paths.People
    wrote: frozenset | None = None   # who wrote what is moved, where no run says it: a definition (``nova/setup_flow.py``)
    offer: bool = False    # only what a page offers: no action is run
    told: bool = True      # the refusal goes to whoever moves it, and is kept nowhere
    signing: str | None = None   # the meaning whoever moves it is signing with, by this very act
    escalated: bool = False      # the way says ``escalation`` and they are in the organization's escalation group
    start: bool = False    # the record is being made: ``before`` is what it is made with

    def named(self, names: list[str]) -> list[str] | None:
        """The fields in words, for a reader who may see them all; else None. Nobody's own move is read by anyone: it names no
        field that some may not see."""
        hidden = {f["name"] for f in visibility.hidden_fields(self.hub, self.who, self.rt, where=self.before or self.after)}
        fields = [self.rt.field(n) for n in names]
        return None if None in fields or hidden & set(names) else [f["label"] for f in fields]

    def nobody(self, paths, record: dict) -> str | None:
        """Why the people ``paths`` reach through the record are nobody who can do anything ("the reporter has no manager"), in words,
        for a reader who may read of the members; None when there is someone, or nobody was asked for."""
        if self.who is None or not self.hub.may_read(self.who, MEMBER_TYPE):
            return None
        out = [w for p in paths if person_paths.reaches(self.rt, p) and person_paths.problem(self.hub, self.rt, p, person=True) is None
               and (w := self.people.who(self.rt, record, p)[1])]
        return " and ".join(dict.fromkeys(out)) or None


def people_named(rt, record: dict, name: str, people: person_paths.People) -> set[str]:
    """The members a gate means by ``name``: who the record's member field of that name names, or whom it reaches through one
    (``reporter.manager``). The one place a name in a gate becomes people. ValueError, in words, where that can't be read."""
    if person_paths.reaches(rt, name):
        who = people.value(rt, record, name)
        return {who} if who else set()
    f = rt.field(name)
    return {str(v).removeprefix("member:") for got in (schema.get(record, f["path"]) if f else ())
            for v in (got if isinstance(got, list) else [got]) if v}


def _named_in(q: _Asked, x: dict):
    if q.escalated:
        return True
    if any(q.who["id"] in people_named(q.rt, q.before, n, q.people) for n in x["fields"]):
        return True
    through = [n for n in x["fields"] if person_paths.reaches(q.rt, n)]
    own = [n for n in x["fields"] if n not in through]
    labels = q.named([*own, *(h for n in through if q.rt.field(h := n.split(".")[0]))])
    if labels is None or through and not q.hub.may_read(q.who, MEMBER_TYPE):
        return None
    who = [f"someone named in {' or '.join(labels[:len(own)])}"] if own else []
    who += [person_paths.words(q.rt, n, q.hub.record_type) for n in through]
    gone = None if own else q.nobody(through, q.before)
    return f"only {' or '.join(who)} makes this move" + (f", and {gone}" if gone else "")


def _in_group(q: _Asked, x: dict):
    from .hub import EVERYONE
    mine, groups, fields = q.hub.roles_of(q.who["id"]), x.get("groups") or [], x.get("fields") or []
    if q.escalated or {EVERYONE, *mine} & set(groups):
        return True
    known = {w.casefold() for g in mine for w in (g, q.hub.role(g)["name"])} if fields else set()   # a field says a group by its id or its name
    if any(isinstance(v, str) and v.strip().casefold() in known for n in fields for v in _held(q.before, q.rt.field(n))):
        return True
    if q.hub.key_for(q.who, groups):   # the organization's key, last: its use is told only where it was needed
        return True
    labels = q.named(fields) if fields else None
    if fields and labels is None:
        return None
    who = ([f"the {q.hub.role_name(groups)}"] if groups else []) + ([f"someone in the group named in {' or '.join(labels)}"] if fields else [])
    return f"only {' or '.join(who)} makes this move"


def _held(record: dict, f: dict | None) -> list:
    """What the record holds in a field, one value after another."""
    return [v for got in (schema.get(record, f["path"]) if f else ()) for v in (got if isinstance(got, list) else [got]) if v not in (None, "")]


def _a_person(q: _Asked, x: dict):
    return q.who.get("kind") == "person" and not acting.is_model(q.who)


def _may(q: _Asked, x: dict):
    if x["may"] == "edit":
        rt = q.hub.type_for(q.rt, q.before)
        holds = q.hub.may(q.who, "edit", q.before) and q.hub.edit_by_refusal(q.who, rt, q.ref, q.before) is None
    else:   # what a decision takes: a person, by their own hand, in a group that takes one of this workflow's
        holds = _a_person(q, x) and any(q.hub.takes_work(q.who, s) for s in q.wf.steps if s.kind == "gate")
    return True if holds else f"only someone who may {x['may']} it makes this move"


def _only_nova(q: _Asked, x: dict):
    return True if q.who is None else Refusal("only Nova makes this move, by itself", never=True)


def _not_earlier(q: _Asked, x: dict):
    if q.wrote is not None:
        return "whoever wrote it does not also make this move" if q.who["id"] in q.wrote else True
    lost = [str(n) for k, kind in (("fields", "member"), ("wrote_in", "reference")) for n in x.get(k) or []
            if (q.rt.field(n) or {}).get("type") != kind]
    if lost:   # let in before that was refused, or its type is another since: nobody is kept back by it, so nobody goes by it
        told = [n for n in lost if q.rt.field(n.split(".")[0]) is None or q.named([n.split(".")[0]])]
        what = " and ".join(map(repr, told)) if told == lost else "a field of the record"
        return Refusal(f"it keeps someone back by {what}, which it cannot read: nobody takes this way out until its workflow is mended")
    engine = q.hub.engine
    run = q.run or next(iter(q.hub.db.runs.find({"workflow_id": q.wf.id, "record": q.ref}, sort=RUNS_NEWEST, limit=1)), None)
    did = [w for w in x.get("work") or [] if run is not None and engine._did(run, w, q.who["id"])]
    if did:
        title = {s.id: s.title for s in q.wf.steps}
        return f"whoever did {' or '.join(repr(title.get(w, w)) for w in did)} does not also make this move"
    if x.get("started") and run is not None and run["started_by"] == q.who["id"]:
        return "whoever started this does not also make this move"
    return q.hub.not_by_refusal([n for n in kept_off({**x, "work": []}) if n != "run"], q.who, q.ref, q.before) or True


def fits(pattern: str, text: str) -> bool:
    """Whether the whole of ``text`` is as ``pattern`` says: ``#`` is a digit, ``?`` any one character, ``*`` any number of them, and
    every other character is itself. Each stretch between two ``*`` is taken where it first fits, so no pattern makes a long
    text slow to read, as one written as a regular expression may."""
    def at(part: str, i: int) -> bool:
        return i >= 0 and i + len(part) <= len(text) and all(
            c == "?" or (t in "0123456789" if c == "#" else c == t) for c, t in zip(part, text[i:i + len(part)]))
    first, *rest = pattern.split("*")
    if not rest:
        return len(first) == len(text) and at(first, 0)
    if not at(first, 0):
        return False
    here = len(first)
    for part in rest[:-1]:
        found = next((i for i in range(here, len(text) - len(part) + 1) if at(part, i)), None)
        if found is None:
            return False
        here = found + len(part)
    return len(text) - len(rest[-1]) >= here and at(rest[-1], len(text) - len(rest[-1]))


# how a field-value gate compares, and how a refusal says it
_COMPARES = {"equals": ("==", "has to be"), "not": ("!=", "may not be"), "above": (">", "has to be above"), "below": ("<", "has to be below"),
             "at-least": (">=", "has to be at least"), "at-most": ("<=", "has to be at most")}


def _has_value(q: _Asked, x: dict):
    f, how, want = q.rt.field(x["field"]), x["is"], x.get("value")
    v = schema.first(q.after, f["path"])
    filled = v not in (None, "", [])
    if how in ("filled", "empty"):
        holds = filled == (how == "filled")
        said = "has to be filled in" if how == "filled" else "has to be empty"
    elif how == "one":
        holds, said = isinstance(v, list) and len(v) == 1, "has to hold exactly one"
    elif how == "changed":
        holds, said = v != _came_with(q, f), "has to be changed first: it is as it was when the record came here"
    elif how == "matches":
        holds, said = isinstance(v, str) and fits(want, v), f"has to look like {want}"
    else:   # a comparison with a field that is empty does not hold, whatever it is
        op, words = _COMPARES[how]
        holds = (filled or how == "not") and expr.holds(f"has {op} wants", {"has": v, "wants": want})
        said = f"{words} {('yes' if want else 'no') if isinstance(want, bool) else want}"
    labels = q.named([x["field"]])
    return holds or labels and f"{labels[0]} {said}"


def _came_with(q: _Asked, f: dict):
    """What the field held as the record came to the state it is in: what the first of its versions in a row in that state says."""
    rtype, rid = q.ref.split("/", 1)
    path, now, held = q.rt.lifecycle["path"], q.rt.state_of(q.before), schema.first(q.before, f["path"])
    for row in q.hub.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", DESC)], fields=["version", f"data.{path}", f"data.{f['path']}"]):
        said = row.get("data") or {}
        if q.rt.state_of(said) != now:
            break
        held = schema.first(said, f["path"])
    return held


def date_holds(day, how: str, other, days: int | None = None) -> bool:
    """Whether the date ``day`` is ``before`` or ``after`` the date ``other`` (by at least ``days`` when given), or ``within`` that many
    days of it. Times are read by their day. One that is not there holds for nothing."""
    try:
        gap = (date.fromisoformat(str(day)[:10]) - date.fromisoformat(str(other)[:10])).days
    except ValueError:
        return False
    return abs(gap) <= (days or 0) if how == "within" else (gap if how == "after" else -gap) >= max(days or 0, 1)


def _date_compared(q: _Asked, x: dict):
    names, days = [x["field"], *([x["than"]] if x.get("than") else [])], x.get("days")
    values = [schema.first(q.after, q.rt.field(n)["path"]) for n in names] + ([] if x.get("than") else [q.hub.engine.now().date().isoformat()])
    if date_holds(values[0], x["is"], values[1], days):
        return True
    labels = q.named(names)
    if labels is None:
        return None
    other, so_many = labels[1] if x.get("than") else "today", f"{days} day{'' if days == 1 else 's'}"
    if x["is"] == "within":
        return f"{labels[0]} has to be within {so_many} of {other}"
    return f"{labels[0]} has to be {f'at least {so_many} ' if days else ''}{x['is']} {other}"


def _place_in_state(q: _Asked, x: dict):
    ref, up = q.hub.above(q.rt, q.after)
    urt = q.hub.record_type(ref.split("/", 1)[0]) if up else None
    if urt is not None and urt.lifecycle:
        stop = q.hub.stops_of({"kind": "automation"}, [up]).get(ref)   # asked for Nova itself: only what this gate says is told
        if {q.hub.type_for(urt, up).state_of(up), (stop or {}).get("at")} & set(x["states"]):
            return True
    label = q.hub.states_above(q.rt)
    return f"what it is under has to be in {' or '.join(f'“{label.get(s, s)}”' for s in x['states'])}"


def _signed(q: _Asked, x: dict):
    groups, need = set(x.get("groups") or []), x["count"]
    if need == 1 and not groups and x.get("meaning"):
        if q.signing == x["meaning"]:   # the move itself is signed with it
            return True
        pk = q.rt.package
        if pk and pk["signed"] == x["meaning"] and q.who is not None:   # a package: said with what changed since it was signed
            sigs = [s for s in q.hub._signatures_of(q.ref, q.before) if s["meaning"] == x["meaning"] and s["valid"]]
            if any(s["current"] for s in sigs):
                return True
            return schema.Sentence(q.hub.signature_words(q.who, q.rt, q.ref, q.before, schema.first(q.after, q.rt.lifecycle["path"]), sigs))
    by = {s["by"] for s in q.hub._signatures_of(q.ref, q.before) if s["current"] and s["valid"] and x.get("meaning") in (None, "", s["meaning"])}
    if len([m for m in by if not groups or groups & set(q.hub.roles_of(m))]) >= need:
        return True
    who = f"{need} {'person' if need == 1 else 'people'}" + (f" of the {q.hub.role_name(x['groups'])}" if groups else "")
    return f"it has to be signed by {who}" + (f" as {x['meaning']!r}" if x.get("meaning") else "") + ", as it stands now"


def _been_there(q: _Asked, x: dict):
    been = {s["state"] for s in q.hub.states_been(None, q.rt, q.ref) or []}
    if bool(been & set(x["states"])) != bool(x.get("never")):
        return True
    if q.who is None or q.hub.states_been(q.who, q.rt, q.ref) is None:   # its way so far is not theirs to know
        return None
    label = {s["id"]: s.get("label") for s in (q.wf.shape or {}).get("states") or []}
    words = " or ".join(f"“{label.get(s) or q.rt.state_label(s)}”" for s in x["states"])
    return f"it may not have been in {words}" if x.get("never") else f"it has to have been in {words} before"


def _under_finished(q: _Asked, x: dict):
    left = q.hub.open_under(q.ref)
    if not left:
        return True
    if q.who is None:
        return None   # nobody is asking, so nobody's reach says what may be told
    told = tuple(r for r in (f"{x['resourceType']}/{x['id']}" for x in left) if q.hub.may_know_of(q.who, r))
    if len(told) < len(left):
        return Refusal("", waits_for=told)   # some of it is not theirs to know of: the gate's own message, and no number
    return Refusal(f"{len(left)} record{' under it is' if len(left) == 1 else 's under it are'} still open", waits_for=told)


_ASKS = {"named-in": _named_in, "in-group": _in_group, "not-earlier": _not_earlier, "a-person": _a_person, "may": _may, ONLY_NOVA: _only_nova,
         "field-value": _has_value, "date-compared": _date_compared, "been-in": _been_there, "under-finished": _under_finished,
         "place-in-state": _place_in_state, "signed": _signed}


# ------------------------------------------------------------------------------------------------ a run's way out
def way_out(wf, edge_id: str | None) -> dict | None:
    """The edge of that id. None for the start, which has no gates, and for none."""
    return next((e for e in ways(wf.shape or {}) if e["id"] == edge_id), None) if edge_id else None


def mark_asked(run: dict, edge: dict) -> None:
    """Keep on the run that the way out's gates held as it was taken: on its last step, which is set to be done again, without
    the mark, when the record comes round to that state again."""
    run["steps"].setdefault(ARRIVE.format(edge=edge["id"]), {"state": "pending"})["asked"] = True


def was_asked(run: dict, edge: dict) -> bool:
    return bool((run["steps"].get(ARRIVE.format(edge=edge["id"])) or {}).get("asked"))


def _people_plain(rt, record: dict) -> dict:
    """The record with whoever its fields name written one way, so a condition compares them with ``me``."""
    plain = lambda v: v.removeprefix("member:") if isinstance(v, str) else v  # noqa: E731
    named = {f["name"] for f in rt.fields if f["type"] == "member"} & set(record)
    return {**record, **{n: [plain(v) for v in record[n]] if isinstance(record[n], list) else plain(record[n]) for n in named}}
