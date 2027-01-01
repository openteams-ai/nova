"""A record's own moves over MCP (#510): the ways on its page offers, made with the page's checks, whether a move by hand
(``Hub.move_record``) or the way out of the open task of its workflow (``Engine.complete``). What a move still needs is not a
vague failure: the answer names it, each with the argument to give it in (:class:`Missing`), so the chat asks the person once
and calls again.

Approving stays with a person on the page (to settle 20). A decision, a move that is signed and one that puts the record into
force are refused whoever's credential calls, with the link to the page where the person makes it; an agent moves no record."""

from __future__ import annotations

from . import naming, schema
from . import fields as fieldmod
from . import mcp_names
from .hub import Conflict, Denied, HubError, Invalid
from .pull_back import PullBackMixin

SHOWN = 25  # people who may be given a piece of work, named in an answer


class Missing(Invalid):
    """What a move needs and was not given: ``more["missing"]``, one entry each, with the ``argument`` it is given in."""
    kind = "missing"

    def __init__(self, label: str, rows: list[dict]):
        super().__init__(f"“{label}” needs more before it is made: ask for it, then call again with it",
                         [r["needs"] for r in rows])
        self.more = {"missing": rows}


def link(ref: str) -> str:
    """The record's page in Nova."""
    return f"/records/{ref}"


# ------------------------------------------------------------------------------------------------ what is offered
def for_good(rt, t: dict) -> bool:
    """Whether the move ``t`` cannot be put right by moving the record again: from where it lands, no way leads back to one
    of the states it leaves."""
    lc = rt.lifecycle
    ways = [w for w in lc["transition"] if not w.get("abandon") and not w.get("entry")]
    been, todo = {t["to"]}, [t["to"]]
    while todo:
        at = todo.pop()
        for w in ways:
            if schema.leaves(lc, w, at) and w["to"] not in been:
                been.add(w["to"])
                todo.append(w["to"])
    return any(s not in been for s in rt.states() if schema.leaves(lc, t, s) and s != t["to"])


def by_task(hub, rt) -> list[dict]:
    """The moves of the type its workflow makes when a person finishes a task (their edges), less those into force and the
    ways out of a state where a person decides."""
    from .mcp import puts_in_force
    ts = [t for t in (rt.lifecycle or {}).get("transition", []) if t["by"] == "workflow" and t.get("edge")
          and not t.get("abandon") and not t.get("entry") and not puts_in_force(rt, t)]
    wf = hub._own_workflow(rt) if ts else None
    decided = {s.at_state for s in wf.steps if s.kind == "gate"} if wf is not None else set()
    return [t for t in ts if set(t["from"]) - decided]


def properties(rt, hand: list[dict], edges: list[dict]) -> dict:
    """The arguments of a type's move tool that say which move, and what the work around it takes."""
    to = {"type": "string", "maxLength": 200, "description": "the state to move it to, or the move's own name where two lead there"}
    if not (rt.workflow or {}).get("from"):  # else each record moves as the workflow of its scope says: its states are its own
        to["enum"] = sorted({t["to"] for t in [*hand, *edges]})
    return {"to": to, **WORK}


# what the work around a move takes, the same for every type
WORK = {"assign": {"type": ["string", "object"],
                   "description": "who does the work the move sets going: a person's name, or {\"the work's title\": \"a "
                                  "person's name\"} when there are several. Left out, the answer says whether it is needed "
                                  "and who may be chosen"},
        "answer": {"type": "object", "description": "what the record's open task asks, by field, when the move finishes that "
                                                    "task. Left out, the answer says what is needed"}}


# ------------------------------------------------------------------------------------------------ the move
def move(hub, member: dict, rt, ref: str, before: dict, a: dict, seq: int, batch=None) -> tuple[dict, str]:
    """Move the record as its page would. ``a``: the tool's arguments, their names settled. The record as it is after, as
    the mover sees it, and what to say of a comment the move does not keep (else ""): it asks for none, and one given is not
    dropped in silence."""
    try:
        with hub.db:
            hub.require_told(member, before)
            way = _way(hub, member, rt, ref, before, str(a["to"]).strip())
            if way["step"] is None:
                _by_hand(hub, member, rt, ref, before, way["t"], a, seq, batch)
            else:
                _by_task(hub, member, ref, before, way, a, seq, batch)
            keeps = way["step"] is None and _keeps_comment(rt, way["t"], rt.state_of(before))
            lost = "" if keeps or not str(a.get("comment") or "").strip() else f"“{way['t']['label']}” keeps no comment, so yours was not kept"
            return hub.face_of(member, hub.records.read(*ref.split("/", 1))), lost
    except HubError as exc:  # whatever it was refused for, the page is where the person looks
        exc.more = {**getattr(exc, "more", {}), "link": link(ref)}
        raise


def ways(hub, member, rt, ref, raw, opened, cur) -> list[dict]:
    """The ways on from where the record stands that its page has for the member, as ``{"t", "why", "step"}``."""
    by_hand = [{"t": o["t"], "why": o["why"], "step": None} for o in hub.move_options(member, rt, ref, raw, opened)]
    return by_hand + _edges(hub, member, rt, opened, cur)


def _way(hub, member, rt, ref, raw, to: str) -> dict:
    """The one way on that ``to`` names, open to the caller, as ``{"t", "step", "run", "item"}`` (``step``: the open task that
    makes it, None for a move by hand); refused, in words, where there is none, it is not theirs, or a person makes it."""
    from .mcp import puts_in_force
    opened = hub.open_step(rt, ref) or False
    cur = rt.state_of(raw)
    on = ways(hub, member, rt, ref, raw, opened, cur)
    here = f"{schema.a_an(schema.mid_sentence(rt.label))} that is {schema.mid_sentence(rt.state_label(cur))}"

    def said(t):
        return {naming.fold(x).strip() for x in (t["label"], rt.state_label(t["to"]), t.get("edge") or "")}
    fits = [w for w in on if w["t"]["to"] == to] or [w for w in on if naming.fold(to).strip() in said(w["t"])]
    if not fits:
        open_ = sorted({f"“{w['t']['label']}” ({w['t']['to']})" for w in on if not w["why"] and not puts_in_force(rt, w["t"])})
        raise Invalid(f"{here} does not move to {to!r}: " + (f"from there you may choose {' or '.join(open_)}" if open_ else
                                                               "there is no way on from there that you may make"))
    at_gate = bool(opened) and opened[2].kind == "gate" and opened[2].at_state == cur
    fits, persons = [w for w in fits if not (w["t"].get("sign") or puts_in_force(rt, w["t"]) or at_gate and w["t"]["by"] == "workflow")], fits
    if not fits:
        raise Denied(f"“{persons[0]['t']['label']}” is a person's to decide, on the record's page in Nova: it is never made from here")
    theirs = [w for w in fits if not w["why"]]
    if not theirs:
        raise Denied(fits[0]["why"])
    hand = [w for w in theirs if w["step"] is None]
    if hand or len(theirs) == 1:  # as a board does: the move by hand before a task's to the same state
        return (hand or theirs)[0]
    names = " or ".join(f"“{w['t']['label']}”" for w in theirs)
    exc = Invalid(f"{len(theirs)} moves lead to {schema.mid_sentence(rt.state_label(to))}: ask which is meant, then give its name as to",
                  [f"to: {to!r} may mean {names}"])
    exc.kind, exc.more = "which", {"matches": [{"argument": "to", "said": to, "matches": [
        {"to": w["t"]["label"], "state": w["t"]["to"]} for w in theirs]}]}
    raise exc


def _edges(hub, member, rt, opened, cur) -> list[dict]:
    """The ways out of its state that the caller's open work on the record makes, one for each edge (none where the work is not
    theirs to do; to a model, what only a person does is not)."""
    if not opened:
        return []
    run, _, step, item = opened
    if step.at_state != cur or not hub.engine.eligibility(member, item)[0]:
        return []
    edges = hub.engine.open_outcomes(run, step, member, item) if step.outcomes else [step.on_edge]
    lc, out = rt.lifecycle, {}
    for t in lc["transition"]:
        if t["by"] == "workflow" and t.get("edge") in edges and t["edge"] not in out and t["to"] != cur and not t.get("abandon") \
                and not t.get("entry") and schema.leaves(lc, t, cur) and hub.engine.exit_open_to(member, item, step, t["edge"]):
            out[t["edge"]] = {"t": t, "why": None, "step": step, "run": run, "item": item}
    return list(out.values())


def _keeps_comment(rt, t: dict, st) -> bool:
    """Whether the move ``t`` of a record in the state ``st`` keeps a comment: one that puts it aside or pulls it back says why there."""
    return bool(t["comment"]) or t["to"] in (rt.lifecycle.get("gone") or []) or PullBackMixin.asks_why(rt, t, st)


def _given(rt, label: str, a: dict, asks: list[dict]) -> list[str]:
    """The names of the record's fields that ``a`` gives, each one of those the move ``asks`` of the caller; else refused, never dropped."""
    given = [f["name"] for f in rt.fields if f["name"] in a and f["name"] not in ARGUMENTS]
    if extra := [n for n in given if n not in {f["name"] for f in asks}]:
        raise Invalid(f"“{label}” takes no {', '.join(rt.field(n)['label'] for n in extra)}: change that with the update tool")
    return given


def _by_hand(hub, member, rt, ref, before, t, a, seq, batch) -> None:
    from .mcp import _values
    label, kept = t["label"], hub.move_kept(member, rt, ref, t)
    asks = [rt.field(n) for n in t["asks"] if not kept(n)]
    given = _given(rt, label, a, asks)
    after = _values(rt, a, {k: v for k, v in before.items() if k != "meta"}, only=[f["name"] for f in asks])
    values = {f["name"]: schema.first(after, f["path"]) for f in asks if f["name"] in given}
    rows = [field_row(f, f["name"]) for f in asks if (f.get("required") is True or f["name"] in t["requires"])
            and fieldmod.blank(schema.first(after, f["path"]))]
    tasks = hub.move_answers(member, ref, t["to"])
    names = mcp_names.Names(hub, member, batch)
    answer = _answer(names, tasks, a, label, rows)
    needed = hub.move_assignments(ref, t["to"], member, values)
    picks = _picks(names, needed, a.get("assign"), label, rows, required=member.get("kind") == "person")
    names.done()
    if rows:
        raise Missing(label, rows)
    hub.move_record(member, ref, t["to"], values, comment=a.get("comment") if _keeps_comment(rt, t, rt.state_of(before)) else None,
                    expected_version=a["version"], assign=picks, assign_required=member.get("kind") == "person", answer=answer, cause=seq)


def _by_task(hub, member, ref, before, way, a, seq, batch) -> None:
    from .mcp import _mark_run, _values
    if str((before.get("meta") or {}).get("versionId", "")) != str(a["version"]):  # (a move by hand asks the same itself)
        raise Conflict(f"{ref} changed since version {a['version']}: read it again, then make your change")
    t, step, run, item, eng = way["t"], way["step"], way["run"], way["item"], hub.engine
    outcome = t["edge"] if step.outcomes else ""
    tasks = [{**f, "_agents": fit} if f["type"] == "member" and f.get("agents") and
             (fit := eng.answer_agents(run, step, f)) is not None else f
             for f in eng.fields_for(step, run, member, item) if f["name"] != "outcome" and fieldmod.asked(f, outcome)]
    names, rows = mcp_names.Names(hub, member, batch), []
    answer = _answer(names, tasks, a, t["label"], rows)
    rt = hub.type_for(hub.record_type(ref.split("/", 1)[0]), before)
    asks = [f for tab in (eng.screen_view(member, run, step, outcome) or {"tabs": []})["tabs"] for f in tab["fields"]]
    given = _given(rt, t["label"], a, asks)   # what the record's own screen asks, by its fields
    after = _values(rt, a, {k: v for k, v in before.items() if k != "meta"}, only=given)
    rows += [field_row(f, f["name"]) for f in asks if f.get("required") is True and fieldmod.blank(schema.first(after, f["path"]))]
    needed = eng.assignments_needed(run, step, outcome, member)
    picks = _picks(names, needed, a.get("assign"), t["label"], rows, required=member.get("kind") == "person")
    names.done()
    if rows:
        raise Missing(t["label"], rows)
    typed = {"record": {f["name"]: schema.first(after, f["path"]) for f in asks if f["name"] in given}} if asks else {}
    it = eng.complete(member, item["id"], {**answer, **({"outcome": outcome} if outcome else {}), **typed}, assign=picks,
                      assign_required=member.get("kind") == "person", cause=seq)
    _mark_run(hub, member, eng.run(it["run_id"]))


ARGUMENTS = ("id", "version", "to", "comment", "assign", "answer")  # of the tool itself, whatever fields the type has


# ------------------------------------------------------------------------------------------------ what it needs
def _answer(names, fs: list[dict], a: dict, label: str, rows: list[dict]) -> dict:
    """The open task's answer, its names settled; a field it needs that was not given is added to ``rows``."""
    answer = names.answers(fs, a.get("answer") or {})
    for k in set(answer) - {f["name"] for f in fs}:
        names.refuse("answer", k, f"is nothing “{label}” asks for" + (f": it asks for {', '.join(f['name'] for f in fs)}" if fs else ""))
    rows += [field_row(f, "answer") for f in fs if f.get("required") and fieldmod.blank(answer.get(f["name"]))
             and fieldmod.blank(f.get("default"))]
    return answer


def field_row(f: dict, argument: str) -> dict:
    """A field to fill in, and the argument it goes in."""
    choices = [str(c) for c in f.get("choices") or []]
    return {"needs": f"{f['label']} ({argument if argument == f['name'] else f'{argument}.{f['name']}'})"
                     + (f": one of {', '.join(choices)}" if choices else ""),
            "argument": argument, "field": f["name"], "label": f["label"], "type": f["type"],
            **({"choices": choices} if choices else {}), **({"help": f["help"]} if f.get("help") else {})}


def _picks(names, needed: list[dict], said, label: str, rows: list[dict], *, required: bool) -> dict:
    """Who does each piece of work the move sets going, by its key; what was not said is added to ``rows``."""
    hub, picks = names.hub, {}
    if isinstance(said, str) and said.strip():
        if len(needed) == 1:
            said = {needed[0]["key"]: said}
        elif needed:
            names.refuse("assign", said, "is one person, and it sets several pieces of work going: say who does each, as "
                                         + ", ".join(f"“{n['title']}”" for n in needed))
            return {}
    said = dict(said) if isinstance(said, dict) else {"": said} if said else {}
    if said and not needed:
        names.refuse("assign", next(iter(said.values())) or "", f"is given nothing by “{label}”: leave assign out")
        return {}
    for n in needed:
        keys = n.get("keys") or [n["key"]]
        got = next((said.pop(k) for k in list(said) if k in keys or naming.fold(k).strip() == naming.fold(n["title"]).strip()), None)
        if not isinstance(got, str) or not got.strip():
            if required:
                people = [names.someone(m) for m in n["people"][:SHOWN]]
                first = next((x for x in (n.get("default"), n.get("last")) if x), None)
                rows.append({"needs": f"who does “{n['title']}” (assign): "
                                      + " or ".join([m["name"] for m in people] + (["others"] if len(n["people"]) > SHOWN else [])),
                             "argument": "assign", "work": n["title"], "people": people,
                             **({"suggested": f"member:{first}"} if first else {})})
            continue
        barred = {b["id"]: b for b in n.get("barred") or []}
        who = names.one_of(f"assign, “{n['title']}”", got, [*n["people"], *(hub.member(b) for b in barred)])
        if who in barred:  # shown on the page too, with why
            names.refuse(f"assign, “{n['title']}”", got, f"may not do it: {barred[who]['why']}")
        picks[keys[0]] = who
    for k in said:
        names.refuse("assign", str(k), f"is no work “{label}” sets going: it is " + " or ".join(f"“{n['title']}”" for n in needed))
    return picks
