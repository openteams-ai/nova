"""The workflow editor's model, written out as the JSON a workflow is authored in.

The visual editor (``editor`` in ``assets.py``) edits a workflow as the document ``remarks.raw`` reads from its text:
``start``, ``state`` with its ``work``, and ``edge`` with its ``do`` (see
``nova/states.py``). It sends that document here, and the hub writes the text: the same text is checked as it
is edited, shown in the text tab, and proposed. Keys the editor has no control for are kept as they were read.

A workflow in the old form (a list of ``[[steps]]``) is not opened in the editor: it says so and offers the text.
"""

from __future__ import annotations

import json
import re

from .. import expr, gates, remarks, states
from ..bpmn import slug

HEAD = ("id", "title", "record", "summary")
DROP_FALSE = {"persons_only", "from_their_chat", "required", "terminal", "uncounted", "in_force", "locked", "put_aside", "by_automation", "final"}  # false is what leaving them out says
CONDITIONS = ("when", "until", "agent_criteria")
# kept to the letter: there a blank says something (a ``params`` value clears a field, an empty ``signatures`` lets none be given,
# an empty ``out_of_use`` or ``drop_revision`` is still said)
AS_WRITTEN = ("params", "signatures", "out_of_use", "drop_revision")


def is_old_form(data) -> bool:
    """Whether a workflow's document is written in the old form, as a list of steps, rather than states and edges."""
    return isinstance(data, dict) and "steps" in data and not ("state" in data or "start" in data or "edge" in data)


def _clean(v):
    """What the editor's model says, without what an empty control leaves behind (blank text, empty lists). What is under a
    key of ``AS_WRITTEN`` stays as it is."""
    if isinstance(v, dict):
        out = {}
        for k, x in v.items():
            if str(k).startswith("_"):
                continue
            if k in AS_WRITTEN:
                out[str(k)] = x
                continue
            x = _clean(x)
            if k in gates.GROUPS and x == []:   # a group of gates with none in it yet: the check says so, as it is written
                out[k] = x
            if x is None or (isinstance(x, (str, list, dict)) and not x) or (x is False and k in DROP_FALSE):
                continue
            out[str(k)] = x
        return out
    if isinstance(v, list):
        return [_clean(x) for x in v if x is not None]
    return v


def _aot(v) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(x, dict) for x in v)


def _edge_order(states: list, edges: list) -> list[int]:
    """The positions of the edges in the order the text writes them: grouped by the state they leave, in the states'
    order, the rest after."""
    order = dict.fromkeys(i for s in states for i, e in enumerate(edges) if e.get("from") == s.get("id"))
    return list(order) + [i for i in range(len(edges)) if i not in order]


def editor_text(model: dict) -> str:
    """The workflow's text (JSON, the one layout of ``remarks.dumps``) from the editor's model: its own keys, its tables
    (``trigger``, ``start``...), what the starter gives, then the states and, after them, the edges grouped by the state they
    leave. Keys the editor has no control for, remarks among them, are kept as they were read."""
    if not isinstance(model, dict):
        raise ValueError("the workflow is a table of its keys")
    doc = _clean(model)
    out: dict = {k: doc[k] for k in HEAD if k in doc}
    rest = {k: v for k, v in doc.items() if k not in HEAD}
    if "remark" in rest:
        out = {"remark": rest.pop("remark"), **out}
    out.update({k: v for k, v in rest.items() if not isinstance(v, dict) and not _aot(v)})
    out.update({k: v for k, v in rest.items() if isinstance(v, dict)})
    states = doc.get("state") if _aot(doc.get("state")) else []
    edges = doc.get("edge") if _aot(doc.get("edge")) else []
    out.update({k: v for k, v in rest.items() if _aot(v) and k not in ("state", "edge")})
    if states:
        out["state"] = states
    ordered = [edges[i] for i in _edge_order(states, edges)]
    if ordered:
        out["edge"] = ordered
    return remarks.dumps(out)


# what a type says of a move made by hand that finishing a piece of work cannot give: the move's own dialog asks it
BY_HAND = ("asks", "requires", "sign", "comment", "only_by", "opens", "writes", "confirm", "screen")


def from_lifecycle(rt, tone=lambda st: None) -> dict | None:
    """What a new workflow about ``rt`` starts from in the editor: the type's own lifecycle as states and ways out
    (``{"start", "state", "edge"}``), so that once the type names the workflow the record's status is where its work is, and
    its page draws one line. None for a type with no states to walk, or one whose records follow a workflow already. ``tone``:
    how a state reads (``done``, ``ended``...), or None.

    A stage for each state, in its words; its moves are the ways out. A stage with a way out has one task, given to no one in
    particular, since a record leaves a stage by its work. Two things stay the type's, made by hand on the record's page as
    before: a correction open from every state, and the way back out of a state the type says the work is finished in
    (reopening what is done): such a stage is marked so (``terminal``), and the work starts again where that move puts the record
    (the start's ``Walk it from``). For a type that marks none, one that reads as over is offered as such a state: its author sees
    the tick in the editor, and leaves it or takes it out. A move
    that says more than where it goes (``BY_HAND``), where the task has other ways to end, is made by its own dialog while
    the task is open (``moves``) and is a way out only then."""
    lc = rt.stages
    if not lc or rt.workflow:
        return None
    order, first, at = lc["states"], lc["initial"], f"record.{lc['field']} == "
    reads, marks = {st: tone(st) for st in order}, bool(set(lc["terminal"]) - set(lc["unmarked"]))

    def out(st: str) -> list[dict]:
        ways = [t for t in lc["transition"] if st in t["from"] and t["to"] != st and not t.get("abandon")]
        over = st in lc["terminal"] or not marks and st != first and reads[st] in ("done", "ended") and all(
            reads[t["to"]] == "ended" or order.index(t["to"]) < order.index(st) for t in ways)
        return [] if over else ways
    ways = {st: out(st) for st in order}
    if not ways[first]:
        return None
    taken = {states.START}

    def fresh(*said: str) -> str:
        """An id made of the first of ``said`` that is free, else of the last with a number."""
        names = [slug(x) for x in said]
        name = next((x for x in names if x not in taken), None)
        n = 2
        while name is None or name in taken:
            name, n = f"{names[-1]}-{n}", n + 1
        taken.add(name)
        return name
    stages, edges = [], []
    for st in order:
        stage = {"id": st, "label": rt.state_label(st), **({"tone": reads[st]} if reads[st] else {}), **({} if ways[st] else {"terminal": True})}
        by_hand = [t for t in ways[st] if len(ways[st]) > 1 and t["by"] != "workflow"
                   and (t["to"] in lc["gone"] or any(t.get(k) for k in BY_HAND))]
        if ways[st]:
            stage["work"] = [{"id": fresh(f"do {st}"), "title": "Do the work", "kind": "task",
                              **({"when": at + repr(st), "moves": list(dict.fromkeys(t["to"] for t in by_hand))} if by_hand else {}),
                              "context": [f"record:{rt.data_class}"],
                              "fields": [{"name": "note", "label": "Note", "type": "text"}]}]   # a task asks for something
        stages.append(stage)
        edges += [{"id": fresh(t["label"], f"{t['label']} {st}"), "from": st, "to": t["to"], "label": t["label"],
                   **({"when": at + repr(t["to"])} if any(t is x for x in by_hand) else {})} for t in ways[st]]
    led = {first}   # where the work leads from the first; into the rest a record is put by a move of the type's own
    for _ in order:
        led |= {e["to"] for e in edges if e["from"] in led}
    put = {t["to"] for t in lc["transition"] if "*" in t["from"] or any(not ways[f] for f in t["from"])} | set(lc["starts"])
    walk = [st for st in order if ways[st] and st != first and (st in put or st not in led)]
    return {"start": {"to": first, **({"do": [{"id": fresh(f"from {st}"), "title": f"Walk it from {rt.state_label(st)}",
                                               "when": at + repr(st), "to": st} for st in walk]} if walk else {})},
            "state": stages, "edge": edges}


def source_of(form: dict) -> str:
    """The text a proposal sends: the text editor's, else the visual editor's model written out."""
    source = str(form.get("source") or "")
    if source.strip() or not form.get("model"):
        return source
    try:
        return editor_text(json.loads(form["model"]))
    except (ValueError, TypeError):
        return ""


# the key of a step, state or edge a problem is about, when its words start with it or say it in other words
_KEYS = states.KEYS["work"] | states.KEYS["automation"] | {"from", "terminal", *states.MARK_KEYS}
_SAYS = {"there is no skill": "skill", "there is no action": "action", "an automation names its action": "action",
         "a gate needs the meaning": "meaning", "a wait needs until": "until", "a diversion says when": "when", "the work on a state is": "kind",
         "nothing leads out of it": "terminal", "the work is finished there": "terminal", "an id ": "id", "an edge's id": "id", "give every state its id": "id", "give it its id": "id", "two ": "id",
         "field ": "fields", "there is no gate": "gates"}
_NO_RECORD = ": state moves the run's record; the workflow is about none"


def _field(problem: str) -> dict:
    """The control of a part's form that a problem is about, if its words tell."""
    if getattr(problem, "param", None):
        return {"param": problem.param}
    before = ""
    for said in problem.split(": ")[1:]:
        param = re.search(r"its parameter '(\w+)'", said) or "." in before and re.match(r"(\w+) (?:takes|is required|is a record's)", said)
        before = said
        if param:
            return {"param": param[1]}
        gate = re.match(r"gate ([\w-]+)$", said)
        if gate:
            return {"field": "gates", "gate": gate[1]}
        key = next((k for start, k in _SAYS.items() if said.startswith(start)), None) or said.split(" ")[0]
        if key in _KEYS:
            return {"field": key}
    return {}


def places(data, problems: list[str], model: dict | None = None, record_type=None) -> list[dict | None]:
    """Where each problem of a workflow's document is, for the editor to lead there, one for each: ``{"at": [...]}`` (a
    part, as ``states.Problem.place``; ``[]``: the workflow's own settings) with the ``field`` or action ``param`` it is
    about when the words tell; ``{"type": id, "href": ...}`` for one in the record type (``record_type(id)`` gives its
    address, or None for who may not read it); None where there is no one place. ``model``: the editor's model the text
    was written from, whose edges may be in another order."""
    data = data if isinstance(data, dict) else {}
    steps: dict = {}  # id -> the places of the compiled steps that have it
    try:
        for s in states.compile_states(data, [])[0]:
            steps.setdefault(str(s.get("id")), []).append(s["place"])
        edges = [str(e.get("id")) for e in data.get("edge") or []]
    except Exception:  # noqa: BLE001 - what cannot be read has no places; its problems say why
        edges = []
    written = _clean(model) if model else {}
    order = _edge_order(written.get("state") or [], written["edge"]) \
        if _aot(written.get("state") or None) and _aot(written.get("edge")) else None

    def at(place, problem):
        if order and place and place[0] in ("edge", "do") and place[1] >= 0:
            place = (place[0], order[place[1]], *place[2:])
        return {"at": list(place), **_field(problem)}

    def where(problem):
        head = problem.partition(": ")[0]
        if problem.startswith("lifecycle."):
            return {"type": data.get("record"), "href": record_type and record_type(data.get("record"))}
        if problem.endswith(_NO_RECORD):
            return {"at": [], "field": "record", "needs": "record"}
        place = getattr(problem, "place", None)
        edge = re.match(r"step [^:]+: edge ([^:]+): when", problem)  # a way out's condition, read by a step
        if edge and edge[1] in edges:
            return at(("edge", edges.index(edge[1])), problem)
        if place == ("input",) or head.startswith("input "):
            return {"at": [], "field": "input"}
        if place:
            return at(place, problem)
        if head.startswith("edge ") and head[5:] in edges:   # its gates
            return at(("edge", edges.index(head[5:])), problem)
        if head.startswith("step ") and len(steps.get(head[5:], ())) == 1:
            return at(steps[head[5:]][0], problem)
        if head == "start":
            return at(("start",), problem)
        if head in ("id", "title", "record"):
            return {"at": [], "field": head}
        if head.startswith("trigger."):
            return {"at": [], "field": head[8:]}
        if head == "deadline":
            return {"at": [], "field": "escalate_to" if "there is no group" in problem else "within"}
        return None

    return [where(p) for p in problems]


def condition_words(data, say=None) -> dict:
    """Each condition the workflow says, in words, for the editor to show beside it (``expr.words``, or ``say(condition)``
    where the page can say it better: a status by its name)."""
    out: dict = {}

    def walk(v):
        if isinstance(v, dict):
            for k, x in v.items():
                if k in CONDITIONS and isinstance(x, str) and x.strip():
                    out[x] = (say(x) if say else "") or expr.words(x)
                else:
                    walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)
    walk(data)
    return out
