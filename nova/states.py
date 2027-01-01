"""A workflow written as its record's states and the edges between them, as an issue tracker's workflow is.

A **state** is where the record waits. Its ``work`` is what someone does while it is there (a person's task or a
signed decision; an agent may do a task). An **edge** is a way out of a state: what the person who did the work
chose. People pick the edge, never the state it leads to. An edge says where the record goes (``to``), may be
offered only when a condition holds (``when``, an edge's condition), and carries the automations that run as the
record moves along it (``do``). An automation may **divert** the record to another state (``to`` on it, with its
``when``): the edge still runs its other automations, and the record lands where the last diversion that ran sent
it, else where the edge goes. ``[start]`` is the edge a new record (or one the workflow starts on again) enters by.

    [start]
    to = "sorting"
    [[start.do]]
    id = "check"
    block = "range-check"
    [[start.do]]
    id = "urgent"
    when = "check.band == 'critical'"
    to = "received"            # a diversion: straight to review

    [[state]]
    id = "sorting"
    [[state.work]]
    id = "sort"
    kind = "task"
    role = "team-assistant"
    skill = "sorting"

    [[edge]]
    id = "sorted"
    from = "sorting"
    to = "received"

An edge out of a state that holds no work and isn't finished, or one that says ``by_hand``, is **taken by hand**: it is no outcome of any
work and nobody is asked to take it. Whoever may move the record does, on its page, on a board or through the tool that moves records; the
work open there is closed, and the edge's automations run (``Engine.take_hand``). It may say ``comment``, ``confirm``, ``stamp`` and ``sign``.

A state with one edge out takes it once its work is done; a state with several asks the person which (its work's
outcomes are its edges, in order). A person's task on a state with one plain edge out (no ``when``, no diversion) is
that move: moving the record along it on the record's page does the task (a signed move is signed there), and the
task done moves the record before the edge's automations run. A state may also be **automated**: its work is an
automation (``kind = "automation"``, an action or a block), and the record leaves it on its own, by the first edge out whose ``when``
holds once the work is done (an edge with no ``when``, the last, is the way out otherwise). That choice is made once,
by a step of its own (``<state>--route``, its output ``{"edge": "<id>"}``) before any edge moves the record; the
edges' steps read it, never the conditions, so an edge that changes what they read cannot route twice. A wait (``kind =
"wait"``: until a condition holds, for a while, or at a moment) is automated work too. There, an edge's ``when``
routes the record; on a person's state it says whether the edge is offered. A record type with no lifecycle of
its own has the states of the workflow it follows (``catalog.takes_states``). A state with no work and no edge out is where the record ends.
``terminal = true`` says that the work on the record is finished in the state (``terminal_states``), whatever its tone and whether or
not an edge leaves it; it holds no work for anyone, though a wait may stand in it. An edge out of one with no wait, to a state that is not
terminal, **pulls the record back** (``shape["pull_backs"]``): no work takes it and no run makes it. Whoever may move the record does, by
hand, says why and whom its work goes to, and the workflow takes the record up again in the state the edge leads to
(``nova/pull_back.py``). It may have ``gates``, and has no ``when`` and no automations. An edge from one terminal state to another is
a way only where it says ``by_hand`` itself: taken by hand as any such way, with no reason asked and no automations. Three more marks say what a
state means (``MARK_KEYS``): ``in_force`` (the one people work from; one state of a workflow), ``locked`` (people change nothing but
the state) and ``put_aside`` (left out of what lists the work; locked, and no way leads out of it). ``final`` says that nothing changes
a record there any more, not a person, an automation or an upgrade: it is finished and locked, and no way leads out. A state may name
several pieces of work, each with its own ``when`` (a critical result's review is urgent): the one that holds is
done. With ``in_order`` they are done one after the other, people's work and scripts mixed; a task's ``save`` is the script that keeps its
answer in the state, and with ``subtasks`` the task is done piece by piece there. So a state says where the record is, and never stands for
a script to run or a round to go. The record's type says which values its state field takes (every state here is one of them, where the
states are the type's: ``catalog.takes_states``), the moves people make by hand, and where a record goes when its work is cancelled
(``abandoned``). The moves the workflow makes are its edges, and its states' words and tones are said here: the type
repeats neither (``catalog.lifecycle_fit``).

A lifecycle may loop (a document returned to its author, revised after it was approved). States are listed in the
order a pass goes through them: an edge back into a state the walk of the graph from the start is still inside of
(``_loops``) is a loop (``ends_pass`` on the edge). Where it lands decides what happens:

- back to one of the record's statuses (a document revised after it was released), the move ends the pass. The record
  moves there and the run ends; the record's own workflow walks the next pass, a run of its own (``run.previous`` is
  this one), so such a run never loops. The status is the record's own: whoever reads it sees the record start
  again, and work that follows a status (its type's ``when``) follows it.
- back to a stop the record's status has no value for (a document sent back from approval to its review,
  a stop inside its draft status), the run goes back round itself (``Engine._go_round``): the record's status goes back
  to the one the stop is inside (``status_inside``), and the work of the stop and of every state it can reach is
  set to be done again in the same run, which goes on from the stop. Nothing before the stop runs again (the start
  edge's automations), and the run's own move along its own edge starts no new pass: a new pass follows only a
  change of status, the loop's above or one from outside the run (a person's move by hand, another run's), which
  ``Hub._owner_follows_move`` picks up. The run keeps each time round (``run.laps``), so its history tells each one.

A state's only task is the move along its one edge (finishing it moves the record). A state with several tasks, or a
task once per person beside another, has no task that moves the record: the edge's own move waits for all of the
work, and each task's button says "Done".

A person's task, alone in its state, whose ``moves`` names
where its state's one edge goes is done by that move made by hand on the record's page (an author sending a draft
for review there has done the task that asked them to).

It is compiled to ordinary steps (``compile_states``), so a run, its history and its analytics read as any
workflow's: each work is a step; each automation of an edge a step after that work, run when that edge was chosen;
each edge ends with a step that moves the record to where it goes unless a diversion sent it elsewhere. An edge's
automations run side by side: each waits only for the work and for an earlier automation whose output it reads, so
one that fails holds up only what needs it; the record moves once they are all done. One that must wait for an
earlier one on its edge without reading it names it: ``after = ["prescribe"]`` (only automations of the same edge).
An automation that may fail names where the record goes if it does: ``on_fail = "callback"`` (a state). Its failure
is still recorded and told to the organization, but the record moves there and the run goes on from there; what was
waiting on the automation to move the record along its edge does not run.

A workflow may also only act (a sweep that must never move its record): its ``[start]`` has automations
(``[[start.do]]``) and no ``to``, and it has no states and no edges. Its automations run as any edge's; nothing moves
the record, and the run ends once they are done.

``[start] open = "<automation>"`` names one of its automations that makes a record (``record.create``, or a module's
action that answers the ``reference`` it made): a person who starts the workflow by hand is taken to that record's
page, once it is made and when they may read it, instead of back to the record the work is about (work planned from a
page opens what it made; Use this template opens its new package).
"""

from __future__ import annotations

import json
import re

from . import expr

ARRIVE = "{edge}--to"           # the step that moves the record along an edge (an id no author writes: ``--``)
ROUTE = "{state}--route"        # the step that decides, once, which edge an automated state's record leaves by
FAILED = "{step}--failed"       # the step that moves the record where an automation's on_fail says, if it fails
# The marks a state carries beside ``terminal`` (finished): what the state means, whatever the organization calls it. They are Nova's,
# few and fixed, and only what is written says one (``RecordType.marked``).
MARK_KEYS = ("in_force", "locked", "put_aside")
START = "start"


def _signature_entries(raw, signers: dict, covers: set, bare: set, where: str, problems: list) -> list[str] | None:
    """The meanings a state's ``signatures`` lists, in order, noting in ``signers`` who each says signs it and in ``covers`` the
    one that says it covers what the record holds; None where it is no list of meanings, each once."""
    out = []
    for x in raw if isinstance(raw, list) else [None]:
        said = x if isinstance(x, dict) else {"meaning": x}
        meaning = said.get("meaning")
        by, not_by = said.get("by", []), said.get("not_by", [])
        if not (isinstance(meaning, str) and meaning.strip()) or set(said) - {"meaning", "by", "not_by", "covers"} or meaning in out \
                or not all(isinstance(v, list) and all(isinstance(n, str) and n for n in v) for v in (by, not_by)):
            return None
        out.append(meaning)
        if "covers" in said:
            covers.add(meaning)
            if said["covers"] != "contents" or not by:
                problems.append(f"{where}: signatures: {meaning!r}: \"covers\" is \"contents\", said with who signs it (\"by\")")
        if isinstance(x, dict) and not by:   # (anybody who may read is said as the group everybody is in)
            problems.append(f"{where}: signatures: {meaning!r}: say who (\"by\": [\"everyone\"] for anyone who may read the record), "
                            f"or the meaning alone")
        elif not isinstance(x, dict):
            bare.add(meaning)
        elif signers.setdefault(meaning, {"roles": list(by), "not_by": list(not_by)}) != {"roles": list(by), "not_by": list(not_by)}:
            problems.append(f"{where}: signatures: {meaning!r} is said with another by or not_by in another state: say the same "
                            f"wherever it is given")
    return out


def moved_by(wf, edge: dict, landed_step: str | None) -> str | None:
    """The title of the diversion that put the record where it is, when the move is the entry's (``[start]``) and a
    diversion of it, not the entry's own move, did: a pass that starts again where an earlier one ended (a loop's
    next pass) is entered by that diversion ("Sent back to review"), not by what a record is first filed as ("Picked
    from a batch"). None for any other move, or a diversion with no words."""
    if edge.get("id") != START or not landed_step or landed_step not in (edge.get("steps") or []):
        return None
    try:
        return str(wf.step(landed_step).title or "") or None
    except KeyError:
        return None
def status_inside(shape: dict, stop: str, statuses, initial: str | None) -> str | None:
    """The record's status a stop its status field has no value for is inside: the last of the record's statuses
    listed before the stop in the workflow's states (a pass goes through them in that order), else the status a
    record starts in (``initial``). A document's review, after its drafting stops, is inside its draft status."""
    if (outer := inside_of(shape, stop)) in statuses:
        return outer
    order = [s["id"] for s in shape.get("states") or []]
    before = order[:order.index(stop)] if stop in order else []
    return next((s for s in reversed(before) if s in statuses), initial)


def resting_stops(shape: dict, statuses) -> dict[str, str]:
    """The ends of a workflow its record's status has no value for, that the record rests at in one of its statuses:
    a state with no work and no edge out, that is no status, entered only from one status (an outcome its work wrote
    down: a submitted proposal Accepted stays Released), or from stops that are all inside that one status (an
    answer written down at the stop where it was waited for: ``status_inside``). ``{stop: the status it rests in}``,
    in the order the workflow lists them. Each list, board and strip that says where a record is reads its outcome
    from here."""
    statuses = set(statuses or ())
    edges = [e for e in shape.get("edges") or [] if e.get("id")]
    out: dict[str, str] = {}
    for st in shape.get("states") or []:
        sid = st.get("id")
        if not sid or sid in statuses or st.get("work") or st.get("out"):
            continue
        froms = {e.get("from") for e in edges if sid in (e.get("lands") or [e.get("to")])}
        rests = {src if src in statuses else status_inside(shape, src, statuses, None) for src in froms}
        if len(rests) == 1 and None not in rests:
            out[sid] = next(iter(rests))
    return out


def passes_through(wf, sid: str) -> bool:
    """Whether a record never waits in state ``sid`` of the workflow ``wf``: all its work is automations, which run at once and
    send it on (a wait is not one: that holds it), and it is not where the record starts, one no edge leaves, or a state a person's
    own move leads into (that move is shown beside its stage). A page that draws the workflow's stages leaves such a state out, unless the
    record is at it (an automation that stopped). No workflow (a type's own moves only): never."""
    if wf is None:
        return False
    shape = wf.shape or {}
    kinds = {x.id: x.kind for x in wf.steps}
    held: dict[str, set] = {}
    for x in wf.steps:
        if x.at_state:
            held.setdefault(x.at_state, set()).add(x.kind)
    if held.get(sid) != {"automation"} or sid == (shape.get("start") or {}).get("to"):
        return False
    edges = shape.get("edges") or []
    if sid in no_edge_leaves(shape):
        return False
    return not any(sid in (e.get("lands") or [e.get("to")]) and held.get(e.get("from"), set()) & {"task", "gate"} for e in edges)


def marked_states(shape: dict, key: str) -> list[str]:
    """The states of a workflow that carry the mark ``key`` (one of ``MARK_KEYS``), in the order it lists them."""
    return [st["id"] for st in shape.get("states") or [] if st.get("id") and st.get(key) is True]


def no_edge_leaves(shape: dict) -> list[str]:
    """The states of a workflow that no edge leaves, neither the state nor a step inside it (``within``), in the order it lists
    them: no pass of the workflow starts there (``Hub._pick_up``), whether or not its record's type lists it as ``final``. It says how the graph is drawn and no more: whether
    the work is finished in a state is ``terminal_states``."""
    out_of = {e.get("from") for e in shape.get("edges") or []}
    out_of |= {st.get("within") for st in shape.get("states") or [] if st.get("id") in out_of}
    return [st["id"] for st in shape.get("states") or [] if st.get("id") and st["id"] not in out_of]


def _task_move(edge: dict, states: list, edges: list) -> bool:
    """Whether ``edge`` is one a person's move along takes for the run, said ``by_hand`` as well: the one way out of a state that its work
    takes (every other is taken by hand), to a state a person's task there lists in ``moves``, asking nothing of whoever moves it (a
    state with a decision has its ways from the decision; other work beside the task, as a module adds, is waited for before the task's
    own way is taken for the run); or a way out of a state where the run
    only waits, taken once its ``when`` holds. The record is moved along it on its page, or by whatever writes its state, and the run
    goes on from there."""
    work = next((s.get("work") for s in states if str(s.get("id", "")) == edge["from"]), None)
    work = [work] if isinstance(work, dict) else work
    if isinstance(work, list) and len(work) == 1 and isinstance(work[0], dict) and work[0].get("kind") == "wait" and edge.get("when"):
        return True   # the run takes it once the record is where it leads: whoever moves it there is offered that move
    work = [w for w in work if isinstance(w, dict)] if isinstance(work, list) else []
    tasks = [w for w in work if w.get("kind", "task") == "task"]
    if not tasks or any(w.get("kind") == "gate" for w in work):
        return False
    asks = any(isinstance(g, dict) and g.get("gate") == "field-value" and g.get("is") == "filled" for g in edge.get("gates") or [])
    return any(edge["to"] in (w.get("moves") or []) for w in tasks) and not edge.get("when") and not asks \
        and all(x.get("by_hand") for x in edges if x is not edge and x["from"] == edge["from"])


def _not_one_task(e: dict, raw_states: list, edges: list) -> str | None:
    """Why the edge ``e``, taken by a state's work, may not be signed: it is signed where it is the one plain way out of a
    state whose work is one task that no agent takes, so that the move is made on the record's page with a signature."""
    state = next((s for s in raw_states if str(s.get("id", "")) == e["from"]), {})
    work = state.get("work") if isinstance(state.get("work"), list) else [state.get("work")]
    work = [w for w in work if isinstance(w, dict)]
    others = [x for x in edges if x["from"] == e["from"] and x is not e and not x.get("by_hand")]
    if len(work) != 1 or work[0].get("kind", "task") != "task" or state.get("in_order") or work[0].get("for_each"):
        return "a signed way out of a state with work is for one task; a choice between ways is a decision (kind gate)"
    if others or e.get("when"):
        return "it is signed only as the one way out of its state, with no condition: a choice between ways is a decision (kind gate)"
    if (work[0].get("skill") or work[0].get("block")) and not work[0].get("persons_only"):
        return "an agent may take this task, and only a person signs: say persons_only on it"
    return None


def _by_hand_keys(e: dict, where: str, problems: list) -> dict:
    """What an edge says of the move a person makes along it (``by_hand``, ``stamp``, ``confirm``, ``comment``, ``sign``), checked."""
    out = {}
    for k, kind, says in (("by_hand", bool, "true or false"), ("comment", bool, "true or false"), ("stamp", list, "a list of fields"),
                          ("asks", list, "a list of fields"),
                          ("confirm", str, "what the person is told before the move"), ("sign", str, "what the signature means")):
        if k not in e:
            continue
        if not isinstance(e[k], kind) or kind is list and not all(isinstance(x, str) for x in e[k]):
            problems.append(f"{where}: {k} is {says}")
        elif e[k]:
            out[k] = e[k]
    return out


def _said_keys(e: dict, where: str, problems: list) -> dict:
    """What an edge says besides its move: ``out_of_use`` (a record that takes it is out of use), ``drop_revision`` (taking it
    drops a revision), ``escalation`` (the organization's escalation group may take it too) and ``writes``, checked."""
    out = {}
    if "out_of_use" in e:
        v = e["out_of_use"]
        if isinstance(v, dict) and set(v) <= {"on", "by"} and all(isinstance(x, str) for x in v.values()):
            out["out_of_use"] = {"on": v.get("on") or "", "by": v.get("by") or ""}
        else:
            problems.append(f"{where}: out_of_use is {{\"on\": a date field, \"by\": a reference field}}, both optional: a record "
                            f"that takes this way is out of use")
    if "drop_revision" in e:
        v = e["drop_revision"]
        if isinstance(v, dict) and set(v) <= {"clear"} and isinstance(v.get("clear", []), list) and all(isinstance(x, str) for x in v.get("clear", [])):
            out["drop_revision"] = {"clear": list(v.get("clear", []))}
        else:
            problems.append(f"{where}: drop_revision is {{\"clear\": [the notes emptied]}}: taking this way drops the revision being written")
    if "escalation" in e:
        if not isinstance(e["escalation"], bool):
            problems.append(f"{where}: escalation is true or false: whether the organization's escalation group may take it too")
        elif e["escalation"]:
            out["escalation"] = True
    if "only_by" in e:
        v = e["only_by"]
        if isinstance(v, dict) and v and set(v) <= {"fields", "roles"} and all(isinstance(v.get(k, []), list) and all(isinstance(x, str) for x in v.get(k, [])) for k in v):
            out["only_by"] = {"fields": list(v.get("fields", [])), "roles": list(v.get("roles", []))}
        else:
            problems.append(f"{where}: only_by is {{\"fields\": [member fields], \"roles\": [groups]}}: whose the move is")
    if "writes" in e:
        if isinstance(e["writes"], str) and e["writes"].strip():
            out["writes"] = e["writes"].strip()
        else:
            problems.append(f"{where}: writes names the code that gives the fields the move writes")
    return out


def who_of(gates: list | None) -> tuple[bool, dict | None]:
    """``(whether the gates only say who, as a move's ``only_by``)``: ``{"fields", "roles"}``, or None where there are none."""
    fields, roles = [], []
    for x in gates or []:
        for y in (x["any"] if set(x) == {"any"} and len(gates) == 1 else [x]):
            if y.get("gate") == "named-in" and set(y) == {"gate", "fields"}:
                fields += y["fields"]
            elif y.get("gate") == "in-group" and set(y) == {"gate", "groups"}:
                roles += y["groups"]
            else:
                return False, None
    if len(gates or []) > 1:   # each has to hold: that is no list of who may
        return False, None
    return True, {"fields": fields, "roles": roles} if gates else None


def _drop_edge(e: dict, raw_states: list, at: int, problems: list) -> dict:
    """An edge that drops a revision, checked: it leads back to the state in force, and says nothing but who may."""
    where = f"edge {e['id']}: it drops a revision"
    for k in ("when", "do", "main", "screen", "by_hand", "asks", "only_by", "stamp", "confirm", "comment", "sign", "writes", "out_of_use"):
        if e.get(k):
            problems.append(Problem(f"{where}, so it takes no {k}", ("edge", at)))
    if e["from"] == e["to"] or not any(str(s.get("id", "")) == e["to"] and s.get("in_force") is True for s in raw_states):
        problems.append(Problem(f"{where}, so it leads from another state to the one that is in force", ("edge", at)))
    only, by = who_of(e.get("gates"))
    if not only:
        problems.append(Problem(f"{where}, so its gates say only who may: named-in and in-group, in one any", ("edge", at)))
    esc = bool(e.get("escalation"))
    return {"id": e["id"], "label": e["label"], "from": e["from"], "to": e["to"], "clear": e["drop_revision"]["clear"] if isinstance(e["drop_revision"], dict) else [],
            "only_by": {**(by or {"fields": [], "roles": []}), **({"escalation": True} if esc else {})} if by or esc else None}


def inside_of(shape: dict, sid) -> str | None:
    """The state the state ``sid`` is a step inside (``within``), or None."""
    return next((s.get("within") for s in shape.get("states") or [] if s.get("id") == sid), None)


def waits_by_hand(shape: dict, sid) -> bool:
    """Whether a record in the state ``sid`` waits for somebody to move it: the state holds no work and every way out is taken by hand."""
    st = next((x for x in shape.get("states") or [] if x["id"] == sid), None)
    return bool(st and not st.get("work") and st.get("out"))


def ways(shape: dict) -> list[dict]:
    """Every way out a workflow has: its edges, which the work on a state takes, those by which someone pulls a finished record
    back (``pull_backs``), and those only an automation takes (``automation_edges``)."""
    return [*(shape.get("edges") or []), *(shape.get("pull_backs") or []), *(shape.get("automation_edges") or [])]


def terminal_states(shape: dict, begins: str | None = None) -> list[str]:
    """The states of a workflow in which the work on its record is finished, in the order it lists them: the ones it marks
    (``"terminal": true``). A state no edge leaves that is not marked counts too: a version from before the mark
    (``shape["unmarked"]``: what a new version must put right), but never ``begins``: the state its record is made in, where its type
    has a move on from there (``RecordType.begins``). A workflow that sends the record back there ends, and the work on the record is
    all still to do. What asks about a record asks its type (``RecordType.is_terminal``), which has these."""
    ends = set(no_edge_leaves(shape)) - {begins}
    return [st["id"] for st in shape.get("states") or [] if st.get("id") and st.get("terminal", st["id"] in ends)]


def state_of(wf, step) -> str | None:
    """The state a step of the workflow belongs to: the one its work is done in, whose answer it keeps, whose way out it runs on, or
    chooses. None for the start edge's own steps, and for a step of a workflow written as steps."""
    if step.at_state:
        return step.at_state
    if step.answers:
        return wf.step(step.answers).at_state
    route = ROUTE.format(state="")
    if step.id.endswith(route):
        return step.id[:-len(route)]
    return next((e.get("from") for e in (wf.shape or {}).get("edges") or [] if step.on_edge and e.get("id") == step.on_edge), None)


def status_at(shape: dict, state: str, statuses, initial: str | None) -> str | None:
    """The status of a record at ``state`` of its workflow: that state, or the status it is inside (``status_inside``)."""
    return state if state in statuses else status_inside(shape, state, statuses, initial)


# what the workflow works out from its states and edges, and no author writes on work or on an automation
WORKED_OUT = ("state", "route", "needs", "on_edge", "edge_label", "at_state", "exits", "outcome_when", "outcome_labels", "answers", "follows", "held")
# what a workflow says, and where: a key that is none of these is a slip of the pen, refused rather than ignored
KEYS = {
    "workflow": {"id", "title", "summary", "record", "trigger", "input", "deadline", "new_record", "on_cancel",
                 "cancel_by", "usual", "only_makes", "stands_in", "change_kind_by", "agent_drafts", "start", "state", "edge"},
    "trigger": {"event", "when", "schedule", "in_spaces", "for_each", "where", "one_open_per", "allow_duplicate",
                "one_open_while", "one_open_within", "one_open_same", "ends_when_not", "start_guard", "where_says", "offer_by_guard", "start_note", "start_check",
                "start_note_check"},
    "start": {"to", "label", "do", "open", "makes", "gates", "when", "again"},
    "work": {"id", "title", "kind", "when", "risk", "skill", "instructions", "context", "context_note",
             "own_record_only",
             "fields", "review_of",
             "not_by", "signer", "meaning", "meanings", "meanings_if_did", "say_why", "why_words", "unsigned", "checked", "agent_criteria", "action", "params",
             "persons_only", "from_their_chat", "gates", "block", "due", "escalate_to", "reassign_by", "priority", "assign_to", "default_to", "people_role", "for_each",
             "where", "until", "for", "at", "timeout", "moves", "requires_links", "internet", "internet_optional", "sources", "sources_for", "scratch", "in_parts",
             "fields_from", "warn", "subtasks", "save", "screen", "reads", "as", "tells_agent"},
    "automation": {"id", "title", "kind", "when", "action", "block", "params", "for_each", "where", "context",
                   "after", "to", "on_fail", "unread", "run_anyway", "refuses", "reads", "writes", "as", "tells_agent", "through"},
    "save": {"id", "title", "action", "params", "on_fail", "unread", "through"},
}
SCREEN_NAME = re.compile(r"[a-z][a-z0-9-]*")


EDGE_KEYS = {"id", "label", "from", "to", "when", "gates", "do", "help", "main", "screen", "by_hand", "asks", "only_by", "stamp", "confirm", "comment", "sign", "by_automation", "on",
             "out_of_use", "drop_revision", "escalation", "writes"}
CONTENTS = ("open", "locked", "frozen", "let_go")   # what a state does to what is kept in the record (``contents``)
# what an edge with ``on`` is taken by: Nova, when this happens to the record's work. Its words where it has no label of its own.
ON = {"cancelled": "When its work is cancelled"}
TAKEN = "{edge}--taken"         # what the steps of an edge taken by hand hang from; done only by the move itself (``Engine.take_hand``)
# a key no longer read, with what says it now: refused in those words, not as a typo
REMOVED_KEY = {
    "trigger": {"starters": "who may start a workflow by hand is its Start list: access.workflows.<workflow id>.start in the "
                            "overlay, a list of group ids"},
    "work": {"role": "who takes a state's work is the groups that may take the exits out of it: "
                     "access.workflows.<workflow id>.exits.<edge id> in the overlay, a list of group ids (an exit with no list "
                     "uses the Move list of the record type)"},
}


class _Bad(Exception):
    pass


def _cond(*parts) -> str | None:
    parts = [p for p in parts if p]
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else " and ".join(f"({p})" for p in parts)


def _either(parts) -> str | None:
    parts = [p for p in parts if p]
    if not parts:
        return None
    return parts[0] if len(parts) == 1 else "(" + " or ".join(parts) + ")"


def _reads(step: dict, sid: str) -> bool:
    """Whether an automation reads what an earlier one on its edge produced (``{{sid.x}}``, or ``sid.x`` in its
    condition): it waits for it even when it is marked ``run_anyway`` (what it reads is not there if that one failed)."""
    text = json.dumps({k: v for k, v in step.items() if k != "id"}, default=str)
    return re.search(rf"(?<![A-Za-z0-9_\-]){re.escape(sid)}\.", text) is not None


def _may_divert(edge: dict) -> bool:
    """Whether an edge's automations may send the record elsewhere than its ``to``: a diversion (``to``), one
    that says where the record goes if it fails (``on_fail``), or one that may refuse the move (``refuses``). In a version that
    came into force before every way's automations ran first (``compile_states``, ``after``), only such an edge's move waits
    for them."""
    return any(isinstance(a, dict) and (a.get("to") or a.get("on_fail") or a.get("refuses")) for a in edge["do"])


def leads_back(shape: dict) -> list[str]:
    """What leads a record back to the state it is in, in words: an edge, or a diversion or ``on_fail`` of its automations. Every way out changes the state, so a
    new version of a workflow has none (``Hub.check_workflow``); one in force since before may."""
    out, names = [], {s["id"]: s.get("label") or s["id"] for s in shape.get("states") or []}
    for e in shape.get("edges") or []:
        here = f"it leads back to {names.get(e['from'], e['from'])!r}, the state it leaves"
        if e["to"] == e["from"]:
            out.append(f"edge {e['label']}: {here}. Every way out changes the state: work that is done again and again is a list of sub-tasks inside the "
                       f"state (subtasks), and a try that comes to nothing refuses the answer (refuses)")
        for a in e.get("do") or []:
            if isinstance(a, dict) and a.get("to") == e["from"]:
                out.append(f"edge {e['label']}: automation {a.get('title') or a.get('id')}: {here}. Every way out changes the state")
            if isinstance(a, dict) and a.get("on_fail") == e["from"]:
                out.append(f"edge {e['label']}: automation {a.get('title') or a.get('id')}: when it fails, {here}. To leave the work open and say why, write "
                           f"\"refuses\": true in place of on_fail")
    return out


def _begins(shape: dict, ids: list[str]) -> list[str]:
    """Where a record starts, and where the automations of its entry may send it."""
    start = shape.get("start") or {}
    return [x for x in dict.fromkeys([start.get("to"), *(start.get("lands") or [])]) if x in ids]


def _forward(shape: dict, aside=()) -> tuple[list[dict], object]:
    """The edges that go forward (not back round a loop), and whether one leads on to a proper end, as a function of it:
    not only to a side end (``aside``: the states a record is put aside in, Discarded)."""
    ids = [s["id"] for s in shape.get("states") or [] if s.get("id")]
    first = (shape.get("start") or {}).get("to")
    edges = [e for e in shape.get("edges") or [] if e.get("from") in ids and e.get("to") in ids]
    back = {(eid, to) for eid, to in _loops(
        [{**e, "do": e.get("do") or []} for e in edges], ids, _begins(shape, ids))}
    fwd = [e for e in edges if (e["id"], e["to"]) not in back and e["from"] != e["to"]]

    # the ends a record is put to the side at (Discarded) are not where the main course goes
    leaves = {x for x in ids if not any(e["from"] == x for e in fwd)}
    sides = leaves & set(aside or ())
    reach: dict[str, set] = {}

    def onward(x: str) -> set:
        """The ends the forward edges lead to from ``x``, ``x`` itself when it has none."""
        if x not in reach:
            seen, todo = {x}, [x]
            while todo:
                y = todo.pop()
                for e in fwd:
                    if e["from"] == y and e["to"] not in seen:
                        seen.add(e["to"])
                        todo.append(e["to"])
            reach[x] = seen & leaves
        return reach[x]

    # a main course exists to some end that is not a side one; a workflow with only side ends keeps every way
    plain = bool(onward(first) - sides)

    def good(e: dict) -> bool:
        return not plain or bool(onward(e["to"]) - sides)

    return fwd, good


def stage_path(shape: dict, current: str | None = None, aside=()) -> list[str]:
    """The stages a record's page draws its workflow as, in order: where it starts, the main course, and where it
    ends. The main course is the one the workflow's author lists: from where a record starts, each state's first
    edge in the order they are written that is offered always (it has no ``when``), does not go back round a
    loop and does not lead only to a side end (``aside``: the states its type puts a record aside in, ``gone``: Discarded);
    when every edge always offered does, the first edge with a ``when`` that leads on to a proper end instead (a
    package sorted into Submitted), and when there is none, the first of the always offered; a state with none
    leaves it. A record at a state off the main course (a branch, a loop's second pass) is
    shown on its way there from the start (the fewest edges, none going back) and goes on from it by the same rule,
    to the state it rejoins the main course at or to an end. Empty when the shape has no states. ``current``: the
    state the record is at (None: the main course alone)."""
    ids = [s["id"] for s in shape.get("states") or [] if s.get("id")]
    first = (shape.get("start") or {}).get("to")
    if first not in ids:
        return []
    begins = _begins(shape, ids)
    fwd, good = _forward(shape, aside)

    def course(at: str, seen: list[str]) -> list[str]:
        out = list(seen)
        while at not in out:
            out.append(at)
            ahead = [e for e in fwd if e["from"] == at and e["to"] not in out]
            always = [e for e in ahead if not e.get("when")]
            pick = next((e for e in always if good(e)), None)
            if pick is None and always:  # what is always offered leads only to side ends: the first way on that does not
                pick = next((e for e in ahead if e.get("when") and good(e)), None)
            if pick is None and always:  # no way on leads anywhere else: the one always offered, to where it ends
                pick = always[0]
            if pick is None:
                break
            at = pick["to"]
        return out

    main = course(first, [])
    if current is None or current in main or current not in ids:
        return main
    # the fewest edges from the start to where it is, then on from there by the same rule
    came: dict = dict.fromkeys(begins)
    todo = [*begins]
    while todo and current not in came:
        x = todo.pop(0)
        for e in fwd:
            if e["from"] == x and e["to"] not in came:
                came[e["to"]] = x
                todo.append(e["to"])
    if current not in came:
        return [*main, current]
    head, x = [], current
    while x is not None:
        head.append(x)
        x = came[x]
    head.reverse()
    out = course(current, head[:-1])
    return out


def main_way(shape: dict, current: str | None, offered=(), finished=(), aside=()) -> dict | None:
    """The edge out of ``current`` a record's page draws as the main button: the one its author marks (``main``), else
    the only one that goes forward, else None (several go forward, or none does, and nobody said which is meant; or the
    work on the record is finished in ``current``).
    Forward is what ``stage_path`` follows: not back round a loop, not only to a side end (``aside``: the states where no
    way on leads), and no side step either, from where every way leads back here (a customer stepping out), unless the work is
    finished there (``finished``: the states marked so; a record may be opened again). An edge with a ``when`` counts only
    while it is on offer (``offered``: the ids of the edges that are). A state's tone is asked one thing: which of two ways on
    is meant, one that ends well or one that stops where nothing says how."""
    states = {s["id"]: s for s in shape.get("states") or [] if s.get("id")}
    if current not in states:
        return None
    offered = set(offered)
    ways = [e for e in shape.get("edges") or [] if e.get("from") == current and e.get("to") in states
            and e["to"] != current and (not e.get("when") or e["id"] in offered)]
    ways = [e for e in ways if e.get("main") is not False]   # (said to be no way on)
    marked = [e for e in ways if e.get("main")]
    if marked:
        return marked[0] if len(marked) == 1 else None
    if current in finished:  # what else may be done to a finished record is not the way on
        return None
    fwd, good = _forward(shape, aside)

    def side_step(sid: str) -> bool:
        leaves = [e for e in shape["edges"] if e.get("from") == sid and e.get("to") in states]
        return bool(leaves) and sid not in finished and not any(e in fwd and good(e) for e in leaves)

    ahead = [e for e in ways if e in fwd and good(e) and e["to"] not in aside and not side_step(e["to"])]
    # one that goes on, or ends well (its tone), before one that stops where nothing says what kind of end it is (a no-show)
    sure = [e for e in ahead if states[e["to"]].get("tone") == "done" or any(x.get("from") == e["to"] and x in fwd for x in shape["edges"])]
    ahead = sure or ahead
    return ahead[0] if len(ahead) == 1 else None


def way_taken(shape: dict, current: str, been: list[str] | None, aside=()) -> list[str]:
    """The states a record's page draws, in order: those it was in before the one it is at now (``been``: every state it
    came to, oldest first, each time it did), that one, and the main course on from it (``stage_path``). Behind it is what
    it came through before it first came here, so a record sent back shows what is ahead of it again. What is ahead is not
    also behind. ``been`` None, or without ``current`` (its history does not say, or may not be told): the main course.
    ``aside``: as ``stage_path`` takes it."""
    course = stage_path(shape, current, aside)
    if not been or current not in been or current not in course:
        return course
    ahead = course[course.index(current) + 1:]
    known = {s["id"] for s in shape.get("states") or [] if s.get("id")} - _only_holds(shape)
    first = list(dict.fromkeys(x for x in been if x in known))
    return [*[x for x in first[:first.index(current)] if x not in ahead], current, *ahead]


def _only_holds(shape: dict) -> set[str]:
    """The states that only hold steps (``within``): no edge leads into or out of one and no record starts there. A record's
    history says it, as its status is it, but it is no stage beside the steps inside it."""
    edged = {x for e in shape.get("edges") or [] for x in (e.get("from"), *(e.get("lands") or [e.get("to")]))}
    held = {s.get("within") for s in shape.get("states") or []} - {None}
    return held - edged - {(shape.get("start") or {}).get("to")}


def runs_itself(shape: dict, sid: str) -> bool:
    """Whether a state is only on the way: Nova's own automations are its work, and it is neither where a record starts nor
    where one ends. A phase is shown for the other states in it (``in_phases``)."""
    state = next((x for x in shape.get("states") or [] if x.get("id") == sid), None) or {}
    return bool(state.get("automated")) and sid != (shape.get("start") or {}).get("to") and bool(state.get("out"))


def next_states(shape: dict, current: str, through=lambda sid: False) -> list[str]:
    """The states a record at ``current`` can come to next, as its workflow lists the ways out, each once: past the states
    that are only on the way (``through``, or in a phase and ``runs_itself``: the phase says it). Not one of the phase it is in, but what follows that one:
    a phase is where the record is, as its page draws it. Empty at an end."""
    states = {s["id"]: s for s in shape.get("states") or [] if s.get("id")}
    phase = lambda sid: states[sid].get("phase")  # noqa: E731
    out, seen, todo = [], {current}, [current]
    while todo:
        at = todo.pop(0)
        for to in (x for e in shape.get("edges") or [] if e.get("from") == at for x in (e.get("lands") or [e.get("to")])):
            if to not in states or to in seen:
                continue
            seen.add(to)
            if through(to) or (phase(to) and (phase(to) == phase(current) or runs_itself(shape, to))):
                todo.append(to)
            else:
                out.append(to)
    return out


def in_phases(shape: dict, way: list[str], current: str | None) -> list[dict]:
    """The stages of a workflow whose states name a ``phase``: ``[{"phase", "states", "when"}]`` for the states ``way``
    (``way_taken``), each phase once, in the order the record comes to it. A state with no phase is a stage by itself
    (``phase`` None). ``when``: past, now or future (past and future with no ``current``: future). A phase behind the
    record is shown when it was in a state of it that is more than on the way (``runs_itself``): a check that found
    nothing to do is not a stage it went through. One ahead is shown when it has such a state at all."""
    of = {s["id"]: s.get("phase") for s in shape.get("states") or [] if s.get("id")}
    at = way.index(current) if current in way else -1
    here = of.get(current) if at >= 0 else None
    groups: dict = {}
    for n, sid in enumerate(way):
        when = "now" if n == at or (here and of.get(sid) == here) else "past" if n < at else "future"
        key = of.get(sid) or ("", sid)
        g = groups.setdefault(key, {"phase": of.get(sid), "states": [], "when": when})
        g["states"].append(sid)
        if when == "future" and g["when"] == "past":  # more of it is still to come
            g["when"] = when
    real = {p for s, p in of.items() if p and not runs_itself(shape, s)}

    def shown(g: dict) -> bool:
        if g["when"] == "now":
            return True
        if g["when"] == "future" and g["phase"]:
            return g["phase"] in real
        return any(not runs_itself(shape, s) for s in g["states"])
    out = [g for g in groups.values() if shown(g)]
    order = {"past": 0, "now": 1, "future": 2}
    return sorted(out, key=lambda g: order[g["when"]])


def _loops(edges: list[dict], order: list[str], first=None) -> set:
    """The (edge, state) moves that go back round a loop: a move into a state the walk is still inside of. The walk
    goes depth first from the initial state(s) ``first`` (a state, or a list of them), along the edges as listed and
    the diversions their automations make; states it never reaches are walked after, as listed, so the order the
    states are written in does not matter. A move into a state still open on the walk's path closes a cycle: that
    is a loop. A move into a state the walk has finished with, or reached by another way, is forward (it enters a
    cycle from a side branch, or joins two branches). Such a loop move never counts as the way into its state
    (``lands``): to one of the record's statuses it ends the pass (the run ends there, and its type's workflow walks
    the next pass, a run of its own); to a stop inside a status, the run goes back round itself
    (``Engine._go_round``)."""
    nxt: dict = {}
    for e in edges:
        nxt.setdefault(e["from"], []).append(e)
    known = set(order)
    roots = [x for x in ([first] if isinstance(first, str) else list(first or [])) if x in known]
    done: set = set()
    out: set = set()

    def walk(x) -> None:
        done.add(x)
        on_path.add(x)
        for e in nxt.get(x, ()):
            for to in [e["to"], *[a.get(k) for a in e["do"] if isinstance(a, dict) for k in ("to", "on_fail") if a.get(k)]]:
                if to not in known:
                    continue
                if to in on_path:
                    out.add((e["id"], to))
                elif to not in done:
                    walk(to)
        on_path.discard(x)

    on_path: set = set()
    for x in [*roots, *order]:
        if x not in done:
            walk(x)
    return out


class Problem(str):
    """A problem of a workflow, in its words, that also knows which part of the document it is about (``place``:
    ``("state", i)``, ``("work", i, j)``, ``("edge", i)``, ``("do", i, j)`` with ``i`` -1 for ``[start]``, or
    ``("input",)``), by position, since ids may be missing or twice while someone is writing. ``state``: the id of the state it
    asks to be marked (``shape["unmarked"]``)."""

    def __new__(cls, words: str, place: tuple = (), state: str | None = None):
        self = super().__new__(cls, words)
        self.place, self.state = place, state
        return self


def placed(problems: list, since: int, *place) -> None:
    """Say that the problems added after the first ``since`` are about ``place``; one that says where already keeps it."""
    problems[since:] = [p if isinstance(p, Problem) else Problem(p, place) for p in problems[since:]]


def _additions(raw_states: list, raw_edges: list, problems: list[str]) -> tuple[list, list]:
    """What a module adds to a workflow another part of the organization owns (``extends/workflows/<id>.json``,
    appended to its text): new states and edges, and work on a state it has (``[[state]] state = "<id>"`` with its
    ``[[state.work]]``) or automations on an edge it has (``[[edge]] edge = "<id>"`` with its ``[[edge.do]]``). An
    addition names what it adds to and adds; it changes nothing the workflow says."""
    states = [dict(x) for x in raw_states if "state" not in x]
    edges = [dict(x) for x in raw_edges if "edge" not in x]
    for x in raw_states:
        if "state" not in x:
            continue
        to = next((s for s in states if s.get("id") == x["state"]), None)
        if to is None or set(x) - {"state", "work"}:
            problems.append(f"state {x['state']}: work added to a state names one the workflow has "
                            f"([[state]] state = \"<id>\") and adds only its work ([[state.work]])")
            continue
        have = to.get("work") or []
        to["work"] = ([have] if isinstance(have, dict) else list(have)) + list(x.get("work") or [])
    for x in raw_edges:
        if "edge" not in x:
            continue
        to = next((e for e in edges if e.get("id") == x["edge"]), None)
        if to is None or set(x) - {"edge", "do"}:
            problems.append(f"edge {x['edge']}: automations added to an edge name one the workflow has "
                            f"([[edge]] edge = \"<id>\") and add only automations ([[edge.do]])")
            continue
        to["do"] = list(to.get("do") or []) + list(x.get("do") or [])
    return states, edges


def extension_problems(base: dict, ext: dict) -> list[str]:
    """What a module's additions (``ext``, its ``extends/workflows/<id>.json``) would redefine in the workflow ``base``
    says. An addition takes ids of its own for its states, edges, work and automations: a state or edge it adds to it
    names (``state = "<id>"``, ``edge = "<id>"``), and it never says again what the workflow says."""
    def listed(v) -> list:
        v = v or []
        return [x for x in ([v] if isinstance(v, dict) else v if isinstance(v, list) else []) if isinstance(x, dict)]
    states, edges = listed(base.get("state")), listed(base.get("edge"))
    start = base.get("start") if isinstance(base.get("start"), dict) else {}
    have_states = {str(s.get("id")) for s in states if "state" not in s}
    have_edges = {str(e.get("id")) for e in edges if "edge" not in e} | {START}
    have_steps = ({str(w.get("id")) for s in states for w in listed(s.get("work"))}
                  | {str(d.get("id")) for e in [*edges, start] for d in listed(e.get("do"))})
    out = []
    for s in listed(ext.get("state")):
        sid = str(s.get("id"))
        if "state" not in s and sid in have_states:
            out.append(f"state {sid}: the workflow has this state; a module adds work to it ([[state]] state = "
                       f"\"{sid}\" with its [[state.work]]) and never redefines it")
        for w in listed(s.get("work")):
            if str(w.get("id")) in have_steps:
                out.append(f"work {w.get('id')}: the workflow has work or an automation with this id; what a module "
                           f"adds takes ids of its own")
    for e in listed(ext.get("edge")):
        eid = str(e.get("id"))
        if "edge" not in e and eid in have_edges:
            out.append(f"edge {eid}: the workflow has this edge; a module adds automations to it ([[edge]] edge = "
                       f"\"{eid}\" with its [[edge.do]]) and never changes where it goes from or to, or when")
        for d in listed(e.get("do")):
            if str(d.get("id")) in have_steps:
                out.append(f"automation {d.get('id')}: the workflow has work or an automation with this id; what a "
                           f"module adds takes ids of its own")
    return out


def unknown(where: str, table, kind: str, also=()) -> list[str]:
    """``where: unknown key "untill" (did you mean "until"?)`` for each key a table of this kind does not have
    (``also``: keys refused in words of their own)."""
    import difflib
    out = []
    for k in table if isinstance(table, dict) else ():
        if k in REMOVED_KEY.get(kind, {}):
            out.append(f'{where}: "{k}" is no longer read: {REMOVED_KEY[kind][k]}')
        elif k not in KEYS[kind] and k not in also:
            near = difflib.get_close_matches(str(k), sorted(KEYS[kind]), n=1)
            out.append(f'{where}: unknown key "{k}"' + (f' (did you mean "{near[0]}"?)' if near else ""))
    return out


def _automations(table: dict, where: str, problems: list[str]) -> list:
    """``do`` of an edge (or of ``[start]``): a list of automations, whatever was written there."""
    do = table.get("do") or []
    do = [do] if isinstance(do, dict) else do
    if not isinstance(do, list):
        problems.append(f"{where}: do is a list of automations ([[{'start' if where == 'start' else 'edge'}.do]])")
        return []
    return [{**a, "id": _given_id(f"{where}: automation \"{a.get('title') or a.get('action') or i}\"", a, str(a.get("title") or a.get("action") or i),
                                  problems)} if isinstance(a, dict) and not a.get("id") else a for i, a in enumerate(do, 1)]


def _saved(w: dict, where: str, outs: list, in_turn: bool, known, problems: list[str]) -> dict | None:
    """Work whose answer a script keeps as it is made, in the state it is done in (``save``), here as the step that script is run as:
    after the task, before the way out of its state. With ``subtasks`` the work is done piece by piece, one after the other: the
    provider named lists what is left, and while something is, the next sub-task is opened in the same state (``Engine._next_subtask``)
    and no edge is taken. A ``save`` that fails may send the record elsewhere (``on_fail``), along the state's one way out: only where no
    other work of the state can be open then (``in_turn``: it has one piece, or they are done in order)."""
    of, s = w.get("subtasks"), w.get("save")
    if of is None and s is None:
        return None
    if of is not None and not (isinstance(of, str) and re.fullmatch(r"provider:[a-z][a-z0-9_.\-]*", of)):
        problems.append(f"{where}: subtasks names the provider that lists what is left, as \"provider:<name>\"")
    if not isinstance(s, dict):
        problems.append(f"{where}: save is the script that keeps its answer{' to each sub-task' if of is not None else ''}: its id, action and params")
        return None
    a = dict(s)
    problems += unknown(f"{where}: save", a, "save")
    _plain_id(f"{where}: save", a.get("id"), problems)
    if w.get("kind", "task") != "task" or w.get("for_each"):
        problems.append(f"{where}: {'subtasks' if of is not None else 'save'} is for a task, not a decision, a wait, an automation or a task done once "
                        f"per person (for_each)")
    if len(outs) != 1:
        problems.append(f"{where}: save: the state has exactly one way out, taken once the answer is kept{' and nothing is left' if of is not None else ''}")
    if not isinstance(a.get("action"), str) or not a["action"]:
        problems.append(f"{where}: save names its action, the script that keeps the answer")
    elif a["action"].startswith("own."):   # a worker runs it, outside the transaction that says what is left
        problems.append(f"{where}: save is an action of Nova's or of a module's, not one of the organization's own")
    fail = a.pop("on_fail", None)
    if fail is not None:
        if fail not in known:
            problems.append(f"{where}: save: on_fail {fail!r} is not one of the workflow's states")
            fail = None
        elif outs and fail == outs[0]["from"]:
            problems.append(f"{where}: save: on_fail names the state the work is in; a failure goes to another state, or is left to a policy "
                            f"owner to try again (leave on_fail out)")
            fail = None
        elif not in_turn:
            problems.append(f"{where}: save: on_fail would move the record while other work of its state is open: give the state one piece "
                            f"of work, or have its pieces done in order (in_order)")
            fail = None
    a.setdefault("title", f"Save: {w.get('title') or w.get('id')}")
    a.update(kind="automation", answers=w.get("id"), after=[w.get("id")], needs=[w.get("id")], on_fail=fail,
             when=f"{w.get('id')}.by != null")   # nothing was left when the state was entered: no answer, so nothing to save
    return a


def screen_name(said: dict, where: str, problems: list[str]) -> str | list[dict] | None:
    """The ``screen`` a way out or a piece of work gives, by its name on the record: one name, or a list of ``{"when", "screen"}`` of
    which the first whose condition holds is asked, the last may go without one, as the otherwise. Which screen that is, and whether
    every type the workflow can be on has one, is the hub's to say (``CatalogMixin.flow_screen_problems``)."""
    got = said.get("screen")
    if got in (None, ""):
        return None
    if isinstance(got, str) and SCREEN_NAME.fullmatch(got):
        return got
    if not isinstance(got, list):
        problems.append(f"{where}: screen is the name its record has a screen under (lower case letters, digits and -), or a list of "
                        f"{{\"when\", \"screen\"}}, of which the first that holds is asked")
        return None
    out = []
    for i, c in enumerate(got):
        at = f"{where}: screen {i + 1}"
        if not isinstance(c, dict) or set(c) - {"when", "screen"} or not isinstance(c.get("screen"), str) or not SCREEN_NAME.fullmatch(c["screen"]):
            problems.append(f"{at}: a choice takes screen (the name its record has it under) and when (the condition it is asked on)")
            continue
        if not c.get("when") and i < len(got) - 1:
            problems.append(f"{at}: only the last may go without a when, as the otherwise: those after it would never be asked")
        elif c.get("when"):
            try:
                expr.check(c["when"])
                if other := sorted({p for p in expr.paths(c["when"]) if not p.startswith("record.") and p != "run.today"}):
                    problems.append(f"{at}: when reads the record as it is before the move (record.<field>) and run.today, not {', '.join(other)}")
            except (expr.ExprError, TypeError) as exc:
                problems.append(f"{at}: when: {exc}")
        out.append({k: c[k] for k in ("when", "screen") if c.get(k)})
    return out or None


def _no_one_fills(edge: dict, works: list[dict], outs: list[dict], automated: bool) -> str | None:
    """Why the way out ``edge`` of a state asks nobody a screen, in words, or None: one person's (or agent's) act takes it, once, and
    signs nothing by it."""
    if automated or not works:
        return "nobody takes this way out, so there is nobody to fill it in"
    if len(outs) == 1 and len(works) > 1:
        return "the way out is taken once several pieces of work are done, by none of them: give the screen to the piece of work that asks it"
    if any(w.get("for_each") or w.get("subtasks") for w in works):
        return "the work before it is done more than once (for_each, subtasks), and a record has one value for each of its fields"
    if any(w.get("kind") == "gate" and edge["id"] not in (w["unsigned"] if isinstance(w.get("unsigned"), list) else []) for w in works):
        return ("the decision that takes this way out is signed, over the record as it was read: ask the screen on the work before it, or on "
                "a way out that is not signed (unsigned)")
    return None


def made_by_workflow(sid) -> bool:
    """Whether a step is one the workflow makes for itself (``<edge>--to``, ``<state>--route``, ``<step>--failed``):
    how the engine moves the record along an edge, not work anyone reads as a step of its own."""
    return "--" in str(sid or "")


def _plain_id(what: str, sid, problems: list[str]) -> None:
    """Ids with a double dash are the ones the workflow makes for its own steps (``<edge>--to``): none is written."""
    if "--" in str(sid or ""):
        problems.append(f"{what}: an id has single dashes only (a double dash marks the steps the workflow makes "
                        f"itself)")


def _given_id(what: str, table: dict, words: str, problems: list[str], sid: str = "") -> str:
    """The id of ``table``, or, where it was written without one, a stand-in made of ``words``, and the words that say which it is and
    what to add. (What follows is read with the stand-in, so that nothing more is said of the id that is missing.)"""
    if table.get("id"):
        return str(table["id"])
    stand_in = sid or re.sub(r"[^a-z0-9]+", "-", words.lower()).strip("-") or "it"
    problems.append(f"{what}: give it its id (an id is lower-case letters, digits and dashes), such as \"id\": \"{stand_in}\"")
    return stand_in


def moved_first(wf) -> set:
    """The ways out whose automations run after the record has moved: the order of a version that was in force before the
    record moved once they had run. Every other way with automations moves the record after them."""
    edges = (wf.shape or {}).get("edges") or []
    return {e["id"] for s in wf.steps if s.state and s.at_state and not s.held for e in edges
            if e["from"] == s.at_state and e.get("steps") and (s.on_edge == e["id"] or e["to"] == s.state)}


# actions that write none of a record's content
WRITES_NO_CONTENT = ("message.send", "context.set", "record.comment", "notice.send", "record.assign")


def changes_signed(wf) -> list[str]:
    """A warning for each automation that, by what it says, writes the record of a way out that is signed by a task (its
    move waits for it): the signature would not cover what it wrote, so the person is asked to sign again."""
    out = []
    for edge in (wf.shape or {}).get("edges") or []:
        if not edge.get("sign") or not any(s.held and s.on_edge == edge["id"] for s in wf.steps):
            continue
        for a in edge.get("do") or []:
            params = a.get("params") or {}
            ref = str(params.get("ref") or ("{{run.record}}" if a.get("action") == "record.update" else "")).replace(" ", "")
            if a.get("action") not in (None, *WRITES_NO_CONTENT) and ref == "{{run.record}}":
                out.append(f"“{a.get('title') or a.get('id')}” changes what is signed on the way “{edge.get('label')}”: "
                           f"put it before the signature.")
    return out


def order_changes(old, new) -> list[str]:
    """What a proposed version (``new``) changes of when the record moves, from the one in force (``old``), in words."""
    after = moved_first(old) - moved_first(new)
    return [f"The record now moves after the automations on the way “{e.get('label')}”." for e in (new.shape or {}).get("edges") or []
            if e["id"] in after and e.get("steps")]


def compile_states(doc: dict, problems: list[str], after: bool = True) -> tuple[list[dict], dict]:
    """The steps a states-and-edges workflow runs as, and its shape for its page:
    ``{"start": edge, "states": [state], "edges": [edge]}``, each edge with ``steps`` (its automations' ids) and
    ``lands`` (the states it can end in)."""
    from .gates import of_work, who_takes, work_problems as work_gates, shape_problems as gate_shape   # (gates.py reads workflows.py, which reads this)
    from .schema import state_rule
    raw_states = doc.get("state") or []
    raw_edges = doc.get("edge") or []
    start = doc.get("start") or {}
    if not isinstance(raw_states, list) or not all(isinstance(s, dict) for s in raw_states):
        problems.append("state: a list of states ([[state]]), each with its id")
        return [], {}
    if not isinstance(raw_edges, list) or not all(isinstance(e, dict) for e in raw_edges):
        problems.append("edge: a list of edges ([[edge]]), each with its id, from and to")
        return [], {}
    state_at = [i for i, x in enumerate(raw_states) if "state" not in x]  # positions as written
    edge_at = [i for i, x in enumerate(raw_edges) if "edge" not in x]
    raw_states, raw_edges = _additions(raw_states, raw_edges, problems)
    raw_states = [{**s, "terminal": True} if s.get("final") is True else s for s in raw_states]   # (final is finished too)
    acts_only = isinstance(start, dict) and not start.get("to") and bool(start.get("do")) \
        and not raw_states and not raw_edges  # a workflow that only acts (a sweep): it ends once [start] has run
    problems += unknown("start", start, "start")
    if not isinstance(start, dict) or not start.get("to") and not acts_only:
        problems.append("start: say which state a record enters in ([start] to = \"<state>\")")
        start = {"to": None}
    nameless = {}   # position -> the stand-in of a state written without an id
    raw_states = list(raw_states)
    for i, st in enumerate(raw_states):
        if not st.get("id"):
            nameless[i] = re.sub(r"[^a-z0-9]+", "-", str(st.get("label") or "").lower()).strip("-") or f"state-{i + 1}"
            raw_states[i] = {**st, "id": nameless[i]}
    state_ids = [str(s["id"]) for s in raw_states]
    known = set(state_ids)
    for i, sid in enumerate(state_ids):
        since = len(problems)
        if i in nameless:
            problems.append(f"state {raw_states[i].get('label') or i + 1}: give every state its id, the value its record's state field "
                            f"takes, such as \"id\": \"{sid}\"")
        _plain_id(f"state {sid}", sid, problems)
        placed(problems, since, "state", state_at[i])
    if len(known) != len(state_ids):
        twice = next(i for i, sid in enumerate(state_ids) if sid in state_ids[:i])
        problems.append(Problem("state: two states share an id", ("state", state_at[twice])))
    edges: list[dict] = []
    edge_ids: set = set()
    for i, e in enumerate(raw_edges):
        since = len(problems)
        frm, to = e.get("from"), e.get("to")
        eid = _given_id(f"edge {i + 1} ({frm} to {to})", e, f"{frm}-{to}", problems)
        where = f"edge {eid}"
        if "--" in eid:
            problems.append(f"{where}: an edge's id is lower-case letters, digits and single dashes")
        if eid in edge_ids or eid == START:
            problems.append(f"{where}: two edges share this id (or it is 'start', the entry's)")
        edge_ids.add(eid)
        if frm not in known:
            problems.append(f"{where}: from {frm!r} is not one of the workflow's states")
        if to not in known:
            problems.append(f"{where}: to {to!r} is not one of the workflow's states")
        if set(e) - EDGE_KEYS:
            problems.append(f"{where}: an edge takes id, label, from, to, when (offered only when it holds), gates (what has to "
                            f"hold), screen (the name of the record's screen whoever takes it fills in), help, main (the way on drawn as the main "
                            f"button) and do (its automations), by_automation, on, out_of_use, drop_revision, escalation and writes, not {', '.join(sorted(set(e) - EDGE_KEYS))}")
        asks = e.get("gates")
        wrong = gate_shape(asks, f"{where}: gates") if asks not in (None, []) else []
        problems += wrong
        main = e.get("main", False)
        if not isinstance(main, bool):
            problems.append(f"{where}: main is true or false: whether this is the way on its records' pages draw as the main button, false that it never is")
        elif main and not e.get("when"):  # (two that each hold only at times may both be marked: one is on offer at a time)
            twice = next((x for x in edges if x.get("main") and x["from"] == frm and not x["when"]), None)
            if twice:
                problems.append(f"{where}: main is said of one way out of a state, and {twice['id']!r} has it already")
        on = e.get("on")
        if "on" in e and (not isinstance(on, str) or on not in ON):
            problems.append(f"{where}: on is what makes Nova take it: " + " or ".join(f'"{k}" ({v.lower()})' for k, v in ON.items()))
            on = None
        edges.append({"id": eid, "label": str(e.get("label") or ON.get(on) or eid.replace("-", " ").capitalize()), **({"on": on} if on else {}),
                      "from": frm, "to": to, "when": e.get("when") or None, "help": str(e.get("help") or ""),
                      **({"main": main} if "main" in e and isinstance(main, bool) else {}),
                      **({"screen": asked} if (asked := screen_name(e, where, problems)) else {}),
                      **_by_hand_keys(e, where, problems),
                      **_said_keys(e, where, problems),
                      **({"by_automation": True} if e.get("by_automation") is True else {}),
                      "do": _automations(e, where, problems), **({"gates": asks} if asks and not wrong else {})})
        placed(problems, since, "edge", edge_at[i])
    if start.get("to") is not None and start["to"] not in known:
        problems.append(f"start: to {start['to']!r} is not one of the workflow's states")
    entry = {"id": START, "label": str(start.get("label") or "Filed"), "from": None, "to": start.get("to"),
             "when": None, "help": "", "do": _automations(start, "start", problems)}
    if (asks := start.get("gates")) not in (None, []):
        wrong = gate_shape(asks, "start: gates") if start.get("to") else ["start: gates are asked of a record that enters a state: say which (to)"]
        problems += wrong
        if not wrong:
            entry["gates"] = asks
    if "open" in start:  # the record a person who started it by hand is taken to: one its automations make
        if not any(isinstance(d, dict) and d.get("id") == start["open"] and d.get("action") for d in entry["do"]):
            problems.append("start: open names one of its automations that makes a record (a start automation with "
                            "an action, as record.create, whose answer names the record it made), e.g. open = \"make\"")
        else:
            entry["open"] = start["open"]
    if "makes" in start:  # the record the run is about, when it was started with none: its first automation makes it
        first = entry["do"][0] if entry["do"] and isinstance(entry["do"][0], dict) else {}
        if not first.get("action") or first.get("id") != start["makes"] or any(k in first for k in ("when", "for_each", "on_fail", "to")):
            problems.append("start: makes names the first of its automations, an action whose answer holds the reference of the record it made, "
                            "with no when, for_each, to or on_fail: nothing goes on without its record")
        elif not doc.get("record") or doc.get("new_record"):
            problems.append("start: makes is for a workflow about a record (\"record\"), in place of new_record")
        else:
            entry["makes"] = start["makes"]
    sealed = {str(s.get("id", "")) for s in raw_states if s.get("final") is True}
    for i, e in enumerate(edges):
        if e["from"] in sealed and e["to"] != e["from"]:
            problems.append(Problem(f"edge {e['id']}: it leads out of a final state, and nothing changes a record there", ("edge", edge_at[i])))
    # an edge only an automation takes (``by_automation``) is no outcome of work and nobody's move: it says where Nova may take the record
    by_nova = []
    taken_on: set = set()   # (what Nova takes it on, the state it leaves): one edge each
    marked = {str(s.get("id", "")): [k for k in ("put_aside", "final") if s.get(k) is True] for s in raw_states}
    for i, e in enumerate(edges):
        only = e.pop("by_automation", False)
        if not only and not e.get("on"):
            continue
        since = len(problems)
        if on := e.get("on"):
            said = f"edge {e['id']}: Nova takes it (on: {on})"
            if only:
                problems.append(f"{said}, so it says no by_automation")
            for k in ("when", "gates", "do", "main", "screen", "by_hand", "asks", "only_by", "stamp", "confirm", "comment", "sign", "drop_revision",
                      "escalation", "writes", "out_of_use"):
                if e.get(k):
                    problems.append(f"{said}, so it takes no {k}")
            if e["from"] == e["to"]:
                problems.append(f"{said}: a record that stays where it is needs no edge")
            if e["from"] in known and marked.get(e["from"]):
                problems.append(f"{said}: nothing moves a record out of a state marked {' and '.join(marked[e['from']])}")
            if (on, e["from"]) in taken_on:
                problems.append(f"{said}: one edge at most leaves a state that way")
            taken_on.add((on, e["from"]))
            e["when"] = None
            e.pop("gates", None)
        for k in ("do", "main", "screen", "by_hand", "asks", "only_by", "stamp", "confirm", "comment", "sign", "drop_revision", "escalation", "writes"):
            if e.get(k) and not e.get("on"):
                problems.append(f"edge {e['id']}: only an automation takes it (by_automation), so it takes no {k}")
        placed(problems, since, "edge", edge_at[i])
        e.update(do=[], steps=[], lands=[e["to"]], ends_pass=[], by_automation=True)
        by_nova.append((e, edge_at[i]))
    edge_at = [n for e, n in zip(edges, edge_at) if not e.get("by_automation")]
    edges = [e for e in edges if not e.get("by_automation")]
    # an edge that drops a revision (``drop_revision``) is its own act (``Hub.drop_revision``): no work takes it, no move is made of
    # it, and its gates say who may
    drops = [_drop_edge(e, raw_states, n, problems) for e, n in zip(edges, edge_at) if "drop_revision" in e]
    edge_at = [n for e, n in zip(edges, edge_at) if "drop_revision" not in e]
    edges = [e for e in edges if "drop_revision" not in e]
    # a way out of a state where the work is finished, which nobody's work takes, pulls the record back: a person's move by hand
    # (``shape["pull_backs"]``), so it is no step of a run and no part of the way through
    over = {str(s.get("id", "")): not s.get("work") for s in raw_states if s.get("terminal") is True}
    pulls = [bool(over.get(e["from"])) and e["to"] in known and e["to"] not in over for e in edges]
    for i, e in enumerate(edges):
        if not pulls[i]:
            continue
        since = len(problems)
        for k, says in (("when", "say who may in its gates"), ("do", "put them on the ways out of the state it goes to"),
                        ("main", "it is never the way on"),
                        ("screen", "write the move in the type's own lifecycle to have it ask a screen")):
            if e.pop(k, None):
                problems.append(f"edge {e['id']}: it pulls a finished record back, which someone does by hand and says why, so it takes "
                                f"no {k}: {says}")
        placed(problems, since, "edge", edge_at[i])
        e.update(when=None, do=[], steps=[], lands=[e["to"]], ends_pass=[])
    pull_backs = [(e, n) for e, n, back in zip(edges, edge_at, pulls) if back]
    edges, edge_at = [e for e, back in zip(edges, pulls) if not back], [n for n, back in zip(edge_at, pulls) if not back]
    # an edge out of a state that holds no work and isn't finished, or one that says ``by_hand``, is no outcome of any work:
    # someone takes it by hand, on the record's page (``e["hand"]``). Between two finished states only one that says so itself
    # is a way: it pulls nothing back, and no work or automation comes of it
    worked = {str(s.get("id", "")) for s in raw_states if s.get("work")}
    for i, e in enumerate(edges):
        if e.get("by_hand") and _task_move(e, raw_states, edges):
            e["offered"] = True   # the task's own way out, which its page's move takes: moving the record so does the task
        elif e["from"] in known and e["from"] not in over and (e.get("by_hand") or e["from"] not in worked):
            e["hand"] = True
        elif e.get("by_hand") is True and e["from"] in over and e["to"] in over:
            e["hand"] = True
            if e["do"]:
                problems.append(Problem(f"edge {e['id']}: it goes from one finished state to another, so it runs no automations: "
                                        f"it takes no do", ("edge", edge_at[i])))
        elif e.get("sign") and (why := _not_one_task(e, raw_states, edges)):
            problems.append(Problem(f"edge {e['id']}: sign: {why}", ("edge", edge_at[i])))
        if not (e.get("hand") or e.get("offered")) and (said := [k for k in ("escalation", "writes", "asks", "only_by") if e.get(k)]):
            problems.append(Problem(f"edge {e['id']}: {' and '.join(said)}: said of a move somebody makes by hand (by_hand)",
                                    ("edge", edge_at[i])))
    out_of: dict = {sid: [e for e in edges if e["from"] == sid and not e.get("hand")] for sid in state_ids}
    all_out: dict = {sid: [e for e in edges if e["from"] == sid] for sid in state_ids}
    names = {str(s.get("id", "")): str(s.get("label") or s.get("id", "")) for s in raw_states}

    def waits(e: dict) -> bool:
        """Whether the record moves along ``e`` only once its automations have run."""
        return bool(e["do"]) if after else _may_divert(e)

    def state_said(sid: str) -> str:   # a problem names its state by its title ("Review"), by its id only when it has none
        return f"state {names[sid]}" if names.get(sid) and names[sid] != sid else f"state {sid}"
    # where a walk of the graph begins: the entry's state and the states its automations divert to; a start that
    # only runs automations leads where its first real edge starts
    seeds = [entry["to"], *[a.get(k) for a in entry["do"] if isinstance(a, dict) for k in ("to", "on_fail") if a.get(k)]]
    # where a save sends the record when it fails is along its state's way out, as an edge's own automation's is
    fails_to: dict = {}
    for s in raw_states:
        for w in (s.get("work") if isinstance(s.get("work"), list) else [s.get("work")]):
            a = w.get("save") if isinstance(w, dict) else None
            if isinstance(a, dict) and a.get("on_fail") and a["on_fail"] != str(s.get("id", "")):
                fails_to.setdefault(str(s.get("id", "")), []).append({"on_fail": a["on_fail"]})
    loops = _loops([{**e, "do": [*fails_to.get(e["from"], []), *e["do"]]} if e["from"] in fails_to else e for e in edges if not e.get("hand")], state_ids,
                   [x for x in seeds if x] or ([edges[0]["from"]] if edges else []))
    steps: list[dict] = []
    works: dict[str, list[dict]] = {}
    scripts: dict[str, list[dict]] = {}  # state -> the scripts that keep the answers of its work (``save``)
    routes: dict[str, dict] = {}  # automated state -> the step that decides which edge it leaves by
    lands: dict[str, list[str]] = {sid: [] for sid in state_ids}  # state -> steps that may move the record there
    shape_states = []
    signers: dict = {}   # meaning -> {"roles", "not_by"}, where a state says who signs it
    covers: set = set()   # the meaning whose signature covers what the record holds
    bare: set = set()    # meanings a state lists alone
    unmarked: list[Problem] = []   # what a new version is refused for (``Hub.check_workflow``), and one in force runs on with
    for si, s in enumerate(raw_states):
        since = len(problems)
        sid = str(s.get("id", ""))
        if set(s) - {"id", "label", "tone", "phase", "work", "help", "in_order", "terminal", "uncounted", "within", "final", "edit_by", "comment_by",
                      "contents", "contents_go_on", "signatures", *MARK_KEYS}:
            problems.append(f"{state_said(sid)}: a state takes id, label, tone, phase, help, work (what is done there), in_order (its work "
                            f"is done one piece after the other), terminal (the work on its record is finished there), uncounted (that work was never "
                            f"done), in_force (it is the "
                            f"one people work from), locked (people change nothing there), put_aside (it is left out of what lists "
                            f"the work), edit_by and comment_by (who of those the permission specification lets edit or comment there), contents "
                            f"and contents_go_on (what is done to what is kept in the record) and signatures (which may be given there)")
        if not isinstance(s.get("terminal", False), bool):
            problems.append(f"{state_said(sid)}: terminal is true or false")
        if (outer := s.get("within")) is not None:   # a step inside another state: its record says that state
            of = next((x for x in raw_states if str(x.get("id", "")) == str(outer)), None)
            if of is None or str(outer) == sid or of.get("within") is not None:
                problems.append(f"{state_said(sid)}: within names another state of the workflow, one that is not itself a step inside one")
            if said := [k for k in ("uncounted", "final", "edit_by", "comment_by", "contents", "contents_go_on",
                                    "signatures", *MARK_KEYS) if s.get(k)]:
                problems.append(f"{state_said(sid)}: it is a step inside {state_said(str(outer))}, which says {', '.join(said)} for it")
        if not isinstance(s.get("uncounted", False), bool):
            problems.append(f"{state_said(sid)}: uncounted is true or false")
        if not isinstance(s.get("final", False), bool):
            problems.append(f"{state_said(sid)}: final is true or false")
        problems += [f"{state_said(sid)}: {k} is true or false" for k in MARK_KEYS if not isinstance(s.get(k, False), bool)]
        rules = {k: state_rule(s[k], keys, f"{state_said(sid)}: {k}", problems)
                 for k, keys in (("edit_by", ("fields", "roles", "authors", "work")), ("comment_by", ("roles", "work"))) if s.get(k) is not None}
        if "contents" in s and s["contents"] not in CONTENTS:
            problems.append(f"{state_said(sid)}: contents is what the state does to what is kept in the record: " + ", ".join(CONTENTS))
        if "contents_go_on" in s and (not isinstance(s["contents_go_on"], bool) or s["contents_go_on"] and s.get("contents") != "open"):
            problems.append(f"{state_said(sid)}: contents_go_on is true or false, said beside \"contents\": \"open\": what is kept in "
                            f"the record follows its own workflows meanwhile")
        if "signatures" in s and (meanings := _signature_entries(s["signatures"], signers, covers, bare, state_said(sid), problems)) is None:
            problems.append(f"{state_said(sid)}: signatures is a list of the meanings that may be given there, each once: the meaning "
                            f'alone, or {{"meaning": ..., "by": [groups], "not_by": [names]}} to say who signs it')
        if len(rules) == 2:
            problems.append(f"{state_said(sid)}: its edit_by says who edits it, so a comment_by there says nothing: comments on the record "
                            f"are the permission specification's")
        if s.get("in_force") is True:
            if s.get("put_aside") is True:
                problems.append(f"{state_said(sid)}: a record put aside is not in force: say in_force or put_aside, not both")
            if first := next((x["id"] for x in shape_states if x.get("in_force")), None):
                problems.append(f"{state_said(sid)}: one state of a workflow is in force, and {state_said(first)} is it already")
        if s.get("in_order") not in (None, True, False):
            problems.append(f"{state_said(sid)}: in_order is true or false")
        in_order = s.get("in_order") is True
        if s.get("phase") is not None and (not isinstance(s["phase"], str) or not s["phase"].strip()):
            problems.append(f"{state_said(sid)}: phase is a few words, the stage of the workflow its record's page shows it in")
        ws = s.get("work") or []
        ws = [ws] if isinstance(ws, dict) else ws
        if not isinstance(ws, list) or not all(isinstance(w, dict) for w in ws):
            problems.append(f"{state_said(sid)}: work is what someone does while the record is here ([[state.work]])")
            ws = []
        outs = out_of.get(sid, [])
        if ws and not outs:
            problems.append(f"{state_said(sid)}: work is done here, but no edge leads out of it")
        every = all_out.get(sid, [])
        if outs and not ws:   # (only a finished state has such edges left: the others are taken by hand)
            problems.append(f"{state_said(sid)}: the work is finished there (terminal), so a way out of it pulls the record back, to a state "
                            f"where it is not: {', '.join(e['id'] for e in outs)} leads to one where it is (a way from one finished state to "
                            f"another says \"by_hand\": true)")
        compiled = []
        kinds = {w.get("kind", "task") for w in ws}
        if s.get("put_aside") is True and (every or kinds - {"wait"} or any(e["from"] == sid for e, _ in pull_backs)):
            problems.append(f"{state_said(sid)}: a record is put aside there (put_aside), so no way leads out of it and it holds no work "
                            f"for anyone")
        if s.get("terminal") is True and kinds - {"wait"}:
            problems.append(f"{state_said(sid)}: the work is finished there (terminal), so it holds no work for anyone: only a wait may stand in "
                            f"it, until something takes the record on")
        elif not every and not ws and s.get("terminal") is not True and not any(   # (or a step inside it has a way out)
                str(x.get("within")) == sid and all_out.get(str(x.get("id", ""))) for x in raw_states):
            unmarked.append(Problem(f"{state_said(sid)}: nothing leads out of it: say that the work is finished there (\"terminal\": true), or "
                                    f"give it a way out", ("state", state_at[si]), sid))
        automated = bool(ws) and kinds <= {"automation", "wait"}
        if kinds & {"automation", "wait"} and not automated and not in_order:
            problems.append(f"{state_said(sid)}: a state is worked by people or automated, not both at once: have its pieces done one after "
                            f"the other, in the order listed (in_order = true), or put the automation on an edge")
        turns = in_order and not automated and len(ws) > 1   # its pieces take turns, and the record leaves once the last is done
        if turns and (len(outs) != 1 or outs[0]["when"]):
            problems.append(f"{state_said(sid)}: its work is done in order, so it has exactly one way out, with no condition, taken once "
                            f"the last piece is done")
        if automated and len(outs) > 1:
            for e in outs[:-1]:
                if not e["when"]:
                    problems.append(f"{state_said(sid)}: it is automated, so the record leaves by the first edge whose "
                                    f"when holds: give edge {e['id']} its when (only the last edge may go without)")
        # a state's only task is its edge's move; where there is more work (side by side, or once per person
        # beside another task) the edge's own move step waits for all of it, and no one task moves the record
        alone = len(ws) == 1
        for wi, w in enumerate(ws):
            before = len(problems)
            w = dict(w)
            if not w.get("id"):
                title = str(w.get("title") or f"work {wi + 1}")
                w["id"] = _given_id(f"{state_said(sid)}: work \"{title}\"", w, title, problems)
            where = f"{state_said(sid)}: work {w.get('title') or w['id']}"
            if w.get("kind", "task") not in ("task", "gate", "automation", "wait"):
                problems.append(f"{where}: the work on a state is a person's task, a signed decision, an "
                                f"automation or a wait (\"kind\": \"task\", \"gate\", \"automation\" or \"wait\")")
            _plain_id(where, w.get("id"), problems)
            problems += unknown(where, w, "work", ("outcomes", "after", *WORKED_OUT))
            wrong = work_gates(w, where) if w.get("gates") not in (None, []) else []
            problems += wrong
            asks = [] if wrong else w.get("gates") or []
            w.update(gates=of_work({**w, "gates": asks}), own_gates=asks, **who_takes({**w, "gates": asks}))
            for k in ("outcomes", "after", *WORKED_OUT):
                if k in w:
                    problems.append(f"{where}: {k} is the workflow's to work out from its states and edges")
            if automated:
                pass  # it leaves by its edges' conditions, not by anyone's choice
            elif len(outs) > 1:
                w["outcomes"] = [e["id"] for e in outs]
                conds = {e["id"]: e["when"] for e in outs if e["when"]}
                if conds:
                    w["outcome_when"] = conds
                labels = {e["id"]: e["label"] for e in outs}
                w["outcome_labels"] = labels
            elif w.get("kind") == "gate":
                problems.append(f"{where}: a decision chooses between edges; this state has "
                                f"{'one' if outs else 'none'}")
            elif alone and outs and w.get("kind", "task") == "task" and outs[0]["to"] in (w.get("moves") or []) \
                    and (not waits(outs[0]) or after and not _may_divert(outs[0])):
                w["state"] = outs[0]["to"]  # moving the record along its one edge by hand does the task
                if after and outs[0]["do"]:   # once the way's automations have run, as on any way
                    w["on_edge"], w["held"] = outs[0]["id"], True
            w["at_state"] = sid
            w["exits"] = [e["id"] for e in outs]   # the edges out of its state: who takes them is the organization's ``access``
            if turns:   # Nova takes the way out: who does each piece is a list of its own in ``access``, by the piece's id
                w["exits"] = [w.get("id")]
                if any(w.get("id") == e["id"] for e in edges):
                    problems.append(f"{where}: its id is an edge's too: a piece of work done in order has a list of its own in access, "
                                    f"by its id, so give one of them another")
            if in_order and compiled:   # it waits for the piece before it, and for the script that keeps that one's answer
                w["follows"] = [compiled[-1].get("id"), *[a.get("id") for a in scripts.get(sid, []) if a["answers"] == compiled[-1].get("id")]]
            if not automated and alone and len(outs) == 1 and w.get("kind", "task") == "task" and not outs[0]["when"] \
                    and (not waits(outs[0]) or after and (outs[0].get("sign") or not _may_divert(outs[0]))):
                # one way on: the task is that move, so moving the record along it on its page does the task
                w["state"], w["on_edge"] = outs[0]["to"], outs[0]["id"]
                if after and outs[0]["do"]:   # asked for (and signed) there, and made once the way's automations have run
                    w["held"] = True
            if not automated and alone and len(outs) == 1 and w.get("kind", "task") == "task" and not outs[0]["when"]:
                w["edge_label"] = outs[0]["label"]  # what the button that does it says, as an outcome's label would
            w["place"] = ("work", state_at[si], wi)
            script = _saved(w, where, outs, alone or in_order, known, problems)
            w.pop("save", None)
            if script:
                script["place"] = w["place"]
                scripts.setdefault(sid, []).append(script)
                for k in ("state", "on_edge", "held", *(["edge_label"] if w.get("subtasks") else [])):   # its way out is taken once it is kept
                    w.pop(k, None)
            compiled.append(w)
            placed(problems, before, *w["place"])
        placed(problems, since, "state", state_at[si])
        for ei, e in enumerate(edges):
            if e.get("screen") and not e.get("hand") and e["from"] == sid and (why := _no_one_fills(e, ws, outs, automated)):
                problems.append(Problem(f"edge {e['id']}: screen: {why}", ("edge", edge_at[ei])))
        works[sid] = compiled
        from .schema import TONES
        tone = s.get("tone")
        if tone not in (None, "", *TONES):   # in force already, it is drawn as the neutral tone
            unmarked.append(Problem(f"{state_said(sid)}: tone is {tone!r}, not one of {', '.join(TONES)}", ("state", state_at[si])))
            tone = "waiting"
        shape_states.append({"id": sid, "label": s.get("label"), "tone": tone, "help": str(s.get("help") or ""),
                             **({"phase": s["phase"].strip()} if isinstance(s.get("phase"), str) and s["phase"].strip() else {}),
                             "work": [w.get("id") for w in compiled], "out": [e["id"] for e in every],
                             **({"in_order": True} if turns else {}),
                             **({"terminal": s["terminal"]} if isinstance(s.get("terminal"), bool) else {}),
                             **({"uncounted": True} if s.get("uncounted") is True else {}),
                             **({"final": True} if s.get("final") is True else {}),
                             **({"within": str(s["within"])} if s.get("within") is not None else {}),
                             **{k: True for k in MARK_KEYS if s.get(k) is True},
                             **{k: r for k, r in rules.items() if r},
                             **({"contents": s["contents"]} if s.get("contents") in CONTENTS else {}),
                             **({"contents_go_on": True} if s.get("contents_go_on") is True else {}),
                             **({"signatures": meanings} if isinstance(s.get("signatures"), list) and meanings is not None else {}),
                             **({"saves": {a["answers"]: {k: a[k] for k in ("id", "title", "action", "params", "unread", "on_fail", "through") if a.get(k)}
                                               for a in scripts[sid]}} if sid in scripts else {}),
                             "automated": automated})
        if automated and any(e["when"] for e in outs):
            # the first edge whose condition holds, decided once, when the work is done: the edges' own steps read
            # that choice, not the conditions, which an edge that has already moved the record could make hold again
            rid = ROUTE.format(state=sid)
            routes[sid] = {"id": rid, "title": f"Choose the way out of {names.get(sid, sid)}", "kind": "automation",
                           "route": [[e["id"], e["when"]] for e in outs], "after": [w.get("id") for w in compiled],
                           "needs": [w.get("id") for w in compiled], "place": ("state", state_at[si])}
            for e in outs:
                e["route"] = f"{rid}.edge == '{e['id']}'"
    def failing(e: dict, a: dict, to: str) -> None:
        """The move an automation's ``on_fail`` makes instead of its edge's own. Never runs on its own: the engine does it when the
        automation fails."""
        fid = FAILED.format(step=a.get("id"))
        steps.append({"id": fid, "kind": "automation", "state": to,
                      "title": f"Move to {names.get(to, to)} ({a.get('title') or a.get('id')} failed)",
                      "after": [a.get("id")], "needs": [a.get("id")], "on_edge": e["id"], "when": "false",
                      "place": a["place"]})
        if (e["id"], to) not in loops:
            lands.setdefault(to, []).append(fid)
        if to not in e["lands"]:
            e["lands"].append(to)

    # each edge's automations, then the step that moves the record along it
    for ei, e in enumerate([entry, *edges]):
        at_edge = edge_at[ei - 1] if ei else -1  # -1: [start]
        hand = e.get("hand")
        frm_works = works.get(e["from"], []) if e["from"] and not hand else []
        anchors = [w.get("id") for w in frm_works]
        if hand:
            anchors = [TAKEN.format(edge=e["id"])]
            steps.append({"id": anchors[0], "title": e["label"], "kind": "automation", "after": [], "needs": [], "on_edge": e["id"],
                          "when": "false", "state": e["from"], "place": ("edge", at_edge)})
        saved = [] if hand else scripts.get(e["from"], [])   # what the edge's steps wait for: the work, with the scripts run on its answers, and
        first = anchors + [a.get("id") for a in saved]   # the choice of the way out if one is made
        if "route" in e:
            chosen = e["route"]
            first = first + [routes[e["from"]]["id"]]
        elif e["from"] and not hand and len(out_of.get(e["from"], [])) > 1:
            chosen = _either([f"{a}.outcome == '{e['id']}'" for a in anchors])
        else:
            chosen = None
        diverts, done = [], []
        e["steps"], e["lands"] = [], [e["to"]] if e["to"] else []
        for a in saved:   # the scripts that keep the answers come first, and one that fails may send the record along this edge elsewhere
            on_fail = a.pop("on_fail", None)
            steps.append(a)
            if on_fail:
                failing(e, a, on_fail)
                e.setdefault("scripts", []).append(a["id"])
        for j, a in enumerate(e["do"]):
            if not isinstance(a, dict):
                problems.append(Problem(f"edge {e['id']}: do is a list of automations ([[edge.do]])", ("edge", at_edge)))
                continue
            since = len(problems)
            a = dict(a)
            said = e["label"] if e["label"] != e["id"].replace("-", " ").capitalize() else e["id"]   # by its title when it has one
            where = f"edge {said}: automation {a.get('title') or a.get('id', j + 1)}"
            if a.get("kind", "automation") != "automation":
                problems.append(f"{where}: an edge carries automations; a person's work goes on a state")
            _plain_id(where, a.get("id"), problems)
            problems += unknown(where, a, "automation", ("outcomes", *WORKED_OUT))
            for k in ("outcomes", *WORKED_OUT):
                if k in a:
                    problems.append(f"{where}: {k} is the workflow's to work out from its states and edges")
            waits = a.pop("after", None) or []  # earlier automations of this edge it waits for, besides those it reads
            waits = [waits] if isinstance(waits, str) else waits
            if not isinstance(waits, list) or not all(isinstance(w, str) for w in waits):
                problems.append(f"{where}: after is a list of earlier automations of the same edge")
                waits = []
            for w in waits:
                if w not in done:
                    problems.append(f"{where}: after {w!r} is not an earlier automation of edge {e['id']}: an "
                                    f"automation waits only for one before it on its own edge")
            anyway = a.pop("run_anyway", False)  # runs even if an earlier automation of the edge failed
            if anyway not in (True, False):
                problems.append(f"{where}: run_anyway is true or false")
                anyway = False
            to = a.pop("to", None)
            on_fail = a.pop("on_fail", None)
            if "refuses" in a and (a["refuses"] is not True or not a.get("action") or on_fail or to or a.get("unread") or anyway
                                   or not any(w.get("kind", "task") in ("task", "gate") for w in frm_works)):
                problems.append(f"{where}: refuses is true, on an action of an edge out of a person's or an agent's work: when it fails, the answer that took the "
                                f"edge is refused in its words. It goes with no to, on_fail, unread or run_anyway")
            if on_fail is not None and on_fail not in known:
                problems.append(f"{where}: on_fail {on_fail!r} is not one of the workflow's states")
                on_fail = None
            if to is not None and to not in known:
                problems.append(f"{where}: to {to!r} is not one of the workflow's states")
            if to is not None and not a.get("when"):
                problems.append(f"{where}: a diversion says when it diverts the record (\"when\": \"...\"); to always "
                                f"send it there, make it the edge's own to")
            own = a.get("when")
            a.update(kind="automation", place=("do", at_edge, j), after=first + [d for d in done if not anyway or d in waits or _reads(a, d)],
                     when=_cond(chosen, own),
                     needs=list(anchors),
                     on_edge=e["id"])
            if to:
                a["state"] = to
                diverts.append(own)
                if (e["id"], to) not in loops:
                    lands.setdefault(to, []).append(a.get("id"))
                if to not in e["lands"]:
                    e["lands"].append(to)
            placed(problems, since, "do", at_edge, j)
            steps.append(a)
            done.append(a.get("id"))
            e["steps"].append(a.get("id"))
            if on_fail:
                failing(e, a, on_fail)
        if e["to"]:
            arrive = ARRIVE.format(edge=e["id"])
            steps.append({"id": arrive, "title": f"Move to {names.get(e['to'], e['to'])}", "kind": "automation",
                          "state": e["to"], "place": ("edge", at_edge) if ei else ("start",),
                          "after": first + done, "needs": list(anchors), "on_edge": e["id"],
                          "when": _cond(chosen, *[f"not ({d})" for d in diverts if d])})
            if (e["id"], e["to"]) not in loops:
                lands.setdefault(e["to"], []).append(arrive)
        e["ends_pass"] = sorted({t for (eid, t) in loops if eid == e["id"]})
    for e, n in [*pull_backs, *by_nova]:   # a state only a pull back (or an automation's own edge) leads to: no pass comes to it, but one that takes the record up there (``Engine._take_up_at``)
        if not lands[e["to"]]:
            arrive = ARRIVE.format(edge=e["id"])
            steps.append({"id": arrive, "title": f"Move to {names[e['to']]}", "kind": "automation", "state": e["to"], "after": [], "needs": [],
                          "on_edge": e["id"], "when": "false", "place": ("edge", n)})
            lands[e["to"]].append(arrive)
    # the work on each state follows every step that may move the record there
    work_steps = []
    for si, sid in enumerate(state_ids):
        for w in works.get(sid, []):
            w["after"] = list(lands.get(sid, []))
            follows = w.get("follows") or []
            if not w["after"]:
                problems.append(Problem(f"{state_said(sid)}: no edge leads into it, so its work is never done: add an "
                                        f"edge whose to is {sid!r}, or make it the start's to", ("state", state_at[si])))
            if follows:   # done in its turn, even after a piece that was not needed: only the ways in say whether it is
                w["needs"], w["after"] = list(w["after"]), [*w["after"], *follows]
            work_steps.append(w)
    # (a workflow with no work anywhere, its records only moved by hand, has nothing to finish: it need mark no state)
    if raw_states and not unmarked and any(s.get("work") for s in shape_states) and not any(s.get("terminal") for s in shape_states):
        unmarked.append(Problem("state: say of at least one state that the work on the record is finished there (\"terminal\": true)"))
    problems += [f"signatures: {m!r} says who signs it in one state and not in another: say the same by and not_by wherever it "
                 f"is given" for m in sorted(bare & set(signers)) if signers[m] != {"roles": [], "not_by": []}]
    if len(covers) > 1:
        problems.append(f"signatures: one signature covers what the record holds, and {' and '.join(map(repr, sorted(covers)))} "
                        f"each say they do")
    shape = {"start": entry, "states": shape_states, "edges": edges, **({"signers": signers} if signers else {}), **({"covers": min(covers)} if covers else {}), **({"pull_backs": [e for e, _ in pull_backs]} if pull_backs else {}),
             **({"automation_edges": [e for e, _ in by_nova]} if by_nova else {}),
             **({"drop_edges": drops} if drops else {}),
             **({"unmarked": unmarked} if unmarked else {})}
    return work_steps + list(routes.values()) + steps, shape
