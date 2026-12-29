"""Gates: what has to hold before a record takes a way out of a state, kept as a library that workflows name.

A gate is a definition (``kind`` "gate" in ``Hub.KINDS``), proposed and approved like a skill. An edge of a workflow
lists the ones it asks, each with its settings:

    "gates": [{"gate": "in-group", "groups": ["reviewers"]},
              {"any": [{"gate": "named-in", "fields": ["keeper"]},
                       {"gate": "field-value", "field": "due", "is": "filled"}]}]

Every one of the list has to hold. ``any`` holds when one of its own does, ``all`` when each does, and they nest. (A
decision a person signs is work of the kind ``gate``: that is another thing.)

A gate is about the ``person`` who makes the move or about the ``record``, and names the record types it is for. What it
asks is a condition (``must``; one about a person says ``me``) or code (``code``: a function of a module's ``GATES``, or
the core's own). Nova brings a few (``stock``: ``nova/base/gates/``), a module or an overlay brings its own
(``gates/<id>.json``), and an organization proposes its own as a condition with a message.

    {"id": "keeper-only", "title": "The person is the record's keeper", "about": "person", "types": ["Record"],
     "must": "record.keeper == me", "message": "Only its keeper may make this move."}

What is checked when a gate, or a workflow that names one, is proposed is here (``parse``, ``GatesMixin.gate_problems``), and
the one function that asks them (``GatesMixin.edge_refusal``), under every way a record is moved: work that is done and what
Nova goes on to by itself come to it through ``Engine._ask_edge`` and ``Engine._ask_answer``, a move by hand and any other
write of a record's state through ``GatesMixin.move_gates``. A gate only narrows: who may take a way out at all is its access
list's to say.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import definitions, expr, remarks, schema, visibility
from . import pack as packmod
from .states import ARRIVE
from .store import RUNS_NEWEST
from .workflows import DefinitionError

ID = re.compile(r"[a-z][a-z0-9-]{0,47}")
NAME = re.compile(r"[a-z][a-z0-9_]{0,40}")
KEYS = {"id", "title", "summary", "about", "types", "settings", "must", "code", "message"}
ABOUT = ("person", "record")
SETTING_KEYS = {"name", "label", "help", "type", "of", "many", "required", "choices"}
# what a setting names: a field of the record, a group, earlier work of the workflow, a state, a plain value, one of a
# list, or a yes or no
SETTING_TYPES = ("field", "group", "work", "state", "value", "choice", "yes")
GROUPS = ("any", "all")
MAX_DEPTH = 5   # how deep any and all may nest: more than anyone reads
STOCK_DIR = Path(__file__).with_name("base") / "gates"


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
    must, code = doc.get("must"), doc.get("code")
    if (must is None) == (code is None):
        problems.append("must or code: a gate asks a condition (must) or names a module's function (code), one of the two")
    if must is not None:
        problems += _must_problems(must, about)
        if settings:
            problems.append("settings: a condition takes none; what differs from one workflow to another needs code, or a gate "
                            "for each")
    if code is not None and (not isinstance(code, str) or not code):
        problems.append("code: the name of a function in a module's GATES")
    g = Gate(id=gid, title=str(doc.get("title") or "").strip(), about=str(about), types=list(types),
             message=str(doc.get("message") or "").strip(), summary=str(doc.get("summary") or "").strip(), settings=settings,
             must=must if isinstance(must, str) else None, code=code if isinstance(code, str) else None, source=source)
    if hub is not None and not problems:
        for t in g.types:
            rt = schema.bases().get(t) or hub.record_type(t)
            if rt is None:
                near = difflib.get_close_matches(t, sorted(hub.type_ids()), n=1)
                problems.append(f"types: there is no record type {t!r}" + (f' (did you mean "{near[0]}"?)' if near else ""))
            else:
                problems += _reads_problems(g, rt)
        if g.code and g.code not in (hub.pack.gates if hub.pack else {}):
            problems.append(f"code: no module here brings {g.code!r} (GATES in its pack.py); an organization's own gate says a "
                            f"condition (must)")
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


def _reads_problems(g: Gate, rt) -> list[str]:
    """The fields a gate's condition reads that records of ``rt`` do not have."""
    if not g.must:
        return []
    have = {f["name"] for f in rt.fields} | rt.top_keys()
    return [f"must: {schema.a_an(rt.label)} has no field {n!r}"
            + (f' (did you mean "{near[0]}"?)' if (near := difflib.get_close_matches(n, sorted(have), n=1)) else "")
            for n in dict.fromkeys(p.split(".")[1] for p in expr.paths(g.must) if p.startswith("record.")) if n not in have]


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


def named_in(wf) -> set[str]:
    """The ids of the gates a workflow's edges name."""
    return {x["gate"] for e in (wf.shape or {}).get("edges") or [] for x in each(e.get("gates"))}


class GatesMixin:
    """The library, on the Hub."""

    def gate(self, gid: str) -> Gate | None:
        """The gate in force, Nova's own or one here."""
        return stock().get(gid) or self._def_get("gate", gid)

    def gates_now(self) -> dict[str, Gate]:
        """Every gate a workflow may name, by id."""
        return {**{g: d for g in self._def_ids("gate") if (d := self._def_get("gate", g))}, **stock()}

    def gate_problems(self, wf) -> list[str]:
        """What is wrong with the gates a workflow's edges name: each is in force and is for its record type, its settings
        say what the workflow has, and one about a person is on a way out that a person takes. Each says which edge."""
        shape = wf.shape or {}
        edges = [e for e in shape.get("edges") or [] if e.get("gates")]
        if not edges:
            return []
        rt = self.record_type(wf.record) if wf.record else None
        if rt is None:
            return []   # refused already: a state of a workflow is a state of its record
        # nobody makes the move out of a state Nova works alone, or whose last piece, of those done in order, is Nova's
        automated = {s["id"] for s in shape.get("states") or [] if s.get("automated") or
                     s.get("in_order") and s["work"] and getattr(wf.step(s["work"][-1]), "kind", "") in ("automation", "wait")}
        out = []
        for e in edges:
            for x in each(e["gates"]):
                where = f"edge {e['id']}: gate {x['gate']}"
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
                out += [f"{where}: {p}" for p in [*_reads_problems(g, rt), *self._setting_problems(g, x, wf, rt, e)]]
        return list(dict.fromkeys(out))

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
                why = self._setting_problem(s, one, wf, rt, edge)
                if why:
                    out.append(f"{s['name']}: {why}")
        return out or (_CROSS[g.code](x, rt, edge) if g.id in stock() and g.code in _CROSS else [])

    def _setting_problem(self, s: dict, v, wf, rt, edge: dict) -> str | None:
        kind = s["type"]
        if kind == "yes":
            return None if isinstance(v, bool) else "true or false"
        if kind == "choice":
            return None if v in s["choices"] else f"one of {', '.join(map(str, s['choices']))}, not {v!r}"
        if kind == "value":
            return None if isinstance(v, (str, int, float)) else "one plain value: text, a number, or yes or no"
        if not isinstance(v, str):
            return f"{_asked_for(s)}, not {v!r}"
        if kind == "field":
            f = rt.field(v)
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
        step = next((y for y in wf.steps if y.id == v), None)   # work
        if step is None or not step.at_state or step.kind not in ("task", "gate"):
            people = [y.id for y in wf.steps if y.at_state and y.at_state != edge["from"] and y.kind in ("task", "gate")]
            return f"there is no work {v!r} that someone does (work: {', '.join(people) or 'none before this'})"
        if step.at_state == edge["from"]:
            return f"{v} is the work this way out finishes: whoever does it is who makes the move; name earlier work"
        return None

    # -------------------------------------------------------------------------------------------- asking them
    def edge_refusal(self, who: dict | None, wf, edge: dict, ref: str, before: dict, after: dict, run: dict | None = None,
                     given=()) -> Refusal | None:
        """Why the gates of ``edge``, a way out in the workflow ``wf``, keep the record ``ref`` from taking it now, or None.
        The one place a gate is asked, whoever moves the record and however. ``who``: the member whose act sets the move
        going; None, or Nova's own automation, when nobody's does: a gate about a person then refuses. ``before``: the record
        as it stands, ``after``: with what the move writes. ``given``: the fields a form still asks for: a gate that reads
        one is not judged before it is answered (what is offered, never the move itself)."""
        if not edge.get("gates"):
            return None
        rt = self.record_type(ref.split("/", 1)[0])
        q = _Asked(self, None if (who or {}).get("kind") in (None, "automation") else who, wf, ref, rt, before, after, run,
                   frozenset(given))
        return self._all_hold(q, edge["gates"])

    def _all_hold(self, q: _Asked, listed: list) -> Refusal | None:
        no = [r for x in listed if (r := self._holds(q, x)) is not None]
        no = [r for r in no if r.never] or no   # what is about the person comes first: the rest is not theirs to mend
        return Refusal("; ".join(dict.fromkeys(r.words for r in no)), no[0].never) if no else None

    def _holds(self, q: _Asked, x: dict) -> Refusal | None:
        if "all" in x:
            return self._all_hold(q, x["all"])
        if "any" in x:
            no = [self._holds(q, y) for y in x["any"]]
            if None in no:
                return None
            words = list(dict.fromkeys(r.words for r in no))
            return Refusal(("either " if len(words) > 1 else "") + ", or ".join(words), all(r.never for r in no))
        g = self._gate_to_ask(x["gate"])
        if g is None:   # never a pass: what cannot be asked has not been answered
            return Refusal(f"the gate {x['gate']!r} on it cannot be asked now")
        if g.about == "person" and q.who is None:
            return Refusal(f"{schema.mid_sentence(g.title)}: nobody is making this move, so that cannot be asked")
        reads = {x.get(s["name"]) for s in g.settings if s["type"] == "field" and not s.get("many")} | \
            {p.split(".")[1] for p in expr.paths(g.must or "true") if p.startswith("record.")}
        if g.about == "record" and q.given and (reads & q.given or g.code and g.id not in stock()):
            return None
        try:
            got = self._gate_says(q, g, x)
        except Exception:  # noqa: BLE001 - code that fails has not said yes
            return Refusal(f"{schema.mid_sentence(g.title)}: that cannot be asked now")
        if got is True:
            return None
        return Refusal(got.strip().rstrip(".") if isinstance(got, str) and got.strip() else g.message.rstrip("."), g.about == "person")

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
        """What a gate answers: True when it holds; else what has to, or nothing for its own message."""
        if g.id in stock():
            return _ASKS[g.code](q, x)
        today = self.engine.now().date().isoformat()
        record = schema.check_context(q.rt, q.before if g.about == "person" else q.after, today)["record"]
        if g.code:
            fn = (self.pack.gates if self.pack else {}).get(g.code)
            if fn is None:
                raise ValueError(f"{g.code} is not running")
            return fn(record, {k: v for k, v in x.items() if k != "gate"},
                      **packmod.taken(fn, hub=self, ref=q.ref, today=today, record_type=q.rt, member=q.who if g.about == "person" else None))
        me = {"reference": q.who["id"], "groups": self.roles_of(q.who["id"])} if g.about == "person" else None
        return expr.holds(g.must, {"record": _people_plain(q.rt, record), "run": {"today": today}, "me": me})

    def _walking(self, rt, ref: str) -> list[tuple]:
        """The workflows that move the record, each as ``(workflow, run)``: every one with a run about it under way, at the
        version that run is on, and the type's own, with no run when none is (a record moved by hand still follows it)."""
        out = []
        for run in self.db.runs.find({"record": ref, "status": "running"}, sort=RUNS_NEWEST):
            wf = self._active_workflow(run["workflow_id"], run["version"])
            if wf is not None:
                out.append((wf, run))
        own = self._own_workflow(rt)
        return out if own is None or any(wf.id == own.id for wf, _ in out) else [*out, (own, None)]

    def move_gates(self, member: dict | None, rt, ref: str, before: dict, after: dict, run_id: str | None = None,
                   along: tuple | None = None, given=()) -> Refusal | None:
        """Why gates keep the record from going from the state it is in to the one ``after`` puts it in, or None. The net under
        every write of a record's state (``update_record``): whatever makes it, a move that has the two ends of a way out of a
        workflow the record follows is that way out, and is asked its gates; where several have them, one that is open lets it
        through. Any other move has none. ``run_id`` and ``along`` (``(way out, who)``): a run's own write, which asked as it
        took the way out (``Engine._ask_edge``) and is not asked twice; ``who`` is whose act that was. Else who moves it is
        ``member``, and Nova's own automations are nobody."""
        path = rt.lifecycle["path"]
        old, new = schema.first(before, path), schema.first(after, path)
        for wf, run in self._walking(rt, ref) if old != new else []:
            edges = (wf.shape or {}).get("edges") or []
            if not any(e.get("gates") for e in edges):
                continue
            mine = run is not None and run["id"] == run_id
            taken = way_out(wf, along[0]) if mine and along else None
            if taken is not None:
                ways = [taken]
            else:   # from the stop its run keeps, when it is at one; else from its state
                at = (run or {}).get("at")
                ways = [e for e in edges if e["to"] == new and e["from"] == at] or [e for e in edges if e["to"] == new and e["from"] == old]
            if not ways or mine and any(was_asked(run, e) for e in ways):
                continue
            no = [self.edge_refusal(along[1] if along else member, wf, e, ref, before, after, run, given) for e in ways]
            if None not in no:
                return next((r for r in no if not r.never), no[0])
        return None

    def require_gates(self, member: dict | None, rt, ref: str, before: dict, after: dict, run_id: str | None = None,
                      along: tuple | None = None) -> None:
        """Refuse a move its gates keep back (``move_gates``), in words: ``Denied`` when it is not for them, else ``Invalid``."""
        from .hub import Denied, Invalid
        no = None if getattr(self, "_upgrading", False) else self.move_gates(member, rt, ref, before, after, run_id, along)
        if no is not None:
            raise (Denied if no.never else Invalid)(self.gate_words(rt, schema.first(after, rt.lifecycle["path"]), no))

    def gate_words(self, rt, to, no: Refusal) -> str:
        return (f"to move {schema.with_article(schema.mid_sentence(rt.label))} to {schema.mid_sentence(rt.state_label(to))}: {no.words}")


def _asked_for(s: dict) -> str:
    return {"field": "a field of the record", "group": "a group", "work": "earlier work, by its id", "state": "a state",
            "value": "a value", "choice": "one of " + ", ".join(map(str, s.get("choices") or [])), "yes": "true or false"}[s["type"]]


# ------------------------------------------------------------------------------------------------ Nova's own, further
COMPARED = ("equals", "not", "at-least", "at-most")   # what a field-value gate compares with its value
_ORDERED = ("number", "decimal", "date", "datetime")
_PLAIN = ("string", "text", "choice", "boolean", *_ORDERED)


def _field_value(x: dict, rt, edge: dict) -> list[str]:
    f, how, v = rt.field(x["field"]), x["is"], x.get("value")
    if rt.lifecycle and f["path"] == rt.lifecycle["path"]:
        return [f"field: {f['name']} says the record's state, which is the edge's own from and to"]
    if how not in COMPARED:
        return [f"value: {how} compares with none; leave it out"] if v is not None else []
    if v in (None, ""):
        return [f"value: say what {f['name']} is compared with"]
    if f["type"] not in (_ORDERED if how.startswith("at-") else _PLAIN) or f.get("list"):
        return [f"is: {how} does not go with {f['name']}, which holds {schema.field_type_words(f).lower()}: only filled or empty "
                f"can be asked of it" if f["type"] not in _PLAIN or f.get("list") else
                f"is: {how} is for a number or a date, and {f['name']} holds {schema.field_type_words(f).lower()}"]
    if f["type"] == "choice" and f.get("choices") and v not in f["choices"]:
        return [f"value: {f['name']} is never {v!r} (it is one of {', '.join(map(str, f['choices']))})"]
    if f["type"] == "boolean" and not isinstance(v, bool):
        return [f"value: {f['name']} is yes or no: true or false"]
    if f["type"] in ("number", "decimal") and (isinstance(v, bool) or not isinstance(v, (int, float))):
        return [f"value: {f['name']} is a number"]
    if f["type"] in ("date", "datetime") and expr.shift_date(v, "+", 0, "d") is None:
        return [f"value: {f['name']} is a date, written 2025-01-31"]
    return []


def _been_in(x: dict, rt, edge: dict) -> list[str]:
    if edge["from"] in x["states"]:
        return [f"states: the record is in {edge['from']!r} when it takes this way out, so it always has been: name another"]
    return []


_CROSS = {"field-value": _field_value, "been-in": _been_in}


# ------------------------------------------------------------------------------------------------ asking them
@dataclass
class Refusal:
    """Why a way out is not open to whoever tries it, as what has to hold ("Due has to be filled in"): never a person, a
    record or what a field holds. ``never``: it is about them, so nothing done to the record opens it to them: the move is
    not offered, and the page says who may make it."""
    words: str
    never: bool = False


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

    def named(self, names: list[str]) -> list[str] | None:
        """The fields in words, for a reader who may see them all; else None. Nobody's own move is read by anyone: it names no
        field that some may not see."""
        hidden = {f["name"] for f in visibility.hidden_fields(self.hub, self.who, self.rt)}
        fields = [self.rt.field(n) for n in names]
        return None if None in fields or hidden & set(names) else [f["label"] for f in fields]


def people_named(rt, record: dict, name: str) -> set[str]:
    """The members a gate means by ``name``: who the record's member field of that name names. The one place a name in a gate
    becomes people: a way of naming one through another (someone's manager) is worked out here."""
    f = rt.field(name)
    return {str(v).removeprefix("member:") for got in (schema.get(record, f["path"]) if f else ())
            for v in (got if isinstance(got, list) else [got]) if v}


def _named_in(q: _Asked, x: dict):
    if any(q.who["id"] in people_named(q.rt, q.before, n) for n in x["fields"]):
        return True
    labels = q.named(x["fields"])
    return labels and f"only someone named in {' or '.join(labels)} makes this move"


def _in_group(q: _Asked, x: dict):
    from .hub import EVERYONE
    if {EVERYONE, *q.hub.roles_of(q.who["id"])} & set(x["groups"]):
        return True
    return f"only the {q.hub.role_name(x['groups'])} makes this move"


def _not_earlier(q: _Asked, x: dict):
    engine = q.hub.engine
    run = q.run or next(iter(q.hub.db.runs.find({"workflow_id": q.wf.id, "record": q.ref}, sort=RUNS_NEWEST, limit=1)), None)
    did = [w for w in x["work"] if run is not None and engine._did(run, w, q.who["id"])]
    if not did:
        return True
    title = {s.id: s.title for s in q.wf.steps}
    return f"whoever did {' or '.join(repr(title.get(w, w)) for w in did)} does not also make this move"


def _has_value(q: _Asked, x: dict):
    f, how, want = q.rt.field(x["field"]), x["is"], x.get("value")
    v = schema.first(q.after, f["path"])
    filled = v not in (None, "", [])
    if how in ("filled", "empty"):
        holds = filled == (how == "filled")
        said = "has to be filled in" if how == "filled" else "has to be empty"
    else:   # a comparison with a field that is empty does not hold, whatever it is
        op, words = {"equals": ("==", "has to be"), "not": ("!=", "may not be"), "at-least": (">=", "has to be at least"),
                     "at-most": ("<=", "has to be at most")}[how]
        holds = (filled or how == "not") and expr.holds(f"has {op} wants", {"has": v, "wants": want})
        said = f"{words} {('yes' if want else 'no') if isinstance(want, bool) else want}"
    labels = q.named([x["field"]])
    return holds or labels and f"{labels[0]} {said}"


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
    if q.who is None or len(q.hub.reachable([q.hub.redact(q.who, r) for r in left if q.hub.may_read(q.who, r["resourceType"])])) < len(left):
        return None   # some of it is not theirs to know of
    return f"{len(left)} record{' under it is' if len(left) == 1 else 's under it are'} still open"


_ASKS = {"named-in": _named_in, "in-group": _in_group, "not-earlier": _not_earlier, "field-value": _has_value,
         "been-in": _been_there, "under-finished": _under_finished}


# ------------------------------------------------------------------------------------------------ a run's way out
def way_out(wf, edge_id: str | None) -> dict | None:
    """The edge of that id. None for the start, which has no gates, and for none."""
    return next((e for e in (wf.shape or {}).get("edges") or [] if e["id"] == edge_id), None) if edge_id else None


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
