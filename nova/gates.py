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

What is checked when a gate, or a workflow that names one, is proposed is here (``parse``, ``GatesMixin.gate_problems``).
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import definitions, expr, remarks, schema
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
ASKED = False   # the moves do not ask a gate yet: until they do, a workflow that names one is refused (``gate_problems``)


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
        if not ASKED:
            return ["gates: this Nova keeps gates and does not ask them yet, so no workflow may rely on one"]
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
