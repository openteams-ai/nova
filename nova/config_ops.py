"""Structural changes to a definition, written by code.

A small model cannot reproduce exact text, but it can say what to change: "add a state on-hold", "add a choice
cancelled to the status field". ``apply_ops`` takes the text in force and a list of such operations, changes the
definition's data, and writes it back with the one writer (``remarks.dumps``): the order of everything else is kept, and
so is every ``remark`` (a remark is an ordinary key of its table: what an operation does not change stays, and goes
with its table when the table is removed; ``nova/remarks.py``). A text still in TOML is read as it is and comes back as
JSON. The diff the card shows is computed from the result, never given. An operation that cannot be done says exactly
why, and the text is not kept. What a module added to the definition (a table marked ``added_by``) is not the
operations' to change.

The words are those of the definitions (state, edge, field, move) and carry nothing of a trade.
"""
from __future__ import annotations

import math
import re

from . import remarks, schema


class OpError(ValueError):
    """An operation that cannot be done as asked: what is wrong, said so the model can fix the call."""


NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,40}$")          # a field's name
IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,50}$")      # a state's, an edge's or a state value's id
KEY = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,40}$")
WORK = ("title", "instructions", "assign_to", "due")   # what a work step is given, as the workflow takes it
# who does a state's work is no key of a definition; a model that names a group is told where it is said, and the change is made
ACCESS = ("role", "group")
# what an operation may carry beside its name: the model writes them flat, the rest goes in ``set``
FLAT = ("label", "tone", "type", "required", "help", "choices", "from", "to", "title", "instructions", "final",
        "terminal", "value")
OP_NAMES = ("add_field", "remove_field", "set_field", "add_choice", "remove_choice", "add_state", "remove_state",
            "set_state", "add_work", "add_edge", "remove_edge", "set_edge", "add_move", "set_key")
FOR = {"add_field": ("type",), "remove_field": ("type",), "set_field": ("type",), "add_choice": ("type",),
       "remove_choice": ("type",), "add_move": ("type",), "add_state": ("type", "workflow"),
       "remove_state": ("workflow",), "set_state": ("workflow",), "add_work": ("workflow",), "add_edge": ("workflow",),
       "remove_edge": ("workflow",), "set_edge": ("workflow",),
       "set_key": ("type", "view", "skill", "workflow", "block")}
_INSTEAD = {("type", "add_edge"): "add_move {from: [states] or [\"*\"], to, label}: a move of a record type is from states to a state",
            ("type", "set_edge"): "add_move for a new move; a type's moves are changed with edits",
            ("type", "remove_edge"): "edits to remove a move",
            ("workflow", "add_move"): "add_edge {id, label, from, to}", ("workflow", "add_field"): "edits to change a workflow's work",
            ("workflow", "add_choice"): "edits"}
_FIELD_OPS = ("add_field", "remove_field", "set_field", "add_choice", "remove_choice")
TAKES = {   # the arguments each takes (besides op); a stray one is told
    "add_field": ("name", "label", "type", "required", "help", "choices", "set"),
    "remove_field": ("name",),
    "set_field": ("name", "label", "type", "required", "help", "choices", "set"),
    "add_choice": ("name", "value"),
    "remove_choice": ("name", "value"),
    "add_move": ("from", "to", "label", "set"),
    "add_state:type": ("id", "label", "tone", "terminal", "final"),
    "add_state:workflow": ("id", "label", "tone", "terminal", "work"),
    "remove_state": ("id",),
    "set_state": ("id", "label", "tone", "terminal", "set"),
    "add_work": ("id", *WORK, *ACCESS),
    "add_edge": ("id", "label", "from", "to", "set"),
    "remove_edge": ("id",),
    "set_edge": ("id", "label", "from", "to", "set"),
    "set_key": ("set",)}


# ------------------------------------------------------------------------------------------------------- values
def _scalar(v, where: str):
    if isinstance(v, bool) or isinstance(v, int):
        return v
    if isinstance(v, float):
        if not math.isfinite(v):
            raise OpError(f"{where}: a number, not {v}")
        return v
    if isinstance(v, str):
        if len(v) > 4000:
            raise OpError(f"{where}: text longer than 4000 characters")
        return "".join(c for c in v if c == "\n" or c == "\t" or ord(c) >= 32 and ord(c) != 127)
    raise OpError(f"{where}: expected text, a number, true/false, a list of those or a table of those")


def clean(v, where: str):
    """A value to write: text, a number, true/false, a list of those, or a table of those (one level)."""
    if isinstance(v, list):
        if len(v) > 60:
            raise OpError(f"{where}: at most 60 items")
        return [_scalar(x, where) for x in v]
    if isinstance(v, dict):
        if len(v) > 40:
            raise OpError(f"{where}: at most 40 entries")
        for k in v:
            if not isinstance(k, str) or not re.match(r"^[A-Za-z0-9][A-Za-z0-9_ .-]{0,60}$", k):
                raise OpError(f"{where}: {k!r} is not a plain name")
        return {k: _scalar(x, where) for k, x in v.items()}
    return _scalar(v, where)


# ------------------------------------------------------------------------------------------------------- tables
def _own(items) -> list[dict]:
    """The tables of a list that are the organization's own: a table a module added (marked ``added_by``) is not."""
    return [x for x in (items or []) if isinstance(x, dict) and not isinstance(x.get(remarks.ADDED_BY), str)]


def _find(doc: dict, path: str, key: str, val) -> dict | None:
    """The table of the list ``path`` (``field``, ``state``, ``edge``, ``lifecycle.transition``) whose ``key`` is ``val``."""
    for x in _own(_list_at(doc, path)):
        if x.get(key) == val:
            return x
    return None


def _list_at(doc: dict, path: str) -> list:
    node = doc
    for part in path.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node if isinstance(node, list) else []


def _append(doc: dict, path: str, item: dict) -> None:
    node = doc
    parts = path.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    if not isinstance(node.get(parts[-1]), list):
        node[parts[-1]] = []
    node[parts[-1]].append(item)


def _set_key(table: dict, key: str, value, scalars_first: bool = False) -> None:
    """Write ``key: value`` in the table: in place when it is there, else after its last key (``scalars_first``: before the
    first nested table, so a new top-level key stays with the others). ``None`` takes the key away."""
    if key in table:
        if value is None:
            del table[key]
        else:
            table[key] = value
        return
    if value is None:
        return
    if scalars_first:
        keep = list(table.items())
        at = next((n for n, (_, v) in enumerate(keep) if isinstance(v, dict) or (isinstance(v, list) and v and
                                                                                all(isinstance(x, dict) for x in v))),
                  len(keep))
        table.clear()
        table.update(dict(keep[:at] + [(key, value)] + keep[at:]))
    else:
        table[key] = value


# ------------------------------------------------------------------------------------------------------- the ops
def _words(s: str) -> str:
    s = s.replace("-", " ").replace("_", " ").strip()
    return s[:1].upper() + s[1:]


def _extras(op: dict, i: int, name: str, skip=()) -> dict:
    """The flat keys and ``set`` of an operation, cleaned: key -> value (None takes a key away)."""
    out = {}
    for k in FLAT:
        if k in op and k not in skip and k not in ("from", "to", "value", "final", "work", "title", "instructions"):
            out[k] = op[k]
    s = op.get("set")
    if s is not None:
        if not isinstance(s, dict):
            raise OpError(f"op {i} ({name}): set is an object of key: value")
        for k, v in s.items():
            out[k] = v
    res = {}
    for k, v in out.items():
        if not KEY.match(str(k)):
            raise OpError(f"op {i} ({name}): {k!r} is not a key name")
        if k == "id":
            raise OpError(f"op {i} ({name}): an id is not changed; remove it and add another")
        res[k] = None if v is None else clean(v, f"op {i} ({name}): {k}")
    return res


def _need(op: dict, i: int, name: str, *args: str) -> None:
    for a in args:
        if op.get(a) in (None, "", []):
            raise OpError(f"op {i} ({name}): {a} is required (you gave: {', '.join(op.get('_gave') or []) or 'nothing'})")


def _ident(op, i, name, arg="id", pattern=IDENT) -> str:
    v = op.get(arg)
    if not isinstance(v, str) or not pattern.match(v):
        raise OpError(f"op {i} ({name}): {arg} is a short id of letters, digits, - and _ (no spaces), not {v!r}"
                      + (f" (you gave: {', '.join(op.get('_gave') or [])})" if v is None else ""))
    return v


def _ordered(first: list[tuple[str, object]], extra: dict) -> dict:
    seen = {k for k, _ in first}
    return {k: v for k, v in [*first, *((k, v) for k, v in extra.items() if k not in seen)] if v is not None}


def apply_ops(kind: str, text: str, ops: list, notes: list | None = None) -> str:
    """The text with the operations done, in order, as JSON (the one layout of ``remarks.dumps``). Raises OpError (with
    the operation's number) for any that cannot be. What an operation was given that it does not use is left out and said
    in ``notes``."""
    if not isinstance(ops, list) or not ops:
        raise OpError("ops is a list of operations")
    try:
        doc = remarks.raw(text)
    except remarks.TextError as exc:
        raise OpError(f"the text is {exc}; this cannot be changed by an operation: use edits")
    notes = notes if notes is not None else []
    made: set = set()   # the states an earlier operation of this call added
    for i, op in enumerate(ops, 1):
        if not isinstance(op, dict):
            raise OpError(f"op {i}: an object with op and its arguments")
        name = op.get("op")
        if name not in OP_NAMES:
            raise OpError(f"op {i}: op is one of {', '.join(OP_NAMES)}, not {name!r}")
        if kind not in FOR[name]:
            raise OpError(f"op {i} ({name}): this changes {schema.a_an(' or '.join(FOR[name]))}, and this is {schema.a_an(kind)}"
                          + (f": use {_INSTEAD[(kind, name)]}" if (kind, name) in _INSTEAD else
                             ": use edits or source" if kind in ("view", "skill", "block") and name != "set_key" else ""))
        op = {**op, "_gave": [k for k in op if k != "op"]}
        if name in _FIELD_OPS and not (isinstance(op.get("name"), str) and NAME.match(op["name"])):
            # said as id, with spaces, or only by its label: the name is its words in snake case
            said = op.get("name") or op.get("id") or op.get("label") or op.get("field")
            if isinstance(said, str) and said.strip():
                op = {**op, "name": re.sub(r"[^a-z0-9]+", "_", said.strip().lower()).strip("_")}
                op.pop("id", None)
                op.pop("field", None)
        takes = TAKES.get(f"{name}:{kind}") or TAKES[name]
        stray = [k for k in op if k not in ("op", "_gave", "_merge", *takes) and op[k] is not None]
        if stray:
            notes.append(f"op {i} ({name}): {', '.join(stray)} left out, {name} does not use them (it takes "
                         f"{', '.join(takes)})")
            op = {k: v for k, v in op.items() if k not in stray}
        if name == "add_state" and isinstance(op.get("id"), str) and (op["id"] in made or _has_state(kind, doc, op["id"])):
            # the state is there (said twice, or by an op before, or already in the text): what this one adds is its words
            if kind == "workflow":
                words = {k: v for k, v in op.items() if k in ("id", "label", "tone") and v or k == "terminal" and v is not None}
                if len(words) < 2:
                    raise OpError(f"op {i} ({name}): the state {op['id']!r} is already there; say a label, a tone or terminal to "
                                  f"change it (set_state), or add_work {{id}} to give it work")
                op, name = {"op": "set_state", "_gave": op.get("_gave"), **words}, "set_state"
            else:
                op = {**op, "_merge": True}
        _DO[name](kind, doc, op, i, name)
        work = op.get("work") if name == "add_state" else op if name == "add_work" else None
        if kind == "workflow" and isinstance(work, dict):
            group = next((work[k] for k in ACCESS if work.get(k)), None)
            wid = doc.get("id")
            notes.append(f"op {i} ({name}): who does this work is set on the workflow's Access tab (/workflows/{wid}/access)"
                         + (f": give {group} a way out of the state there" if group else ": give a group a way out of the state there"))
        if name == "add_state":
            made.add(op.get("id"))
        try:
            remarks.dumps(doc)
        except remarks.TextError as exc:   # a value that JSON cannot say
            raise OpError(f"op {i} ({name}): the result cannot be written ({exc})")
    return remarks.dumps(doc)


# --- a record type's fields
def _field(doc, name, i, opname) -> dict:
    f = _find(doc, "field", "name", name)
    if f is None:
        have = [x.get("name") for x in _own(doc.get("field"))]
        raise OpError(f"op {i} ({opname}): there is no field {name!r} in the text you can change"
                      + (f" (its own fields: {', '.join(map(str, have))})" if have else "")
                      + "; a field the type inherits from its parent is changed on the parent")
    return f


def _add_field(kind, doc, op, i, name):
    n = _ident(op, i, name, "name", NAME)
    if _find(doc, "field", "name", n) is not None:
        raise OpError(f"op {i} ({name}): the field {n!r} is already there: use set_field")
    extra = _extras(op, i, name)
    if "choices" in extra and "type" not in extra:
        extra["type"] = "choice"
    if extra.get("type") == "choice" and not extra.get("choices"):
        raise OpError(f"op {i} ({name}): a choice field needs choices (a list of the words it offers)")
    label = extra.pop("label", None) or _words(n)
    rest = {k: extra[k] for k in ("type", "required", "help", "choices") if k in extra}
    rest.update({k: v for k, v in extra.items() if k not in rest})
    _append(doc, "field", _ordered([("name", n), ("label", label)], rest))


def _remove_field(kind, doc, op, i, name):
    _need(op, i, name, "name")
    f = _field(doc, op["name"], i, name)
    doc["field"] = [x for x in doc["field"] if x is not f]
    if not doc["field"]:
        del doc["field"]


def _set_field(kind, doc, op, i, name):
    _need(op, i, name, "name")
    f = _field(doc, op["name"], i, name)
    extra = _extras(op, i, name)
    if not extra:
        raise OpError(f"op {i} ({name}): say what to set (label, required, help, choices, ... or set)")
    for k, v in extra.items():
        _set_key(f, k, v)


def _choices_of(doc, fname, i, opname) -> tuple[dict, list]:
    f = _field(doc, fname, i, opname)
    ch = f.get("choices")
    if not isinstance(ch, list):
        raise OpError(f"op {i} ({opname}): the field {fname!r} is not a choice field (it has no choices)")
    return f, ch


def _add_choice(kind, doc, op, i, name):
    _need(op, i, name, "name", "value")
    f, ch = _choices_of(doc, op["name"], i, name)
    v = _ident(op, i, name, "value", re.compile(r"^[^\n]{1,80}$"))
    if v in ch:
        raise OpError(f"op {i} ({name}): {v!r} is already a choice of {op['name']} ({', '.join(ch)})")
    f["choices"] = ch + [v]


def _remove_choice(kind, doc, op, i, name):
    _need(op, i, name, "name", "value")
    f, ch = _choices_of(doc, op["name"], i, name)
    if op["value"] not in ch:
        raise OpError(f"op {i} ({name}): {op['value']!r} is not a choice of {op['name']} ({', '.join(ch)})")
    f["choices"] = [c for c in ch if c != op["value"]]


# --- a record type's lifecycle: its states are the values of one field, its moves are lifecycle.transition
def _lifecycle(doc, i, opname) -> dict:
    lc = doc.get("lifecycle")
    if not isinstance(lc, dict):
        raise OpError(f"op {i} ({opname}): this type has no lifecycle of its own to change (it may take its parent's)")
    return lc


def _lifecycle_states(doc, lc: dict, i, opname) -> list:
    if isinstance(lc.get("states"), list):
        return lc["states"]
    f = _find(doc, "field", "name", lc.get("field"))
    if f is None:
        raise OpError(f"op {i} ({opname}): the state field {lc.get('field')!r} is not one of this type's own fields")
    ch = f.get("choices")
    return ch if isinstance(ch, list) else []


def _finished(op: dict, i: int, name: str) -> bool | None:
    """What an operation says of whether the work on a record is finished in the state (``terminal``), None for nothing."""
    if op.get("terminal") not in (None, True, False):
        raise OpError(f"op {i} ({name}): terminal is true or false: whether the work on a record is finished in the state")
    return op.get("terminal")


def _add_state_type(kind, doc, op, i, name):
    lc = _lifecycle(doc, i, name)
    sid = _ident(op, i, name)
    states = _lifecycle_states(doc, lc, i, name)
    if sid in states and not op.get("_merge"):
        raise OpError(f"op {i} ({name}): {sid!r} is already a state ({', '.join(states)})")
    if sid in states:
        pass
    elif isinstance(lc.get("states"), list):
        lc["states"] = states + [sid]
    else:
        _find(doc, "field", "name", lc.get("field"))["choices"] = states + [sid]
    for key, arg in (("labels", "label"), ("tones", "tone")):
        if op.get(arg):
            table = lc.get(key) if isinstance(lc.get(key), dict) else {}
            table[sid] = clean(op[arg], f"op {i} ({name}): {arg}")
            lc[key] = table
    _finished(op, i, name)
    for key in ("terminal", "final"):
        if op.get(key) is True and sid not in (lc.get(key) or []):
            lc[key] = list(lc.get(key) or []) + [sid]
    if op.get("terminal") is False and sid in (lc.get("terminal") or []):
        lc["terminal"] = [x for x in lc["terminal"] if x != sid]


def _add_move(kind, doc, op, i, name):
    lc = _lifecycle(doc, i, name)
    states = _lifecycle_states(doc, lc, i, name)
    _need(op, i, name, "from", "to")
    to = op["to"]
    if to not in states:
        raise OpError(f"op {i} ({name}): to {to!r} is not one of the type's states ({', '.join(states)}); add_state first")
    frm = op["from"] if isinstance(op["from"], list) else [op["from"]]
    bad = [f for f in frm if f != "*" and f not in states]
    if bad or not all(isinstance(f, str) for f in frm):
        raise OpError(f"op {i} ({name}): from {bad or frm!r} is not a state ({', '.join(states)}; \"*\" is every state that "
                      f"is not final)")
    extra = _extras(op, i, name)
    _append(doc, "lifecycle.transition", _ordered([("from", frm), ("to", to), ("label", extra.pop("label", None))], extra))


# --- a workflow's states and edges
def _states(doc) -> list[str]:
    return [x.get("id") for x in _own(doc.get("state"))]


def _work(sid: str, op: dict, doc, i, name, default_title: str) -> dict:
    title = op.get("title") or default_title
    wid = f"{sid}-work"
    if any(w.get("id") == wid for s in _own(doc.get("state")) for w in _own(s.get("work"))):
        wid += "-2"
    work = {"id": wid, "title": clean(title, f"op {i} ({name}): title"), "kind": "task"}
    if op.get("instructions"):
        work["instructions"] = clean(op["instructions"], f"op {i} ({name}): instructions")
    work.update({k: op[k] for k in ("assign_to", "due") if op.get(k) is not None})
    # a task has to ask for something: a note, as the work of the other states does
    work["fields"] = [{"name": "note", "label": "Note", "type": "text"}]
    return work


def _add_state_workflow(kind, doc, op, i, name):
    sid = _ident(op, i, name)
    if sid in _states(doc):
        raise OpError(f"op {i} ({name}): the state {sid!r} is already there ({', '.join(map(str, _states(doc)))})")
    label = clean(op.get("label") or _words(sid), f"op {i} ({name}): label")
    state = {"id": sid, "label": label}
    if op.get("tone"):
        state["tone"] = clean(op["tone"], f"op {i} ({name}): tone")
    if _finished(op, i, name) is not None:
        state["terminal"] = op["terminal"]
    work = op.get("work")
    if work is not None:
        if not isinstance(work, dict):
            raise OpError(f"op {i} ({name}): work is an object: {{{', '.join(WORK)}}}")
        extra = [k for k in work if k not in (*WORK, *ACCESS)]
        if extra:
            raise OpError(f"op {i} ({name}): work takes {', '.join(WORK)}, not {', '.join(extra)}")
        state["work"] = [_work(sid, work, doc, i, name, label)]
    _append(doc, "state", state)


def _state_of(doc, sid, i, name) -> dict:
    s = _find(doc, "state", "id", sid)
    if s is None:
        raise OpError(f"op {i} ({name}): there is no state {sid!r} (the states: {', '.join(map(str, _states(doc)))})")
    return s


def _add_work(kind, doc, op, i, name):
    _need(op, i, name, "id")
    s = _state_of(doc, op["id"], i, name)
    if _own(s.get("work")):
        raise OpError(f"op {i} ({name}): the state {op['id']!r} has work already: change it with edits")
    s["work"] = [*(s.get("work") or []), _work(op["id"], op, doc, i, name, str(s.get("label") or op["id"]))]


def _remove_outcome_refs(node, edge_id: str) -> None:
    """Take an edge's id out of the ``outcomes`` of the fields that named it."""
    if isinstance(node, dict):
        oc = node.get("outcomes")
        if isinstance(oc, list) and edge_id in oc:
            left = [x for x in oc if x != edge_id]
            if left:
                node["outcomes"] = left
            else:
                del node["outcomes"]
        for v in list(node.values()):
            _remove_outcome_refs(v, edge_id)
    elif isinstance(node, list):
        for v in node:
            _remove_outcome_refs(v, edge_id)


def _add_edge(kind, doc, op, i, name):
    eid = _ident(op, i, name)
    edges = _own(doc.get("edge"))
    if eid == "start" or any(e.get("id") == eid for e in edges):
        raise OpError(f"op {i} ({name}): the edge id {eid!r} is taken (or is 'start'); the edges: "
                      f"{', '.join(str(e.get('id')) for e in edges)}")
    _need(op, i, name, "from", "to")
    st = _states(doc)
    for arg in ("from", "to"):
        if not isinstance(op[arg], str) or op[arg] not in st:
            raise OpError(f"op {i} ({name}): {arg} {op[arg]!r} is not a state of the workflow (the states: "
                          f"{', '.join(map(str, st))}); add_state first")
    extra = _extras(op, i, name)
    _append(doc, "edge", _ordered([("id", eid), ("label", extra.pop("label", None) or _words(eid)), ("from", op["from"]),
                                   ("to", op["to"])], extra))


def _drop(doc, path: str, item: dict) -> None:
    doc[path] = [x for x in doc[path] if x is not item]
    if not doc[path]:
        del doc[path]


def _remove_edge(kind, doc, op, i, name):
    _need(op, i, name, "id")
    e = _find(doc, "edge", "id", op["id"])
    if e is None:
        raise OpError(f"op {i} ({name}): there is no edge {op['id']!r} (the edges: "
                      f"{', '.join(str(x.get('id')) for x in _own(doc.get('edge')))})")
    _drop(doc, "edge", e)
    _remove_outcome_refs(doc, op["id"])


def _to_of(node, sid) -> bool:
    if isinstance(node, dict):
        return node.get("to") == sid or any(_to_of(v, sid) for v in node.values())
    if isinstance(node, list):
        return any(_to_of(v, sid) for v in node)
    return False


def _remove_state(kind, doc, op, i, name):
    _need(op, i, name, "id")
    sid = op["id"]
    s = _state_of(doc, sid, i, name)
    if _to_of(doc.get("start"), sid):
        raise OpError(f"op {i} ({name}): {sid!r} is where records start (the start table's to): change that with "
                      f"edits first")
    gone = [e.get("id") for e in _own(doc.get("edge")) if sid in (e.get("from"), e.get("to"))]
    for eid in gone:
        _drop(doc, "edge", _find(doc, "edge", "id", eid))
    _drop(doc, "state", s)
    for eid in gone:
        _remove_outcome_refs(doc, eid)


def _set_in(path: str, doc, op, i, name, ident: str):
    _need(op, i, name, "id")
    t = _find(doc, path, "id", op["id"])
    if t is None:
        have = [str(x.get("id")) for x in _own(doc.get(path))]
        raise OpError(f"op {i} ({name}): there is no {ident} {op['id']!r} (the {ident}s: {', '.join(have)})")
    extra = {}
    for arg in ("label", "tone", "from", "to"):
        if op.get(arg) is not None:
            extra[arg] = clean(op[arg], f"op {i} ({name}): {arg}")
    extra.update(_extras(op, i, name, skip=("label", "tone")))
    if not extra:
        raise OpError(f"op {i} ({name}): say what to set (label, tone, ... or set)")
    if path == "edge":
        st = _states(doc)
        for arg in ("from", "to"):
            if arg in extra and extra[arg] not in st:
                raise OpError(f"op {i} ({name}): {arg} {extra[arg]!r} is not a state (the states: {', '.join(map(str, st))})")
    for key2, v in extra.items():
        _set_key(t, key2, v)


def _set_state(kind, doc, op, i, name):
    _finished(op, i, name)
    _set_in("state", doc, op, i, name, "state")


def _set_edge(kind, doc, op, i, name):
    _set_in("edge", doc, op, i, name, "edge")


def _set_top(kind, doc, op, i, name):
    s = op.get("set")
    if not isinstance(s, dict) or not s:
        raise OpError(f"op {i} ({name}): set is an object of the top-level keys to write, like {{\"summary\": \"...\"}}")
    for k, v in s.items():
        if not KEY.match(str(k)) or k == "id":
            raise OpError(f"op {i} ({name}): {k!r} cannot be set here" + (" (an id is not changed)" if k == "id" else ""))
        v = None if v is None else clean(v, f"op {i} ({name}): {k}")
        have = doc.get(k)
        if v is not None and (isinstance(have, dict) or (isinstance(have, list) and have and isinstance(have[0], dict))):
            raise OpError(f"op {i} ({name}): {k} is written inside a table, not at the top: use edits")
        _set_key(doc, k, v, scalars_first=True)


def _has_state(kind, doc, sid) -> bool:
    try:
        if kind == "workflow":
            return sid in _states(doc)
        lc = doc.get("lifecycle")
        return isinstance(lc, dict) and sid in _lifecycle_states(doc, lc, 0, "add_state")
    except OpError:
        return False


def _add_state(kind, doc, op, i, name):
    (_add_state_type if kind == "type" else _add_state_workflow)(kind, doc, op, i, name)


_DO = {"add_field": _add_field, "remove_field": _remove_field, "set_field": _set_field, "add_choice": _add_choice,
       "remove_choice": _remove_choice, "add_state": _add_state, "remove_state": _remove_state,
       "set_state": _set_state, "add_work": _add_work, "add_edge": _add_edge, "remove_edge": _remove_edge,
       "set_edge": _set_edge, "add_move": _add_move, "set_key": _set_top}
