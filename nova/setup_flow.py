"""Setup's workflow: the one way everything in Setup goes from a draft into force (issue #623, phase 8), and beside it one workflow of the
same small kind for each sort of thing that is asked for and approved (``ASKS``, #772). A definition of its own kind, which can say very little: states, moves between them, which groups make each move, whether it asks for a comment or a
signature, and gates of the library.

It is no workflow of the engine's (``nova/workflows.py``). Nothing runs by it: no automation, action, code, agent or schedule has a word in
it to be written with, so none can be put there, on whichever way the text comes (:func:`parse`). Nova asks it where a definition is
written, sent, moved on, approved, sent back or retired (``SetupFlowMixin``), and the specifications' records have its states and moves as
their lifecycle (``nova/approved.py``).

Three states are always there, by their ids: ``draft`` (a change is written), ``in-force`` and ``retired``. They may be called something else.
Whatever is between draft and in force is a state in which somebody looks at the change. And this is always kept, whatever the text says:

* what is in force came there from such a state, by an approval that a policy owner signs;
* there is such a way, somebody can go it, and what is in force can be changed again: a text without is refused.

Whether a second person approves is said here, by two gates on a move that approves or retires (#772): ``not-earlier`` with
``wrote`` (not whoever asked for it) and, beside it in an ``any``, ``owner-alone`` (or the organization's owner alone, with a reason that
is kept). Nova's code asks for neither on its own: ``Hub.approval_refusal`` does what the gates say, as they were when the change was
proposed. A text without ``approvals`` was written before they were said, and is read with both (``explicit``).

So a change of this workflow goes through it as it stands, like any other. Where nobody can go it any more, because people left, the
organization's owner puts the one Nova came with back from Settings (``restore_setup_flow``).

A workflow of what is asked for (``ASKS``) has two states that are always there, ``asked`` and ``in-force``, and one move, ``Approve``. What an
organization changes is that move: its groups and its two gates (and ``a-person``, which holds anyway). The change of such a workflow is
approved by Setup's own. What waits keeps the gates it was asked under (``Hub.kept_rule``). Nova's code keeps, whatever one says: an approver
is a person, active, and a policy owner; an approval is signed; an agent approves nothing.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

from . import acting, gates, person_paths, remarks, schema
from .groups import HUB
from .workflows import ID, DefinitionError

KIND = "setup"
FLOW = "setup"                     # the id of the one there is
DRAFT, REVIEW, IN_FORCE, RETIRED = "draft", "review", "in-force", "retired"
ASKED = "asked"                    # where what is asked for waits, in the workflows of ``ASKS``
PEOPLE, AGENTS, OUTSIDE, RULES, MODULES = "people", "agents", "outside", "rules", "modules"
# the workflows of what is asked for, each by its id: what it is called, and what it is about
ASKS = {PEOPLE: ("People and groups", "giving somebody a group that approves or manages, switching somebody off, and a way in for a member"),
        AGENTS: ("Agents and services", "what an agent may do and the Frames agents are given"),
        OUTSIDE: ("Outside connections", "outside services, internet access and hosted models"),
        RULES: ("Access and settings", "access lists, permission specifications of a space, groups and what they may do, groups by signing "
                                       "in, settings and the overlay's own changes"),
        MODULES: ("Modules and connectors", "installing, upgrading and removing modules and connectors, the review of their code and of the "
                                            "overlay's, and where a connector reaches")}
ALWAYS = {DRAFT: "a change is written in it", IN_FORCE: "what is in it is what the organization runs by", RETIRED: "what is no longer used is in it"}
KEYS, STATE_KEYS = {"id", "state", "move", "approvals"}, {"id", "label"}
MOVE_KEYS = {"from", "to", "label", "groups", "comment", "sign", "gates"}
OUT_OF = {DRAFT: "to a state in which somebody looks at it", IN_FORCE: f"to {DRAFT} (a change of it) or to {RETIRED}", RETIRED: f"to {DRAFT}"}
MOST = 12                          # states: more than anyone reads
NOT_HERE = ("Setup's workflow holds states and moves, with the groups that make a move, a comment, a signature and gates: no automation, action, "
            "code, agent or schedule")
GATES = {"a-person": set(), "not-earlier": {"wrote"}}   # of Nova's own, those that a version of a definition can be asked about, with the settings that can
SECOND = {"gate": "not-earlier", "wrote": True}        # not whoever asked for it
ALONE = {"gate": "owner-alone"}                        # or the organization's owner, alone, with a reason: only beside SECOND in an ``any``
EXCUSED = {"any": [SECOND, ALONE]}
SECOND_WORDS = "not whoever asked for it"
ALONE_WORDS = "or the organization's owner, alone, with a reason that is kept"

SHIPPED = remarks.dumps({
    "remark": ["The one way everything in Setup goes into force (nova/setup_flow.py)."],
    "id": FLOW,
    "approvals": "gates",
    "state": [{"id": DRAFT, "label": "Draft"}, {"id": REVIEW, "label": "In review"}, {"id": IN_FORCE, "label": "In force"},
              {"id": RETIRED, "label": "Retired"}],
    "move": [
        {"from": DRAFT, "to": REVIEW, "label": "Send for review"},
        {"from": REVIEW, "to": IN_FORCE, "label": "Approve", "sign": True, "gates": [EXCUSED]},
        {"from": REVIEW, "to": DRAFT, "label": "Send back"},
        {"from": IN_FORCE, "to": DRAFT, "label": "Change it"},
        {"from": IN_FORCE, "to": RETIRED, "label": "Retire", "gates": [EXCUSED]},
        {"from": RETIRED, "to": DRAFT, "label": "Bring back"},
    ]})


def shipped(fid: str) -> str:
    """The text Nova comes with for Setup's workflow (``FLOW``) or one of ``ASKS``: a second person, whom the owner may stand in for."""
    if fid == FLOW:
        return SHIPPED
    title, about = ASKS[fid]
    return remarks.dumps({
        "remark": [f"{title}: who approves {about} (nova/setup_flow.py)."],
        "id": fid,
        "approvals": "gates",
        "state": [{"id": ASKED, "label": "Asked for"}, {"id": IN_FORCE, "label": "In force"}],
        "move": [{"from": ASKED, "to": IN_FORCE, "label": "Approve", "sign": True, "gates": [EXCUSED]}]})


def title_of(fid: str) -> str:
    """What the workflow of the id is called."""
    return ASKS[fid][0] if fid in ASKS else "Setup"


def name_of(fid: str) -> str:
    """The same as its record and page are headed."""
    return ASKS[fid][0] if fid in ASKS else "Setup's workflow"


def second(two: bool) -> str:
    """Who approves what is asked for, in words."""
    return "a second policy owner" if two else "a policy owner"


def another(two: bool) -> str:
    """The same, of whoever isn't the one reading."""
    return "another policy owner" if two else "a policy owner"


def strictest(rules) -> list[bool]:
    """Of several ``(a second person is asked, the owner may approve alone)``, the one that asks most."""
    rules = [list(r) for r in rules]
    two = any(two for two, _ in rules)
    return [two, two and all(alone for asked, alone in rules if asked)]


@dataclass
class Flow:
    states: list[dict]             # {"id", "label"}, in the order they are shown
    moves: list[dict]              # {"from", "to", "label", "groups", "comment", "sign", "gates"}
    source: str = ""
    id: str = FLOW
    title: str = "Setup"           # what it is called: the Setup workflow

    @property
    def between(self) -> list[str]:
        """The states in which somebody looks at a change."""
        return [s["id"] for s in self.states if s["id"] not in ALWAYS]

    @property
    def first(self) -> str:
        """Where a change that is sent goes."""
        return next(m["to"] for m in self.moves if m["from"] == DRAFT)

    def label(self, state: str) -> str:
        return next((s["label"] for s in self.states if s["id"] == state), state)

    def move(self, frm: str, to: str) -> dict | None:
        return next((m for m in self.moves if (m["from"], m["to"]) == (frm, to)), None)

    def out_of(self, state: str) -> list[dict]:
        return [m for m in self.moves if m["from"] == state]

    @property
    def approves_from(self) -> list[str]:
        """The states out of which a change is approved."""
        return [m["from"] for m in self.moves if m["to"] == IN_FORCE]

    def meaning(self, move: dict) -> str | None:
        """What a signature on the move is given as; None where it takes none, or its own: an approval's and a retirement's."""
        return move["label"] if move["sign"] and move["to"] not in (IN_FORCE, RETIRED) else None


# ------------------------------------------------------------------------------------------------ what a move says of a second person
def flat(listed):
    """The gates that all have to hold, ``all`` opened."""
    for x in listed or []:
        if isinstance(x, dict) and isinstance(x.get("all"), list):
            yield from flat(x["all"])
        else:
            yield x


def excused(x) -> bool:
    """Whether it is "not whoever asked for it, or the organization's owner alone"."""
    said = lambda xs: sorted(json.dumps(y, sort_keys=True) for y in xs)   # noqa: E731
    return isinstance(x, dict) and set(x) == {"any"} and isinstance(x["any"], list) and said(x["any"]) == said(EXCUSED["any"])


def asked_of(listed) -> list:
    """The gates asked as any gate is: all but the excused one, which the approval itself does (``Hub.approval_refusal``)."""
    return [x for x in flat(listed) if not excused(x)]


def rule(move: dict) -> tuple[bool, bool]:
    """``(a second person is asked, the organization's owner may approve alone)``, as the gates of the move say."""
    listed = list(flat(move.get("gates")))
    plain, or_alone = SECOND in listed, any(map(excused, listed))
    return plain or or_alone, or_alone and not plain


def explicit(doc: dict) -> dict:
    """A text written before its gates said who approves, with the two gates on every move that approves or retires."""
    if "approvals" in doc or not isinstance(doc.get("move"), list):
        return doc
    moves = []
    for m in doc["move"]:
        if isinstance(m, dict) and m.get("to") in (IN_FORCE, RETIRED):
            had = m.get("gates") or []
            if isinstance(had, list) and not any(map(excused, flat(had))):
                m = {**m, "gates": [*had, EXCUSED]}
        moves.append(m)
    return {**doc, "approvals": "gates", "move": moves}


# ------------------------------------------------------------------------------------------------ reading one
def parse(source: str, hub=None) -> Flow:
    """Read the text. Raises DefinitionError with everything that is wrong with it by itself, and (``hub``) in that organization."""
    try:
        doc = remarks.loads(source)
    except remarks.TextError as exc:
        raise DefinitionError([f"Setup's workflow is {exc}"]) from None
    if not isinstance(doc, dict):
        raise DefinitionError(["Setup's workflow is an object with state and move"])
    if isinstance(doc.get("id"), str) and doc["id"] in ASKS:
        return _parse_ask(doc, source, hub)
    doc = explicit(doc)
    out = _strangers(doc, KEYS, "")
    if doc.get("approvals") != "gates":
        out.append('approvals: "gates", for its gates say who approves')
    if doc.get("id") != FLOW:
        out.append(f"id: there is one workflow of Setup, {FLOW!r}")
    states, wrong = _states(doc.get("state"))
    out += wrong
    moves, wrong = _moves(doc.get("move"), {s["id"]: s["label"] for s in states})
    out += wrong
    flow = Flow(states=states, moves=moves, source=source)
    if not out:
        out = _always_kept(flow) or (hub.setup_flow_problems(flow) if hub is not None else [])
    if out:
        raise DefinitionError(list(dict.fromkeys(out)))
    return flow


def _parse_ask(doc: dict, source: str, hub) -> Flow:
    """A workflow of what is asked for: the two states Nova comes with, one move between them, and nothing else."""
    fid = doc["id"]
    fixed = remarks.meaning(shipped(fid))
    states = fixed["state"]
    out = _strangers(doc, KEYS, "")
    if doc.get("approvals") != "gates":
        out.append('approvals: "gates", for its gates say who approves')
    if doc.get("state") != states:
        out.append("state: what is asked for is Asked for or In force: what waits here has no place to stand in another state yet")
    raw = doc.get("move")
    if not isinstance(raw, list) or len(raw) != 1 or not isinstance(raw[0], dict) or (raw[0].get("from"), raw[0].get("to")) != (ASKED, IN_FORCE):
        out.append(f"move: one, from {ASKED} to {IN_FORCE}: what waits here has no place to stand in another state yet")
        raise DefinitionError(out)
    moves, wrong = _moves(raw, {x["id"]: x["label"] for x in states})
    out += wrong
    if moves and moves[0]["comment"]:
        out.append("move asked to in-force: comment: the approval of what is asked for has nowhere to take one yet")
    flow = Flow(states=list(states), moves=moves, source=source, id=fid, title=title_of(fid))
    if not out and hub is not None:
        out = hub.setup_flow_problems(flow)
    if out:
        raise DefinitionError(list(dict.fromkeys(out)))
    return flow


def _strangers(table: dict, keys: set, where: str) -> list[str]:
    more = [str(k) for k in table if k not in keys]
    return [f"{where}{', '.join(more)}: {NOT_HERE}"] if more else []


def _states(raw) -> tuple[list[dict], list[str]]:
    if not isinstance(raw, list) or not all(isinstance(s, dict) for s in raw):
        return [], ["state: a list of states, each with its id and label"]
    out, wrong = [], []
    for s in raw:
        sid, label = s.get("id"), s.get("label")
        wrong += _strangers(s, STATE_KEYS, f"state {sid}: ")
        if not isinstance(sid, str) or not ID.fullmatch(sid):
            wrong.append(f"state {sid!r}: its id is lower-case letters, digits and dashes")
            continue
        label = label.strip() if isinstance(label, str) and label.strip() else schema.human(sid)
        if len(label) > 60:
            wrong.append(f"state {sid}: its name is at most 60 characters")
        if sid in [x["id"] for x in out] or label.casefold() in [x["label"].casefold() for x in out]:
            wrong.append(f"state {sid}: there is one of that {'id' if sid in [x['id'] for x in out] else 'name'} already")
        out.append({"id": sid, "label": label})
    wrong += [f"state {sid}: it is always there, for {why}: call it something else, but keep it" for sid, why in ALWAYS.items()
              if sid not in [x["id"] for x in out]]
    if len(out) > MOST:
        wrong.append(f"state: at most {MOST}")
    return out, wrong


def _moves(raw, labels: dict[str, str]) -> tuple[list[dict], list[str]]:
    if not isinstance(raw, list) or not all(isinstance(m, dict) for m in raw):
        return [], ["move: a list of moves, each from one state to another"]
    out, wrong = [], []
    for m in raw:
        frm, to = m.get("from"), m.get("to")
        where = f"move {frm} to {to}"
        wrong += _strangers(m, MOVE_KEYS, f"{where}: ")
        if lost := [s for s in (frm, to) if not isinstance(s, str) or s not in labels]:
            wrong.append(f"{where}: there is no state {lost[0]!r}")
            continue
        if any((frm, to) == (x["from"], x["to"]) for x in out):
            wrong.append(f"{where}: it is there twice")
        if why := _not_a_way(frm, to):
            wrong.append(f"{where}: {why}")
        label = m.get("label")
        groups = m.get("groups") or []
        if not isinstance(groups, list) or not all(isinstance(g, str) and g for g in groups):
            wrong.append(f"{where}: groups: a list of groups, by their ids")
            groups = []
        for k in ("comment", "sign"):
            if m.get(k) not in (None, True, False):
                wrong.append(f"{where}: {k} is true or false")
        if to in (IN_FORCE, RETIRED) and m.get("sign") is False:
            two = rule(m)[0] if isinstance(m.get("gates"), list) else False
            wrong.append(f"{where}: it is always signed" + (", by a second person" if two else ""))
        if m.get("gates"):
            wrong += _gates_wrong(m["gates"], frm, to, where)
        out.append({"from": frm, "to": to, "label": label.strip() if isinstance(label, str) and label.strip() else labels[to],
                    "groups": list(dict.fromkeys(groups)), "comment": m.get("comment") is True,
                    "sign": m.get("sign") is True or to in (IN_FORCE, RETIRED), "gates": m.get("gates") or []})
    return out, wrong


def _not_a_way(frm: str, to: str) -> str | None:
    """Why no move goes there from here, whatever it asks; None where one may."""
    if frm == to:
        return "a move goes to another state"
    if frm == DRAFT and to in ALWAYS or frm == IN_FORCE and to not in (DRAFT, RETIRED) or frm == RETIRED and to != DRAFT:
        return f"out of {frm} it goes {OUT_OF[frm]}"
    if to == RETIRED and frm != IN_FORCE:
        return "only what is in force is retired: what never was goes back to draft"
    return None


def _gates_wrong(raw, frm: str, to: str, where: str) -> list[str]:
    """What is wrong with a move's gates that shows without the library."""
    wrong = gates.shape_problems(raw, f"{where}: gates")
    approves = to == RETIRED or to == IN_FORCE and frm not in ALWAYS
    if not wrong and not approves and any(map(excused, flat(raw))):
        wrong.append(f"{where}: gate owner-alone: only on a move that approves or retires")
    for x in [] if wrong else gates.each(asked_of(raw)):
        if x["gate"] == ALONE["gate"]:
            wrong.append(f'{where}: gate owner-alone: say it in "any", beside gate not-earlier with "wrote": true, and nothing else')
        elif x["gate"] in GATES:
            if more := sorted(set(x) - {"gate"} - GATES[x["gate"]]):
                wrong.append(f"{where}: gate {x['gate']}: {', '.join(more)}: there is no such thing to ask of a definition")
            if x["gate"] == "not-earlier" and (x.get("wrote") is not True or frm in ALWAYS and to != RETIRED):
                wrong.append(f"{where}: gate not-earlier: say \"wrote\": true (not whoever wrote it), on a move out of a state in which somebody "
                             f"looks at what was written")
        elif x["gate"] in gates.stock():
            wrong.append(f"{where}: gate {x['gate']}: it is not for Setup's workflow. "
                         + ("Say the groups of the move." if x["gate"] == "in-group" else f"Of Nova's own, {_or(sorted(GATES))} is."))
    return wrong


def _always_kept(flow: Flow) -> list[str]:
    """What a text that reads well still may not do away with."""
    out = []
    if not flow.between:
        return ["state: nothing is between draft and in force: a second person looks at a change in a state of its own"]

    def reached(start: str, back: bool = False) -> set[str]:
        got, left = {start}, [start]
        while left:
            at = left.pop()
            for m in flow.moves:
                a, b = (m["to"], m["from"]) if back else (m["from"], m["to"])
                if a == at and b not in got and not (b == IN_FORCE and not back or a == IN_FORCE and back and b in ALWAYS):
                    got.add(b)
                    left.append(b)
        return got
    ahead = reached(DRAFT)
    if not any(s in ahead for s in flow.approves_from):
        out.append(f"move: no way leads from {flow.label(DRAFT)} into {flow.label(IN_FORCE)}: nothing could be approved any more")
    if len(flow.out_of(DRAFT)) > 1:
        out.append(f"move: more than one leads out of {flow.label(DRAFT)}: a change that is sent goes to one place")
    if flow.move(IN_FORCE, DRAFT) is None:
        out.append(f"move {IN_FORCE} to {DRAFT}: without it nothing in force could be changed any more, this workflow included")
    ends = {s for goal in (IN_FORCE, DRAFT) for s in reached(goal, back=True)}
    for s in flow.between:
        if s not in ahead:
            out.append(f"state {s}: no move leads to {flow.label(s)}")
        elif s not in ends:
            out.append(f"state {s}: a change that comes to {flow.label(s)} never leaves again")
    return out


def move_words(hub, flow: Flow, m: dict) -> str:
    """Who makes a move and what it asks, in words: ``by the Reviewers, with a comment, signed``."""
    who = f"by the {hub.role_name(m['groups'])}" if m["groups"] else ("by a policy owner" if m["to"] in (IN_FORCE, RETIRED) or m["to"] == DRAFT and m["from"] in flow.between
                                                                    else "by anyone who may write one")
    two, alone = rule(m)
    if m["to"] in (IN_FORCE, RETIRED):
        if m["groups"]:
            who += " who is one of the policy owners" + (", and not the one who asks for it" if two else "")
        elif two:
            who += " who did not ask for it"
        if alone:
            who += f", {ALONE_WORDS}"
    asks = [*(["with a comment"] if m["comment"] else []), *(["signed"] if m["sign"] else []), *(f"if {w}" for w in gate_words(hub, asked_of(m["gates"])))]
    return ", ".join([who, *asks])


def gate_words(hub, listed: list) -> list[str]:
    """What the gates of a move ask, each in words."""
    out = []
    for x in listed or []:
        if excused(x):
            out.append(f"{SECOND_WORDS}, {ALONE_WORDS}")
        elif (inner := next((k for k in gates.GROUPS if k in x), None)) is not None:
            out.append((" or " if inner == "any" else " and ").join(gate_words(hub, x[inner])))
        elif x["gate"] == "not-earlier":
            out.append("they did not write it")
        elif x["gate"] == "a-person":
            out.append("they are a person")
        else:
            out.append(f"the gate {(g.title if (g := hub.gate(x['gate'])) else x['gate'])} holds")
    return out


def changes(hub, was: Flow | None, now: Flow) -> list[str]:
    """What another text changes, for whoever approves it to read."""
    if was is None:
        return []
    out = [f"{now.label(s)} is a new state." for s in now.between if s not in was.between]
    out += [f"{was.label(s)} goes." for s in was.between if s not in now.between]
    out += [f"{was.label(s['id'])} is called {s['label']}." for s in now.states if s["id"] in [x["id"] for x in was.states] and was.label(s["id"]) != s["label"]]
    kept = [[s["id"] for s in f.states if s["id"] in [x["id"] for x in g.states]] for f, g in ((was, now), (now, was))]
    out += ["The states are in another order."] if kept[0] != kept[1] else []
    for m in now.moves:
        old, name = was.move(m["from"], m["to"]), f"{m['label']} ({now.label(m['from'])} to {now.label(m['to'])})"
        if old is None:
            out.append(f"{name} is a new move, made {move_words(hub, now, m)}.")
        elif {k: v for k, v in old.items() if k != "label"} != {k: v for k, v in m.items() if k != "label"}:
            out.append(f"{name} is made {move_words(hub, now, m)}; until now, {move_words(hub, was, old)}.")
        elif old["label"] != m["label"]:
            out.append(f"{old['label']} ({now.label(m['from'])} to {now.label(m['to'])}) is called {m['label']}.")
        if m["to"] in (IN_FORCE, RETIRED):
            was_two, was_alone = rule(old) if old else (True, True)
            two, alone = rule(m)
            if was_two and not two:
                out.append(f"{name}: a second person is no longer asked. Whoever asks for it may approve it.")
            elif two and not was_two:
                out.append(f"{name}: a second person is asked from now on.")
            if two and not alone and (was_alone or not was_two):   # (with no second person asked, the owner did too)
                out.append(f"{name}: the organization's owner may no longer approve alone.")
    out += [f"{m['label']} ({was.label(m['from'])} to {was.label(m['to'])}) goes." for m in was.moves if now.move(m["from"], m["to"]) is None]
    return out


# ------------------------------------------------------------------------------------------------ the operations of the editor and the chat
class NotDone(ValueError):
    """An operation that cannot be made of this text, in words."""


OPERATIONS = {
    "add_state": ("label", "after"), "rename_state": ("state", "label"), "move_state": ("state", "after"), "remove_state": ("state",),
    "add_move": ("from", "to", "label"), "remove_move": ("from", "to"), "set_move": ("from", "to", "label", "groups", "comment", "sign", "gates"),
}


def changed(source: str, op: str, says: dict) -> str:
    """The text with one operation made: what the editor's buttons and the chat's ``ops`` come to. It may be half done (a state that no
    move leads to yet), so what is wrong with it as a whole is said by :func:`parse`, and stops it being sent."""
    if op not in OPERATIONS:
        raise NotDone(f"{op}: {NOT_HERE}. What can be done: {', '.join(OPERATIONS)}")
    if more := [k for k in says if k not in OPERATIONS[op]]:
        raise NotDone(f"{op}: {', '.join(more)}: {NOT_HERE}")
    doc = explicit(remarks.raw(source))
    states, moves = doc.setdefault("state", []), doc.setdefault("move", [])
    names = [s.get("id") for s in states]

    def state(key: str = "state") -> dict:
        if says.get(key) not in names:
            raise NotDone(f"there is no state {says.get(key)!r}")
        return states[names.index(says[key])]

    def put(s: dict) -> None:
        """After the state named, or first of all."""
        at = [x.get("id") for x in states].index(state("after")["id"]) + 1 if says.get("after") else 0
        states.insert(at, s)
    move = next((m for m in moves if (m.get("from"), m.get("to")) == (says.get("from"), says.get("to"))), None)
    if op == "add_state":
        label = _said(says, "label", "what the state is called")
        sid = _id_for(label, names)
        put({"id": sid, "label": label})
    elif op == "rename_state":
        state()["label"] = _said(says, "label", "what the state is called")
    elif op == "move_state":
        s = state()
        if says.get("after") == s["id"]:
            raise NotDone("a state does not come after itself")
        states.remove(s)
        names = [x.get("id") for x in states]
        put(s)
    elif op == "remove_state":
        s = state()
        if s["id"] in ALWAYS:
            raise NotDone(f"{s.get('label') or s['id']} is always there, for {ALWAYS[s['id']]}: call it something else, but keep it")
        states.remove(s)
        doc["move"] = [m for m in moves if s["id"] not in (m.get("from"), m.get("to"))]
    elif op == "add_move":
        frm, to = state("from"), state("to")
        if move is not None:
            raise NotDone(f"there is a move from {frm['label']} to {to['label']} already")
        if why := _not_a_way(frm["id"], to["id"]):
            raise NotDone(why)
        moves.append({"from": frm["id"], "to": to["id"], "label": str(says.get("label") or "").strip() or to["label"],
                      **({"sign": True, "gates": [EXCUSED]} if to["id"] in (IN_FORCE, RETIRED) else {})})
    elif move is None:
        raise NotDone(f"there is no move from {says.get('from')!r} to {says.get('to')!r}")
    elif op == "remove_move":
        moves.remove(move)
    else:
        for k in OPERATIONS[op][2:]:
            if k in says:
                move.pop(k, None)
                if says[k] or k == "sign" and move["to"] in (IN_FORCE, RETIRED) and says[k] is not None:   # (never signed: parse says no)
                    move[k] = says[k]
    return remarks.dumps(doc)


def _said(says: dict, key: str, what: str) -> str:
    v = says.get(key)
    if not isinstance(v, str) or not v.strip():
        raise NotDone(f"say {what}")
    return v.strip()


def _id_for(label: str, taken: list) -> str:
    """An id for a new state, from what it is called."""
    base = "-".join("".join(c if c.isascii() and c.isalnum() else " " for c in label.lower()).split())[:40]
    base = base if base and base[0].isalpha() else f"state-{base}".rstrip("-")
    return next(s for s in (base, *(f"{base}-{n}" for n in range(2, len(taken) + 3))) if s not in taken)


# ------------------------------------------------------------------------------------------------ what the records of definitions go by
def lifecycle_moves(flow: Flow, approval: str, needs=()) -> tuple[list[dict], list[dict]]:
    """The moves of a type whose records are approved by this workflow, and the signatures they are signed with, beside the approval's own.
    ``approval``: what that one is signed as; ``needs``: the fields a record is sent with. Who makes a move is asked of the workflow itself,
    each time (``Hub.setup_record_refusal``): these say none of it."""
    moves, signs = [], {}
    for m in flow.moves:
        frm, to = m["from"], m["to"]
        signed = approval if to == IN_FORCE else flow.meaning(m)
        if signed and to != IN_FORCE:
            signs.setdefault(signed, []).append(frm)
        why = m["comment"] or to == RETIRED or frm not in ALWAYS   # a word is always possible where somebody decides
        moves.append({"from": frm, "to": to, "label": m["label"], **({"requires": list(needs)} if needs and frm == DRAFT else {}),
                      **({"sign": signed} if signed else {}), **({"comment": True} if why else {})})
    return moves, [{"meaning": w, "states": at} for w, at in signs.items()]


# ------------------------------------------------------------------------------------------------ asking it
class SetupFlowMixin:
    """Mixed into Hub."""

    def setup_flow(self) -> Flow:
        """The one in force. Where there is none yet, or its text is not what was approved, it is the one Nova came with, which asks for
        everything that is always kept and nothing else (``verify`` says that it was changed around Nova)."""
        from .hub import Invalid

        def work():
            try:
                got = self._def_get(KIND, FLOW) if getattr(self, "pack", None) else None
            except (Invalid, DefinitionError):
                got = None
            return got or parse(SHIPPED)
        return self._worked_out(("setup flow",), work)

    # ------------------------------------------------------------------ the workflows of what is asked for (``ASKS``)
    def ask_flow(self, fid: str) -> Flow:
        """The one in force for what is asked for under the id; where there is none yet, or its text no longer reads, Nova's own."""
        from .hub import Invalid

        def work():
            try:
                got = self._def_get(KIND, fid) if getattr(self, "pack", None) else None
            except (Invalid, DefinitionError):
                got = None
            return got or parse(shipped(fid))
        return self._worked_out(("ask flow", fid), work)

    def flows_in_force(self) -> list[Flow]:
        """Setup's workflow and those of what is asked for."""
        return [self.setup_flow(), *(self.ask_flow(f) for f in ASKS)]

    def ask_rule(self, fid: str) -> list[bool]:
        """``[a second person is asked, the owner may approve alone]`` of what is asked for now."""
        return list(rule(self.ask_flow(fid).moves[0]))

    def approver_of(self, fid: str, start: bool = False) -> str:
        """Who approves what is asked for now, in words; ``start``: to begin a sentence with."""
        said = second(self.ask_rule(fid)[0])
        return schema.sentence(said) if start else said

    def kept_rule(self, fid: str, waiting: dict | None) -> list[bool]:
        """What a request made now keeps: the rule in force, and never less than the request it takes the place of kept."""
        return strictest([self.ask_rule(fid), *([waiting.get("rule") or [True, True]] if waiting else [])])

    def asked_two(self, request: dict) -> tuple[bool, bool]:
        """``second_person_asked`` of a request that waits, by the rule it keeps (one from before it kept any asks for both)."""
        return self.second_person_asked({"rule": request.get("rule")})

    def ask_refusal(self, actor: dict, fid: str) -> str | None:
        """Why this policy owner doesn't approve what is asked for, by the groups of the move in force, or None. Its gates are done by
        the approval itself, as the request keeps them."""
        from .hub import EVERYONE
        move = self.ask_flow(fid).moves[0]
        if move["groups"] and not set(move["groups"]) & {EVERYONE, *self.roles_of(actor["id"])} and not self.key_for(actor, move["groups"]):
            return f"this is approved by the {self.role_name(move['groups'])}"
        return None

    def _by_setup_flow(self, kind: str) -> bool:
        """Whether definitions of the kind go by it: all that Setup keeps a record of, whoever proposed the version."""
        return kind in self._kinds_kept()

    def setup_stage_of(self, row: dict) -> str:
        """The state a version that was sent waits in."""
        flow = self.setup_flow()
        return row["stage"] if row.get("stage") in flow.between else flow.first

    def setup_move_refusal(self, actor: dict, frm: str, to: str, asked=None, comment: str | None = None) -> str | None:
        """Why this member doesn't make the move, by Setup's workflow alone, or None: it has no such move, a group or a gate keeps them from
        it, or it asks for a comment (``comment``: what they said; None: not asked now). ``asked``: what the gates are asked about, worked
        out only where there are some: ``(ref, the record, who wrote what is moved)``."""
        from .hub import EVERYONE
        flow = self.setup_flow()
        move = flow.move(frm, to)
        if move is None:
            return f"Setup's workflow has no move from {flow.label(frm)} to {flow.label(to)}"
        if move["groups"] and not set(move["groups"]) & {EVERYONE, *self.roles_of(actor["id"])} and not self.key_for(actor, move["groups"]):
            return f"{move['label']} is a move the {self.role_name(move['groups'])} makes in Setup"
        if listed := asked_of(move["gates"]):
            ref, rec, wrote = asked()
            q = gates._Asked(self, None if actor.get("kind") == "automation" else actor, None, ref, self.record_type(ref.partition("/")[0]),
                             rec, rec, None, frozenset(), person_paths.People(self), frozenset(wrote))
            if (no := self._all_hold(q, listed)) is not None:
                return no.words
        if comment is not None and move["comment"] and not comment.strip():
            return _say_why(move)
        return None

    # ------------------------------------------------------------------ whether a second person approves, as the gates say
    def rules_by_state(self) -> dict[str, list[bool]]:
        """For each state a change is approved from: ``[a second person is asked, the owner may approve alone]``."""
        return {m["from"]: list(rule(m)) for m in self.setup_flow().moves if m["to"] == IN_FORCE}

    def retire_rule(self) -> list[bool]:
        move = self.setup_flow().move(IN_FORCE, RETIRED)
        return list(rule(move)) if move else [True, True]

    def owner_may_stand_in(self) -> bool:
        """Whether every move that asks for a second person, in Setup's workflow and those of what is asked for, lets the organization's
        owner approve alone."""
        return not self.flows_without_owner()

    def flows_without_owner(self) -> list[Flow]:
        """The workflows with a move that asks for a second person whom the organization's owner doesn't stand in for."""
        return [f for f in self.flows_in_force() if any(two and not alone for two, alone in (rule(m) for m in f.moves
                                                                                            if m["to"] in (IN_FORCE, RETIRED)))]

    def use_again_rule(self) -> list[bool]:
        """Bringing back into use has no state to wait in: the strictest of the moves that approve."""
        rules = list(self.rules_by_state().values())
        return [any(two for two, _ in rules), all(alone for two, alone in rules if two)]

    def who_approves_words(self) -> str:
        """Who approves a definition proposed now, in words."""
        return "a policy owner who did not write it" if self.use_again_rule()[0] else "a policy owner"

    def second_person_asked(self, row: dict) -> tuple[bool, bool]:
        """``(a second person is asked, the owner may approve alone)`` for what waits: as the gates said when it was proposed
        (``rules``, by the state it waits in; ``rule``, of a request). What keeps none of that, a change that waited since before or one
        that doesn't go by Setup's workflow, asks for a second person, whom the owner may stand in for. Of several proposed together,
        the strictest."""
        if "rule" in row:
            return tuple(row["rule"] or (True, True))
        rows = [r for _, r in self.rows_together(row["together"])] if row.get("together") else [row]
        got = [tuple(r["rules"].get(self.setup_stage_of(r), (True, True))) if r.get("rules") else (True, True) for r in rows]
        if named := self.named_in([("", r) for r in rows]):   # and what the specification proposed with them was sent under
            got.append(self.signing_rule(named["ref"]))
        return any(two for two, _ in got), all(alone for two, alone in got if two)

    def _definition_authors(self, row: dict) -> set[str]:
        """Who wrote what a version says: its author, and those of the versions it was built on; of a set, of all of them."""
        rows = [r for _, r in self.rows_together(row["together"])] if row.get("together") else [row]
        named = self.named_in([("", r) for r in rows])
        return {p["author"] for r in rows for p in self._proposal_chain(r)} | (self.revision_authors(named["ref"]) if named else set())

    def _definition_move_refusal(self, actor: dict, kind: str, did: str, frm: str, to: str, row: dict | None = None, comment: str | None = None) -> str | None:
        """``setup_move_refusal`` for a definition: the version ``row`` of it, or what is in force."""
        def asked():
            from .definition_records import type_of
            ref = f"{type_of(kind)}/{did}"   # (a new one has no record until this change is written: it says nothing yet)
            return ref, self.records.read(*ref.split("/", 1)) or {}, self._definition_authors(row) if row else ()
        return self.setup_move_refusal(actor, frm, to, asked, comment)

    def setup_record_refusal(self, actor: dict, rt, ref: str, t: dict) -> str | None:
        """Why Setup's workflow keeps this member from the move ``t`` of a record that goes by it, or None: a specification's every
        move, and those that put a drawing into force and retire it. Who is a second person for a retirement is asked of whoever
        asked for it (``Hub.retire_refusal``), not of who wrote the record."""
        from .drawings import DRAWING_TYPE   # (which imports this)
        from . import workflow_naming   # (which imports this)
        if t["to"] == IN_FORCE and (why := workflow_naming.alone_refusal(self, ref)):
            return why
        drawn = rt.id == DRAWING_TYPE and t["to"] in (IN_FORCE, RETIRED)
        if actor.get("kind") == "automation" or not (drawn or rt.id in self.specification_types()):
            return None
        froms = t["from"][:1]
        if drawn and t["to"] == IN_FORCE:   # it waits in its own state: by the move out of it, or, where Setup's workflow has none, by all that approve
            flow = self.setup_flow()
            froms = [REVIEW] if flow.move(REVIEW, IN_FORCE) else flow.approves_from
        asked = lambda: (ref, self.records.read(*ref.split("/", 1)) or {},   # noqa: E731
                         () if t["to"] == RETIRED else self.revision_authors(ref))
        return next((why for frm in froms if (why := self.setup_move_refusal(actor, frm, t["to"], asked))), None)

    def setup_comment_refusal(self, rt, t: dict, said: str | None) -> str | None:
        """What is missing, when Setup's workflow asks for a comment on the move ``t`` of such a record and none was given."""
        from .drawings import DRAWING_TYPE
        flow, frm = self.setup_flow(), t["from"][0]
        if rt.id == DRAWING_TYPE and t["to"] == RETIRED:
            move = flow.move(IN_FORCE, RETIRED)
        elif rt.id == DRAWING_TYPE and t["to"] == IN_FORCE:
            move = flow.move(REVIEW, IN_FORCE) or next((m for m in flow.moves if m["to"] == IN_FORCE and m["comment"]), None)
        else:
            move = flow.move(frm, t["to"]) if rt.id in self.specification_types() else None
        return _say_why(move) if move and move["comment"] and not (said or "").strip() else None

    def specification_types(self) -> list[str]:
        """The types of what Setup holds whose records people write themselves and that go by its workflow."""
        ours = self.definition_types()
        return [t for t, rt in self.types_ruled_by_setup().items() if rt.lifecycle and t not in ours]

    def _setup_sends(self, actor: dict, kind: str, did: str, comment: str, begun: bool = False) -> None:
        """Refuse, in words, whoever may not send a change of the definition on from its draft, nor (unless it is ``begun``) begin one."""
        from .hub import Denied
        if self._by_setup_flow(kind) and (why := (None if begun else self.begin_refusal(actor, kind, did)) or self._definition_move_refusal(
                actor, kind, did, DRAFT, self.setup_flow().first, comment=comment)):
            raise Denied(why)

    def _setup_retires(self, actor: dict, kind: str, did: str, comment: str | None = None) -> None:
        """Refuse, in words, whoever does not make the move that retires what is in force: the one who asks for it and the one who approves
        it, who are two people, are both asked."""
        from .hub import Denied
        if self._by_setup_flow(kind) and (why := self._definition_move_refusal(actor, kind, did, IN_FORCE, RETIRED, comment=comment)):
            raise Denied(why)

    def begin_refusal(self, actor: dict, kind: str, did: str) -> str | None:
        """Why this member may not begin a change of the definition, or None: it is in force, or was retired, and the move to a draft isn't
        theirs. A new one is begun by anybody who may write one."""
        if not self._by_setup_flow(kind):
            return None
        table, col = self.KINDS[kind]
        now = {r["status"] for r in self.db[table].find({col: did, "status": {"$in": ["active", "retired"]}}, fields=["status"])}
        frm = IN_FORCE if "active" in now else RETIRED if now else None
        return self._definition_move_refusal(actor, kind, did, frm, DRAFT) if frm else None

    def approve_refusal(self, actor: dict, kind: str, row: dict, comment: str | None = None) -> str | None:
        """Why Setup's workflow keeps this policy owner from approving a version that waits, or None. What is always kept, that a second
        person approves, is asked beside this (``approval_refusal``), and the owner's reason for approving alone answers only that."""
        if not self._by_setup_flow(kind):
            return None
        flow, frm = self.setup_flow(), self.setup_stage_of(row)
        if flow.move(frm, IN_FORCE) is None:
            return f"it waits in {flow.label(frm)}, and nothing comes into force from there"
        return self._definition_move_refusal(actor, kind, row[self.KINDS[kind][1]], frm, IN_FORCE, row, comment)

    def decline_refusal(self, actor: dict, kind: str, row: dict, comment: str | None = None) -> str | None:
        """Why this member may not send a version that waits back, or None. Whoever proposed it takes it back whenever they like, and what a
        later approval has overtaken, which nobody can approve any more, any policy owner closes."""
        if row["author"] == actor["id"]:
            return None
        flow, frm, policy = self.setup_flow(), self.setup_stage_of(row), None if self.is_policy_owner(actor) else "only its author or a policy owner may withdraw a proposal"
        if not self._by_setup_flow(kind) or self.stale_by(row) is not None:
            return policy
        named = (flow.move(frm, DRAFT) or {}).get("groups")   # they make the move, policy owners or not
        return (None if named else policy) or self._definition_move_refusal(actor, kind, row[self.KINDS[kind][1]], frm, DRAFT, row, comment)

    def onward(self, actor: dict, kind: str, row: dict) -> list[dict]:
        """The moves this member makes of a version that waits, to another state in which somebody looks at it."""
        if not self._by_setup_flow(kind) or actor.get("kind") != "person" or self.stale_by(row) is not None:
            return []
        frm = self.setup_stage_of(row)
        return [m for m in self.setup_flow().out_of(frm) if m["to"] not in ALWAYS
                and self._definition_move_refusal(actor, kind, row[self.KINDS[kind][1]], frm, m["to"], row) is None]

    def move_version(self, actor: dict, kind: str, did: str, version: int, to: str, comment: str = "") -> dict:
        """Move a version that waits on, to another state of Setup's workflow in which somebody looks at it; one proposed together with
        others moves with them. (Into force it goes by an approval, and back to a draft by being declined.)"""
        from .hub import Denied, Invalid
        table, col = self.KINDS[kind]
        if actor.get("kind") != "person" or actor.get("status") != "active" or acting.is_model(actor):
            raise Denied("a definition is moved on by a person, never an agent")
        with self.db:
            row = self.db[table].find_one({col: did, "version": version})
            if row is None or row["status"] != "proposed" or not self._by_setup_flow(kind):
                raise Invalid("only a version that waits is moved on")
            if (newer := self.stale_by(row)) is not None:
                raise Invalid(f"version {newer} was approved after this was proposed: propose the change again")
            flow, frm = self.setup_flow(), self.setup_stage_of(row)
            if to not in flow.between:
                raise Invalid(f"there is no state {to!r} in which somebody looks at a change")
            if why := self._definition_move_refusal(actor, kind, did, frm, to, row, comment):
                raise Denied(why)
            said, tid = flow.meaning(flow.move(frm, to)), row.get("together")
            self._settle_approval(self._waits(kind, row))
            for k, r in self.rows_together(tid) if tid else [(kind, row)]:
                i = r[self.KINDS[k][1]]
                self.db[self.KINDS[k][0]].update({"_id": r["_id"], "status": "proposed"}, {"$set": {"stage": to}})
                seq = self.track.append(actor, f"{k}.moved", f"{k}:{i}",
                                        data={"version": r["version"], "from": flow.label(frm), "to": flow.label(to), "comment": comment.strip(),
                                              **({"together": tid} if tid else {})},
                                        signed={k: i, "version": r["version"], "source_sha256": self._sha(r["source"]), "meaning": said} if said else None)
            if tid:
                self._tell_of_together(actor, tid, comment)
            else:
                self._tell_of_proposal(kind, actor, did, version, comment, seq, row["source"])
        return {f"{kind}_id": did, "version": version, "stage": to}

    def _told_of(self, kind: str, row: dict) -> tuple[list[dict] | None, set[str], str]:
        """Who is told of a version that waits: the members, or None for the policy owners; who of them is not, for they could not approve it;
        and the state it waits in, where nothing is approved from there."""
        people, flow, frm = [m for m in self.members("person") if m["status"] == "active"], self.setup_flow(), self.setup_stage_of(row)
        if not self._by_setup_flow(kind) or flow.move(frm, IN_FORCE):
            return None, {m["id"] for m in people if self.approval_refusal(m, row) or self.approve_refusal(m, kind, row)}, ""
        return [p for p in people if any(m["groups"] or self.is_listed(p, "policy_owner", "organization:main") for m in self.onward(p, kind, row))], set(), flow.label(frm)

    # ------------------------------------------------------------------ whether somebody can go it
    def setup_flow_problems(self, flow: Flow) -> list[str]:
        """What is wrong with the workflow in this organization: a group or a gate it hasn't, or a move that nobody can make."""
        from .hub import EVERYONE
        out, known = [], {EVERYONE, *self.group_names()}
        people = [m for m in self.members("person") if m["status"] == "active"]
        for m in flow.moves:
            where = f"move {m['from']} to {m['to']}"
            if lost := [g for g in m["groups"] if g not in known]:
                out.append(f"{where}: there is no group {', '.join(map(repr, lost))}")
                continue
            out += [f"{where}: {w}" for w in self._setup_gate_problems(m, flow.id)]
            able = [p for p in people if not m["groups"] or set(m["groups"]) & {EVERYONE, *self.roles_of(p["id"])}]
            who = f"the {self.role_name(m['groups'])}" if m["groups"] else "the organization"
            if not able:
                out.append(f"{where}: nobody is in {who}, so nobody could make it")
            elif m["to"] in (IN_FORCE, RETIRED):
                policy = [p for p in able if self.is_listed(p, "policy_owner", "organization:main")]
                two, alone = rule(m)
                if len(policy) < (2 if two else 1) and not (alone and any(self.is_organization_owner(p) for p in policy)):
                    add = f'. Add "{ALONE_WORDS}" to this move, or a second policy owner' if any(map(self.is_organization_owner, policy)) else ""
                    does = "approve what is asked for" if flow.id != FLOW else "approve what they write" if m["to"] == IN_FORCE and policy else "make it"
                    out.append(f"{where}: {'one policy owner is' if policy else 'no policy owner is'} in {who}, and it takes "
                               f"{'a second one than who asks for it' if two else 'one'}: nobody could {does}{add}")
        return out

    def _setup_gate_problems(self, move: dict, fid: str = FLOW) -> list[str]:
        """What is wrong with the gates of the organization's own that a move names: each is in force, says a condition (never code), and
        reads what every record in Setup has."""
        out = []
        for x in gates.each(asked_of(move["gates"])):
            if x["gate"] in GATES or x["gate"] == ALONE["gate"]:
                continue
            if fid != FLOW:
                out.append(f"gate {x['gate']}: what waits here is no record, so there is nothing for it to read")
                continue
            g = self.gate(x["gate"])
            if g is None:
                out.append(f"there is no gate {x['gate']!r}")
            elif g.code or g.action:
                out.append(f"gate {x['gate']}: it is code, and there is no code in Setup's workflow")
            elif more := [k for k in x if k != "gate"]:
                out.append(f"gate {x['gate']}: it has no setting {', '.join(more)}")
            else:
                for rt in (rt for t, rt in self.types_ruled_by_setup().items() if rt.lifecycle):
                    if not any(self.is_a(rt.id, t) for t in g.types):
                        out.append(f"gate {x['gate']}: it is for {', '.join(g.types)}, and everything in Setup goes by this workflow")
                        break
                    if wrong := gates._reads_problems(self, g, rt):
                        out.append(f"gate {x['gate']}: {wrong[0]}")
                        break
        return out

    def _setup_flow_leaves(self, now: Flow, version: int) -> None:
        """Before another workflow is put in force: refused while something waits in a state it no longer has, for nobody could move it."""
        from .hub import Invalid
        was = self.setup_flow()
        gone = [s for s in was.between if s not in now.between]
        n = sum(1 for kind in self._kinds_kept() if gone for r in self.db[self.KINDS[kind][0]].find({"status": "proposed"})
                if self.setup_stage_of(r) in gone and not (kind == KIND and r["version"] == version))
        n += self.db.records.count({"type": {"$in": self.specification_types()}, "data.status": {"$in": gone}, "data.meta.deleted": None}) if gone else 0
        if n:
            raise Invalid(f"{schema.counted(n, 'change')} {'waits' if n == 1 else 'wait'} in {_or([was.label(s) for s in gone])}, which would go: "
                          f"decide on {'it' if n == 1 else 'them'} first, or move {'it' if n == 1 else 'them'} on")

    def _setup_flow_taken_up(self, was: Flow) -> None:
        """Once another is in force, and in the same change: the types of what Setup holds have its states and moves, and what waits (or was
        put aside waiting) in a state that is gone is in the first one there is. Nothing is approved by that, or lost."""
        from . import specifications
        self._defs_reset()
        now = self.setup_flow()
        gone = [s for s in was.between if s not in now.between]
        waits = [(t, rec) for t in self.specification_types() for rec in self.records.search(t, limit=None, aside=True) if rec.get("status") in gone] if gone else []
        self._definition_types_ready(HUB)
        specifications.follow_flow(self)
        for kind in self._kinds_kept() if gone else ():
            self.db[self.KINDS[kind][0]].update({"status": "proposed", "stage": {"$in": gone}}, {"$set": {"stage": now.first}}, many=True)
        for t, rec in waits:
            rec = self.records.update(t, rec["id"], {**rec, "status": now.first})
            self._write_version(self.record_type(t), rec, HUB, None, comment="Setup's workflow no longer has the state it was in")
            self.track.append(HUB, "record.updated", f"{t}/{rec['id']}", data={"changed": ["status"]})
        self._keep_definition_records(self._kinds_kept())

    def restore_setup_flow(self, actor: dict, reason: str, version: int | None = None) -> dict:
        """Put Setup's workflow back at once, to the one Nova came with or to an earlier ``version`` that was in force: the organization's owner
        alone, with a reason, from Settings. It is the way out where nobody can go the one in force any more, so it asks nothing of that one."""
        from .hub import Invalid
        alone = self._owner_alone(actor, reason)
        with self._definitions_change():
            row = self.db[self.KINDS[KIND][0]].get(f"{FLOW}@{version}") if version is not None else None
            if version is not None and (row is None or not row.get("approved_at")):
                raise Invalid(f"version {version} of Setup's workflow was never in force")
            source = row["source"] if row else SHIPPED
            if row is not None:   # the one Nova came with asks nothing that an organization may not have
                self.check_definition(KIND, source, legacy=True)
            was, force = self.setup_flow(), self._active_row(KIND, FLOW)
            if force and remarks.same_meaning(force["source"], source):
                raise Invalid("that is what Setup's workflow says already")
            n = self._propose(KIND, actor, FLOW, source, f"Back to version {version}" if row else "Back to the workflow Nova came with")["version"]
            self._activate(KIND, actor, FLOW, n, {**self.db[self.KINDS[KIND][0]].get(f"{FLOW}@{n}"), "_alone": alone},
                           "I put this workflow back in force for everything in Setup", extra={"restored": True})
            self._setup_flow_taken_up(was)
        return {"setup_id": FLOW, "version": n}

    def _setup_flow_ready(self, actor: dict) -> None:
        """Those Nova comes with, in force: each made once, and its text kept in step with Nova's own until the organization changes it.
        Setup's, where the organization changed it before the gates said who approves, gets those gates, once, as a version of its own."""
        table, col = self.KINDS[KIND]
        for fid in (FLOW, *ASKS):
            row, own = self._active_row(KIND, fid), shipped(fid)
            if row is None and not self.db[table].exists({col: fid}):
                self._install_put(actor, "", None, KIND, fid, own, name_of(fid), new=True)
                self._defs_reset()
            elif row is not None and row["source"] != own and row.get("author") == actor["id"] and not row.get("theirs"):
                self._put_version(actor, KIND, fid, own, "Kept in step with Nova", "", None, f"{KIND}.upgraded")
                self._defs_reset()
            elif row is not None and fid == FLOW and "approvals" not in (doc := remarks.raw(row["source"])):
                n = self._put_version(actor, KIND, FLOW, remarks.dumps(explicit(doc)),
                                      f"Added to your workflow, on each move that approves or retires: {SECOND_WORDS}, {ALONE_WORDS}. "
                                      "Who approves is as before", "", None, f"{KIND}.upgraded")
                self.db[table].update({"_id": f"{FLOW}@{n}"}, {"$set": {"theirs": True}})   # (not one to keep in step with Nova's)
                self._defs_reset()


def _say_why(move: dict) -> str:
    return f"say why: Setup's workflow asks for a comment on this move ({move['label']})"


def _or(names: list[str]) -> str:
    """``a, b or c``."""
    return " or ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)
