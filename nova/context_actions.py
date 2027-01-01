"""An action that works out what a step is shown (#770): ``"context": ["action:own.<id>"]``, or ``"action:<module>.<id>"`` for one a module
brings in two files. One rule for both.

Such an action only answers, as a module's provider does: it writes nothing, fetches nothing and does not go on later. ``run`` returns

    {"sections": [{"title": "...", "text": "..."},
                  {"title": "...", "rows": [{"<column>": "<value>"}]},
                  {"title": "...", "parts": [{"title": "...", "text": "...", "ref": "..."}]}]}

and the step is given ``{"sections": [...], "parts": [...]}``: the sections with words or rows, and the parts of the others in one list, which a
step may work through (``in_parts`` over ``action:own.<id>.parts``, keyed by ``ref``).

Beside or in place of sections it may answer ``"lines"``, a list of words a line each, and ``"form"``, a list of field specs. A step that names the
action in ``warn`` says the lines to whoever does it (:func:`warned`); a field's ``lines_for`` may name them (``action:own.<id>.lines``, of an entry
of the step's context); and ``fields_from`` may ask the answer by the form (``action:own.<id>.form``, the action in the step's context too, and one
that says no ``outside``). All of it is asked as whoever does the step.

**What it is given** is an action's ``input``, with ``input["step"]``: the id of the step it is worked out for.

**It reads as whoever does the step.** The record it works on and everything it asks Nova for (``nova/asks.py``) are what that person or agent may
read, field by field, and what is closed to them is absent. It is worked out each time the step is shown and kept nowhere. Nobody's own
automation is given it, and ``record.advance`` does not answer a task whose form one works out.

**Words from outside.** Its definition says ``"outside": "<what they are and who wrote them>"`` when what it gives holds them: an agent is then given
each piece framed (``web_access.framed``), and the step is held as one that reads a module's ``OUTSIDE`` provider (``Hub._reads_fetched``). It has
to say so when what it reads is written by an action that fetches from the internet, or made of what one read (:func:`outside_fields`).
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import re
from functools import partial
from types import SimpleNamespace

from . import acting, actions as actionsmod, agent_writes, decimals, field_lines, limits, schema, web_access
from .fields import check_spec, coerce, normalize

PREFIX = "action:"
MAX_SECTIONS, MAX_PARTS, MAX_ROWS, MAX_COLUMNS = 50, 200, 200, 20
MAX_TITLE, MAX_TEXT, MAX_PART, MAX_CELL, MAX_COLUMN = 200, 40000, 30000, 2000, 80
MAX_ALL = 400_000   # characters of all one action gives one step
# a part's name, which is not framed as the words are: no spaces, but one short word and a colon before it ("redo: a-1"), to name the same
# things apart in one scratchpad
REF = re.compile(r"(?:[a-z]{1,20}: )?[A-Za-z0-9][A-Za-z0-9._/\-]{0,99}")

CLOSED_TO_AGENTS = ("Not shown to an agent: it holds words from records that not everybody who reads this work may open.")
STRANGERS_UNSAID = ("Not shown to this agent: it holds words from outside the organization, which the action's definition does not say.")

log = logging.getLogger(__name__)


def key_in(entry: str) -> str:
    """The action a context entry names: ``own.<id>``, or a module's ``<module>.<id>``."""
    return entry[len(PREFIX):]


def entries(step) -> list[str]:
    return [c for c in step.context if c.startswith(PREFIX)]


def unfit(a) -> str | None:
    """Why the action ``a`` cannot work out what a step is shown, or None."""
    if a.gives:
        return "it gives a list, which a screen or a view shows, not a step"
    if a.writes_any():
        return f"it declares writes ({a.writes_in_words()}), and one that shows a step only answers"
    if a.fetches:
        return "it declares fetches from the internet, and one that shows a step only answers"
    if a.goes_on:
        return "it says goes_on, and one that shows a step answers at once"
    if need := [p["name"] for p in a.params if p.get("required") and p.get("default") is None]:
        return f"it takes {', '.join(need)}, which nothing gives it where it shows a step"
    return None


def named(step) -> list[str]:
    """Every action the step names to be worked out for whoever does it: in its context, and in ``warn``, each once."""
    return list(dict.fromkeys([*entries(step), *(w for w in step.warns() if w.startswith(PREFIX))]))


def names_action(key: str) -> bool:
    """Whether ``key`` is how a definition names an action that is a record: the organization's own ``own.<id>``, or one a module or a
    connector brought, ``<module>.<id>``. Not its version of a data provider, which a step names by the provider (``nova/provided.py``)."""
    return bool(actionsmod.BROUGHT.fullmatch(str(key))) and not str(key).startswith("provider.")


def in_force(hub, key: str):
    """``(action, version)`` of the action ``key`` in force, or None: the organization's own, or a module's (the organization's version of it
    where one stands in, ``nova/replaced.py``). One rule for both, at every place that asks one to show, check or list."""
    if not names_action(key) and not str(key).startswith("provider."):   # (the organization's version of a provider, for provided.py)
        return None
    try:
        a, row = hub.action(actionsmod.id_of(key))
    except Exception:  # noqa: BLE001 - none in force, or one that cannot be read
        return None
    return (a, row["version"]) if actionsmod.key_of(a.id) == key else None   # one way to name each


def title_of(hub, key: str) -> str:
    got = in_force(hub, key)
    return got[0].title if got else key


def outside_of(hub, key: str) -> str:
    """What the action ``key`` in force says its words from outside are, or ""."""
    got = in_force(hub, key)
    return got[0].outside if got else ""


# ------------------------------------------------------------------------------------------------ which fields hold words from outside
def _written(a) -> dict[str, set[str]]:
    """What the action writes, by type: field names, ``*`` for all of a record it makes."""
    out: dict[str, set[str]] = {}
    if a.set:
        out.setdefault(a.record, set()).update(a.set)
    for t, names in a.change.items():
        out.setdefault(t, set()).update(names)
    for t in a.create:
        out.setdefault(t, set()).add("*")
    return out


def _read(a) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {a.record: set(a.reads)} if a.reads else {}
    for t, names in a.asks.items():
        out.setdefault(t, set()).update(names)
    return out


def _meet(hub, reads: dict, held: dict) -> tuple[str, str, str] | None:
    """``(type, field, who wrote it)`` of the first field ``reads`` names that ``held`` holds, or None."""
    for t, names in sorted(reads.items()):
        for u, fields in sorted(held.items()):
            if hub.is_a(t, u) or hub.is_a(u, t):
                for n in sorted(names):
                    if by := fields.get(n) or fields.get("*"):
                        return t, n, by
    return None


def unsaid(hub, a, held: dict) -> tuple[str, str, str] | None:
    """``(type, field, who wrote it)`` of a field the action reads that holds words from outside (``held``: :func:`outside_fields`)."""
    return _meet(hub, _read(a), held)


def outside_fields(hub) -> dict[str, dict[str, str]]:
    """``{type: {field or "*": who writes it}}``: what holds words from outside, or an agent's that read them. Written by an action of the
    organization's that fetches from the internet or says ``outside``, by one a workflow runs unread after an agent's work, by a workflow that
    puts a fetching action's answer in a record, and by any action that reads one of these and writes."""
    own = {}
    for aid in sorted(hub.db.action_versions.distinct("action_id", {"status": "active"})):
        if got := in_force(hub, actionsmod.key_of(aid)):
            own[got[0].key] = got[0]
    held: dict[str, dict[str, str]] = {}

    def add(writes: dict, by: str) -> bool:
        grew = False
        for t, names in writes.items():
            at = held.setdefault(t, {})
            for n in names:
                grew |= n not in at
                at.setdefault(n, by)
        return grew

    for a in own.values():
        if a.fetches or a.outside:
            add(_written(a), f"the action “{a.title}”")
    for row in hub.workflows():
        wf = row["workflow"]
        fetching = [s.id for s in wf.steps if s.kind == "automation" and hub.action_fetches(s.action)]
        for s in wf.steps:
            if s.kind == "automation" and s.action in ("record.update", "record.create") and any(web_access.reads(s, sid) for sid in fetching):
                t = wf.record if s.action == "record.update" else str((s.params or {}).get("type") or "")
                given = (s.params or {}).get("set")
                if t:
                    add({t: set(given) if s.action == "record.update" and isinstance(given, dict) else {"*"}}, f"the workflow “{wf.title}”")
        shape = wf.shape or {}
        marks = [a for st in shape.get("states", []) for a in (st.get("saves") or {}).values()]
        marks += [a for e in [*shape.get("edges", []), *([shape["start"]] if shape.get("start") else [])] for a in e.get("do") or []]
        for m in marks:
            if isinstance(m, dict) and m.get("unread") is True and (a := own.get(str(m.get("action") or ""))):
                add(_written(a), f"the action “{a.title}”, run unread by the workflow “{wf.title}”")
    grew = True
    while grew:
        grew = False
        for a in own.values():
            if _written(a) and _meet(hub, _read(a), held):
                grew |= add(_written(a), f"the action “{a.title}”")
    return held


def problems(hub, wf) -> list[str]:
    """Why a step of the workflow may not be shown what an action it names works out."""
    from . import provided
    out, held = provided.step_problems(hub, wf), None
    for s in wf.steps:
        if as_workflow(s):
            out += flow_problems(hub, wf, s)
        if str(s.fields_from or "").startswith(PREFIX):
            entry, _, last = s.fields_from.rpartition(".")
            if last != "form" or entry not in s.context:
                out.append(f"step {s.id}: fields_from {s.fields_from!r}: the form of an action that the step's context names, as "
                           f"{entry + '.form'!r} with {entry!r} in the context")
            elif (got := in_force(hub, key_in(entry))) and got[0].outside:
                out.append(f"step {s.id}: fields_from {s.fields_from!r}: the action “{got[0].title}” gives words from outside the organization, "
                           f"which a form's labels would pass on unmarked")
        for c in named(s):
            where = f"step {s.id}: {'context' if c in s.context else 'warn'} {c!r}"
            key = key_in(c)
            if not names_action(key) or s.kind not in ("task", "gate"):   # (the first is said by the pack's check)
                continue
            if not (got := in_force(hub, key)):
                out.append(f"{where}: there is no action {key!r} in force: approve it first")
                continue
            a = got[0]
            if why := unfit(a):
                out.append(f"{where}: the action “{a.title}” cannot show a step: {why}")
                continue
            if a.reads and not (wf.record and hub.is_a(wf.record, a.record)):
                out.append(f"{where}: the action “{a.title}” reads fields of a {a.record}, and the workflow is about {wf.record or 'no record'}")
            if a.outside or c not in s.context:   # (a warning is a person's alone to read)
                continue
            held = outside_fields(hub) if held is None else held
            if met := _meet(hub, _read(a), held):
                t, name, by = met
                out.append(f"{where}: the action “{a.title}” reads {name} of {t}, which holds words from outside the organization "
                           f'(written by {by}), so its definition has to say "outside": what they are and who wrote them')
    return out


def offered(hub) -> list[dict]:
    """The actions in force that may show a step, for the workflow editor: ``{value, title, types, outside}``, the types a workflow may be
    about for it to be one (None: any, for it reads no record)."""
    out = []
    for aid in sorted(hub.db.action_versions.distinct("action_id", {"status": "active"})):
        if aid.startswith("provider."):   # (a version of a module's provider is shown where the provider is named, and nowhere else)
            continue
        got = in_force(hub, actionsmod.key_of(aid))
        if got and not unfit(a := got[0]):
            out.append({"value": PREFIX + a.key, "title": a.title, "outside": bool(a.outside),
                        "types": [t for t in hub.record_types() if hub.is_a(t, a.record)] if a.reads else None})
    return sorted(out, key=lambda x: x["title"].lower())


def asking(hub, aid: str) -> list[tuple[str, str, str]]:
    """The work in force that is shown what the action ``aid`` works out, each ``(step title, workflow title, page)``."""
    entry = PREFIX + actionsmod.key_of(aid)
    return [(s.title, row["workflow"].title, f"/workflows/{row['workflow'].id}")
            for row in hub.workflows() for s in row["workflow"].steps if entry in named(s)]


def _record(hub, ref: str) -> dict | None:
    return hub.records.read(*ref.split("/", 1)) if "/" in ref else None


def _has_check(hub, skill: str) -> bool:
    try:
        return bool(hub.skill(skill).check)
    except Exception:  # noqa: BLE001 - not in force yet: there is nothing to say of it
        return False


# ---------------------------------------------------------------------------------------------- not for an automation
def no_automation(title: str) -> str:
    """Why ``record.advance`` does not answer the step ``title``, whose form an action works out."""
    return f"the form of “{title}” is worked out for whoever does it, so a person or an agent does this step, not an automation"


def advance_problems(hub, wf) -> list[str]:
    """Where a proposed ``record.advance`` can be told to meet such a step: it names this run's record, or one a reference
    field names, and its state in words, and every task of that type's own workflows with a way there has an action's form.
    Anything else is refused when it runs (``engine.act_record_advance``)."""
    from .hub import NotFound
    out = []
    rt = hub.record_type(wf.record) if wf.record else None
    for s in [*wf.steps, *(getattr(wf, "on_cancel", None) or [])]:
        if s.action != "record.advance" or rt is None:
            continue
        ref, to = ((s.params or {}).get(k) for k in ("ref", "to"))
        if not isinstance(ref, str) or not isinstance(to, str) or "{{" in to:
            continue
        named = re.fullmatch(r"\{\{\s*(?:run\.record|record\.(\w+))\s*\}\}", ref)
        if not named:
            continue
        target = rt
        if named[1] and named[1] != "id":
            kinds = next((f.get("target") or [] for f in rt.fields if f["name"] == named[1]), [])
            target = hub.record_type(kinds[0]) if len(kinds) == 1 else None
        met = []
        for wid in sorted(hub.own_workflows(target)) if target else ():
            try:
                other = hub.workflow(wid)[0]
            except NotFound:
                continue
            ways = {e["from"] for e in (other.shape or {}).get("edges", []) if e.get("to") == to or to in (e.get("lands") or [])}
            met += [x for x in other.steps if x.kind == "task" and x.at_state in ways]
        if met and all((x.fields_from or "").startswith(PREFIX) for x in met):
            out.append(f"step {s.id}: record.advance: {no_automation(met[0].title)}")
    return out


def said_to_approver(hub, wf) -> list[str]:
    """What the workflow's approver reads of each action that shows a step: what it may read."""
    from . import provided
    from .hub import EVERYONE
    out, titles = [], {s.id: s.title or s.id for s in wf.steps}
    for s in wf.steps:
        if s.scratch is not None and s.skill and _has_check(hub, s.skill):
            out.append(f"the step “{s.title}”: its skill's check is given what the agent kept in its scratchpad")
        for sid, names in agent_writes.kept_of(wf, s).items():
            what = [w for k, w in (("kept", "what the agent kept in its scratchpad"), ("shown", "the references of the documents it was shown"),
                                   ("opened", "the addresses of the pages it opened on the web")) if k in names]
            out.append(f"the step “{s.title}” gives its action {' and '.join(what)} while working on “{titles[sid]}”, which nobody has read; "
                       f"the action may write of it into records")
    for s in wf.steps:
        if as_workflow(s):
            _, closed = _closed_to_agents(hub, wf, s)
            for name in sorted({*closed, *s.tells_agent} - {ONLINE}):
                who = closed.get(name)
                out.append(f"the step “{s.title}” reads as the workflow: the agent is given {_words(hub, [name])}"
                           + (f", which {', '.join(x['name'] for x in who[:3])} may not open itself" if who else ", should it be one it may not open itself"))
            if told := {*closed, *s.tells_agent} - {ONLINE}:
                rt = hub.record_type_for_reading(wf.record) if wf.record else None
                groups = hub.scheme_viewers(rt.scheme) if rt is not None else []
                only = f" (those in {hub.group_words(groups)})" if groups and EVERYONE not in groups else ""
                out.append(f"the step “{s.title}” reads as the workflow: what it answers may hold what it was given, and is read by whoever "
                           f"may open the {schema.mid_sentence(rt.label) if rt is not None else 'record'}{only}, or takes work that quotes it, "
                           f"who may not be able to open {_words(hub, told)} themselves")
            if ONLINE in s.tells_agent:
                out.append(f"the step “{s.title}” reads as the workflow: what it gives so may go to an agent with internet access")
        stood = {provided.entry(n): n for n in providers_of(s) if in_force(hub, provided.aid(n))}
        for c in [*named(s), *stood]:
            if not (got := in_force(hub, key_in(c))):
                continue
            a = got[0]
            rt = hub.record_type(a.record)
            own = [f["label"] for n in a.reads if rt is not None and (f := rt.field(n))]
            reads = "; ".join(x for x in (
                f"of the record: {', '.join(own)}" if own else "",
                a.asks_in_words(hub) if a.asks else "",
                f"the organization's settings {a.organization_in_words(hub)}" if a.organization else "",
                f"the names of who is in {a.groups_in_words(hub)}" if a.groups else "",
                a.active_in_words(hub)) if x) or "no record"
            what = (f"what your organization’s version “{a.title}” works out in place of “{provided.words(hub, stood[c])}”" if c in stood
                    else f"what the action “{a.title}” works out")
            warns = c not in s.context and c not in stood
            out.append(f"the step “{s.title}” {'warns whoever does it with' if warns else 'is shown'} {what}, which may read {reads}, each only as far as "
                       f"{'the workflow may, for an agent' if as_workflow(s) and c not in stood else 'whoever does the step may'}"
                       + (f"; it holds words from outside: {a.outside}" if a.outside else ""))
    return [*out, *_provided(hub, wf), *_made_from(hub, wf)]


def providers_of(step) -> list[str]:
    """The data providers a step names: what it is shown, warned of, works through and lists its sub-tasks or fields by."""
    named = [*step.context, str((step.in_parts or {}).get("over") or ""), step.subtasks or "", step.fields_from or ""]
    got = [x[len("provider:"):].partition(".")[0] for x in named if x.startswith("provider:")]
    return list(dict.fromkeys([*got, *(w for w in step.warns() if not w.startswith(PREFIX))]))


def _provided(hub, wf) -> list[str]:
    """What the workflow's approver reads of each module's data provider that a step names: what it gives, as the module says it
    (``PROVIDER_GIVES``), and, of one that does not ask whether its reader may open the records, who takes the step and may not."""
    from .engine import CORE_PROVIDERS
    out = []
    for s in wf.steps:
        for name in providers_of(s):
            if name in CORE_PROVIDERS or in_force(hub, "provider." + name):   # Nova's own lists; or the organization's version, said above
                continue
            said = (hub.pack.provider_gives if hub.pack else {}).get(name)
            if said is None:
                out.append(f"the step “{s.title}” is given what its module's code works out ({name})")
                continue
            out.append(f"the step “{s.title}” is given {said['gives']}" + ("" if said["asks"] else _shut_out(hub, wf, s, said["of"])))
    return out


def _action_of(hub, name: str):
    """The action a step names by ``name`` (``own.<id>``, or a part's id where the organization's version of it is in force)."""
    return hub.action(actionsmod.id_of(name) if name.startswith(actionsmod.PREFIX) else name)[0]


def _takers(hub, wf, step) -> list[str]:
    return hub.work_takers(step, wf.record) or ([step.role] if step.role else [])


def _let_in(hub, gid: str, may: set) -> bool:
    """Whether a list that names ``may`` lets the group ``gid`` in. ``everyone`` is every person, never an agent (as ``Hub.access_of_group``)."""
    from .hub import EVERYONE
    if gid in may or EVERYONE not in may:
        return gid in may
    members = hub.group_members(gid) if gid != EVERYONE else []
    return not (hub.role_agents_only(gid) or members and all(m["kind"] != "person" for m in members))


def _out_of(hub, takers, tid: str) -> dict[str, bool]:
    """Of the groups ``takers``, those the permission lines do not let view records of the type ``tid``: each with whether that is so by
    every list of the type, or only in some spaces."""
    lists = [set(hub.scheme_viewers(x.partition(":")[2])) for x in hub.lists_anywhere(tid)]
    out = {g: sum(not _let_in(hub, g, may) for may in lists) for g in takers}
    return {g: n == len(lists) for g, n in out.items() if n}


def _made_from(hub, wf) -> list[str]:
    """What the workflow's approver reads of an earlier automation's answer that a step names, where an action of the organization's own
    made it of what somebody who takes the step may not open."""
    autos = {s.id: s for s in wf.steps if s.kind == "automation" and hub.action_is_written(s.action)}
    out = []
    for s in wf.steps:
        named = [*s.context, str((s.in_parts or {}).get("over") or "")]
        for sid in dict.fromkeys(x.partition(".")[0] for x in named):
            if sid not in autos or sid == s.id:
                continue
            try:
                answer = _action_of(hub, autos[sid].action).output
            except Exception:  # noqa: BLE001 - none in force: the workflow is refused for it elsewhere
                continue
            if not (shut := _closed_sources(hub, wf, s, autos, sid)):
                continue
            fields = [x.partition(".")[2] for x in named if x.startswith(f"{sid}.")]
            gives = ", ".join((f.get("label") or f["name"]) + (f" ({', '.join(c['name'] for c in f['columns'])})" if f.get("columns") else "")
                              for f in answer if not all(fields) or not fields or f["name"] in {x.partition(".")[0] for x in fields})
            out.append(f"the step “{s.title}” is given what “{autos[sid].title or sid}” gives{': ' + gives if gives else ''}. " + ". ".join(
                f"It was made from {' and '.join(what)}, which those in {hub.group_words(list(who))} may not open" + ("" if everywhere else " in some spaces")
                for (who, everywhere), what in shut.items()))
    return out


def _closed_sources(hub, wf, step, autos, first: str) -> dict[tuple, list[str]]:
    """``{(groups, everywhere): what, in words}`` of what the automation ``first`` was made from, and those before it whose answers it was
    handed, that those groups, who take ``step``, may not open."""
    takers, sources, todo = _takers(hub, wf, step), {}, [first]
    for sid in todo:
        try:
            a = _action_of(hub, autos[sid].action)
        except Exception:  # noqa: BLE001 - as above
            continue
        for tid, names in [*([(a.record, a.reads)] if a.record and a.record == wf.record else []), *a.asks.items()]:
            sources.setdefault((tid, tid == wf.record and tid == a.record), {}).update(dict.fromkeys(names))
        params = json.dumps(autos[sid].params, default=str)
        todo += [x for x in autos if x not in todo and web_access._holds(params, x)]
    shut: dict[tuple, list[str]] = {}
    for (tid, own), names in sources.items():
        if (rt := hub.record_type_for_reading(tid)) is None:
            continue
        of = f"the {schema.mid_sentence(rt.label)}" if own else schema.mid_sentence(rt.plural)
        out = _out_of(hub, takers, rt.id)
        said = {(g, everywhere): [f"fields of {of}"] for g, everywhere in out.items()}
        for n in names:
            if (f := rt.field(n)) is None:
                continue
            for c in field_lines.guards(hub, rt, f) - {rt.scheme}:
                may = set(hub.scheme_viewers(c))
                for g in takers:
                    if g not in out and not _let_in(hub, g, may):
                        said.setdefault((g, True), []).append(f"the {schema.mid_sentence(f['label'])} of {of}")
        by: dict[tuple, list[str]] = {}
        for (g, everywhere), what in said.items():
            by.setdefault((tuple(dict.fromkeys(what)), everywhere), []).append(g)
        for (what, everywhere), who in by.items():
            shut.setdefault((tuple(who), everywhere), []).extend(what)
    return shut


def _shut_out(hub, wf, step, types: list[str]) -> str:
    """``, which those in … may not open``: the groups that take the step and that the permission lines of ``types`` do not let view, "" when
    there are none. "in some spaces": where some lists of the type let them and others do not."""
    takers = _takers(hub, wf, step)
    shut: dict[tuple, list[str]] = {}
    for tid in types:
        if (rt := hub.record_type_for_reading(tid)) is None:
            continue
        out_of = _out_of(hub, takers, rt.id)
        for everywhere in (True, False):
            if who := tuple(g for g, every in out_of.items() if every is everywhere):
                shut.setdefault((who, everywhere), []).append(schema.mid_sentence(rt.plural))
    return "".join(f"; those in {hub.group_words(list(who))} may not open {' or '.join(kinds)}" + ("" if everywhere else " in some spaces")
                   for (who, everywhere), kinds in shut.items())


def classes(hub, step, record_type: str | None) -> set[str]:
    """The classes kept from some who read the run's record that the actions showing this step may give: what the step answers is read by
    those who read them (``visibility.step_given``)."""
    from . import provided
    out: set[str] = set()
    shown_by = [got[0] for c in entries(step) if (got := in_force(hub, key_in(c)))]
    for a in [*shown_by, *provided.versions(hub, step)]:   # (a run may be given any version ever approved)
        out |= actionsmod.asked_schemes(hub, a)
        rt = hub.record_type(a.record)
        out |= {x for n in a.reads if rt is not None and (f := rt.field(n)) for x in field_lines.guards(hub, rt, f)}
    own = hub.record_type_for_reading(record_type) if record_type else None
    return out - ({own.scheme} if own is not None else set())


# ------------------------------------------------------------------------------------------------ working it out
class _Bad(ValueError):
    pass


def _title(row: dict) -> str:
    t = row.get("title")
    if not isinstance(t, str) or not t.strip() or len(t) > MAX_TITLE or "\n" in t:
        raise _Bad("title")
    return t.strip()


def _text(v, most: int) -> str:
    if not isinstance(v, str) or len(v) > most:
        raise _Bad("text")
    return v


def _cell(v):
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if not isinstance(v, str):
        v = decimals.jsonable(v)
    return _text(v, MAX_CELL)


def held(answer) -> dict:
    """What an action answered, in the forms a step is shown and within their sizes; raises ``ValueError``."""
    if not isinstance(answer, dict) or not answer or set(answer) - {"sections", "lines", "form"} \
            or not isinstance(answer.get("sections", []), list) or len(answer.get("sections", [])) > MAX_SECTIONS:
        raise _Bad("sections")
    sections, parts, total, refs = [], [], 0, set()
    for row in answer.get("sections", []):
        kinds = set(row) - {"title"} if isinstance(row, dict) else set()
        if len(kinds) != 1 or not kinds <= {"text", "rows", "parts"}:
            raise _Bad("section")
        title = _title(row)
        total += len(title)
        if "text" in row:
            sections.append({"title": title, "text": _text(row["text"], MAX_TEXT)})
            total += len(row["text"])
        elif "rows" in row:
            rows = row["rows"]
            if not isinstance(rows, list) or len(rows) > MAX_ROWS or not all(
                    isinstance(r, dict) and len(r) <= MAX_COLUMNS and all(isinstance(k, str) and 0 < len(k) <= MAX_COLUMN for k in r) for r in rows):
                raise _Bad("rows")
            sections.append({"title": title, "rows": [{k: _cell(v) for k, v in r.items()} for r in rows]})
            total += sum(len(k) + len(str(v)) for r in sections[-1]["rows"] for k, v in r.items())
        else:
            got = row["parts"]
            if not isinstance(got, list) or len(parts) + len(got) > MAX_PARTS:
                raise _Bad("parts")
            for p in got:
                if not isinstance(p, dict) or set(p) != {"title", "text", "ref"} or not isinstance(p["ref"], str) \
                        or not REF.fullmatch(p["ref"]) or p["ref"] in refs:
                    raise _Bad("part")
                refs.add(p["ref"])
                parts.append({"title": _title(p), "text": _text(p["text"], MAX_PART), "ref": p["ref"], "section": title})
                total += len(parts[-1]["title"]) + len(p["text"]) + len(p["ref"])
    more = {}
    if "lines" in answer:
        lines = answer["lines"]
        if not isinstance(lines, list) or len(lines) > MAX_ROWS or not all(isinstance(x, str) for x in lines):
            raise _Bad("lines")
        more["lines"] = [_text(" ".join(x.split()), MAX_CELL) for x in lines if x.strip()]
        total += sum(map(len, more["lines"]))
    if "form" in answer:
        form = answer["form"]
        if not isinstance(form, list) or len(form) > MAX_ROWS or not all(isinstance(f, dict) and not check_spec(f) for f in form) \
                or len({f["name"] for f in form}) != len(form):
            raise _Bad("form")
        more["form"] = [normalize(f) for f in form]
        total += len(json.dumps(more["form"], default=str))
    if total > MAX_ALL:
        raise _Bad("size")
    return {"sections": sections, "parts": parts, **more}


def _framed(shown: dict, source: str) -> dict:
    """Every word of it marked as from outside, its titles and column names with it."""
    def mark(*words):
        return web_access.framed(source, "\n".join(words))

    def body(s):
        return s["text"] if "text" in s else "\n".join("; ".join(f"{k}: {'' if v is None else v}" for k, v in r.items()) for r in s["rows"])

    return {"sections": [{"title": f"Piece {n}", "text": mark(s["title"], body(s))} for n, s in enumerate(shown["sections"], 1)],
            "parts": [{"title": f"Part {n}", "text": mark(p["section"], p["title"], p["text"]), "ref": p["ref"], "section": ""}
                      for n, p in enumerate(shown["parts"], 1)],
            # (a form's labels can't be framed, so an agent is asked without it)
            **({"lines": [mark(x) for x in shown["lines"]]} if "lines" in shown else {})}


def _missing(hub, member: dict, types) -> str:
    """What ``member`` lacks to be shown a step, and who gives it, where an action stopped at a type they may not read: types and groups by
    name, and nothing of any record. "" when that is not why. Where the action reads as the workflow, it is not the member who reads."""
    kinds = [rt for t in sorted(types) if (rt := hub.record_type_for_reading(t)) is not None and not hub.may_read(member, rt.id)]
    if not kinds:
        return ""
    whose = [hub.role_name(g) for g in member.get("roles") or []]
    its = "its" if member.get("kind") == "agent" else "their"
    group = f"{its} group ({whose[0]})" if len(whose) == 1 else f"one of {its} groups" + (f" ({', '.join(whose)})" if whose else "")
    return (f"{member.get('name') or member['id']} may not read {' or '.join(schema.mid_sentence(rt.plural) for rt in kinds)}. A policy owner "
            f"puts {group} on the View list of {' and '.join(rt.label for rt in kinds)} in the permission specification that holds here.")


def _without(line: str) -> dict:
    return {"sections": [], "parts": [], "not_shown": line}


# ------------------------------------------------------------------------------------------------ as the workflow, for an agent
def as_workflow(step) -> bool:
    """A task that says ``as: workflow``: an agent is given what its actions work out as the workflow reads it, what it may not open
    itself named in ``tells_agent``."""
    return step.kind == "task" and bool(getattr(step, "as_workflow", False))


# the entry of ``tells_agent`` that says an agent with internet access may be given what it may not open itself
ONLINE = "internet access"
# what an agent holding words given to it as the workflow may still do: read, and the work of the step that gave them (never a scratchpad or
# parts, which keep words between turns)
_HELD_READS = web_access.ALLOWED_ACTIONS
_HELD_WORK = web_access.WORK_ACTIONS - {"agent.scratch", "agent.parts"}
GIVEN_BACK = "the agent gave this back; what it wrote about it is not kept, since the step had given it words as the workflow"
_ANSWERING: contextvars.ContextVar = contextvars.ContextVar("nova_answering_as_workflow", default=None)


@contextlib.contextmanager
def answering(item_id: str):
    """While the item ``item_id`` is being answered: what the answer does is the step's, checked at approval (:func:`flow_problems`)."""
    token = _ANSWERING.set(item_id)
    try:
        yield
    finally:
        _ANSWERING.reset(token)


def barred(hub, actor: dict, action: str, subject: str = "") -> None:
    """Asked before every event (``Hub.step_barred``, the one place no write goes round): an agent working on a step that gave it words as
    the workflow writes nothing but that step's answer. What it may not open itself goes nowhere else: no comment, record, draft, notice or
    message, from that work or any other call it makes meanwhile."""
    if actor.get("kind") != "agent" or action in _HELD_READS:
        return
    held = {row["_id"]: row["read_as_workflow"] for row in
            hub.db.items.find({"claimed_by": actor.get("id"), "status": "claimed"}, fields=["read_as_workflow"])
            if row.get("read_as_workflow")}
    if not held or _ANSWERING.get() in held:
        return
    if action in _HELD_WORK and subject.startswith("item:") and (subject[5:] in held or action == "item.claimed"):
        return
    from .hub import Denied
    words = _words(hub, {ref.partition("/")[0] for rows in held.values() for ref, _ in rows})
    hub.db.surviving(lambda: hub.track.append(actor, "access.denied", f"member:{actor['id']}", data={
        "relation": "read_as_workflow", "what": action, "why": "a step gave this agent words as the workflow"}))
    raise Denied(f"this step gave you {words} as the workflow: put it in your answer")


def _covered(hub, name: str, tells) -> bool:
    """Whether ``tells`` names ``name`` (``Type`` or ``Type.field``), by its own type or one above it."""
    tid, _, field = name.partition(".")
    return any(f == field and hub.is_a(tid, t) for t, _, f in (x.partition(".") for x in tells))


def _words(hub, names) -> str:
    return ", ".join(agent_writes._said(hub, n) for n in sorted(names))


def _closed_to_agents(hub, wf, step) -> tuple[set[str], dict[str, list[dict]]]:
    """``(all the step's actions may read, {name: the active agents who may not})``, as ``tells_agent`` names them."""
    every: set[str] = set()
    closed: dict[str, list[dict]] = {}
    # those who could be given the step as their skills stand; whoever takes it is asked again, of the records themselves
    agents = [a for a in agent_writes._agents(hub) if step.skill in (a.get("profile") or {}).get("skills", [])]
    for c in entries(step):
        if not (got := in_force(hub, key_in(c))):
            continue
        for t, n in agent_writes._sources(hub, got[0], SimpleNamespace(reads=list(got[0].asks)), wf.record):
            every.add(agent_writes._name(t, n))
            if who := [a for a in agents if not agent_writes._may(hub, a, t, n)]:
                closed.setdefault(agent_writes._name(t, n), who)
    return every, closed


def flow_problems(hub, wf, step) -> list[str]:
    """What is wrong with ``as: workflow`` on a task: a type or field some agent may not read is not named; a name that is none of what
    its actions read; and an automation that would copy the agent's answer to where nothing asks again who may read it."""
    where, out = f"step {step.id}", []
    every, closed = _closed_to_agents(hub, wf, step)
    out += [f"{where}: tells_agent: {x!r} is nothing its actions read" for x in step.tells_agent
            if x != ONLINE and not any(_covered(hub, n, [x]) for n in every)
            and all(in_force(hub, key_in(c)) for c in entries(step))]   # (an action not there yet is said apart, and what it reads is unknown)
    if step.scratch is not None or step.in_parts:
        out.append(f"{where}: a step that reads as the workflow keeps no scratchpad and is not worked in parts: what the agent is given "
                   f"goes into its answer alone")
    if ONLINE not in step.tells_agent and (who := next((a for x in closed.values() for a in x if hub.is_web_agent(a)), None)):
        out.append(f"{where}: {who['name']} has internet access and is given what it may not open itself: to allow that, add "
                   f"\"{ONLINE}\" to the step's tells_agent")
    for name, who in sorted(closed.items()):
        if not _covered(hub, name, step.tells_agent):
            out.append(f"{where}: {who[0]['name']} may not read {_words(hub, [name])}, which its action reads: name it in the step's "
                       f"tells_agent as \"{name}\"")
    # its answer, followed through the actions that quote it: an own action's writes are asked of what was read, as are a write on the
    # run's own record; nothing else is
    steps = [s for s in [*wf.steps, *(wf.on_cancel or [])] if s.kind == "automation"]
    todo, seen = [step.id], set()
    while todo:
        sid = todo.pop()
        for s in steps:
            if s.id in seen or not (web_access._holds(json.dumps(s.params, default=str), sid) or web_access.reads(s, sid)):
                continue
            seen.add(s.id)
            if hub.action_is_written(s.action):
                todo.append(s.id)
            elif not (s.action in ("record.update", "record.comment") and str((s.params or {}).get("ref") or "{{run.record}}") == "{{run.record}}"):
                out.append(f"{where}: {s.id} copies what was answered, which may hold what the agent was given as the workflow: only an action "
                           f"of the organization's own, or a change of the run's own record or a comment on it, may take it")
    return out


def _limited(hub, member: dict, given: dict) -> str | None:
    """The type of a record of ``given`` that a limit keeps from the agent: naming a type in ``tells_agent`` never lifts a limit a person set."""
    return next((ref.partition("/")[0] for ref in given if limits.holding(hub, ref) and not agent_writes._opens(hub, member, ref)), None)


def _not_told(hub, step, member: dict, given: dict) -> list[str]:
    """What of ``given`` (``{ref: fields}``) the agent may not read and ``tells_agent`` does not name."""
    return [n for n in _beyond(hub, member, given) if not _covered(hub, n, step.tells_agent)]


def _beyond(hub, member: dict, given: dict) -> list[str]:
    """What of ``given`` the agent may not read itself."""
    needed: set[str] = set()
    for ref, names in given.items():
        tid = ref.partition("/")[0]
        if agent_writes._opens(hub, member, ref):
            needed.update(agent_writes._closed(hub, member, ref, names))
        else:
            needed |= {tid, *(f"{tid}.{n}" for n in names if not agent_writes._may(hub, member, tid, n))}
    return sorted(needed)


def gives(hub, agent: str, skills, web: bool | None = None) -> list[str]:
    """What the workflows in force give the agent ``agent``, with these ``skills``, that it may not open itself: a line a step, for whoever
    approves what the agent may do. An agent with internet access is given such words only where the step says so. ``web``: whether it would
    have internet access, when that is what is being approved."""
    member = {"id": agent, "kind": "agent", **(hub.db.members.get(agent) or {})}
    out = []
    for row in hub.db.workflow_versions.find({"status": "active"}, fields=["workflow_id"]):
        try:
            wf = hub.workflow(row["workflow_id"])[0]
        except Exception:  # noqa: BLE001 - one that no longer reads gives nothing
            continue
        for s in wf.steps:
            if not as_workflow(s) or s.skill not in skills:
                continue
            names = set()
            for c in entries(s):
                if got := in_force(hub, key_in(c)):
                    for t, n in agent_writes._sources(hub, got[0], SimpleNamespace(reads=list(got[0].asks)), wf.record):
                        if not agent_writes._may(hub, member, t, n):
                            names.add(agent_writes._name(t, n))
            if not (names := {n for n in names if _covered(hub, n, s.tells_agent)}):
                continue
            line = f"the step “{s.title}” of the workflow {wf.title} gives it {_words(hub, names)}, which it may not open itself"
            if hub.is_web_agent(member) if web is None else web:
                line += ("; it has internet access, which the step allows" if ONLINE in s.tells_agent else
                         "; with internet access it is given none of it, since the step does not say that may be")
            out.append(line)
    return sorted(out)


def _keep_read(engine, item: dict, given: dict) -> None:
    row = engine.hub.db.items.get(item["id"]) or {}
    held = {r: set(names) for r, names in row.get("read_as_workflow") or []}
    for ref, names in given.items():
        held.setdefault(ref, set()).update(names)
    engine.hub.db.items.set(item["id"], {"read_as_workflow": [[r, sorted(n)] for r, n in sorted(held.items())]})


def count_read(engine, run: dict, step, item: dict) -> None:
    """As a step is answered: what its agent was given as the workflow counts as read by it (``read_by``, asked at each write of an
    action that quotes it; ``read_for``, asked of who is given a later step that reads the answer)."""
    if not as_workflow(step):
        return
    held = (engine.hub.db.items.get(item["id"]) or {}).get("read_as_workflow")
    for key in ("read_by", "read_for") if held else ():
        at = run["ctx"].setdefault("run", {}).setdefault(key, {}).setdefault(step.id, {})
        for ref, names in held:
            at[ref] = sorted({*at.get(ref, ()), *names})


def block_for(hub, a, version: int, ref: str):
    """The block of an action worked out only to be shown, about the record ``ref`` ("": none)."""
    block = actionsmod.OwnBlock(a, version)
    block.follows = hub.reach(None).follows(ref) if ref else None
    block.beyond = actionsmod.beyond_schemes(hub, a)
    block.limits, block.given, block.given_limits = limits.holding(hub, ref) if ref else set(), [], set()
    block.files = actionsmod.MAX_FILES_BYTES if any(a.file_fields(hub)) else 0
    return block


def worked_out(engine, a, version: int, ref: str, member: dict, answering, of_run: dict | None = None, step: str = "", **run):
    """Run ``a`` for ``member`` about the record ``ref`` ("": none), only reading (``answering``: ``asks.Shows`` or one under it):
    ``(what it returned, what answered it, the record as it was given it or None, its block)``."""
    from . import asks as asksmod
    hub = engine.hub
    block = block_for(hub, a, version, ref)
    answers = answering(hub, block, ref, member)
    answers.run = of_run   # what ``agent_for`` finds the work in
    record = None
    if (a.reads or a.gives) and "/" in ref and hub.is_a(ref.split("/")[0], a.record):   # a list is told which record it is on, fields or none
        rt = hub.record_type(ref.split("/")[0])
        try:
            seen = answers._read(member, rt, ref.split("/", 1)[1])
            record = answers._give(seen, a.reads)
            if a.gives and record is not None:   # whether it is where its workflow starts, which the name of its state does not say: of the
                record = record | {"at_start": hub.at_start(seen)}   # revision they are shown, never that a draft of it is under way
                if member.get("kind") == "person" and rt.field("stage") is None and (stage := hub.shown_stage(member, seen)) is not None:
                    record["stage"] = stage
        except asksmod.Refused:
            record = None
    given = {"params": coerce(a.params, {}), "settings": coerce(a.settings, {}), "today": engine.now().date().isoformat(), "record": record,
             **({"organization": actionsmod.organization_values(hub, a)} if a.organization else {}), **({"step": step} if step else {})}
    try:
        got = actionsmod.run_sandboxed(a.code, given, answer=answers, files=block.files, **run)["output"]
    except Exception as exc:
        exc.not_read = set(answers.not_read)
        raise
    return got, answers, record, block


def warned(engine, run: dict, step, member: dict, entry: str) -> list[str]:
    """The lines the action ``entry`` of a step's ``warn`` says to ``member``; raises ``ValueError``, in words, where it could not."""
    got = shown(engine, run, step, member, entry)
    if got is None:
        return []
    if got.get("not_shown"):
        raise ValueError(f"“{title_of(engine.hub, key_in(entry))}” could not be worked out")
    return got.get("lines") or []


def shows(hub, step) -> bool:
    """Whether an action works out something the step is given, now or for a run under way."""
    from . import provided
    return bool(entries(step) or provided.versions(hub, step))


def shown(engine, run: dict, step, member: dict | None, entry: str, item: dict | None = None, version: int | None = None) -> dict | None:
    """What ``member``, a person or an agent, is shown of the step's ``entry``; None for anybody else (nothing is worked out as the
    workflow). A failing action leaves a line in its place; an agent's work then waits (``ProviderMissing``)."""
    from . import asks as asksmod   # (it reads through ``visibility``, which reads this)
    hub = engine.hub
    if not member or member.get("kind") not in ("person", "agent"):
        return None
    from . import provided
    key = key_in(entry)
    stands_for = provided.name_of(key) if version else ""   # a version of a module's provider: the one the run began with, in force or not
    got, answered = None, False
    try:
        if provided.name_of(key) and not version:   # (a version of a module's provider is given where the provider is named, never by hand)
            raise _Bad("by hand")
        if stands_for:
            got = hub.action(key, version)[0], version
        else:
            got = in_force(hub, key)
        if not got or unfit(got[0]) or stands_for and provided.beyond(hub, stands_for, got[0]):
            raise _Bad("not in force")
        a, version = got
        ref = str(run.get("record") or "")
        flows = not stands_for and as_workflow(step) and member.get("kind") == "agent" and item is not None
        if flows and not (item.get("status") == "claimed" and item.get("claimed_by") == member["id"]):
            return _without(f"“{a.title}” is given to the agent once it has taken the work.")
        if flows:   # only as the workflow reads it, and only what the step names beyond what the agent may read
            answer, answers, record, block = worked_out(
                engine, a, version, ref, engine.automation_actor(run), partial(asksmod.Shows, doer=member,
                                                                               steered=bool(agent_writes.mark_of(_record(hub, ref)))), of_run=run,
                step=step.id)
        else:
            answer, answers, record, block = worked_out(engine, a, version, ref, member, asksmod.Shows, of_run=run, step=step.id)
        answered = True
        out = held(answer)
    except Exception as exc:  # noqa: BLE001 - whatever went wrong is not said: it may hold what a record says
        log.warning("%s could not be worked out for %s on step %s of run %s: %s", key, member["id"], step.id, run.get("id"),
                    " at ".join([type(exc).__name__, *sorted(getattr(exc, "not_read", ()))]))   # (never its words)
        title = got[0].title if got else key
        if why := _missing(hub, member, getattr(exc, "not_read", ())):
            if member.get("kind") == "agent":
                from .hub import NotAllowed
                raise NotAllowed(f"“{title}” could not be worked out: {why}") from None
            return _without(f"“{title}” could not be worked out, so this step is shown without it: {why}")
        # a fault of the action's own (its code, its answer): another try of an agent's is no better, so the work goes back and is counted. A
        # run stopped by the clock may only be a busy machine's: one that uses up its own time is stopped for that, and counts
        faulty = answered or isinstance(exc, actionsmod.ActionRefused) and "ran longer than" not in str(exc)
        if faulty and member.get("kind") == "agent":
            from .hub import Faulty
            raise Faulty(f"“{title}” could not be worked out", f"/actions/{key}") from None
        line = f"“{title}” could not be worked out, so this step is shown without it."
        if member.get("kind") == "agent":
            from .hub import ProviderMissing
            raise ProviderMissing(line) from None
        return _without(line)
    if flows:
        given = {r: set(names) for r, names in answers.read_for.items()}
        if a.reads and record:
            given.setdefault(ref, set()).update(a.reads)
        from .hub import Withheld
        if tid := _limited(hub, member, given):
            raise Withheld(f"“{a.title}” reads {_words(hub, [tid])} that a limit keeps from {member['name']}, which nothing a step says lifts, "
                                  f"so this step is shown without it.")
        if left := _not_told(hub, step, member, given):
            raise Withheld(f"“{a.title}” reads {_words(hub, left)}, which {member['name']} may not read and the step does not name "
                                  f"(tells_agent), so this step is shown without it.")
        if ONLINE not in step.tells_agent and hub.is_web_agent(member) and _beyond(hub, member, given):
            raise Withheld(f"“{a.title}” reads what {member['name']} may not open itself, and the step does not say an agent with "
                                  f"internet access may be given it (tells_agent), so this step is shown without it.")
        _keep_read(engine, item, given)
    for read in [*([ref] if record else []), *block.given]:
        hub.note_view(member, read, how="shown on a work item")
    if acting.reads_as_model(member):
        if member.get("kind") == "agent" and not answers.kept():
            return _without(CLOSED_TO_AGENTS)
        if answers.strangers and not a.outside and member.get("kind") == "agent" and not hub.is_web_agent(member):
            return _without(STRANGERS_UNSAID)
        if a.outside or answers.strangers:
            return _framed(out, a.outside or "words from outside the organization, in the records it was made of")
    return out
