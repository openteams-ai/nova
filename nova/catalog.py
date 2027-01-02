"""The organization's catalog: record types (the object model), views and skills, beside workflows and blocks.

Every definition is JSON under one change control (``Hub.propose`` / ``Hub.approve``): anyone with standing proposes,
a different person who is a policy owner approves, and the approval is signed with the source's SHA-256. A pack or
module installs the first versions; after that the organization owns them and changes them from the UI.

The hub is the catalog every definition is checked against: a record type's data class and reference targets must
exist, a view's record types, workflows and roles must exist, and a workflow's skills are the skills the organization runs
now, not the ones its pack shipped.
"""

from __future__ import annotations

import contextlib
import copy
import difflib
import functools
import hashlib
import json
import logging
import pickle
import re
import threading

from . import agent_reads, context_actions
from . import acting, agent_writes
from . import agent_screens
from . import any_record
from . import definitions, drawings, gates, hooks, ids, pictures, remarks, settings_forms
from . import defaults, expr, field_lines, finished, limits, notices, person_paths, places, schema
from . import reach as reachmod
from . import list_actions, screen_widgets
from . import screens as screensmod
from . import shown as shownmod
from . import state_keys
from . import approved, permission_lines, plain, screen_rows, setup_flow, specification_join, specifications
from . import state_moves, type_changes, workflow_naming
from . import views as viewmod
from . import views_history, views_query, views_rows, views_words, who_changes
from . import workflow_says
from .actions import key_of
from .drawings import DRAWING_TYPE
from .setup_flow import RULES
from .pack import Pack, forked, parse_skill
from .module_records import CONNECTOR_TYPE, MODULE_TYPE
from .restrictions import Restrictions
from .states import MARK_KEYS, marked_states, no_edge_leaves, terminal_states, ways, inside_of, status_at
from .store import ASC, DESC
from .workflows import DefinitionError, no_comments


def _plain(v) -> str:
    """Words compared as people mean them: case, accents and spacing aside."""
    import unicodedata
    text = unicodedata.normalize("NFKD", schema.words(v)).casefold()
    return " ".join("".join(c for c in text if not unicodedata.combining(c)).split())


def takes_states(rt: schema.RecordType, wf) -> bool:
    """Which states a record of ``rt`` that follows the workflow ``wf`` has: the one place that says so (``Hub.type_for`` reads it
    through ``_with_workflow_moves``). True: the workflow's, all and only, and nothing the type says of a state applies to the record.
    False: the type's, where it lists any; what the workflow has besides are stops inside them.

    True where the type lists no state (and no field of its own stands where one is kept), and where the workflow is not the one the
    type names and has a state the type does not list. ``rt``: the type as written, with the workflow followed (``workflow``: ``id``,
    and ``default``, the one it names, where that is another). A type whose workflow a scope record chooses keeps to its own states,
    and so do records of a workflow the type named before that says less than the type does (``before``: ``unsaid_marks``)."""
    states = (getattr(wf, "shape", None) or {}).get("states")
    if not states or schema.scope_of(rt):
        return False
    if not rt.lifecycle:
        return not any(f["path"].split(".")[0] == schema.STATE_KEY for f in rt.fields if not f.get("of_workflow"))
    w = rt.workflow or {}
    named = w["default"] if "default" in w else w.get("id")
    return wf.id != named and not w.get("before") and (wf.record == schema.ROOT or any(st["id"] not in rt.lifecycle["states"] for st in states))


def unsaid_marks(rt: schema.RecordType, wf) -> list[tuple[str, str]]:
    """The states of the workflow ``wf`` that the type marks as in force, locked or put aside and the workflow does not, each with the
    mark. A workflow the type once named was written beside the type's own rules, which held its records: where it leaves one of them
    unsaid, its records are not let go of them (``Hub._named_before``)."""
    has = {st["id"] for st in wf.shape["states"]}
    said = {m: set(marked_states(wf.shape, m)) for m in MARK_KEYS}
    said["locked"] |= said["in_force"] | said["put_aside"]   # (what is in force or put aside is locked too)
    return [(st, m) for m in MARK_KEYS for st in rt.marked(m) if st in has and st not in said[m]]


def _says_of_type(rt: schema.RecordType, wf) -> list[str]:
    """What the states and edges of ``wf`` say that the record type ``rt`` (as written) cannot take, in words: what is done to
    what is kept in a record that keeps nothing, a signature the type does not declare, a field that is not there."""
    shape, one, out = wf.shape, schema.a_an(schema.mid_sentence(rt.label)), []
    signers = shape.get("signers") or {}
    if shape.get("covers") and not rt.package:
        out.append(f"the {wf.id} workflow: signatures: \"covers\": {one} keeps no records of its own (its type has no package)")
    meanings = {g["meaning"] for g in rt.signatures} | set(rt.dropped_signatures)   # (one it dropped is asked of none of its records)
    meanings |= set(signers)   # (one the workflow says who signs is the record's by that)
    for g in rt.signatures:
        if g["meaning"] in signers and _types_own(g):
            out.append(f"the {wf.id} workflow: signatures: {g['meaning']!r} is {schema.a_an(schema.mid_sentence(rt.label))}'s own to say: "
                       f"who signs it is not a workflow's")
    for m, x in signers.items():
        schema._signature_not_by(m, x["not_by"], rt.fields, problems := [])
        out += [f"the {wf.id} workflow: {p}" for p in problems]
    for st in shape["states"]:
        where = f"state {st.get('label') or st['id']} of the {wf.id} workflow"
        if st.get("contents") and not rt.package:
            out.append(f"{where}: contents: {one} keeps no records of its own (its type has no package), so there is nothing "
                       f"to open, lock, freeze or let go")
        out += [f"{where}: signatures: {one} has no signature {m!r}" for m in st.get("signatures") or [] if m not in meanings]
    seen = None
    for e in [*ways(shape), *(shape.get("drop_edges") or [])]:
        where = f"edge {e['id']} of the {wf.id} workflow"
        if marks := e.get("out_of_use"):
            for key, types in (("on", ("date", "datetime")), ("by", ("reference",))):
                if marks[key] and (rt.field(marks[key]) or {}).get("type") not in types:
                    out.append(f"{where}: out_of_use: {key}: {marks[key]!r} is not a {'/'.join(types)} field of {one}")
            if seen is not None and seen != marks:
                out.append(f"{where}: out_of_use: the edges that put a record out of use say the same fields")
            seen = marks
        out += [f"{where}: drop_revision: clear: {n!r} is not a note field of {one}" for n in e.get("clear") or []
                if not (rt.field(n) or {}).get("note")]
        out += [f"{where}: drop_revision: named-in: {n!r} is not a member field of {one}" for n in (e.get("only_by") or {}).get("fields", [])
                if "clear" in e and (rt.field(n) or {}).get("type") != "member"]
    return out


def _of_workflow(rt: schema.RecordType, wf) -> schema.RecordType:
    """``rt`` with the states of the workflow ``wf`` in place of its own (``takes_states``), before their moves, words and marks
    are read into them as any workflow's are. The state is kept where the type keeps it, else under ``status``. Of what the type says
    by the name of a state nothing is left; a signature it gives only in some states is given in the workflow's ``in_force`` one
    where one of those is the type's state in use, or where the type lists no state at all (a controlled document's, read in force),
    and else in none."""
    lc = rt.lifecycle or {}
    states = [st["id"] for st in wf.shape["states"] if not st.get("within")]   # a step inside a state is that state to its record
    every = wf.record == schema.ROOT   # a workflow about every type keeps its state in one place, whatever the type keeps its own in
    path = schema.STATE_KEY if every else lc.get("path", schema.STATE_KEY)
    live = marked_states(wf.shape, "in_force")
    said = {st["id"]: st for st in wf.shape["states"]}
    out = copy.copy(rt)
    out.states_by, out.written, out.bare_lifecycle = wf.id, rt, None
    out.lifecycle = {"field": schema.STATE_KEY if every else lc.get("field", schema.STATE_KEY), "path": path, "states": states,
                     "initial": status_at(wf.shape, (wf.shape.get("start") or {}).get("to") or states[0], states, states[0]), "tones": {}, "progress": {},
                     "uncounted": [s for s in states if said[s].get("uncounted")],
                     "starts": [], "transition": [], "locked": [], "final": [], "gone": [], "terminal": [], "unmarked": [],
                     "abandoned": {}, "in_use": None, "revising": [], "labels": {}, "edit_by": None, "comment_by": None,
                     "obsolete": None, "drop_revision": None}
    out.fields = [{**f, "choices": states} if f["path"] == path and f.get("choices") else f for f in rt.fields]
    if not any(f["path"] == path for f in out.fields):   # the state, for whatever asks for a field by name: a view, a query, an import
        made, _ = schema._spec({"name": out.lifecycle["field"], "label": "Status", "type": "choice", "choices": states}, len(out.fields))
        out.fields.append({**made, "of_workflow": True})
    out.signatures = [{**g, "moves_to": None, "states": ([*live] if live and (not lc.get("states") or lc.get("in_use") in g["states"]) else [None])
                       if g["states"] else []} for g in rt.signatures]
    return out


def _package_in(rt: schema.RecordType, wf, kept: bool = False) -> dict:
    """The package of ``rt`` as the workflow ``wf`` has it: what each of its states does to what is kept in the record (``contents``,
    ``contents_go_on``), over what the type says, and the states that need the package's signature: those a way in asks it of (the
    gate ``signed`` with the meaning ``signed``), whichever way is taken, with those the type lists. Which signature that is,
    the workflow says (``covers``); ``kept``: the type's own word for it stands (``_covers_itself``)."""
    hold, own = dict(rt.package["hold"]), list(rt.package["own_workflows"])
    for st in wf.shape["states"]:
        if st.get("contents"):
            hold[st["id"]] = "editable" if st["contents"] == "open" else st["contents"]
            own = [s for s in own if s != st["id"]] + ([st["id"]] if st.get("contents_go_on") else [])
    covers = None if kept else wf.shape.get("covers")
    meaning = covers if covers and covers not in rt.dropped_signatures else rt.package["signed"]
    signed = [e["to"] for e in ways(wf.shape) if e.get("to") and asks_signature(e.get("gates"), meaning)]
    return {**rt.package, "signed": meaning, "hold": hold, "own_workflows": own,
            "sign_before": list(dict.fromkeys([*rt.package["sign_before"], *signed]))}


def asks_signature(gates: list | None, meaning: str | None) -> bool:
    """Whether what a way lists asks, of every record that takes it, a signature of ``meaning`` given by nobody in particular."""
    return bool(meaning) and any(asks_signature(x["all"], meaning) if "all" in x else
                                 x.get("gate") == "signed" and x.get("meaning") == meaning and x.get("count") == 1 and not x.get("groups")
                                 for x in gates or [])


def _types_own(g: dict) -> bool:
    """A signature only a type says: one of the organization's powers, one that moves the record, or one its readers are asked."""
    return bool(g.get("power") or g.get("moves_to") or g.get("readers"))


def _signatures_in(signatures: list, wf, states: list, said_who: frozenset = frozenset(), kept: frozenset = frozenset(),
                   dropped: tuple = ()) -> list:
    """The signatures of a type with the states in which the workflow ``wf`` lets each be given (``signatures`` of a state), where
    any of its states says so: a meaning none lists is given in none. Where none says, as the type has them. The groups and
    ``not_by`` are the workflow's for a meaning it says them of (``signers``), and the type's for any other. ``said_who``: the
    meanings an approved version of it said who signs: from then on what it lists nowhere is given nowhere, and stays a signature
    of the record's (one with no signatures at all is signed with any words). ``kept``: the meanings whose groups stay the type's
    whatever ``wf`` says (``_says_itself``)."""
    signers = wf.shape.get("signers") or {}
    said = [s for s in wf.shape["states"] if "signatures" in s]
    if signers or said_who:
        given: dict = {}
        for s in said:
            for m in s["signatures"] if s["id"] in states else []:
                given.setdefault(m, []).append(s["id"])
        have = {g["meaning"]: g for g in signatures}
        own = set(have)
        for m in (x for x in [*signers, *sorted(said_who)] if x not in dropped):   # (one its type dropped is not its to sign)
            have.setdefault(m, {"meaning": m, "power": None, "moves_to": None, "readers": False, "roles": [], "not_by": []})

        def who(m: str, g: dict) -> dict:
            if m not in signers or m in kept or _types_own(g):
                return {}
            roles = signers[m]["roles"]
            return {"roles": [] if "everyone" in roles else list(roles), "not_by": list(signers[m]["not_by"])}
        # (one the type has no longer and this version says nobody of is nobody's)
        return [{**g, "states": (given.get(m) if m in own or m in signers else None) or [None], **who(m, g)} for m, g in have.items()]
    if not said:
        return signatures
    return [{**g, "states": [s["id"] for s in said if g["meaning"] in s["signatures"] and s["id"] in states] or [None]}
            for g in signatures]


def holds_unsaid(rt: schema.RecordType, wf) -> list[str]:
    """What nothing in the workflow ``wf`` does for records of ``rt``, in words, for who proposes and who approves it: none of its
    states locks what a package holds, no way asks for the package's signature, or a signature can be given in none of its states."""
    states = [s["id"] for s in (getattr(wf, "shape", None) or {}).get("states") or []]
    if not states:
        return []
    base, said = _as_written(rt), []
    label = schema.mid_sentence(rt.label)
    if base.package:
        package = _package_in(base, wf)
        if not any(package["hold"].get(s) in ("locked", "frozen") for s in states):
            said.append(f"No state of this workflow locks what {schema.a_an(label)} holds.")
        if package["signed"] and not set(package["sign_before"]) & set(states):
            said.append("No way asks for its signature.")
    said += [f"The signature {g['meaning']!r} can be given in no state of this workflow."
             for g in _signatures_in(base.signatures, wf, states) if g.get("states") and not set(g["states"]) & set(states)]
    return said


def _as_written(rt: schema.RecordType) -> schema.RecordType:
    """A copy of ``rt`` as it was before any workflow's moves (or states) were read into it."""
    base = copy.copy(rt)
    base.walks = True
    if rt.states_by:
        was = rt.written
        base.lifecycle, base.signatures, base.states_by, base.written = was.lifecycle, was.signatures, None, None
        base.package = was.package
        path = (was.lifecycle or {}).get("path", schema.STATE_KEY)
        base.fields = [next((w for w in was.fields if w["name"] == f["name"]), f) if f["path"] == path else f
                       for f in rt.fields if not f.get("of_workflow")]
    else:
        base.lifecycle = rt.bare_lifecycle or rt.lifecycle
        if rt.unmerged is not None:
            base.package, base.signatures = rt.unmerged
    base.bare_lifecycle = base.unmerged = None
    lent = (rt.written if rt.states_by else rt).lent
    if lent is not None:   # what was lent for one workflow is not handed on to another
        base.lifecycle, base.signatures, base.fields, base.package, base.lent = lent.lifecycle, lent.signatures, lent.fields, lent.package, None
    return base


def lifecycle_fit(rt: schema.RecordType, wf) -> list[str]:
    """What a record type as written (not merged with its workflow's moves) and its own workflow, written as states
    and edges, may not both say, in words; empty when they fit. The type lists the values its state field takes and
    the moves people make by hand; the workflow says the rest, once:

    - a state the workflow has is named and given its tone there, not in the type's ``lifecycle.labels`` or
      ``tones`` (those are for a value the workflow has no state for);
    - a move an edge of the workflow makes (where it goes, a diversion or an ``on_fail`` included) is not written
      again as a transition ``by = "workflow"``. Such a row is still the type's to write for a move made from
      outside its own run (another workflow's, a signature), for one from a value the workflow has no state for,
      and for one it attaches ``asks``, ``requires``, ``sign``, ``confirm`` or a ``check`` to (an edge that makes the
      move keeps it);
    - a value that only the workflow moves a record out of, over the type's moves and the workflow's edges
      together, says in ``abandoned`` where the record goes if that work is cancelled (itself, if it stays): the
      check a type makes of its own moves alone (``schema._parse``) cannot see the edges;
    - a state the type lists in ``lifecycle.terminal`` and the workflow has is one the workflow marks ``terminal`` too;
    - a state the workflow marks ``in_force``, ``locked`` or ``put_aside`` is a value of the type's state field; where the type
      names a state in use (``lifecycle.in_use``) that the workflow has too, the workflow marks no other ``in_force``; and no
      move of the type's leaves a state the workflow marks ``put_aside``."""
    lc, shape = rt.lifecycle, getattr(wf, "shape", None) or {}
    problems = _says_of_type(rt, wf) if shape.get("states") else []
    if shape.get("states") and takes_states(rt, wf):   # (its states are the workflow's: only what its edges name has to be there)
        return problems + [f"edge {e['id']} of the {wf.id} workflow: {k}: there is no field {n!r} on {schema.a_an(schema.mid_sentence(rt.label))}"
                           for e in ways(shape) for k in ("stamp", "asks") for n in e.get(k) or [] if rt.field(n) is None] + [
            f"edge {e['id']} of the {wf.id} workflow: only_by: named-in: {n!r} is not a member field of {schema.a_an(schema.mid_sentence(rt.label))}"
            for e in ways(shape) if e.get("hand") or e.get("offered") for n in (e.get("only_by") or {}).get("fields", [])
            if (rt.field(n) or {}).get("type") != "member"]
    if not lc or not shape.get("states"):
        return problems
    has = {s["id"] for s in shape["states"]}
    for key, says in (("labels", "names it"), ("tones", "says how it reads")):
        problems += [f"lifecycle.{key}: {st!r} is a state of the {wf.id} workflow, which {says}; leave it out"
                     for st in lc.get(key) or {} if st in has]
    rows = [t for t in lc["transition"] if not t.get("abandon")]  # the moves the type writes
    made = {}  # (from, to) -> the first edge that lands a record there
    for e in shape.get("edges") or []:
        for to in e.get("lands") or []:
            if e["from"] and to != e["from"]:
                made.setdefault((e["from"], to), e["id"])
    # a type under another of the organization's takes a parent's move from people by such a row; and a package's rows are what a
    # kind of it moves by, whose workflow has stops inside a state
    kind = len(rt.chain) > 1 or bool(rt.package)
    for t in rows:
        if kind or t["by"] != "workflow" or t["asks"] or t["requires"] or t["sign"] or t["screen"] or t.get("check") \
                or t.get("stamp") or t.get("writes") or t.get("confirm"):
            continue
        problems += [f"lifecycle.transition to {t['to']!r}: the {wf.id} workflow already moves a record from {f!r} "
                     f"to {t['to']!r} (its edge {made[f, t['to']]}); leave it out"
                     for f in t["from"] if (f, t["to"]) in made]
    # a workflow from before the mark says nothing of it, so there is nothing to disagree with
    finished = set(terminal_states(shape, rt.begins)) if any(s.get("terminal") for s in shape["states"]) else set()
    problems += [f"lifecycle.terminal: {st!r} is a state of the {wf.id} workflow, which does not say that the work is finished "
                 f"there: mark it in the workflow (\"terminal\": true), or leave it out here"
                 for st in lc["terminal"] if finished and st in has - finished and st not in lc["unmarked"]]
    own = rt.bare_lifecycle or lc   # as the type wrote it
    problems += [f"the {wf.id} workflow marks {st!r} {key}, and it is not one of the type's states: a mark is read on the values "
                 f"of its state field" for key in MARK_KEYS for st in marked_states(shape, key) if st not in lc["states"]]
    used = own.get("in_use")
    problems += [f"lifecycle.in_use: {used!r} is in use, and the {wf.id} workflow marks {st!r} in_force: mark the one the type "
                 f"says, or leave the type's out" for st in marked_states(shape, "in_force") if used in has and st != used]
    problems += [f"lifecycle.transition from {st!r}: the {wf.id} workflow puts a record aside there (put_aside), and nothing moves "
                 f"it out" for st in marked_states(shape, "put_aside")
                 if any(st in t["from"] and t["to"] != st and not t.get("abandon") for t in own.get("transition") or [])]
    final = lc.get("final") or []
    problems += [f"edge {e['id']} of the {wf.id} workflow pulls the record back, from one of its states to another: {st!r} is none of them, "
                 f"only a stop of the workflow" for e in shape.get("pull_backs") or [] for st in (e["from"], e["to"]) if st not in lc["states"]]
    for e in ways(shape):  # nothing moves a record out of a final state, its own workflow included, and nobody pulls one back
        if e["from"] in final and any(to != e["from"] for to in e.get("lands") or []):
            problems.append(f"lifecycle.final: the {wf.id} workflow's edge {e['id']} moves a record out of "
                            f"{e['from']!r}, which is final")
        elif e["from"] in lc["gone"]:
            problems.append(f"lifecycle.gone: the {wf.id} workflow's edge {e['id']} moves a record out of {e['from']!r}, where it is "
                            f"put aside: it is restored, not moved")
    for st in lc["states"]:
        if st in final:
            continue
        by = [t["by"] for t in rows if schema.leaves(lc, t, st) and t["to"] != st]
        by += ["workflow" for f, to in made if f == st and to in lc["states"]]
        if by and all(x == "workflow" for x in by) and st not in lc["abandoned"] \
                and not any(e.get("on") == "cancelled" and e["from"] == st for e in shape.get("automation_edges") or []):
            problems.append(f"lifecycle.abandoned: only the {wf.id} workflow moves a record out of {st!r}; say where "
                            f"it goes if that work is cancelled (\"{st}\" itself if it stays)")
    return problems


# kind -> (collection, id field, noun). Workflows and blocks are in the same table of kinds (Hub.KINDS). A view is a record
# (``nova/view_records.py``): it is read here by the text made of it, and written there; ``view_versions`` is what there was before.
DEFINITIONS = {
    "type": ("type_versions", "type_id", "record type"),
    "view": ("view_versions", "view_id", "view"),
    "screen": ("screen_versions", "screen_id", "screen"),
    "skill": ("skill_versions", "skill_id", "skill"),
    "gate": ("gate_versions", "gate_id", "gate"),
    "settings": ("settings_versions", "settings_id", "settings page"),   # a form of settings made here (nova/settings_forms.py)
    "setup": ("setup_versions", "setup_id", "workflow"),   # Setup's own, of which there is one (nova/setup_flow.py)
}


def said(f: dict, v, hub=None):
    """A field's value as a record's title and its headline facts say it: a choice by its words where the field
    gives them (``labels``, or a provider's), several joined with commas; with ``hub``, a reference by the title of
    what it points at and a member by their name (never ``Instrument/d6bcb7704305``); anything else as it is."""
    if v in (None, ""):
        return v
    if hub is not None and f["type"] in ("reference", "member"):
        if isinstance(v, list):
            return ", ".join(w for w in (_named(hub, f, x) for x in v) if w)
        return _named(hub, f, v)
    if f["type"] != "choice" or not f.get("labels"):
        return v
    if isinstance(v, list):
        return ", ".join(schema.choice_words(f, x) for x in v if x not in (None, ""))
    return schema.choice_words(f, v)


_naming = threading.local()

# what a title says of a record it refers to when the reader may not read that record (as the pages say it elsewhere)
NOT_READABLE = "a record you may not read"

# a "reader" that may be told every title: for what is only a key to match by (the title index), never shown to anyone
ALL_READERS = {"id": "*everyone", "name": "everyone", "kind": "automation"}


def _named(hub, f: dict, v) -> str:
    """The words for one reference or member value: what it points at is named by its own short title (so a title
    that names a record that names the first does not go round: the second time round, the reference stays as is)."""
    ref = schema.ref_of(v) if f["type"] == "reference" else None
    if f["type"] == "reference" and not ref:
        return "" if v in (None, "") else str(v)
    mid = str(v.get("reference") if isinstance(v, dict) else v)
    try:
        if f["type"] == "member" or (ref and ref.partition("/")[0] in hub.member_types()):
            return hub.member(mid.removeprefix("member:").rpartition("/")[2])["name"]
        t, _, rid = ref.partition("/")
        busy = _naming.__dict__.setdefault("busy", set())
        if ref in busy or not rid or hub.record_type_for_reading(t) is None:
            return ref
        top = not busy  # only a name worked out from the top is kept for the request (a cycle's inner one is cut short)
        known = hub._title_memo_get(ref) if top else None
        if known is not None:
            return known
        busy.add(ref)
        try:
            rec = hub.records.read(t, rid)
            if rec and not hub.reader_may_name(rec):  # the title of what the reader may not read is not theirs to be told
                text = NOT_READABLE
            else:
                text = (hub.short_title(rec) if rec else "") or ref
        finally:
            busy.discard(ref)
        if top:
            hub._title_memo_put(ref, text)
        return text
    except Exception:  # noqa: BLE001 - gone or unreadable: as it is written
        return mid if f["type"] == "member" else (ref or mid)


class _KeptOfDefinitions:
    """An attribute of the hub that holds what was worked out from the definitions in force, or what runs beside them (the
    organization with its modules, ``pack``, and what is known of those). Every thread of the process
    shares it, but a thread that has others than those (``CatalogMixin._definitions_apart``: it tries texts nobody has
    approved, or its approval is not committed yet) has its own for as long as it does: no other thread reads what comes
    of them, and none of it is there afterwards unless they came into force.

    A request goes on with the set there was when it began (``CatalogMixin.definitions_read_once``), as it does with the rows it
    has read: when a change puts another in its place meanwhile, what the request works out from its own rows is not put into the
    new one, where every other thread would read it."""

    def __init__(self, own=lambda hub, value: value, stays: bool = True):
        """``own(hub, value)``: what a change begins with in place of what every thread has, for it to alter. ``stays``: a change
        that is committed puts its own in place for every thread (else it was the change's alone: ``_upgrading``)."""
        self.own, self.stays = own, stays

    def __set_name__(self, owner, name):
        self.name = name

    @staticmethod
    def _apart(hub) -> dict | None:
        return getattr(hub.__dict__.get("_trial"), "kept", None)

    @staticmethod
    def _of_request(hub) -> dict | None:
        return getattr(hub.__dict__.get("_once"), "kept", None)

    @staticmethod
    def _of_all(hub) -> dict:
        """What every thread has. A change puts another dict in its place, whole (``CatalogMixin._takes_the_place``), so a
        request that begins meanwhile takes the old set or the new, never some of each."""
        return hub.__dict__.setdefault("_kept_for_all", {})

    def __get__(self, hub, owner=None):
        if hub is None:
            return self
        held = self._apart(hub)
        if held is None and (held := self._of_request(hub)) is None:
            held = self._of_all(hub)
        try:
            return held[self.name]
        except KeyError:
            if not self.stays:
                return None
            raise AttributeError(self.name) from None

    def __set__(self, hub, value) -> None:
        apart = self._apart(hub)
        if apart is not None:
            apart[self.name] = value
            return
        if (mine := self._of_request(hub)) is not None:  # the request that makes the change goes on with what it made
            mine[self.name] = value
        self._of_all(hub)[self.name] = value


class CatalogMixin:
    """Mixed into Hub. Expects ``self.db``, ``self.pack``, ``self.track`` and the change-control helpers."""

    # ------------------------------------------------------------------ cache
    _defs = _KeptOfDefinitions(lambda hub, v: dict(v))          # what was read and worked out, by what it was made from
    _sealed_ok = _KeptOfDefinitions(lambda hub, v: set(v))      # the versions found to be as the track sealed them
    broken_types = _KeptOfDefinitions(lambda hub, v: dict(v))   # the types that cannot be read, and why
    restrictions = _KeptOfDefinitions(lambda hub, v: Restrictions(hub))   # what a subject's directives withhold, read by the types in force
    pack = _KeptOfDefinitions(lambda hub, v: forked(v) if isinstance(v, Pack) else v)   # the organization as it runs: its overlay and its modules
    module_problems = _KeptOfDefinitions(lambda hub, v: dict(v))      # what of them does not run, and why
    connector_problems = _KeptOfDefinitions(lambda hub, v: dict(v))
    _module_seq = _KeptOfDefinitions(lambda hub, v: dict(v))          # the sealed event each module that runs came from
    pack_problem = _KeptOfDefinitions()     # why the overlay's code does not run
    pack_warnings = _KeptOfDefinitions()    # told to owners; never a problem: the pack is in force and runs
    _modules_seen = _KeptOfDefinitions()    # what the database said of what runs when it was opened (``Hub._modules_mark``)
    _places = _KeptOfDefinitions(stays=False)      # while the organization is opened: where each module in force is read from
    _upgrading = _KeptOfDefinitions(stays=False)   # an upgrade of the records is writing: the rules for people do not hold it up
    _in_step = _KeptOfDefinitions(stays=False)     # what an upgrade does to the records is part of this change (``upgrades.one_step``)
    _coming = _KeptOfDefinitions(stays=False)      # the overlay being upgraded to: its types are checked before its workflows are in
    _handing = _KeptOfDefinitions(stays=False)     # the hand-over the modules being put in take definitions by
    KEPT = {k: v for k, v in list(vars().items()) if isinstance(v, _KeptOfDefinitions)}
    _defs_seen: dict | None = None        # the counters they were worked out under (``_definitions_mark``)

    def _defs_reset(self) -> None:
        """What is kept of the definitions is worked out anew. A transaction that changes them is made in
        ``_definitions_change``, so that this is about the one thread's own set until it is committed, and the steps such a
        change is made of (a version put into force or retired, a module's part put in) call it as they are. What calls it
        with no transaction open needs no set of its own: a hub that opens serves nobody yet; ``sync_modules`` takes up what
        another process has committed; and where the running organization (``pack``) is changed after a commit, or put back
        after a change that failed, every thread is to read it anew."""
        apart = _KeptOfDefinitions._apart(self) is not None
        if not apart:
            self.db.steps_read_anew()  # first: what a step under way in another thread works out next is from the rows as they are
        self._defs = {}
        self._request_forgets()
        self._directives_reset()
        if not apart:   # (of modules that are not in force yet, none edits a file)
            hooks.editor_follows(self)

    def _as_it_runs(self, **to) -> None:
        """The organization as it runs with these of its tables in place of what it had, for every thread at once: a page
        under way keeps the one it began with."""
        with self.db.lock:
            new = forked(_KeptOfDefinitions._of_all(self)["pack"])
            for name, value in to.items():
                setattr(new, name, value)
            self.pack = new

    def _directives_reset(self) -> None:
        """A subject's directives are read anew. Another object, not this one emptied: one a thread is filling as this is
        called would be filled with what was so before."""
        if hasattr(self, "restrictions"):
            self.restrictions = Restrictions(self)

    def _directives_changed(self) -> None:
        """A directive was written: in force at once in this process. Where the transaction it was written in is undone, they are read
        anew once more, for what was read in it is not so."""
        self.db.surviving(self._directives_reset)

    def _worked_out(self, key: tuple, work):
        """``work()``, kept with the definitions in force until one changes. It goes with those that were in force when it was
        begun: a change meanwhile puts others in their place, and what comes of the ones before is not kept with them."""
        defs = self._defs
        got = defs.get(key, defs)
        if got is defs:
            got = defs[key] = work()
        return got

    @staticmethod
    def _definitions_mark(counters: dict) -> dict:
        """What says that a definition, a group, an access class or a list of who may do what was written: the store's counter
        of every collection it keeps for the process, which every write raises in its own transaction, whichever process makes
        it and whatever for. All of them, so that a new one is minded without being named here; not the settings, which are
        written all day (the clock's places) and name no definition."""
        return {coll: count for coll, count in counters.items() if coll != "settings"}

    def _definitions_followed(self) -> dict:
        """Whatever this process worked out from the definitions in force is worked out anew where another one wrote them since
        (what this one changes it minds where it does: ``_definitions_change``, ``_defs_reset``). Asked where a unit of work begins
        (``sync_modules``) and where a transaction does (``_transaction_begun``), so that a write is checked, and what is worked
        out of a record is stored, by the definitions its own transaction sees, however long the work before it took. The store's
        counters, as read here."""
        counters = self.db.write_counters()
        if self._definitions_mark(counters) != self._defs_seen:
            if _KeptOfDefinitions._apart(self) is None:
                self._definitions_anew()
            else:  # the transaction of a change or of a trial has just begun: its own set is worked out from what it finds
                self._sealed_ok, self.broken_types = set(), {}
                self._defs_reset()
        return counters

    def _keeps_its_own(self) -> bool:
        """Whether this thread is in the middle of a change or of a request: it has a set of its own, to the end of that."""
        return _KeptOfDefinitions._apart(self) is not None or _KeptOfDefinitions._of_request(self) is not None

    def _transaction_begun(self) -> None:
        if not self.db.only_reads():  # a page has one set of definitions to its end, whatever it notes down on the way
            self._definitions_followed()

    def _counters_raised(self, raised: dict) -> None:
        """This process wrote what raised these counters: they say nothing of another's."""
        mine = {coll: after for coll, (before, after) in self._definitions_mark(raised).items() if self._defs_seen.get(coll) == before}
        self._defs_seen = {**self._defs_seen, **mine}

    def _definitions_anew(self) -> None:
        with self.db.lock:  # a change made here is whole: its commit, and what it kept in place of what there was
            now = self._definitions_mark(self.db.write_counters())
            if now == self._defs_seen:
                return
            self._sealed_ok, self.broken_types = set(), {}
            self._defs_reset()
            self._defs_seen = now  # last: a thread that finds it so reads what is there

    def _request_forgets(self) -> None:
        """A definition changed in this very request: it reads the database, and works out what its reader reaches, from
        here on."""
        once = self.__dict__.get("_once")
        if once is not None:
            once.rows = once.reach = None

    @contextlib.contextmanager
    def definitions_kept(self):
        """For the length of one request, in this thread: one set of definitions, and one organization with its modules, to its
        end (``_KeptOfDefinitions``), whatever another thread puts in their place meanwhile. A change this request makes itself
        is its own from there on."""
        once = self.__dict__.setdefault("_once", threading.local())
        around = getattr(once, "kept", None)
        if around is None:
            once.kept = dict(_KeptOfDefinitions._of_all(self))
        try:
            yield
        finally:
            once.kept = around

    @contextlib.contextmanager
    def definitions_read_once(self, request: bool = False):
        """For the length of one request, in this thread: a definition's row (a type's, a workflow's) is read from the
        database once and kept, not once for every record, notice and menu entry a page names. A page that names
        a hundred records asked the database for the same few rows thousands of times. Only the rows are kept, and
        only in the thread that asked; what is parsed from them is kept as always (``_defs``, by the row's text). Each
        request starts from the database as it is then, so a change made elsewhere is in force for the next one;
        a change made in this request (``_defs_reset``) ends the keeping for the rest of it. What is worked out from the rows
        goes with them: the request has one set of definitions to its end (``_KeptOfDefinitions``).

        ``request``: a request of the web server's, which begins for no one in particular (``read_as``). Anything else that reads much at once is
        a part of what it is done for, and goes on for its reader (``reading_as``: a tool's answer)."""
        once = self.__dict__.setdefault("_once", threading.local())
        if getattr(once, "rows", None) is not None:  # already inside one
            yield
            return
        reader = None if request else getattr(once, "reader", None)
        once.rows = {}
        once.reader, once.titles, once.reach, once.running = reader, {}, None, {}  # who the page is for (``read_as``), what it named, the runs it asked of
        try:
            with self.definitions_kept():
                yield
        finally:
            once.rows = None
            once.reader, once.titles, once.reach, once.running = reader, None, None, None

    def read_as(self, member: dict | None) -> None:
        """The request in this thread is for ``member``: a title that names another record (a reference in its
        template) says that record's title only if ``member`` may read it (``reader_may_name``). Called once the
        request knows who it is for; ``definitions_read_once`` forgets it at the request's end. Until it is
        called, and for any work no request is making, the reader is no one in particular: only what is open to every
        reader is named."""
        once = self.__dict__.setdefault("_once", threading.local())
        once.reader, once.titles, once.reach = (member,), ({} if getattr(once, "rows", None) is not None else None), None

    @contextlib.contextmanager
    def reading_as(self, member: dict | None):
        """For the length of the block, in this thread, titles are for ``member`` (``read_as``): the one a notice, an
        agent's prompt or an email is made for, wherever no web request is making it. ``None``: no one in particular,
        who reaches only what is open to every reader (the words a title keeps for text that many people read).
        Already reading as that member, it changes nothing (what the request kept of their reach and of the titles it
        named stays)."""
        once = self.__dict__.setdefault("_once", threading.local())
        now = getattr(once, "reader", None)
        if (now[0] if now else None) is member or (
                member is not None and now and now[0] is not None and now[0].get("id") == member.get("id")):
            yield
            return
        before = self._reader_kept()
        self.read_as(member)
        try:
            yield
        finally:
            self._reader_back(before)

    def _reader_kept(self) -> tuple:
        """Who this thread reads as, and what it kept for them: to read as someone else for a while, and give it back."""
        once = self.__dict__.setdefault("_once", threading.local())
        return tuple(getattr(once, k, None) for k in ("reader", "titles", "reach", "wrote"))

    def _reader_back(self, before: tuple) -> None:
        """The reader of before (``_reader_kept``), with what was kept for them, unless a record, a member or a group was written
        meanwhile: what they reach may be another thing since."""
        once = self._once
        once.reader, once.titles, once.reach, wrote = before
        if getattr(once, "wrote", None) != wrote:
            once.titles, once.reach = (None if once.titles is None else {}), None

    def reader_now(self) -> dict | None:
        """Who this thread reads for (``read_as``), or None: no one in particular, or no request is being made."""
        who = getattr(self.__dict__.get("_once"), "reader", None)
        return who[0] if who else None

    def reader_may_name(self, rec: dict) -> bool:
        """Whether the reader this request is for (``read_as``; else no one in particular, who reaches only what is
        open) may be told the title of ``rec``: the type's data class is theirs to read, the record is in their
        reach (a space they are in) and no directive of its subject withholds it from them."""
        once = self.__dict__.get("_once")
        who = getattr(once, "reader", None)
        member = who[0] if who else None
        if member is ALL_READERS:
            return True
        t = rec.get("resourceType") or ""
        if member is not None and not self.may_read(member, t):
            return False
        reach = getattr(once, "reach", None) if who else None
        if reach is None or reach.here != acting.here():
            reach = self.reach(member)
            if who:
                once.reach = reach
        if reach.keeps_from(rec):
            return False
        ref = f"{t}/{rec.get('id')}"
        return not (hasattr(self, "restrictions") and self.kept_from(member, ref, reach=reach))

    def _reach_now(self, member: dict | None):
        """What ``member`` may reach (``Hub.reach``): the one this request keeps for its reader (``read_as``), when it is for them, so
        a page that asks of a hundred records reads their spaces once. A write to a record, a member or who is in a group ends the
        keeping (``_definition_written``). Outside a request, and for anyone else, a new one each time."""
        once = self.__dict__.get("_once")
        who = getattr(once, "reader", None)
        if getattr(once, "rows", None) is None or not who or not isinstance(who[0], dict) or member is None \
                or who[0].get("id") != member.get("id"):
            return self.reach(member)
        if getattr(once, "reach", None) is None or once.reach.here != acting.here():
            once.reach = self.reach(who[0])
        return once.reach

    def _unnamed_to_model(self, rec: dict) -> bool:
        """Whether the reader is a person a model acts for and ``rec`` is one the model may not be told of. Words kept
        for everyone (``reading_as(None)``) and the title index (``ALL_READERS``) are not a model's."""
        who = getattr(self.__dict__.get("_once"), "reader", None)
        member = who[0] if who else None
        if member is None or member is ALL_READERS or not acting.client_for(member.get("id")):
            return False
        return not self.reader_may_name(rec)

    def _title_memo_get(self, ref: str) -> str | None:
        once = self.__dict__.get("_once")
        titles = getattr(once, "titles", None) if once is not None and getattr(once, "rows", None) is not None else None
        return None if titles is None else titles.get(ref)

    def _title_memo_put(self, ref: str, text: str) -> None:
        once = self.__dict__.get("_once")
        titles = getattr(once, "titles", None) if once is not None and getattr(once, "rows", None) is not None else None
        if titles is not None:
            titles[ref] = text

    def _definition_written(self, coll: str) -> None:
        """A definition's table was written, or a write to it put back, by the thread that is in a request: what it kept
        of the rows is no longer so, and it reads the database from here on."""
        once = self.__dict__.get("_once")
        reached = coll in ("records", "members", "tuples")   # what the request named of other records, and what it reached, may be stale
        if once is not None and reached:
            once.wrote = (getattr(once, "wrote", None) or 0) + 1   # (``_reader_back``)
        if once is not None and getattr(once, "rows", None) is not None:
            if coll in ("roles", "data_classes"):  # the ones made under Settings (``_made_rows``): read again
                once.rows = None
            if reached:
                once.titles, once.reach = {}, None
                for k in [k for k in once.rows if k[0] in ("views", "limits")]:   # and the views, which are records, and what stands beside them
                    once.rows.pop(k, None)
            if coll == "runs":  # a run began or ended: the version a record's run is on is read again
                once.running = {}
            if coll in {t for t, _ in self.KINDS.values()}:
                once.rows = None

    @contextlib.contextmanager
    def _rows_for_a_walk(self):
        """For the length of one walk over the definitions each row is read once, where no request keeps them (outside one, and in
        one that has changed a definition). Only the rows: who is reading, and what was kept for them, are as they were after it."""
        once = self.__dict__.setdefault("_once", threading.local())
        if getattr(once, "rows", None) is not None:
            yield
            return
        reach, once.rows = getattr(once, "reach", None), {}
        try:
            yield
        finally:
            once.rows, once.reach = None, reach

    def _row_once(self, key: tuple, read):
        """``read()``'s answer, kept for the request (``definitions_read_once``); a copy each time, so what a caller
        does to it is its own."""
        once = self.__dict__.get("_once")
        rows = getattr(once, "rows", None) if once is not None else None
        if rows is None:
            return read()
        if key not in rows:
            rows[key] = read()
        got = rows[key]
        return dict(got) if isinstance(got, dict) else list(got) if isinstance(got, list) else got  # (a row's parts: nobody changes them)

    def _row_kept(self, key: tuple):
        """What the request keeps for ``key`` (:meth:`_row_once`), or None: nothing was read for it."""
        return (getattr(self.__dict__.get("_once"), "rows", None) or {}).get(key)

    def _sha(self, text: str) -> str:
        """The SHA-256 of a definition's text, kept by the text (a page reads the same few definitions thousands of times,
        each time to find what it parsed to)."""
        shas = self.__dict__.setdefault("_shas", {})
        got = shas.get(text)
        if got is None:
            if len(shas) > 256:
                shas.clear()
            got = shas[text] = hashlib.sha256(text.encode()).hexdigest()
        return got

    def _def_row(self, kind: str, did: str, version: int | None = None) -> dict | None:
        if kind == "view":
            return self._view_row(did, version)
        table, col, _ = DEFINITIONS[kind]
        if version is None:
            return self._row_once(("row", kind, did), lambda: self.db[table].find_one({col: did, "status": "active"}))
        return self._row_once(("row", kind, did, version), lambda: self.db[table].find_one({col: did, "version": version}))

    def _type_numbers(self) -> dict:
        """The organization's patterns for the number series of the types its modules bring (``[types.<Id>] number``)."""
        return getattr(self.pack, "type_numbers", None) or {}

    def _def_parse(self, kind: str, source: str, catalog=None, retired: bool = False):
        if kind == "type":  # under one of the hub's types: that type as in force (checked when it was approved)
            parent = None if catalog is not None else self._parent_read(source, retired=retired)
            return schema.parse(source, catalog, parent=parent, numbers=self._type_numbers())
        if kind == "view":
            return viewmod.parse(source, catalog)
        if kind == "gate":
            return gates.parse(source, catalog)
        if kind == "screen":
            return screensmod.parse(source, catalog)
        if kind == settings_forms.KIND:
            return settings_forms.parse(source, catalog)
        if kind == setup_flow.KIND:
            return setup_flow.parse(source, catalog)
        return parse_skill(source)

    def _written_type(self, tid: str) -> schema.RecordType | None:
        """The type ``tid`` as written, without any workflow's moves, with the workflow it follows. This is the one way to ask
        which workflow a type as written has: its text may name none and the usual one be its own (``workflow_says.applied``,
        which does the same for a text read elsewhere)."""
        rt = self._def_get("type", tid)
        return workflow_says.signatures_lent(self, workflow_says.applied(self, rt)) if rt is not None else None

    def _def_get(self, kind: str, did: str, version: int | None = None):
        return self._def_of_row(kind, self._def_row(kind, did, version))

    def _def_of_row(self, kind: str, row: dict | None):
        if not row:
            return None
        did, sha = row[DEFINITIONS[kind][1]], self._sha(row["source"])
        how = {"retired": True} if row["status"] == "retired" else {}
        parent = self._parent_read(row["source"], did, **how) if kind == "type" else None
        key = (kind, did, row["version"], sha) + ((parent.chain,) if parent is not None else ())
        if kind == "type" and did in self._type_numbers():
            key += (self._type_numbers()[did],)
        if kind == "view":   # where it is isn't in its text
            key += (row.get("record"), row.get("space"), row.get("tab"))
        defs = self._defs  # a change elsewhere empties it for the next read: this one finishes with what it had
        if key not in defs:
            if row["status"] in ("active", "retired") and not row.get("record"):
                self._require_sealed(kind, row)
            if kind == "type":  # its chain: itself, then its parent's (whose new version makes it anew)
                d = self._type_parsed(key, row["source"], ((did, row["version"], sha),) + (parent.chain if parent is not None else ()), how)
            else:
                d = self._def_parse(kind, self.as_in_space(row["source"], row.get("space")) if kind == "view" else row["source"])
            if kind == "view":
                d.source = row["source"]
                d.ref, d.space, d.tab, d.version = row.get("record") or "", row.get("space"), row.get("tab"), row["version"]
            defs[key] = d
        return defs[key]

    def _type_parsed(self, key: tuple, source: str, chain: tuple, how: dict) -> schema.RecordType:
        """A stored type read from its text, kept by what it was made of (``_types_parsed``) while other definitions change: its row
        (``key``) and, under a type of the hub's, all of that type as it is read now (what a workflow or a provider says of it is
        not in its text). Kept as bytes, so each set of definitions gets an object of its own and nothing done to one reaches
        what is kept. Whether the row may run is not asked here (``_def_of_row``)."""
        parent = self._parent_read(source, **how)
        if parent is not None:
            key += (hashlib.sha256(repr(parent).encode()).digest(),)
        parsed = self.__dict__.setdefault("_types_parsed", {})
        if (got := parsed.get(key)) is not None:
            return pickle.loads(got)
        rt = self._def_parse("type", source, **how)
        rt.chain = chain
        if len(parsed) > 1000:
            parsed.clear()
        parsed[key] = pickle.dumps(rt, pickle.HIGHEST_PROTOCOL)
        return rt

    def _extends_of(self, source: str) -> str | None:
        """What a type's text says it extends (read before the type is: its parent is read first)."""
        def work():
            try:
                ext = remarks.loads(source).get("extends")
            except remarks.TextError:
                ext = None
            return ext if isinstance(ext, str) else None
        return self._worked_out(("extends", self._sha(source)), work)

    def _parent_read(self, source: str, did: str | None = None, retired: bool = False) -> schema.RecordType | None:
        """The type a type's text extends, as in force (for the text of a type that was ``retired``, by its last version when it was
        retired too: the records of both are still read), when that is one of the hub's types (not a core base type);
        None when it extends none of them or that type cannot be read (the parse then says why). A chain that loops
        is never read round: the type met again cannot be read. What is being read is kept per thread: a request reading
        a type's parent is no reason for another, reading the same one, to find it unreadable."""
        ext = self._extends_of(source)
        if not ext or ext in schema.bases():
            return None
        resolving = self.__dict__.setdefault("_resolving", threading.local()).__dict__.setdefault("types", set())
        if ext in resolving or ext == did:
            return None
        resolving.add(ext)
        try:
            return self.record_type_for_reading(ext) if retired else self.record_type(ext)
        finally:
            resolving.discard(ext)

    def type_parent(self, ext: str, child: str) -> tuple[schema.RecordType | None, str | None]:
        """The type ``child`` extends, as in force, and None with why when it cannot: there is no such type, the
        chain would loop or would run through more than ``schema.MAX_CHAIN`` types counting from Record, or that type
        cannot be read."""
        chain, t = [child], ext
        while t is not None and t not in schema.bases():
            if t in chain:
                return None, f"extends: {child} would be under itself ({' → '.join([*chain, t])})"
            chain.append(t)
            if len(chain) > schema.MAX_CHAIN:
                return None, (f"extends: a chain runs through at most {schema.MAX_CHAIN} types, and "
                              f"{' → '.join(chain)} ... is longer")
            row = self._def_row("type", t)
            if row is None:
                return None, (f"extends: there is no record type {t!r}" if t == ext else
                              f"extends: {chain[-2]}, which it is under, extends {t!r}, which is not a record type here")
            t = self._extends_of(row["source"])
        if t is not None and t != schema.ROOT and len(chain) + 1 > schema.MAX_CHAIN:  # the core base is one more
            return None, (f"extends: a chain runs through at most {schema.MAX_CHAIN} types counting from "
                          f"{schema.ROOT}, and {' → '.join(chain)} → {t} is longer")
        rt = self.record_type(ext)
        if rt is None:
            why = getattr(self, "broken_types", {}).get(ext)
            return None, f"extends: {ext} cannot be read" + (f" ({why})" if why else "")
        return rt, None

    def _def_ids(self, kind: str, statuses=("active",)) -> list[str]:
        if kind == "view":   # the whole organization's own: a space's are asked for by the space (``views_of_space``)
            return list(self._own_view_rows())
        table, col, _ = DEFINITIONS[kind]
        return self.db[table].distinct(col, {"status": {"$in": list(statuses)}})

    def _ever_defined(self, kind: str, did: str) -> bool:
        table, col, _ = DEFINITIONS[kind]
        return self.db[table].exists({col: did, "status": {"$in": ["active", "retired"]}}) \
            or kind == "view" and self.view_type() is not None and self.records.read(self.view_type(), did) is not None

    # ------------------------------------------------------------------ record types
    def record_type(self, tid: str, version: int | None = None) -> schema.RecordType | None:
        """The record type the organization uses now. A type a pack names in a data class but ships no schema for is
        permissive (any keys). A type that was retired is gone: its records can be read, not written. A type stored
        before a check that now refuses it is treated as absent (no page fails on it) and named on the record types
        page, until a fixed version is proposed and approved."""
        def read():
            rt = self._record_type_of(tid, version, self._def_row("type", tid, version),
                                      lambda: self._ever_defined("type", tid))
            if rt is None and version is None and tid in self.type_renames():
                return self.record_type(self.type_renames()[tid])  # a module renamed it: what still says the old id means this
            return rt
        if self._choices_asked():   # read without its lists, for a provider that is working one out: not what the request goes on with
            return read()
        return self._row_once(("record type", tid, version), read)   # a page asks for the same type many times: once a request

    def _record_type_of(self, tid: str, version: int | None, row: dict | None, ever_defined, used: bool = True):
        """``record_type`` from the type's row as read (active, or the version asked for) and whether it was ever
        defined (asked only when there is no row): ``record_types`` reads every type's row at once. ``used``: False for a
        caller that asks only what the type's own text says (``_types_by_name``)."""
        try:
            rt = self._def_of_row("type", row)
        except DefinitionError as exc:
            if not hasattr(self, "broken_types"):
                self.broken_types = {}
            self.broken_types[tid] = str(exc)
            return None
        if rt is not None:  # read now: whatever was said of it before is no longer so
            getattr(self, "broken_types", {}).pop(tid, None)
        if rt is not None:   # (what a workflow says of a type holds for every walk: who makes its records, as in ``kept_in_spaces``)
            rt = self._as_used(rt, row) if used else workflow_says.with_it(self, workflow_says.signatures_lent(self, workflow_says.applied(self, rt)))
        if rt is not None or version is not None:
            return rt
        if ever_defined():
            return None
        dc = self.pack.class_of(tid) if self.pack else None
        if not dc:
            return None
        return self._worked_out(("type", tid, "permissive", dc),
                                lambda: schema.permissive(tid, dc, (self.pack.record_labels or {}).get(tid)))

    def _as_used(self, rt, row: dict | None):
        """A type as read from its text, with what the organization has beside it: its workflow's moves and words, and the
        choices a provider gives. ``row``: the stored version it was read from (None: text that is not stored)."""
        rt = workflow_says.signatures_lent(self, workflow_says.applied(self, rt))
        if rt.workflow:
            rt = self._with_workflow_moves(rt, row)
        rt = workflow_says.with_it(self, rt)
        if self._worked_out(("lists provided", id(rt)),   # (the type is kept beside it: its id is never another's)
                            lambda: (rt, any(c.get("choices_from") for f in rt.fields for c in (f, *f.get("columns", ())))))[1]:
            rt = self._with_provided_choices(rt)
        return self._asking(rt)

    def draft_type(self, source: str) -> schema.RecordType:
        """The record type a text would be if it were in force, for a page that shows it (a proposed version, an unsaved
        change): under its parent, its workflow and its providers as they are now. Nothing is stored, and a text that cannot be
        read raises DefinitionError and marks no type as broken (``record_type(id, version)`` would). It is read, not
        checked against the organization (``check_definition``). ``source``: the whole text, with what modules added
        (``with_module_additions``)."""
        parent = self._parent_read(source)
        key = ("draft type", self._sha(source), parent.chain if parent is not None else ())
        defs = self._defs  # a change elsewhere empties it for the next read: this one finishes with what it had
        if key not in defs:
            rt = self._def_parse("type", source)
            # its chain as a stored version's is (``_def_of_row``), from the text: what is kept by it (its workflow's moves) is
            # this text's alone, never another draft's or the version in force's
            rt.chain = ((rt.id, "draft", self._sha(source)),) + (parent.chain if parent is not None else ())
            defs[key] = rt
        return self._as_used(defs[key], None)

    def _own_workflow(self, rt):
        """The workflow a type names (``workflow``), as its version in force reads (or the version a record's run
        finishes on, when ``rt`` has that one: ``on_version``), when that workflow is about this type; else None (the
        type names none, none is in force, it cannot be read, or it is about another type)."""
        if not rt.workflow:
            return None
        wf = self._active_workflow(rt.workflow["id"], rt.on_version)
        return wf if wf is not None and wf.record and rt.is_a(wf.record) else None

    def _active_workflow(self, wid: str, version: int | None = None):
        """The workflow ``wid`` as its version in force reads (or as ``version`` reads, in force or not), or None (none
        is in force, or it cannot be read)."""
        if version is None and (source := specifications.proposed().get(wid)):   # (never in force: see there)
            from . import workflows as wfmod
            return self._with_takers(wfmod.parse(source, after=True))
        if version is None:
            wrow = self._row_once(("workflow row", wid), lambda: self.db.workflow_versions.find_one(
                {"workflow_id": wid, "status": "active"}, fields=["_id", "version", "source", "status", "moves_after"]))
        else:
            wrow = self._row_once(("workflow row", wid, version), lambda: self.db.workflow_versions.find_one(
                {"workflow_id": wid, "version": version}, fields=["_id", "version", "source", "status", "moves_after"]))
        if not wrow:
            return None
        def work():
            try:
                from . import workflows as wfmod
                return self._with_takers(wfmod.parse(wrow["source"], after=wfmod.moves_after(wrow)))
            except Exception:  # noqa: BLE001 - an unreadable workflow is named on its own page; the type stands
                return None
        return self._worked_out(("own workflow", wrow["_id"], self._sha(wrow["source"]), wrow.get("status"), wrow.get("moves_after")), work)

    def type_for(self, rt, rec: dict | None):
        """``rt`` as ``rec`` has it: with the moves of the workflow this record follows (the one it carries from when it
        was made, ``meta.workflow``; else the one its type names), read as any type's are (``_with_workflow_moves``,
        cached by workflow). A record that has a run of its workflow under way has the moves of the version that run
        started on, not the one in force now (``_on_run_version``): it finishes as it began. A record that follows the
        workflow its type names, or no record, gives ``rt`` itself."""
        rt = self._on_run_version(self._as_followed(rt, rec), rec)
        return self._asking(rt, rec) if rec and (self._asks_by_condition(rt) or self._asks_by_space(rt)) else rt

    def _as_followed(self, rt, rec: dict | None):
        """``rt`` with the workflow ``rec`` follows in place of the one it names; ``rt`` where that is the same. A record in a state that
        the version in force no longer has is read by the last version that had it (``_state_left``)."""
        if not rec:
            return rt
        if rt.as_named and not rec.get("id") and not (rec.get("meta") or {}).get("workflow"):
            return rt  # what is being made has no workflow written on it yet: it is read as whoever asks already chose
        rt = rt.as_named or rt
        w, wid = rt.workflow or {}, (rec.get("meta") or {}).get("workflow")
        if not wid or wid == w.get("id"):
            if not rt.states_by:
                return rt
            wid = w["id"]
        now = self._active_workflow(wid)
        kept = self._state_left(rt, wid, now, rec)   # else the last version of one that was taken away, where the record has its states
        if kept is None and wid == w.get("id") or kept == 0:
            return rt
        if now is None and not w.get("from") and not self._walked_by(wid, rt, rec):
            kept = self._states_kept(rt, wid, rec)
            if kept is None:
                return rt  # a module or an overlay took it away, and no work of it is left: the record follows its type's

        def work():  # the type it was made from is kept beside it: its id is never another's
            wf = self._active_workflow(wid, kept)
            base = self._as_before(_as_written(rt), wf)
            base.as_named, base.on_version = rt, kept
            # one its scope chose starts as the type says of its default; one the type named before, as it said of it then
            said = w if w.get("from") else self._said_of_workflow(rt, wid)
            base.workflow = {"when": None, **said, "id": wid, "default": w.get("id")}
            if wf is not None and kept is None and self._held_before(base, wf):
                base.workflow["before"] = True
            if wf is not None and takes_states(base, wf):
                base.workflow = {"when": None, "id": wid, "default": w.get("id")}   # (a ``when`` of the type's reads its states)
            return rt, self._with_workflow_moves(base, None)
        # anew for a new version of the workflow
        return self._asking(self._worked_out(("type for", id(rt), wid, self._sha(now.source) if now else None, now.moves_order() if now else None, kept), work)[1])

    def _state_left(self, rt, wid: str, now, rec: dict) -> int | None:
        """For a record under a workflow with states of its own (``takes_states``) whose version in force, ``now``, has not the state the
        record is in: the newest version before it by which the record is in that state, so that it keeps the state and what was said of it,
        a lock included, until somebody moves it or says where such records go. 0 where only the type itself has the state. None where
        the state is one of ``now``'s, or the record is not kept yet, or a run of the workflow is under way on it (which has its version)."""
        st = schema.first(rec, (rt.lifecycle or {}).get("path", schema.STATE_KEY))
        if st is None or now is None or not (rec.get("meta") or {}).get("versionId") or any(x["id"] == st for x in now.shape.get("states") or []):
            return None
        base = self._as_before(_as_written(rt), now)
        base.workflow = {"when": None, "id": wid, "default": None if wid == (rt.workflow or {}).get("id") else (rt.workflow or {}).get("id")}
        if not takes_states(base, now) or self._held_before(base, now) or self._walked_by(wid, rt, rec):
            return None
        listed = st in ((base.lifecycle or {}).get("states") or ())

        def newest():
            for row in self.db.workflow_versions.find({"workflow_id": wid, "status": "retired"}, sort=[("version", DESC)], fields=["version"]):
                wf = self._active_workflow(wid, row["version"])
                if wf is not None and (any(x["id"] == st for x in (wf.shape or {}).get("states") or []) or listed and not takes_states(base, wf)):
                    return row["version"]
            return 0 if listed else None
        return self._worked_out(("state left", id(rt), wid, st), newest)

    def _held_before(self, rt, wf) -> bool:
        """Whether the type's own states go on holding the records of ``wf``, a workflow with others: the type, or one above it, named it in
        a version that was in force, and it leaves unsaid what the type says of a state of both (``unsaid_marks``). No record is let
        out of a lock by a change of its type alone."""
        return takes_states(rt, wf) and bool(rt.lifecycle and unsaid_marks(rt, wf)) and self._named_before(rt, wf.id)

    def _named_before(self, rt, wid: str) -> bool:
        """Whether a version of the type, or of one above it, that was in force named the workflow ``wid`` as its own. One whose text
        can't be read may have: the stricter answer."""
        return bool({wid, None} & self._workflows_named((rt.id, *rt.ancestors))) or workflow_says.ever_usual(self, rt, wid)

    def _workflows_named(self, tids) -> set:
        """The workflows that any version in force so far of these types named (None: one that can't be read), kept with the definitions
        in force until one changes. Those not known yet are read together."""
        defs, key = self._defs, "workflows named"
        if left := [t for t in dict.fromkeys(tids) if (key, t) not in defs]:
            named = {t: set() for t in left}
            for row in self.db.type_versions.find({"type_id": {"$in": left}, "status": {"$in": ["active", "retired"]}}):
                try:
                    if self._old_unsealed("type", row):
                        named[row["type_id"]].add(None)
                        continue
                    said = remarks.loads(row["source"]).get("workflow")
                    named[row["type_id"]].add(said.get("id") if isinstance(said, dict) else said or "")
                except (DefinitionError, remarks.TextError):
                    named[row["type_id"]].add(None)
            defs.update({(key, t): got for t, got in named.items()})
        return set().union(*(defs[key, t] for t in tids))

    def _states_kept(self, rt, wid: str, rec: dict) -> int | None:
        """For a record whose workflow is no longer in force: the last version of it that was, where the record is in a state that
        only that workflow has (``takes_states``). It keeps that state and what the workflow says of it, a lock included; the type's
        rules are not put on a state that is not the type's."""
        st = schema.first(rec, (rt.lifecycle or {}).get("path", schema.STATE_KEY))
        if st is None or st in rt.states():
            return None
        row = self.db.workflow_versions.find_one({"workflow_id": wid, "status": "retired"}, sort=[("version", DESC)],
                                                 fields=["version"])
        wf = self._active_workflow(wid, row["version"]) if row else None
        base = self._as_before(_as_written(rt), wf)
        base.workflow = {"when": None, "id": wid, "default": (rt.workflow or {}).get("id")}
        return row["version"] if wf is not None and takes_states(base, wf) else None

    def as_held(self, rt, rec: dict | None):
        """``rt``, or, where the states of ``rec`` are those of another workflow it follows (``takes_states``), the type as ``rec``
        has it: whatever reads by the type of many records what a state of one means (a draft kept from readers) asks here."""
        if rt is None or not rec:
            return rt
        own = self._as_followed(rt, rec)
        return self.type_for(rt, rec) if own is not rt and own.states_by else rt

    def states_by_workflow(self, rt) -> list:
        """The type as records of it have it that carry a workflow with states of its own (``takes_states``), one for each such
        workflow: what a search by state over the type's records looks in besides the type's own."""
        out = []
        for wid in sorted(self.carried_workflows(rt)):
            own = self._as_followed(rt, {"resourceType": rt.id, "meta": {"workflow": wid}})
            if own is not rt and own.states_by:
                out.append(own)
        return out

    def _walked_by(self, wid: str, rt, rec: dict) -> bool:
        """Whether a run of the workflow ``wid`` is under way on the record."""
        return bool(rec.get("id")) and self._running_version(wid, f"{rec.get('resourceType') or rt.id}/{rec['id']}") is not None

    def _said_of_workflow(self, rt, wid: str) -> dict:
        """The ``when`` and ``again`` a type (or one above it) gave the workflow ``wid`` in the newest of its approved
        versions that named it, else in the newest that let a scope record choose, else as the type starts the one it names (a space's
        record specification gave the record this one): a record that goes on with it starts it as it did then."""
        scoped = None
        for tid in (rt.id, *rt.ancestors):
            for row in self._type_history().get(tid, []):
                try:
                    if self._old_unsealed("type", row):
                        continue
                    w = remarks.loads(row["source"]).get("workflow")
                except (DefinitionError, remarks.TextError):
                    continue
                w = w if isinstance(w, dict) else {"id": w}
                said = {k: w[k] for k in ("when", "again") if isinstance(w.get(k), str)}
                if w.get("id") == wid:
                    return said
                if scoped is None and w.get("from"):
                    scoped = said
        if scoped is None and (said := workflow_says.begins_of(self, wid)) is not None:
            return said
        return scoped or {k: w[k] for k in ("when", "again") if isinstance((w := rt.workflow or {}).get(k), str)}

    def _old_unsealed(self, kind: str, row: dict) -> bool:
        """For what reads a definition's earlier versions: whether one is not as it was approved, so that it is left out, which the log
        says. The version in force refuses, as wherever it is read."""
        from .hub import Invalid
        try:
            self._require_sealed(kind, row)
        except Invalid as exc:
            if row.get("status") == "active":
                raise
            logging.getLogger(__name__).warning("%s is not readable, so it is left out: %s", row["_id"], exc)
            return True
        return False

    def _on_run_version(self, rt, rec: dict | None):
        """``rt`` with the moves of the version of its workflow that ``rec``'s run is on, when a run of it is under
        way on a version other than the one in force (an edit, or a retirement, since it began): the record's page,
        its moves and the checks of a move read that version's edges, so a run finishes on the workflow it started
        on. Else ``rt``."""
        w = rt.workflow
        if not w or not rec or not rec.get("id") or not (rt.lifecycle or rt.as_named) or rt.on_version is not None:
            return rt
        wid = w["id"]
        run = self._running_version(wid, f"{rec.get('resourceType') or rt.id}/{rec['id']}")
        if run is None:
            return rt
        run = {"version": run}
        now = self._row_once(("workflow row", wid), lambda: self.db.workflow_versions.find_one(
            {"workflow_id": wid, "status": "active"}, fields=["_id", "version", "source"]))
        if now and now["version"] == run["version"]:
            return rt

        def work():
            base = _as_written(rt)
            base.on_version = run["version"]
            on = self._with_workflow_moves(base, None)
            return rt, self._marked_since(on, rt) if on is not base else rt
        return self._asking(self._worked_out(("type on version", id(rt), run["version"]), work)[1])

    def _marked_since(self, on, rt):
        """The type on an older version of its workflow (``on``). When that version is from before its states said where the work
        is finished (``terminal``), a state the version in force (``rt``'s) has too says it as that one does: a record is not less
        finished than others for having begun on an earlier version."""
        old, now = self._own_workflow(on), self._own_workflow(rt)
        if old is None or now is None or not rt.lifecycle or any(st.get("terminal") for st in old.shape["states"]):
            return on
        import copy
        both = {st["id"] for st in now.shape["states"]}
        theirs, own = rt.lifecycle["terminal"], on.lifecycle["terminal"]
        on = copy.copy(on)   # the one it was made from is kept, and used, without them
        on.lifecycle = {**on.lifecycle, "terminal": [s for s in dict.fromkeys([*theirs, *own]) if s in (theirs if s in both else own)]}
        return on

    def _running_version(self, wid: str, ref: str) -> int | None:
        """The version of workflow ``wid`` the record ``ref``'s running run began on, or None when none is running. In a
        request (``definitions_read_once``) each answer is kept, and a page that names many records asks for them
        together first (``prefetch_run_versions``), so the page's cost does not grow with its rows."""
        once = self.__dict__.get("_once")
        kept = getattr(once, "running", None) if once is not None and getattr(once, "rows", None) is not None else None
        if kept is not None and (wid, ref) in kept:
            return kept[(wid, ref)]
        run = self.db.runs.find_one({"workflow_id": wid, "record": ref, "status": "running"}, fields=["version"])
        version = run["version"] if run else None
        if kept is not None:
            kept[(wid, ref)] = version
        return version

    def prefetch_run_versions(self, recs) -> None:
        """For a page that is about to name many records (a list, a board, a tree): the version each one's running run
        began on, read in one query for each workflow, so ``type_for`` on each of them asks the database nothing
        more. Only inside a request; elsewhere each asks for itself."""
        once = self.__dict__.get("_once")
        kept = getattr(once, "running", None) if once is not None and getattr(once, "rows", None) is not None else None
        if kept is None:
            return
        want: dict[str, set[str]] = {}
        for r in recs:
            t = r.get("resourceType") if isinstance(r, dict) else None
            rt = self.record_type(t) if t else None
            if rt is None or not r.get("id"):
                continue
            own = self._as_followed(rt, r)
            if not own.lifecycle:
                continue
            w = own.workflow
            ref = f"{t}/{r['id']}"
            if w and (w["id"], ref) not in kept:
                want.setdefault(w["id"], set()).add(ref)
        for wid, refs in want.items():
            found: dict[str, int] = {}
            refs = sorted(refs)
            for i in range(0, len(refs), 1000):
                for run in self.db.runs.find({"workflow_id": wid, "record": {"$in": refs[i:i + 1000]},
                                              "status": "running"}, fields=["record", "version"]):
                    found[run["record"]] = run["version"]
            for ref in refs:
                kept[(wid, ref)] = found.get(ref)

    def own_workflows(self, rt) -> set[str]:
        """The workflows that are the type's own: the one it names, each one its scope record may choose, each a record specification
        in force gives it, and those its records carry (one it named before). What is not one of them is work about the record, not its moves."""
        w = rt.workflow or {}
        return {x for x in (w.get("id"), w.get("default")) if x} | set(self._scope_choices(rt, {})[0] if w.get("from") else []) \
            | {g["workflow"] for g in specifications.workflows_given(self) if g["type"] == rt.id} | self.carried_workflows(rt)

    def carried_workflows(self, rt) -> set[str]:
        """The workflows the records of the type carry (``records.workflow``, by the ``(type, workflow)`` index)."""
        db = getattr(self.records, "db", None)
        return set() if db is None else {x for x in self._row_once(
            ("carried workflows", rt.id), lambda: db.records.distinct("workflow", {"type": rt.id})) if isinstance(x, str)}

    def type_at(self, rt, ref: str):
        """``type_for`` for the record at ``ref``, read only where it may follow another workflow than its type names."""
        if "/" not in str(ref):
            return rt
        if not (rt.workflow or {}).get("from"):
            row = getattr(self.records, "db", self.db).records.find_one({"_id": ref}, fields=["workflow"])
            if (row or {}).get("workflow") in (None, (rt.workflow or {}).get("id")):
                return rt
        return self.type_for(rt, self.records.read(*ref.split("/", 1)))

    def from_types(self) -> list:
        """The record types whose workflow is chosen by a scope record (``workflow.from``)."""
        return self._worked_out(("from types",), lambda: [rt for rt in self.record_types().values()
                                                          if (rt.workflow or {}).get("from")])

    def _asking(self, rt, rec: dict | None = None):
        """The type with each of its moves asking what the screens it names show (``screens.row_asked``), as those screens are now: a
        shared one that changes is asked as changed from then on. ``rec``: the record whose screens they are, when there is one: of
        screens chosen by a condition, the one that holds for it as it is kept (without it, all it may be)."""
        rows = (rt.lifecycle or {}).get("transition") or ()
        names = self._worked_out(("screens named", id(rt)),   # (kept with the type, as above)
                                 lambda: (rt, list(dict.fromkeys(n for t in rows for n in screensmod.named_by(t)))))[1]
        if not names:
            return rt
        holds = self.screen_conditions(rt.id, rec) if rec and self._asks_by_condition(rt) else None
        if rec and rec.get("id") and self._asks_by_space(rt):   # (as it is kept: its reader may not be told what it is kept in)
            rec = self.records.read(rt.id, str(rec["id"])) or rec
        # with no record, as the type is read, only what its text says: a specification is a record, and reading one needs the types
        got = {n: self.screen_for(rt, n, rec) if rec else self._screen_written(rt, n) for n in names}
        key = ("type asking", id(rt), tuple((n, sc.id, self._sha(sc.source)) if (sc := got[n]) else (n,) for n in names),
               tuple(tuple(screensmod.named_by(t, holds)) for t in rows) if holds else None)

        def work():  # the type it was made from is kept beside it: its id is never another's
            made = copy.copy(rt)
            made.bare_lifecycle = rt.bare_lifecycle or rt.lifecycle
            made.lifecycle = {**rt.lifecycle, "transition": [screensmod.row_asked(rt, t, got, holds) for t in rows]}
            return rt, made
        return self._worked_out(key, work)[1]

    @staticmethod
    def _asks_by_condition(rt) -> bool:
        return any(isinstance(said, list) for t in (rt.lifecycle or {}).get("transition") or () for said in t.get("screens") or ())

    def _asks_by_space(self, rt) -> bool:
        """Whether some space gives the type another screen under a name a move may ask it by. A type whose moves ask no screen by name has
        none (asked for every place a picker offers, most of which are such: the specifications are not read for them)."""
        asks = any(screensmod.named_by(t) for t in (rt.lifecycle or {}).get("transition") or ())
        return bool(asks and specifications.names_given(self, rt.id))

    def screen_conditions(self, rtype: str, rec: dict):
        """Whether a condition a screen is chosen by holds, as a function of it: asked of the record as it is kept, whatever its reader
        may see of it, so the page and the check choose the same. One that cannot be worked out does not hold."""
        kept = self.records.read(rtype, str(rec.get("id") or "")) if rec.get("id") else None
        ctx = self.engine.where_context({"resourceType": rtype, **(kept or rec)})

        def holds(cond: str) -> bool:
            try:
                return expr.holds(cond, ctx)
            except expr.ExprError:
                return False
        return holds

    def _as_before(self, rt, wf):
        """``rt``, which lists no state, with the states, moves and state field an earlier version of it said, for a workflow written
        beside that one: one that was there before the type let them go, and of which no module has put a version in force since
        (an organization's own workflow, and one of Nova's that it changed and kept), and for a version of any from before it, which
        a run under way goes on with (``rt.on_version``). Those records move as they did. Else ``rt``.

        Approved in one second, the track says which was first (``_approved_when``). Where it cannot, the locks and the signature
        are lent as before, and no move made by hand."""
        if rt.lifecycle or not (getattr(wf, "shape", None) or {}).get("states"):
            return rt
        first = rt.chain and rt.chain[0][1] == 1   # (the first version of a type had no version before it to list any)
        former = None if first else self._former_states(rt.id)
        # else those of the type above it that let them go: a kind of it listed none of its own, and had its states
        # (a core base is never stored, and a type at its first version has no version before it: its chain says which, so neither is read)
        none = {*schema.bases(), *(link[0] for link in rt.chain if link[1] == 1)}
        former = former or next((got for tid in reversed(rt.ancestors) if tid not in none and (got := self._former_states(tid))), None)
        if former is None:
            return rt
        was, since, note, let_go = former
        key = ("written beside", rt.id, wf.id, rt.on_version)
        if key not in self._defs:
            rows = list(self.db.workflow_versions.find({"workflow_id": wf.id, "status": {"$in": ["active", "retired"]}}))
            when = [(r.get("approved_at") or r.get("created_at") or "", r) for r in rows]
            said = [(self._approved_when(r, at, since, rt.id, let_go), r["version"]) for at, r in when]
            with_it = (note, f"Installed with {(note or '')[:1].lower()}{(note or '')[1:]}")   # (one new to the module says so)
            module = any(r.get("module") and (at >= since or r.get("note") in with_it) for at, r in when)
            older = {w for w, v in said if v == rt.on_version}
            any_of = {w for w, _ in said}
            self._defs[key] = "all" if "before" in older or "before" in any_of and not module else \
                "locks" if "unknown" in older or "unknown" in any_of and not module else ""
        if not self._defs[key]:
            return rt
        out = copy.copy(rt)
        out.lifecycle, out.lent = was.lifecycle, rt
        if self._defs[key] == "locks":
            out.lifecycle = {k: v for k, v in was.lifecycle.items() if k != "drop_revision"}
            out.lifecycle["transition"] = [t for t in was.lifecycle.get("transition") or [] if t.get("by") == "workflow"]
        if rt.package and was.package:   # the locks and the signature the package's states had are lent with them
            out.package = was.package
        out.signatures = [next((w for w in was.signatures if w["meaning"] == g["meaning"] and not g["states"]), g) for g in rt.signatures]
        out.fields = [*rt.fields, *(f for f in was.fields if f["path"] == was.lifecycle["path"] and rt.field(f["name"]) is None)]
        return out

    def _approved_when(self, row: dict, at: str, since: str, tid: str, let_go: int) -> str:
        """Whether the workflow version ``row``, approved ``at``, came ``before`` or ``after`` the version ``let_go`` of the type
        ``tid`` let its states go (``since``). The times say it, to a second; within one, the track's order of the two approvals
        does, and two approved together count as after: who approved read both. ``unknown`` where an approval is not on the track."""
        if at != since:
            return "before" if at < since else "after"

        def approval(kind: str, did: str, version: int):
            return next(iter(self.track.trusted({"subject": f"{kind}:{did}", "action": f"{kind}.approved", "data.version": version},
                                                sort=[("seq", DESC)], limit=1)), None)
        mine, theirs = approval("workflow", row["workflow_id"], row["version"]), approval("type", tid, let_go)
        if mine is None or theirs is None:
            return "unknown"
        together = mine["data"].get("together")
        return "before" if mine["seq"] < theirs["seq"] and not (together and together == theirs["data"].get("together")) else "after"

    def _former_states(self, tid: str):
        """``(the type as it was, when it let go, the note of the version that did, that version's number)`` for the newest version of
        the type that was in force and listed states, where the one in force lists none; else None."""
        from .hub import Invalid
        key = ("former states", tid)
        if key not in self._defs:
            got, after = None, None
            for row in self.db.type_versions.find({"type_id": tid, "status": {"$in": ["active", "retired"]}}, sort=[("version", DESC)]):
                try:   # (a version that cannot be read, or is not as it was approved, lends nothing)
                    self._require_sealed("type", row)
                    if remarks.loads(row["source"]).get("lifecycle"):
                        if after is not None:
                            # (not checked as a new text is: it was when approved, and checking would ask for every type, this one with them)
                            got = self._parse_former(row["source"]), after.get("approved_at") or after.get("created_at") or "", after.get("note"), after["version"]
                        break
                except (DefinitionError, remarks.TextError, Invalid):
                    break
                after = row
            self._defs[key] = got
        return self._defs[key]

    def _parse_former(self, source: str):
        """A type's earlier version, read as it was approved: with the type it extends as that was when it listed states, and
        without asking the organization's other types, which may be the ones being read."""
        ext = remarks.loads(source).get("extends")
        parent = None
        if ext and ext not in schema.bases():
            former = self._former_states(ext)
            parent = former[0] if former else self._def_get("type", ext)
        return schema.parse(source, parent=parent, numbers=getattr(self.pack, "type_numbers", None))

    def _says_itself(self, rt, wf) -> frozenset:
        """The meanings that a type of the organization's own, ``rt`` or one above it, says who signs, where ``wf`` is a module's
        workflow: what the organization says of its type counts until it says otherwise in a workflow of its own."""
        if not any(r["workflow_id"] == wf.id and r["status"] == "active" and r["module"] for r in workflow_says.rows(self)):
            return frozenset()
        out: set = set()
        for tid in (rt.id, *rt.ancestors):   # (of the rows each walk of the types has read: this is asked of every type)
            mine = next((r for r in self._type_history().get(tid, []) if r["status"] == "active"), None)
            if mine and not mine.get("module"):
                out |= {g["meaning"] for g in remarks.loads(mine["source"]).get("signature") or []
                        if isinstance(g, dict) and g.get("meaning") and not g.get("drop")}
        return frozenset(out)

    def _covers_itself(self, rt, wf) -> bool:
        """``_says_itself`` for ``package.signed``: a type of the organization's own, ``rt`` or one above it, says which signature
        covers what it holds, and ``wf`` is a module's workflow."""
        if not wf.shape.get("covers") \
                or not any(r["workflow_id"] == wf.id and r["status"] == "active" and r["module"] for r in workflow_says.rows(self)):
            return False
        mine = (next((r for r in self._type_history().get(tid, []) if r["status"] == "active"), None) for tid in (rt.id, *rt.ancestors))
        return any(r and not r.get("module") and (remarks.loads(r["source"]).get("package") or {}).get("signed") for r in mine)

    def _with_workflow_moves(self, rt, row: dict | None, wf=None):
        """A type whose workflow is written as states and edges (``nova/states.py``) moves as that workflow
        says: its active version's edges are the type's moves by the workflow (each from the state it leaves to
        every state it can land in, each in its own words, so two edges between the same states are two moves; the
        entry from any state; the type's own move in an edge's words is that edge's, and says so: ``edge``), and its
        states' labels and tones are the type's. A kind (a type under another with the same states) keeps its family's
        words for a state its workflow names otherwise (``statuses``: ``RecordType.status_label``).
        The type says which values its state field takes, the moves people make by hand and where a record goes
        when its work is cancelled (``abandoned``); the workflow, the rest. ``wf``: that workflow, in place of the type's own (one
        that is being checked)."""
        wf = wf or self._own_workflow(rt)
        if wf is None:
            return rt
        rt = self._as_before(rt, wf)
        own_states = takes_states(rt, wf)
        if not own_states and not rt.lifecycle:
            return rt
        said_who = frozenset() if workflow_says.from_before_it_said(self, wf.id, wf) else workflow_says.said_who(self, wf.id)
        kept = self._says_itself(rt, wf) if wf.shape.get("signers") else frozenset()
        key = ("type+moves", row["_id"] if row else rt.id, rt.chain, wf.id, self._sha(wf.source), wf.moves_order(), own_states, said_who, kept, repr(rt.signatures), repr(rt.workflow),
               repr(rt.lent is not None and rt.lifecycle))
        defs = self._defs
        if key in defs:
            return defs[key]
        import copy
        if own_states:
            rt = _of_workflow(rt, wf)
        merged = copy.copy(rt)
        lc = copy.deepcopy(rt.lifecycle)
        states = list(lc.get("states") or [])
        labels, tones = dict(lc.get("labels") or {}), dict(lc.get("tones") or {})
        for st in wf.shape["states"]:
            if st.get("label"):
                labels[st["id"]] = st["label"]
            if st.get("tone"):
                tones[st["id"]] = st["tone"]
        # The type's own moves come first, so one it writes stands (the first move between two states is the one
        # made: its stamps, its signature); then each edge's, unless a move by hand, or the workflow's in the edge's
        # own words, already makes it: two edges between the same states (a close, a close with a corrective action)
        # are two moves, each in its words; then where ``abandoned`` sends a record whose work is cancelled, for a
        # pair no edge makes (an edge that makes the same move says it in its own words); then the entry, which
        # covers the rest.
        written = list(lc.get("transition") or [])
        moves = [t for t in written if not t.get("abandon")]

        def uncovered(frm, to, label=None):
            """The states of ``frm`` no move to ``to`` leaves yet (with a ``label``: no move by hand, nor one by the
            workflow in those words). A final state is left by no move."""
            return [f for f in frm if f in states and f != to and not schema.sealed(rt, f)
                    and not any(t["to"] == to and f in t["from"] and (label is None or t["by"] != "workflow"
                                                                     or t["label"] == label) for t in moves)]

        def said_of(e):
            return {**{k: (list(e[k]) if k == "stamp" else e[k]) for k in ("stamp", "confirm", "sign", "comment", "writes") if e.get(k)},
                    **({"only_by": {"fields": [], "roles": [], **(e.get("only_by") or {}), "escalation": True}}
                       if e.get("escalation") and (e.get("only_by") or not e.get("gates")) else
                       {"only_by": dict(e["only_by"])} if e.get("only_by") else {})}

        def filled_in(row, e):
            """The row asking what the edge says it ``asks``, and asking and requiring what its ``field-value`` gates say has to be
            filled: a move by hand says it in its dialog, and whoever takes it gives it, by the Move list."""
            names = [g["field"] for g in e.get("gates") or []
                     if g.get("gate") == "field-value" and g.get("is") == "filled" and rt.field(g.get("field") or "")]
            row["asks"] = list(dict.fromkeys([*row["asks"], *names, *(n for n in e.get("asks") or [] if rt.field(n))]))
            row["requires"] = list(dict.fromkeys([*row["requires"], *names]))
            return row

        def outer(sid):   # a step inside a state is that state to the record
            return inside_of(wf.shape, sid) or sid if own_states else sid

        def edge_moves(e):
            if e["from"] and outer(e["from"]) != e["from"]:
                e = {**e, "from": outer(e["from"])}
            signed = e.get("sign") and any(x.get("sign") == e["sign"] and x["to"] == e["to"] and not x.get("hand") for x in wf.shape["edges"])
            if signed:   # a person's signature does it, from wherever it is made: the work it finishes is done by it, not set aside
                if e["from"] in states and e["to"] in states and (frm := uncovered([e["from"]], e["to"])):
                    row = schema.move_row(frm, e["to"], by="anyone", label=e["label"], edge=e["id"])
                    row.update(said_of(e))
                    moves.append(row)
                return
            if e.get("offered"):   # a task's way out, said ``by_hand`` too: anyone on the list moves along it, which does the task
                if e["from"] in states and e["to"] in states and (frm := uncovered([e["from"]], e["to"])):
                    row = schema.move_row(frm, e["to"], by="anyone", label=e["label"], edge=e["id"])
                    row.update(said_of(e))
                    moves.append(filled_in(row, e))
                return
            if e.get("hand"):   # taken by hand: a move anyone on the list makes, unless the type writes that move itself
                if e["from"] in states and e["to"] in states:
                    if frm := uncovered([e["from"]], e["to"]):
                        row = schema.move_row(frm, e["to"], by="anyone", label=e["label"], edge=e["id"], hand=True,
                                              **{"when": e["when"]} if e.get("when") else {}, **{"main": e["main"]} if "main" in e else {})
                        row.update(said_of(e))
                        moves.append(filled_in(row, e))
                    else:
                        next((t for t in moves if t["to"] == e["to"] and e["from"] in t["from"]), {}).setdefault("edge", e["id"])
                return
            for to in e.get("lands") or []:
                if to not in states and e["from"] and to in (e.get("ends_pass") or []):
                    # back round a loop to a stop inside an earlier status, the record goes back to that status by
                    # this edge (``Engine._move_record``): the move is the edge's, in its words
                    from .states import status_inside
                    to = status_inside(wf.shape, to, states, lc.get("initial"))
                    if to is None or to == e["from"]:
                        continue
                elif to not in states or own_states and to == e["from"]:  # a stop only the run keeps (the record's field has no value for it)
                    continue
                frm = (uncovered([e["from"]], to, e["label"]) if e["from"]
                       else uncovered([s for s in states if s != to], to))
                if e["from"] and not frm:  # the type's own move in the edge's words is that edge's move
                    said = next((t for t in moves if t["to"] == to and e["from"] in t["from"]
                                 and t["by"] == "workflow" and t["label"] == e["label"]), None)
                    if said is not None:
                        said.setdefault("edge", e["id"])
                if not frm:
                    continue
                # the move the workflow makes between them is the first (``rt.transition``): this edge's says so too
                made = next((t for t in moves if t["to"] == to and t["by"] == "workflow" and frm[0] in t["from"]), None)
                if made and e["from"]:
                    row = {**made, "from": frm, "label": e["label"], "edge": e["id"]}
                else:
                    row = schema.move_row(frm, to, by="workflow", label=e["label"], edge=e["id"],
                                          **({"entry": True} if not e["from"] else {}))
                row.update(said_of(e))
                moves.append(row)
        for e in sorted(wf.shape["edges"], key=lambda x: not (x.get("hand") or x.get("offered"))):   # a person's moves first
            edge_moves(e)
        for e in wf.shape.get("pull_backs") or []:   # by hand, saying why: unless the type writes the move itself, with what it asks
            if e["from"] in states and e["to"] in states and uncovered([e["from"]], e["to"]):
                row = schema.move_row([e["from"]], e["to"], by="anyone", label=e["label"], edge=e["id"], pull_back=True)
                row.update(said_of(e))
                moves.append(row)
        for e in wf.shape.get("automation_edges") or []:   # Nova's alone: offered to nobody
            frm = outer(e["from"])
            if not e.get("on") and frm in states and e["to"] in states and frm != e["to"] and uncovered([frm], e["to"]):
                row = schema.move_row([frm], e["to"], by="workflow", label=e["label"], edge=e["id"], by_automation=True, help=e.get("help") or "",
                                      **{"when": e["when"]} if e.get("when") else {})
                moves.append(row)
        # where cancelled work leaves a record: the workflow's edge says it (``on``), else the type
        cancelled = {outer(e["from"]): e["to"] for e in wf.shape.get("automation_edges") or []
                     if e.get("on") == "cancelled" and outer(e["from"]) in states and e["to"] in states and not schema.sealed(rt, outer(e["from"]))}
        for t in written:
            frm = [f for f in uncovered(t["from"], t["to"]) if f not in cancelled] if t.get("abandon") else []
            if frm:  # named by its target's words, as its workflow has them
                moves.append({**t, "from": frm, "label": labels.get(t["to"]) or t["label"]})
        for frm, to in cancelled.items():
            if uncovered([frm], to):
                moves.append(schema.move_row([frm], to, by="workflow", label=labels.get(to) or schema.state_words(to), abandon=True))
        if cancelled:
            lc["abandoned"] = {**(lc.get("abandoned") or {}), **cancelled}
        edge_moves(wf.shape["start"])
        moves = screensmod.on_ways(moves, wf)
        # a kind's workflow may name a state of its family's in its own words (a proposal's Management review is a
        # document In review): the status keeps its family's words, said beside them (``RecordType.status_label``)
        family = self.record_type(rt.chain[1][0]) if len(rt.chain) > 1 and rt.chain[1][0] != rt.id else None
        if family is not None and family.lifecycle and family.states() == states:
            named = {st["id"] for st in wf.shape["states"] if st.get("label")}  # in the kind's workflow's own words
            lc["statuses"] = {s: family.status_label(s) for s in states
                              if s in named and family.status_label(s) != labels.get(s)}
        # what a state is in force, locked or put aside: the workflow's marks, with the type's. In force is one state, so the
        # workflow's stands where it marks one; a lock or a putting aside the type says is never taken away by a workflow
        marks = {k: [s for s in marked_states(wf.shape, k) if s in states] for k in MARK_KEYS}
        if marks["in_force"]:
            lc["in_use"] = marks["in_force"][0]
        lc["gone"] = list(dict.fromkeys([*lc.get("gone", []), *marks["put_aside"]]))
        final = [s for s in marked_states(wf.shape, "final") if s in states]
        lc["final"] = list(dict.fromkeys([*lc.get("final", []), *final]))
        lc["locked"] = list(dict.fromkeys([*lc.get("locked", []), *marks["locked"], *marks["put_aside"], *final]))
        # who edits and comments in a state: the type's rule, where it lists one, and the workflow's, each to be passed
        for who in ("edit_by", "comment_by"):
            by = {s: list(rules) for s, rules in (lc.get(who) or {}).items()}
            for st in wf.shape["states"]:
                if st.get(who) and st["id"] in states and st[who] not in by.get(st["id"], []):
                    by.setdefault(st["id"], []).append(st[who])
            lc[who] = by or None
        # where the work is finished: its workflow says it of its own states, the type of the values the workflow has no
        # state for. What the type lists counts beside a workflow from before the mark (else ``lifecycle_fit`` has them agree).
        walked = {st["id"]: st for st in wf.shape["states"]}
        ends = set(terminal_states(wf.shape, rt.begins))
        own = [s for s in lc["unmarked"] if s not in walked]
        lc["terminal"] = [s for s in lc["terminal"] if s not in lc["unmarked"] or s in own]
        lc.update(terminal=[s for s in dict.fromkeys([*states, *walked]) if s in ends or s in lc["terminal"]],
                  unmarked=[*own, *[s for s in no_edge_leaves(wf.shape) if s in ends and not walked[s].get("terminal")]])
        lc.update(transition=moves, labels=labels, tones=tones,
                  # a workflow starting on the record again (its entry) is no way back into use
                  revising=schema.revising_states(states, [t for t in moves if not t.get("entry")], lc.get("in_use"),
                                                  lc.get("final") or [], lc["terminal"]))
        if own_states:   # in force with the work finished: nothing opens it again but a move, so it is locked too
            lc["locked"] = list(dict.fromkeys([*lc["locked"], *(s for s in marks["in_force"] if s in lc["terminal"])]))
        out_of_use = [e for e in wf.shape["edges"] if e.get("out_of_use") and e["to"] in states]
        if out_of_use:   # the edge that leads into a state says a record there is out of use
            lc["obsolete"] = {"states": list(dict.fromkeys(e["to"] for e in out_of_use)), **out_of_use[0]["out_of_use"]}
        drops = [e for e in wf.shape.get("drop_edges") or [] if e["from"] in states and e["to"] in states]
        if drops:
            lc["drop_revision"] = {"from": list(dict.fromkeys(e["from"] for e in drops)), "label": drops[0]["label"],
                                   "clear": list(drops[0]["clear"]), "only_by": drops[0]["only_by"]}
        merged.unmerged = (rt.package, rt.signatures)
        if merged.package:
            merged.package = _package_in(merged, wf, self._covers_itself(rt, wf))
            lc["locked"] = list(dict.fromkeys([*lc["locked"], *(s for s, h in merged.package["hold"].items()
                                                                if s in states and h != "editable")]))
        merged.signatures = _signatures_in(merged.signatures, wf, states, said_who, kept, merged.dropped_signatures)
        merged.says_none = any(s.get("signatures") == [] for s in wf.shape["states"])
        merged.lifecycle = lc
        merged.bare_lifecycle = rt.lifecycle  # as the type wrote it: a record that follows another workflow starts here
        merged.making = gates.Making(self, merged, wf)
        merged.walks = not wf.shape.get("states") or any(x.get("work") for x in wf.shape["states"]) \
            or any(e.get("do") for e in [wf.shape.get("start") or {}, *(wf.shape.get("edges") or [])])
        if own_states and merged.only_aside:   # there, or put aside: where it is says that, so no page or form says it
            merged.fields = [{**f, "show": False} if f.get("of_workflow") else f for f in merged.fields]
        defs[key] = merged
        return merged

    def _with_provided_choices(self, rt):
        """A choice field, or a table's column, whose choices a provider of the pack's gives (``choices_from``): its choices and their words
        are the provider's list (``[{value, label, about}]``, ``about`` one line on what it is, or none) as the organization has it now, asked with no run, step or member.
        So a form offers them, a new value outside them is refused (``schema.provided_problems``: one kept from before
        stays), and every page says a value by its words. A provider that is not there (its code not running) or
        fails gives none: the field then takes what it is given, and the log says why.
        A provider may read the types itself (which of them a space may hold): it is given them without their lists, for a list that is
        being worked out is not asked for again in the middle of it. That would never end, and the ``except`` below would hide it."""
        import copy
        if self._choices_asked():
            return rt
        got, asking = {}, self.__dict__.setdefault("_asking_choices", threading.local())
        for name in dict.fromkeys(c["choices_from"] for f in rt.fields for c in (f, *f.get("columns", ())) if c.get("choices_from")):
            from .engine import CORE_PROVIDERS
            fn = CORE_PROVIDERS.get(name) or (self.pack.providers if self.pack else {}).get(name)
            engine = getattr(self, "engine", None)  # not yet, while the hub is being made: none for now
            asking.now = True
            try:
                items = list(fn(engine, {}, None, None) or []) if fn and engine is not None else []
            except Exception as exc:  # noqa: BLE001 - a page never fails on it
                logging.getLogger(__name__).warning("%s: provider %r failed: %s", rt.id, name, exc)
                items = []
            finally:
                asking.now = False
            got[name] = tuple((str(c["value"]), str(c.get("label") or c["value"]), str(c.get("about") or "")) if isinstance(c, dict)
                              else (str(c), str(c), "") for c in items if c not in (None, ""))

        def given(f):
            if f.get("columns"):
                return {**f, "columns": [given(c) for c in f["columns"]]}
            if not f.get("choices_from"):
                return f
            offered = got[f["choices_from"]]
            return {**f, "choices": [v for v, *_ in offered], "labels": {v: w for v, w, _ in offered if w != v},
                    "lines": {v: x for v, _, x in offered if x}}
        def work():  # the type it was made from is kept beside it: its id is never another's
            merged = copy.copy(rt)
            merged.fields = [given(f) for f in rt.fields]
            return rt, merged
        return self._worked_out(("type+choices", id(rt), tuple(sorted(got.items()))), work)[1]

    def _choices_asked(self) -> bool:
        """Whether a provider is working a list of choices out in this thread now (``_with_provided_choices``)."""
        return getattr(self.__dict__.get("_asking_choices"), "now", False)

    def record_type_for_reading(self, tid: str) -> schema.RecordType | None:
        """The type to read a record by: the active one, else the last version before it was retired."""
        rt = self.record_type(tid)
        if rt is not None:
            return rt
        table, col, _ = DEFINITIONS["type"]
        row = self.db[table].find_one({col: tid, "status": "retired"}, sort=[("version", DESC)], fields=["version"])
        return self._def_get("type", tid, row["version"]) if row else None

    def record_types_for_reading(self) -> dict[str, schema.RecordType]:
        """Every type a record may be of: those in force, and each that was retired by its last version (``record_type_for_reading``). What
        limits who sees or changes a record asks these: a type's records keep their limits when it is retired. One that can't be
        read is left out, as none of its records can be read either. As often as :meth:`record_types`, and both from the same rows,
        so a type that is retired meanwhile is among them, whichever way it was read."""
        return self._row_once(("types for reading", self._choices_asked()), self._types_for_reading)

    def _types_for_reading(self) -> dict[str, schema.RecordType]:
        from .hub import HubError
        rows, last = self._type_rows(), {}
        out = dict(self._row_once(("record types", self._choices_asked()), lambda: self._record_types_read(rows)))
        for row in rows:
            tid = row["type_id"]
            if row["status"] == "retired" and tid not in out and (tid not in last or row["version"] > last[tid]["version"]):
                last[tid] = row
        for tid in sorted(last.keys() - self.type_renames().keys()):   # (a type that has another name now is the one of that name)
            try:
                rt = self._def_of_row("type", last[tid])
            except (DefinitionError, HubError):
                continue
            if rt is not None:
                out[tid] = rt
        return out

    def record_types(self) -> dict[str, schema.RecordType]:
        """Every record type the organization uses now, by id, in the order lists show them. Worked out once for a request, as each one is
        (``record_type``): a page asks for all of them for each row it draws, and for each type a row offers. Apart from those, the types
        without their lists, for a provider that is working one out."""
        return self._row_once(("record types", self._choices_asked()), self._record_types_read)

    def _type_rows(self) -> list[dict]:
        """One read of every type's rows, those in force and those before them, not one per type (this runs on every record write)."""
        return self._row_once(("rows", "type"), lambda: list(self.db.type_versions.find({"status": {"$in": ["active", "retired"]}})))

    def _type_history(self) -> dict[str, list[dict]]:
        """Each type's rows that are or were in force, newest first, until a definition changes. Of the rows every walk of the
        types reads (``_type_rows``), so that a walk that asks pays nothing for it."""
        def work():
            out: dict[str, list] = {}
            for row in sorted(self._type_rows(), key=lambda r: -r["version"]):
                out.setdefault(row["type_id"], []).append(row)
            return out
        return self._worked_out(("type history",), work)

    def _record_types_read(self, rows: list[dict] | None = None, used: bool = True) -> dict[str, schema.RecordType]:
        with self._rows_for_a_walk():
            return self._record_types_walked(rows, used)

    def _types_by_name(self) -> dict[str, schema.RecordType]:
        """Every type in force, for a caller that asks only what a type's own text says: which there are, what each is under,
        whether it is abstract or a subject, and their order. Where no request keeps the walk of them all, each call walks them
        anew: with what workflows say of a type (who makes its records, who changes a kind), and without the moves, screens and
        lists that a workflow, a screen or a provider add to it, which such a caller never reads."""
        if getattr(self.__dict__.get("_once"), "rows", None) is not None:
            return self.record_types()   # a request has them all once
        return self._record_types_read(used=False)

    def _record_types_walked(self, rows: list[dict] | None, used: bool) -> dict[str, schema.RecordType]:
        col = DEFINITIONS["type"][1]
        active, ever = {}, set()
        for row in self._type_rows() if rows is None else rows:
            ever.add(row[col])
            if row["status"] == "active":
                active.setdefault(row[col], row)  # the first found, as find_one takes it
        ids = set(active) | set(self.pack.record_types() if self.pack else [])
        out = {}
        for tid in sorted(ids):
            rt = self._record_type_of(tid, None, active.get(tid), lambda t=tid: t in ever, used)
            if rt is not None:
                out[tid] = rt
        return dict(sorted(out.items(), key=lambda kv: (kv[1].order, kv[1].label)))

    def type_ids(self) -> set[str]:
        return set(self._types_by_name())

    def subject_types(self, retired: bool = False) -> set[str]:
        """The types work is about: those under the core's Subject (or that say ``subject = true``). ``retired``: with those that were
        retired, whose records are still somebody's file."""
        rts = self.record_types_for_reading() if retired else self._types_by_name()
        out = {t for t, rt in rts.items() if rt.subject or rt.is_a("Subject")}
        if self.pack:
            out |= {sd["type"] for sd in self.pack.subjects if sd["type"] in rts}
        return out

    def is_a(self, tid: str, base: str) -> bool:
        """Whether records of ``tid`` stand where ``base`` is asked for: itself, any type above it (a core base type
        or one of the hub's), or any record (``Record``, ``*``). A module's reference to ``Subject`` takes whatever
        the organization's subjects are."""
        if tid == base or base in ("*", schema.ROOT):
            return True
        rt = self.record_type_for_reading(tid)
        if rt is not None and rt.is_a(base):
            return True
        return bool(rt and base in self.type_renames() and rt.is_a(self.type_renames()[base]))

    def scoped_types(self) -> dict[str, str]:
        """The types whose records are kept in a scope, a space or a project (``nova/reach.py``), each with the field
        that puts it there: the scope types themselves (their ``[members]`` field, or ``id``), the types under a scope
        (``[access] scope``) and their parts (the field that names the owner). Families are resolved: a type under
        one of them is in it. Empty when the hub has no scopes. The views aside: one of a space is where the space is (``Plan.views``)."""
        from . import reach
        p = reach.plan_of(self)
        return {t: f for t, f in p.scoped.items() if t != p.views}

    def family(self, tid: str) -> list[str]:
        """A type and every type under it, abstract ones too: what naming the type takes in (by the id it had before a
        module renamed it, too)."""
        tid = self.renamed_type(tid)
        return [t for t, rt in self._types_by_name().items() if rt.is_a(tid)] or [tid]

    def root_of(self, rt) -> str:
        """The topmost of the hub's types in ``rt``'s chain (``rt`` itself when it extends none of them, or a core
        base only): the type that says what the chain keeps fixed (its lifecycle, number, period...)."""
        return next((a for a in reversed(rt.ancestors) if a not in schema.bases()), rt.id)

    def family_rx(self, tid: str) -> dict:
        """A match for references (``Type/id``) to records of ``tid``'s family."""
        return {"$regex": "^(?:" + "|".join(re.escape(t) for t in self.family(tid)) + ")/"}

    def of_base(self, base: str) -> list[str]:
        """The types records of ``base`` are created as: the type and those under it that are not abstract (the
        type itself when the hub has no such type)."""
        return self.concrete([base])

    def concrete(self, targets) -> list[str]:
        """Reference targets with each replaced by its family's types that records are created as (none abstract)."""
        rts, out = None, []
        for t in targets:
            if rts is None and t != "*":
                rts = self._types_by_name()
            members = [c for c, rt in (rts or {}).items() if rt.is_a(t) and not rt.abstract] \
                if t in (rts or {}) or t in schema.bases() or t == schema.ROOT else [t]
            for c in members:
                if c not in out:
                    out.append(c)
        return out

    def project(self, rec: dict) -> dict:
        """A record as its core base type sees it (``schema.project``): what the core and modules read."""
        rt = self.record_type_for_reading(rec.get("resourceType") or "")
        return schema.project(rt, rec, self.member_types())

    def title(self, rec: dict | None, *, seen: bool = False) -> str:
        """What a record is called: its type's own ``title``, else the pack's ``summarize``, else its base type's
        title, else its type and id. Every page, picker and notice names records this way, and one being revised by the
        version its reader is shown (``_called_by``). A record a restriction
        withholds from anyone is named neutrally (a title travels), except to a reader shown it whole: ``seen``
        says ``rec`` is that reader's own view of it (``redact``), and it is not a stub."""
        if not rec:
            return ""
        rtype = rec.get("resourceType") or ""
        if self._unnamed_to_model(rec):
            return "a record you may not read"
        if ((rec.get("meta") or {}).get("withheld") or {}).get("scope"):  # out of its reader's reach: names nothing
            from . import reach
            return reach.neutral_title(self, rec)
        if hasattr(self, "restrictions") and self.restrictions.restricted(rec) and not (
                seen and not ((rec.get("meta") or {}).get("withheld") or {}).get("whole")):
            return self.restrictions.neutral_title(rec)
        rt = self.record_type_for_reading(rtype) if rtype else None
        rec = self._called_by(rt, rec)
        values = None
        if guarded := field_lines.guarded(self, rt):  # a title travels (notices, pickers, the track): never from those
            from .visibility import strip
            rec = strip(rec, guarded)

        def vals(template=""):
            return self._title_values(rt, rec, template)
        if rt is not None and rt.title:
            values = vals(rt.title)
            text = schema.render_title(rt.title, values)
            if text:
                return text
        text = self.pack.summarize(self._closed_unnamed(rec), is_a=self.is_a) if self.pack and self.pack.names_records else None
        if text:
            return text
        base = schema.bases().get(rt.base or "") if rt is not None else None
        if base is not None and base.title:
            text = schema.render_title(base.title, vals(base.title))  # its own template: the references it names are looked up too
            if text:
                return text
        if rt is not None:  # a type nothing titles is at least its kind: it is a type of this organization, so nothing is wrong
            return rt.label or rtype
        # the last resort, an id on the screen, says something is wrong: its type is not one of this organization's. Said in
        # the log as well, once for each type.
        told = self.__dict__.setdefault("_untitled", set())
        if rtype not in told:
            told.add(rtype)
            why = getattr(self, "pack_problem", None) or (
                "it is not a record type of this organization" if self.pack else "there is no pack")
            logging.getLogger(__name__).warning("%s/%s is named by its type and id: %s", rtype, rec.get("id", ""), why)
        return f"{rtype} {rec.get('id', '')}".strip()

    def _called_by(self, rt, rec: dict) -> dict:
        """The version of ``rec`` it is named by to the reader this request is for (``read_as``): a record being revised goes by the
        name of its version in force, to a reader who is not shown the draft (``Hub.as_shown``). Text for no reader in particular and
        a title to match by are of ``rec`` as it is given, and so is the name of a version from before the one in force."""
        rt = self.as_held(rt, rec)
        once, lc = self.__dict__.get("_once"), rt.lifecycle if rt is not None else None
        who = getattr(once, "reader", None)
        if not who or who[0] is None or not lc or not lc.get("in_use") or not rec.get("id") \
                or schema.first(rec, lc["path"]) not in lc.get("revising", ()) or getattr(once, "asking", False):
            return rec
        ref = f"{rt.id}/{rec['id']}"
        row = self._title_memo_get(("in force", ref))
        if row is None:
            once.asking = True   # whether they have work on it may name records in turn: words nobody is told, as they are
            try:
                row = self._in_force_for(who[0], rec) or {}
            finally:
                once.asking = False
            self._title_memo_put(("in force", ref), row)
        if not row or row["version"] > int(str((rec.get("meta") or {}).get("versionId") or row["version"])):
            return rec
        return places.kept_where(rt, {**row["data"], "meta": rec.get("meta")}, rec, listed=True)

    def title_for_the_record(self, rec: dict | None) -> str:
        """A title put in text many people read and that stays (the track's ``summary``): for no reader in particular,
        so what it names of other records is only what is open to every reader, whoever was writing. (The record's own
        page names them again, for each reader, when it is read.)"""
        with self.reading_as(None):
            return self.title(rec)

    def title_to_match(self, rec: dict | None) -> str:
        """A title as a key to match by (the title index that ``[[...]]`` and the pickers look names up in): the whole
        of it, whoever wrote the record, so the key does not change with who last saved it. It is never shown."""
        with self.reading_as(ALL_READERS):
            return self.title(rec)

    def _title_values(self, rt, rec: dict, template: str) -> dict:
        """The values a title template fills from: each field in words. A reference or member (looked up) is only
        read when the template names it."""
        named = set(schema.TITLE_PART.findall(template))
        out = {}
        for f in rt.fields:
            if "*" in f["path"]:
                continue
            v = schema.first(rec, f["path"])
            out[f["name"]] = said(f, v, self if f["name"] in named else None)
        out.update(schema.project(rt, rec, self.member_types()))
        return {**out, **{n: self._closed_unnamed(out[n]) for n in named if n in out}}

    def _closed_unnamed(self, v):
        """What a title is made of, with "a record you may not read" for each text in it that is the bare ``Type/id`` of a record the reader may
        not be told of (a reference is named by :func:`_named`)."""
        if isinstance(v, dict):
            return v if "reference" in v else {k: self._closed_unnamed(x) for k, x in v.items()}
        if isinstance(v, list):
            return [self._closed_unnamed(x) for x in v]
        kind = v.partition("/")[0] if isinstance(v, str) and schema.REF_TEXT.fullmatch(v) else None
        if not kind or kind in self.member_types() or self.record_type_for_reading(kind) is None:
            return v
        rec = self.records.read(kind, v.partition("/")[2])
        return NOT_READABLE if rec and not self.reader_may_name(rec) else v

    def short_title(self, rec: dict | None, *, seen: bool = False) -> str:
        """What a record is called where its name travels on screen (the browser tab, breadcrumbs, headings,
        tooltips, notices): its type's ``short_title`` when it has one (a client's name and birth date, without the
        health card number the record itself shows), else :meth:`title`. A restricted record is named neutrally,
        as :meth:`title` says."""
        if not rec:
            return ""
        if self._unnamed_to_model(rec) or ((rec.get("meta") or {}).get("withheld") or {}).get("scope"):
            return self.title(rec)
        if hasattr(self, "restrictions") and self.restrictions.restricted(rec) and not (
                seen and not ((rec.get("meta") or {}).get("withheld") or {}).get("whole")):
            return self.restrictions.neutral_title(rec)
        rt = self.record_type_for_reading(rec.get("resourceType") or "")
        rec = self._called_by(rt, rec)
        if rt is not None and rt.short_title:
            if guarded := field_lines.guarded(self, rt):
                from .visibility import strip
                rec = strip(rec, guarded)
            values = self._title_values(rt, rec, rt.short_title)
            text = schema.render_title(rt.short_title, values)
            if text:
                return text
        return self.title(rec, seen=seen)

    def labelled(self, rec: dict | None, *, short: bool = False, seen: bool = False, key_last: bool = False) -> str:
        """A record as a list, board, tree or picker names it: its key before its title (WEB-3 Guest checkout) when its
        type keys its records, else :meth:`title` (``short``: :meth:`short_title`) alone. A record a restriction
        withholds is named neutrally and shows no key. The one place that builds this, so every view that lists
        records names them the same way. ``key_last``: the title first, the key after it in brackets (Guest checkout
        (WEB-3)), for a path of titles, where every part begins with its title (a Location's choices)."""
        if not rec:
            return ""
        text = self.short_title(rec, seen=seen) if short else self.title(rec, seen=seen)
        key = self.key_shown(rec, seen=seen)
        if key and text and not text.startswith(key):
            return f"{text} ({key})" if key_last else f"{key} {text}"
        return text

    def key_shown(self, rec: dict | None, *, seen: bool = False) -> str:
        """The key a list shows for a record (WEB-3): its own, or "" when its type keys none or a restriction
        withholds the record (the key would say more than its neutral name does)."""
        if not rec or self._unnamed_to_model(rec):
            return ""
        if rec.get("resourceType") in self.types_kept_apart():
            return ""  # a person is named by their name, and so is a definition
        if ((rec.get("meta") or {}).get("withheld") or {}).get("scope"):
            return ""  # a record out of its reader's reach has no key to show: that would name it
        if hasattr(self, "restrictions") and self.restrictions.restricted(rec) and not (
                seen and not ((rec.get("meta") or {}).get("withheld") or {}).get("whole")):
            return ""
        key = (rec.get("meta") or {}).get("key")
        if not key and rec.get("id") and rec.get("resourceType"):
            key = self.key_of(f"{rec['resourceType']}/{rec['id']}")
        return key if isinstance(key, str) else ""

    def facts(self, rec: dict) -> dict:
        """A subject's headline facts: the pack's ``facts``, else its type's ``fact = true`` fields, else the
        identifier and contact its base type has."""
        rt = self.record_type_for_reading(rec.get("resourceType") or "")
        if guarded := field_lines.guarded(self, rt):
            from .visibility import strip
            rec = strip(rec, guarded)
        got = self.pack.facts(rec, today=self.engine.now().date(), is_a=self.is_a) if self.pack else None
        if got is not None:
            return got
        if rt is None:
            return {}
        marked = [f for f in rt.fields if f.get("fact")]
        if marked:  # named by their labels as the type writes them (ID card number, not Id card number)
            return {f["label"]: schema.words(said(f, schema.first(rec, f["path"]), self)) or None for f in marked}
        base = schema.bases().get(rt.base or "")
        seen = schema.project(rt, rec, self.member_types())
        return {bf["label"]: seen.get(bf["name"]) for bf in (base.fields if base else [])
                if bf["name"] in ("identifier", "contact")}

    def duplicates(self, rtype: str, rec: dict, member: dict | None = None) -> list[dict]:
        """Subjects that may be this one already: the same identifier, or the same name and the same values in
        every ``match = true`` field both have. Accents and case aside (Côté is Cote). They are looked for among the
        records of its family (the types from the top of its chain down: a business may be the client an individual
        was filed as). ``member``: whoever is registering; what is out of their reach under scopes is not looked for
        (the page lists each match by its title, and a title out of reach is not theirs to read)."""
        rt = self.record_type(rtype)
        if rt is None:
            return []
        matchers = [f for f in rt.fields if f.get("match")]
        if not rt.base:  # no base to say which field is the name: the ``match`` fields alone say what is the same
            return self._same_by_match(rt, rec, matchers, member)
        mine = schema.project(rt, rec, self.member_types())
        name, ident = _plain(mine.get("name")), _plain(mine.get("identifier"))
        if not name and not ident:
            return []
        family = self.family(self.root_of(rt))
        reach = self._reach_arg(member, family)
        out = []
        # by identifier, a text search finds them; by name, every one of the family is read (accents are spelled many
        # ways, so no text search finds Côté from cote). Registration is rare; the family's records are not many.
        for word in ([ident] if ident else []) + ([None] if name else []):
            for other in self.records.search(family, limit=None, text=word, **reach):
                if other.get("id") == rec.get("id") or any(o.get("id") == other.get("id") for o in out):
                    continue
                theirs = schema.project(self.record_type(other.get("resourceType") or rtype) or rt, other,
                                        self.member_types())
                if ident and _plain(theirs.get("identifier")) == ident:
                    out.append(other)
                    continue
                if name and _plain(theirs.get("name")) == name and all(
                        schema.first(rec, f["path"]) in (None, "") or schema.first(other, f["path"]) in (None, "")
                        or _plain(schema.words(schema.first(rec, f["path"])))
                        == _plain(schema.words(schema.first(other, f["path"]))) for f in matchers):
                    out.append(other)
        return out

    def _same_by_match(self, rt, rec: dict, matchers: list[dict], member: dict | None) -> list[dict]:
        """For a type with no base: the records of its family with the same value (accents and case aside) in every
        ``match = true`` field, when this one has a value in at least one and no other value in the rest."""
        def value(r, f):
            return _plain(schema.words(schema.first(r, f["path"])))
        mine = [f for f in matchers if value(rec, f)]
        if not mine:
            return []
        family = self.family(self.root_of(rt))
        out = []
        for other in self.records.search(family, limit=None, **self._reach_arg(member, family)):
            if other.get("id") == rec.get("id"):
                continue
            if all(value(other, f) == value(rec, f) for f in mine) and all(
                    not value(other, f) or not value(rec, f) or value(other, f) == value(rec, f) for f in matchers):
                out.append(other)
        return out

    def subject_of(self, rec: dict) -> str | None:
        """What a record is about: itself, for a subject type; else its ``rel = "subject"`` reference."""
        rtype = rec.get("resourceType")
        rt = self.record_type(rtype) if rtype else None
        subjects = self.subject_types()
        if rtype in subjects:
            return f"{rtype}/{rec['id']}" if rec.get("id") else None
        if rt is not None:
            for rel, ref in schema.links(rt, rec):
                if rel == "subject" and ref.split("/")[0] in subjects:
                    return ref
        from .records import subject_of
        return subject_of(rec, frozenset(subjects))

    def data_classes(self) -> list[dict]:
        rows = {r["id"]: r for r in self.db.data_classes.find(sort="name")}
        for dc in (self.pack.all_data_classes() if self.pack else []):
            rows.setdefault(dc["id"], {"id": dc["id"], "name": dc.get("name", dc["id"]),
                                       "description": dc.get("description", ""), "module": ""})
        return list(rows.values())

    def data_class_ids(self) -> set[str]:
        return {d["id"] for d in self.data_classes()}

    def role_ids(self) -> set[str]:
        return set(self.db.roles.distinct("id")) | (self.pack.role_ids() if self.pack else set())

    def _key_problems(self, rt: schema.RecordType) -> list[str]:
        """A type's key is its own for good: no other type has it or ever gave it to its records, its own records keep
        the one they were given (a type that sets none takes one from its label, and a new label would change it),
        and it is not the organization's code (which begins the key of work on no record), nor a code a record gave
        (``key_code``). A type keyed from a record (``key = { from = ... }``) has no key of its own: the record it
        points at must hold a code, and what its records were keyed by stays what they are keyed by."""
        rts = self.record_types()
        if rt.key_from:
            return self._key_from_problems(rt)
        mine_up = {rt.id, *rt.ancestors}

        def kin(o):  # a type under one with this key, as rt is: the two share it, and its counter
            return any(a in rts and rts[a].key == rt.key for a in mine_up & {o.id, *o.ancestors})
        same = [o for t, o in rts.items() if t != rt.id and o.key == rt.key and not kin(o)]
        if same:
            return [f"key: {same[0].label} ({same[0].id}) already has the key {rt.key!r}: their records would have the "
                    f"same keys; give this type a key of its own"]
        sharing = [rt.id, *(t for t, o in rts.items() if t != rt.id and o.key == rt.key)]
        held = self.db.records.find_one({"key": {"$type": "string", "$regex": f"^{re.escape(rt.key)}-[0-9]+$"},
                                         "type": {"$nin": sharing}}, fields=["type", "key"])
        if held:
            return [f"key: {held['type']} records were keyed {rt.key} ({held['key']}); a key stays with the type that "
                    f"gave it: give this type a key of its own"]
        # one that became this type's from another (``nova/retype.py``) keeps the key that one gave it
        was = self.former_types(rt.id)
        former = {getattr(self._def_get("type", r["type_id"], r["version"]), "key", None) for r in self.db.type_versions.find(
            {"type_id": {"$in": was}, "status": "retired"}, fields=["type_id", "version"])} - {None} if was else ()
        theirs = {"$not": {"$regex": f"^({'|'.join(map(re.escape, sorted(former)))})-[0-9]+$"}} if former else {}
        mine = self.db.records.find_one({"type": rt.id, "key": {"$type": "string", **theirs}}, fields=["key"])
        if mine and mine["key"].rsplit("-", 1)[0] != rt.key:
            was = mine["key"].rsplit("-", 1)[0]
            return [f"key: its records are keyed {was} ({mine['key']}), and a type keeps its key (one that sets none "
                    f"takes it from its label, so a new label would change it): set the key to \"{was}\""]
        if rt.key == self.organization_code():
            return [f"key: {rt.key} is the organization's code, which begins the key of work on no record "
                    f"({rt.key}-12); give this type another key (\"key\": \"...\")"]
        holder = self.code_holder(rt.key)
        if holder:
            return [f"key: {rt.key} is the code of {holder[0]}, which starts the keys of the records it scopes "
                    f"({rt.key}-1); give this type another key (\"key\": \"...\")"]
        return []

    def code_holder(self, code: str, skip: str | None = None) -> tuple[str, str] | None:
        """The record that holds ``code`` in a field marked ``key_code``: ``("the client Acme", "Client/7f3a")``, or
        None. ``skip``: a record's own ref, which is never its own holder."""
        for t, o in self.record_types().items():
            f = o.code_field
            if f is None:
                continue
            for row in self.db.records.find({"type": t, f"data.{f['path']}": code}, limit=2, fields=["data"]):
                ref = f"{t}/{row['data']['id']}"
                if ref != skip:
                    return f"the {schema.mid_sentence(o.label)} {self.title(row['data'])}", ref
        return None

    def _owner_key_problems(self, rt: schema.RecordType) -> list[str]:
        """A type keyed from its owner (``key = { from = "owner" }``) is keyed by the code of the nearest owner up its
        chain that has one: every chain of owners it may have ends in a type with a ``key_code`` field (or the field
        its ``from`` names), or the key could not be made."""
        kf, out = rt.key_from, []
        for start in rt.owner["target"]:
            seen, todo, found = set(), [start], False
            while todo and not found:
                t = todo.pop(0)
                if t in seen or t in ("*", schema.ROOT):
                    continue
                seen.add(t)
                st = rt if t == rt.id else self.record_type(t)
                if st is None:
                    found = True  # there is no such type: its own check says so
                elif (st.field(kf["code"]) if kf.get("code") else st.code_field) is not None:
                    found = True
                else:
                    todo += (st.owner or {}).get("target") or []
            if not found:
                out.append(f"key.from: no owner of {start} up its chain has "
                           + (f"a field {kf['code']!r}" if kf.get("code") else "a field marked \"key_code\": true")
                           + f", the code that starts a key of {schema.mid_sentence(rt.plural)}")
        return out

    def _key_from_problems(self, rt: schema.RecordType) -> list[str]:
        """What a type keyed from a record (``key = { from = "client.code" }``) needs of the type it points at: the
        field that holds the code, marked ``key_code``. Records it keyed before stay keyed as they were: a type is
        not switched from a key of its own (or the reverse) once its records carry one."""
        kf, out = rt.key_from, []
        if getattr(self, "_codes_to_come", False):   # what the modules add to each other's types goes in after the types: ``_check_codes``
            return out
        if kf.get("owner"):
            return self._owner_key_problems(rt)
        target = rt if kf["target"] == rt.id else self.record_type(kf["target"])
        if target is None:
            return out  # check_type says there is no such type
        code = target.field(kf["code"])
        if code is None:
            near = [x["name"] for x in target.fields if x.get("key_code")]
            out.append(f"key.from: {target.label} has no field {kf['code']!r}, the one that holds the code"
                       + (f' (did you mean "{near[0]}"?)' if near else ""))
        elif not code.get("key_code"):
            out.append(f"key.from: {target.label}'s {kf['code']} is not marked \"key_code\": true: say which field holds "
                       f"the code that starts a key")
        if not out:
            # every keyed record, not one of them: one group for each scope record they point at and the code
            # their keys start with (one pass inside the database, a read for each scope, never a read of each record)
            groups = self.db.records.aggregate([
                {"$match": {"type": rt.id, "key": {"$type": "string"}}},
                {"$group": {"_id": {"scope": f"$data.{kf['path']}",
                                    "code": {"$arrayElemAt": [{"$split": ["$key", "-"]}, 0]}},
                            "key": {"$min": "$key"}}},
                {"$sort": {"key": 1}}])
            for g in groups:
                ref = self.resolve_ref(schema.ref_of(g["_id"].get("scope")))
                scope = self.records.read(*ref.split("/", 1)) if ref else None
                now = schema.first(scope, target.field(kf["code"])["path"]) if scope else None
                if now and g["_id"]["code"] != now:
                    out.append(f"key.from: its records are keyed {g['_id']['code']} ({g['key']}), not by "
                               f"the code of the {schema.mid_sentence(target.label)} they point at: a type keeps how its records "
                               f"are keyed")
                    break
        return out

    def _said_in_force(self, rt: schema.RecordType, meaning: str) -> bool:
        """Whether the text in force of ``rt``, or of a type above it, says the signature ``meaning``."""
        rows = (self._active_row("type", tid) for tid in (rt.id, *rt.ancestors))
        return any(isinstance(g, dict) and g.get("meaning") == meaning and not g.get("drop")
                   for row in rows if row for g in remarks.loads(row["source"]).get("signature") or [])

    def _unsigned_package(self, rt: schema.RecordType, source: str) -> list[str]:
        """Why an organization's own text ``source`` of the package type ``rt`` cannot be: ``package.signed`` is no signature of
        it, also where it has none. A module's text proposed again also has what the version in force has."""
        lent = workflow_says.signatures_lent(self, rt)   # (which signature covers it may be one it does not say)
        signed = (lent.package or {}).get("signed")
        if not signed or lent.signature(signed):
            return []
        if workflow_says.modules_text(self, rt.id, {"source": source}) \
                and (old := self.record_type(rt.id)) is not None and old.signature(signed):
            return []
        return [f"package.signed: {signed!r} is not a signature the type carries (its signatures: "
                f"{', '.join(repr(g['meaning']) for g in rt.signatures) or 'none'})"]

    def check_type(self, rt: schema.RecordType) -> list[str]:
        rt = workflow_says.signatures_lent(self, rt)
        problems = []
        classes = self.data_class_ids()
        if rt.data_class and rt.data_class not in classes | {schema.unsaid_scheme(t) for t in (rt.id, *rt.ancestors)}:
            problems.append(f"scheme: there is no scheme {rt.data_class!r} "
                            f"(schemes: {', '.join(sorted(classes))})")
        for f in rt.fields:
            if f.get("data_class") and f["data_class"] not in classes:
                problems.append(f"field {f['name']}: there is no scheme {f['data_class']!r} "
                                f"(schemes: {', '.join(sorted(classes))})")
        roles = self.role_ids()
        signed = (rt.package or {}).get("signed")
        # (none at all is let by here: a module's coming version is checked before what it lets go is lent, and an
        # organization's own text is asked of at ``_unsigned_package``)
        if signed and rt.signatures and not rt.signature(signed) and not self._said_in_force(rt, signed):
            problems.append(f"package.signed: {signed!r} is not a signature the type carries (its signatures: "
                            f"{', '.join(repr(g['meaning']) for g in rt.signatures)})")
        for g in rt.signatures:
            for r in g["roles"]:
                if r not in roles:
                    problems.append(f"signature {g['meaning']!r}: there is no group {r!r}")
        if [r for r in (rt.change_kind_by or {}).get("roles", []) if r not in roles]:
            problems.append(f"change_kind_by: there is no group "
                            f"{', '.join(repr(r) for r in rt.change_kind_by['roles'] if r not in roles)}")
        for t in (rt.lifecycle or {}).get("transition", []):
            if [r for r in (t.get("only_by") or {}).get("roles", []) if r not in roles]:
                problems.append(f"lifecycle.transition to {t['to']!r}: only_by: there is no group "
                                f"{', '.join(repr(r) for r in t['only_by']['roles'] if r not in roles)}")
        drops = ((rt.lifecycle or {}).get("drop_revision") or {}).get("only_by") or {}
        if [r for r in drops.get("roles", []) if r not in roles]:
            problems.append(f"lifecycle.drop_revision: only_by: there is no group "
                            f"{', '.join(repr(r) for r in drops['roles'] if r not in roles)}")
        for f in rt.fields:
            if f["type"] == "member" and [r for r in f.get("roles") or [] if r not in roles]:
                problems.append(f"field {f['name']}: there is no group "
                                f"{', '.join(repr(r) for r in f['roles'] if r not in roles)}")
            if [r for r in (f.get("change_by") or {}).get("roles", []) if r not in roles]:
                problems.append(f"field {f['name']}: change_by: there is no group "
                                f"{', '.join(repr(r) for r in f['change_by']['roles'] if r not in roles)}")
            from .engine import CORE_PROVIDERS
            for name in [c["choices_from"] for c in (f, *f.get("columns", ())) if c.get("choices_from")]:
                if not self.pack or name in self.pack.providers or name in CORE_PROVIDERS:
                    continue
                problems.append(f"field {f['name']}: choices_from: there is no provider {name!r} (a pack's pack.py "
                                f"PROVIDERS: {', '.join(sorted(self.pack.providers)) or 'none'})")
        known = self.type_ids() | {rt.id} | self.member_types() | set(schema.bases()) | {schema.ROOT, DRAWING_TYPE, *specifications.KINDS}   # (the last are made once a type points at one)
        for f in rt.references:
            for t in f["target"]:
                if t != "*" and t not in known:
                    problems.append(f"field {f['name']}: there is no record type {t!r} to point at. {schema.NOT_HERE_YET}")
        for x in rt.links:
            for t in x["to"]:
                if t != "*" and t not in known:
                    problems.append(f"link {x['rel']!r}: there is no record type {t!r} to point at. {schema.NOT_HERE_YET}")
        for f in rt.references:  # a field that must share a scope: the types it points at have that scope too
            mine = rt.field(f["same"]) if f.get("same") else None
            for t in f["target"] if mine else []:
                tt = self.record_type(t) if t != "*" else None
                theirs = tt.field(f["same"]) if tt else None
                if tt is not None and (theirs is None or theirs["type"] != mine["type"] or theirs.get("list")
                                       or "*" in theirs["path"]):
                    problems.append(f"field {f['name']}: same: {f['same']} is a field of {rt.label}; {tt.label} has no "
                                    f"{mine['type']} field {f['same']!r} to share it by")
        base = schema.bases().get(rt.base or "")
        for bname, m in (rt.base_map.items() if base else ()):
            bf = base.field(bname)
            if bf["type"] != "reference":
                continue
            for n in m.get("fields") or []:
                for t in (rt.field(n) or {}).get("target", []):
                    if t != "*" and t in known and not any(
                            (rt.is_a(x) if t == rt.id else self.is_a(t, x)) for x in bf["target"]):
                        problems.append(f"base.{bname}: {base.id}'s {bname} is {schema.a_an(' or '.join(bf['target']))}; "
                                        f"{t} does not extend it")
        problems += self._tree_problems(rt, known)
        problems += self.member_type_problems(rt)
        problems += self.definition_type_problems(rt)
        problems += self.module_type_problems(rt)
        problems += self.setup_type_problems(rt)
        problems += self.view_type_problems(rt)
        problems += self._key_problems(rt)
        problems += self._reach_problems(rt)
        problems += self._part_problems(rt, known)
        problems += self._package_problems(rt, known)
        problems += self._link_reach_problems(rt)
        if rt.number and not hasattr(self.records, "number_fn"):
            problems.append("number: this organization keeps its records in a store of their own, which "
                            "numbers nothing: a type numbers its records ([number]) only in Nova's own store")
        if rt.key_from and not hasattr(self.records, "key_fn"):
            problems.append("key: this organization keeps its records in a store of their own, which keys "
                            "nothing from another record: a type is keyed from one (key = { from = ... }) only in "
                            "Nova's own store")
        if rt.extends and rt.extends not in schema.bases():
            problems += self._chain_problems(rt)
        problems += self._screen_problems(rt)
        problems += self._descendant_problems(rt)
        wf = self._own_workflow(rt)  # its own workflow, as in force: what the two may not both say
        if wf is not None:
            problems += lifecycle_fit(rt, wf)
        problems += self._from_problems(rt)  # the workflows its scope record chooses between
        for g in specifications.workflows_given(self):   # and those a record specification gives it
            if g["type"] == rt.id and (wf := self._active_workflow(g["workflow"])) is not None:
                unlike = self._unlike(rt, wf)   # (each goes on from "the workflow X"; what ``lifecycle_fit`` says stands by itself)
                problems += [specifications.reason(f"the workflow {wf.title}, which ", specifications.Of(g["by"]), f" gives it{mark}{p}")
                             for mark, said in ((", ", unlike), (": ", [] if unlike else lifecycle_fit(rt, wf))) for p in said]
        if not getattr(self.__dict__.get("_rechecking"), "types", None):   # not a type read again under its parent's new version
            problems += self._instead_of_problems(rt)
        for other in self.from_types():  # and a scope type's own change: the workflows it lists are still sound
            if other.id != rt.id and any(t != "*" and (rt.id == t or rt.is_a(t)) for t in self.workflow_scope_types(other)):
                problems += [f"{other.label}: {p}" for p in self._from_problems(other, {rt.id: rt})]
        return problems

    def _tree_problems(self, rt: schema.RecordType, known: set) -> list[str]:
        """A type under a core base that makes one tree of its types (a base that names a ``parent``): its parent field
        points only at types under that base (or its own kind), and only one type in the tree gives its tops (the
        spaces its navigator opens with): the others say only which of their own states to hide."""
        base = schema.tree_base(rt)
        if base is None or not rt.parent:
            return []
        out = []
        pf = next((f for f in rt.fields if f["path"] == rt.parent), None)
        for t in (pf or {}).get("target", []):
            if t in known and t != rt.id and not rt.is_a(t) and not self.is_a(t, base.id):
                out.append(f"parent: {pf['name']} points at {t}, which is not {schema.a_an(base.label)} type: the types "
                           f"under {base.label} share one tree and sit under one another only")
        if rt.navigator and rt.navigator.get("says_tops"):
            mine = set(self.concrete(rt.owner["target"])) if rt.owner else set()
            for tid, other in self.record_types().items():
                # one family of pages gives its tops once; a family owned by other spaces (documents beside another module's pages) has its own
                if tid != rt.id and other.is_a(base.id) and (other.navigator or {}).get("says_tops") \
                        and (not other.owner or not rt.owner or mine & set(self.concrete(other.owner["target"]))):
                    out.append(f"navigator: {other.label} gives the tops of the tree already, and the types under "
                               f"{base.label} share one: a type says only hide = [...] beside it")
        return out

    def _reach_problems(self, rt: schema.RecordType) -> list[str]:
        """What is wrong with a type's ``[members]`` and ``[access]`` in this organization: they work in Nova's own store
        only (a store of another kind cannot be filtered in the query); an override role is a role there is; a scope field
        points at scope types (a space, or one with ``[members]``) and at nothing else, none of them under a scope itself (one
        hop only); no portal kind is about a record in a scope (a person on the portal is no member); and no record of a type that begins to
        say who may see its records is limited to others than its fields say."""
        out = []
        if (rt.members or rt.access) and not hasattr(self.records, "give_scopes"):
            out.append("a scope ([members], [access]): this organization keeps its records in a store of their own, "
                       "which cannot be filtered by who is in a record: a type is scoped only in Nova's own store")
        if rt.members:
            roles = self.role_ids()
            out += [f"members.override: there is no group {r!r}" for r in rt.members.override if r not in roles]
            out += self._members_data_problems(rt)
        f = rt.field(rt.access) if rt.access else None
        for t in (f["target"] if f else []):
            if t in ("*", schema.ROOT) or t in schema.bases():
                out.append(f"access.scope: {f['name']} may refer to any record; it names a scope: a space, or a type with [members]")
                continue
            tt = self.record_type(t) if t != rt.id else rt
            if tt is None:
                continue  # there is no such type: said where the reference's targets are checked
            if not (tt.members or tt.space):
                out.append(f"access.scope: {f['name']} refers to {tt.label} ({t}), which is not a scope: it is no space (space: true), and has "
                           f"no [members], so it lists nobody who is in one")
            elif tt.access:
                out.append(f"access.scope: {tt.label} is itself under a scope: one hop only, no chains of scopes")
        if rt.access or rt.members:
            out += self._portal_problems(rt)
        return out

    def _portal_problems(self, rt: schema.RecordType) -> list[str]:
        """No portal kind, upload or checklist of the organization is about a record in a scope: the portal shows a person
        their own records, and they are not members of any scope."""
        from . import portal
        cfg = portal.config(self.pack)
        out = []
        for sect in ("kinds", "uploads", "checklists"):
            for kid, k in (cfg.get(sect) or {}).items():
                k = k if isinstance(k, dict) else {}
                tid = (k.get("about") or {}).get("type") if sect == "kinds" else k.get("type")
                if isinstance(tid, str) and (tid == rt.id or rt.is_a(tid)):
                    out.append(f"portal.{sect}.{kid}: it is about {tid}, whose records fall under a scope: a person "
                               f"on the portal is no member of one")
        return out

    def _members_data_problems(self, rt: schema.RecordType) -> list[str]:
        """A scope type with no ``restricted`` field limits every record: when that is new (the type had no ``[members]``
        or had a ``restricted`` field), no record of it may list no member, or it would be seen only by who holds an
        override role. And where the type had no ``[members]``, no record may have a limit on seeing that is not what its fields say: these
        would be its limit from then on, and let in or keep out others than somebody decided."""
        before = getattr(self.__dict__.get("_trial"), "before", None) or {}  # tried as in force: ``rt`` is itself in the table
        was = before[rt.id] if rt.id in before else self.record_type(rt.id)
        if was is not None and not was.members and (others := limits.not_as_fields_say(self, rt)):
            return [f"members: {len(others)} of its records {'is' if len(others) == 1 else 'are'} limited to others than {'its' if len(others) == 1 else 'their'} "
                    f"fields would say ({', '.join(others[:3])}{', …' if len(others) > 3 else ''}): lift these limits first"]
        if rt.members.restricted:
            return []
        if was is not None and was.members and not was.members.restricted:
            return []
        empty = [r["_id"] for r in self.db.records.find({"type": rt.id}, fields=["data"])
                 if not [x for v in schema.get(r["data"], rt.members.path) for x in (v if isinstance(v, list) else [v]) if x]]
        if not empty:
            return []
        return [f"members: without a field that says which are limited (restricted), every {schema.mid_sentence(rt.label)} is "
                f"limited to its members; {len(empty)} of them list none ({', '.join(empty[:3])}"
                f"{'...' if len(empty) > 3 else ''}) and would be seen only by an override group: give them members first"]

    def workflow_scope_types(self, rt) -> list[str]:
        """The types whose records choose the workflow of a type's records (``workflow.from``): what its reference field
        points at; for a type that follows its owner (``from = "owner"``), the types up its owner chain that have the
        choice field (an owner in the middle of the chain has none: the root does)."""
        ref_name, choice = schema.scope_of(rt)
        if not (rt.workflow or {}).get("owner"):
            return list(rt.field(ref_name)["target"])
        out = []
        for t in schema.owner_chain_types(rt, self.record_type):
            st = rt if t == rt.id else self.record_type(t)
            f = st.field(choice) if st is not None else None
            if f is not None and f["type"] == "choice":
                out.append(t)
        return out

    def _scope_choices(self, rt, scopes: dict) -> tuple[list[str], list[str]]:
        """The workflows the scope record of a type whose workflow is chosen (``workflow.from``) lists, in the order
        its scope types list them, and what is wrong with where they are listed. ``scopes``: types to read instead of
        the ones in force (a scope type being checked)."""
        ref_name, choice = schema.scope_of(rt)
        ids, problems = [], []
        if (rt.workflow or {}).get("owner") and not self.workflow_scope_types(rt):
            problems.append(f"workflow.from: none of the owners of {schema.mid_sentence(rt.plural)} has a choice field {choice!r} that "
                            f"lists the workflows they follow")
        for t in self.workflow_scope_types(rt):
            st = scopes.get(t) or (rt if t == rt.id else self.record_type(t))
            if t == "*":
                problems.append(f"workflow.from: {ref_name} may point at any record; name the type whose {choice} "
                                f"lists the workflows")
            elif st is None:  # there is no such type: its own check says so
                continue
            else:
                f = st.field(choice)
                if f is None or f["type"] != "choice" or not f.get("choices"):
                    problems.append(f"workflow.from: {schema.a_an(schema.mid_sentence(st.label))} has no choice field {choice!r} that lists "
                                    f"the workflows its {schema.mid_sentence(rt.plural)} follow")
                else:
                    ids += [c for c in f["choices"] if c not in ids]
        return ids, problems

    @staticmethod
    def stray_states(rt, wf) -> list[str]:
        """The states of a workflow (written as states and edges) that the type's state field does not take: the check
        ``_from_problems`` makes of each workflow a scope record chooses between, in words (empty if there is none)."""
        stray = [st["id"] for st in (getattr(wf, "shape", None) or {}).get("states") or [] if st["id"] not in rt.states()]
        if not stray:
            return []
        return [f"has states {', '.join(repr(x) for x in stray)}, which the {rt.label} "
                f"{(rt.lifecycle or {}).get('field')} field does not take (it takes {', '.join(rt.states())})"]

    def workflow_scope_problems(self, wf) -> list[str]:
        """What a workflow about a type whose workflow a scope record chooses (``workflow.from``) would break in that
        type's check (``_from_problems``): a state its state field lacks, which the type's own states list does not take
        from the workflow, the default included. Asked before a workflow is proposed (a draft): once it is approved,
        every later change to the type or to the scope fails on it."""
        rt = self.record_type(wf.record) if wf.record else None
        if rt is None or not rt.lifecycle or not schema.scope_of(rt):
            return []
        return [f"workflow {wf.id} {p}: add the state to the type first, or in the same change"
                for p in self.stray_states(rt, wf)]

    def _unlike(self, rt, wf) -> list[str]:
        """Why a workflow cannot walk the records of a type that names another one, each as what follows "the workflow X": it is about
        another type, is not written as states and edges, or its states are not the type's. ``rt``: the type as written."""
        shape = getattr(wf, "shape", None) or {}
        if not wf.record or not rt.is_a(wf.record):
            return [f"is about {wf.record or 'nothing'}, not {rt.id}"]
        if not shape.get("states"):
            return ["is not written as states and edges"]
        asked = self._as_before(_as_written(rt), wf)
        asked.workflow = {**(rt.workflow or {"when": None}), "id": wf.id, "default": (rt.workflow or {}).get("id")}
        if self._held_before(asked, wf):
            marks = {"in_force": "in force", "locked": "locked", "put_aside": "put aside"}
            return [f"was the workflow of {schema.mid_sentence(rt.plural)} before, and does not mark the state {st!r} as {marks[m]}, which the "
                    f"type does: mark it in the workflow first, so that none of them is let out of it" for st, m in unsaid_marks(asked, wf)]
        if takes_states(asked, wf):
            own = wf.id == (rt.workflow or {}).get("id")   # (the one it names is no other)
            by = "its package holds what is below it" if rt.package and not own else None
            return [] if by is None else [f"has states of its own, and {schema.a_an(schema.mid_sentence(rt.label))} cannot follow "
                                          f"such a workflow yet: {by} by the states of the workflow its type names"]
        if not asked.lifecycle:
            return [f"cannot be followed until the field {schema.STATE_KEY!r} of {schema.a_an(schema.mid_sentence(rt.label))} is given "
                    f"another name, since a record's state is kept under that one"]
        start, first = (shape.get("start") or {}).get("to"), asked.lifecycle.get("initial")
        return self.stray_states(asked, wf) + ([] if start == first else [
            f"starts a record in {start!r}, where {schema.a_an(schema.mid_sentence(rt.label))} starts in {first!r}"])

    def other_workflow_problems(self, tid: str, wid: str | None) -> list[str]:
        """What is wrong with giving records of the type ``tid`` the workflow ``wid`` in place of the one the type names, in words: it is
        in force and about the type, and either has states of its own, which its records then have (``takes_states``), or uses only the
        type's, starts where the type starts and fits it as the type's own does (``lifecycle_fit``)."""
        rt = self._written_type(tid)   # as written, without its own workflow's moves
        if rt is None:
            return [f"there is no type {tid!r}"]
        wf = self._active_workflow(wid) if wid else None
        if wf is None:
            return [f"there is no workflow {wid!r} in force" if wid else "say which workflow it follows"]
        return [f"the workflow {wf.title} {p}" for p in self._unlike(rt, wf)] or \
            [f"the workflow {wf.title}: {p}" for p in lifecycle_fit(rt, wf)]

    def kept_workflows(self) -> list[dict]:
        """The workflows a record in a space may follow, as choices (``{value, label}``): each in force that some type kept in a space
        could name as its own, said with the type it is about."""
        def work():
            out = []
            self._workflows_named([x for t in self.kept_in_spaces() if (rt := self.record_type(t)) for x in (t, *rt.ancestors)])   # (in one read)
            for wid in sorted({*self.db.workflow_versions.distinct("workflow_id", {"status": "active"}), *specifications.proposed()}):
                wf = self._active_workflow(wid)
                if wf is not None and wf.record and any(self.is_a(t, wf.record) and not self.other_workflow_problems(t, wid)
                                                        for t in self.kept_in_spaces()):
                    about = self.record_type(wf.record)
                    out.append({"value": wid, "label": f"{wf.title} ({about.label if about else wf.record})", "about": wf.summary})
            return sorted(out, key=lambda c: c["label"].casefold())
        return work() if specifications.proposed() else self._worked_out(("kept workflows",), work)

    def _from_problems(self, rt, scopes: dict | None = None) -> list[str]:
        """What is wrong with the workflows a type's scope record chooses between (``workflow.from``), in words:
        each one the scope lists, and the type's default, is an approved workflow about the type, written as states
        and edges, using only values of the type's state field, starting where the type starts and fitting the type
        (``lifecycle_fit``); a state two of them share has the same label and tone in both, so labels, lists and
        history stay the type's. Empty for a type that names a workflow of its own."""
        if not schema.scope_of(rt):
            return []
        if not hasattr(self.records, "number_fn"):
            return ["workflow.from: a scope record chooses the workflow only in Nova's own store, not in a store of another kind"]
        ids, problems = self._scope_choices(rt, scopes or {})
        default = rt.workflow["id"]
        seen: dict[str, tuple] = {}  # state -> ((label, tone), the first workflow that says it so)
        for wid in dict.fromkeys([default, *ids]):
            wf = self._active_workflow(wid)
            where = f"workflow.from: the workflow {wid}"
            if wf is None:
                if not getattr(self, "_installing", False):  # a module's types go in before its workflows
                    problems.append(f"{where} is not approved" + ("" if wid == default else
                                                                  ": a scope lists only workflows in force"))
                continue
            problems += [f"{where} {p}" for p in self._unlike(rt, wf)]
            if not rt.is_a(wf.record or "") or not (wf.shape or {}).get("states"):
                continue   # nothing more to compare
            if wid != default:  # the default's fit is checked as the type's own workflow
                problems += [f"workflow {wid}: {p}" for p in lifecycle_fit(rt, wf)]
            for st in wf.shape["states"]:
                words = (st.get("label") or "", st.get("tone") or "")
                prior = seen.setdefault(st["id"], (words, wid))
                if prior[0] != words:
                    problems.append(f"workflow.from: the state {st['id']!r} is {prior[0][0] or 'unlabelled'} "
                                    f"({prior[0][1] or 'no tone'}) in {prior[1]} and {words[0] or 'unlabelled'} "
                                    f"({words[1] or 'no tone'}) in {wid}: workflows a scope chooses between say a "
                                    f"shared state the same way")
        return problems

    def runs_instead(self, rt, wid: str) -> str | None:
        """The workflow that runs in place of ``wid`` for the records of ``rt`` (its ``instead_of``, or that of a type above
        it), or None: ``wid`` starts for them as it does for the type it is about. Everything that asks which workflows start
        for a type asks this. One that is not in force stands in for nothing: until it is, the other goes on starting."""
        new = rt.instead_of.get(wid) if rt is not None else None
        return new if new and self._active_workflow(new) is not None else None

    def _workflow_at_hand(self, wid: str):
        """The workflow ``wid`` in force, or, when it is not, as a module being installed or upgraded, or an overlay being
        upgraded (``_coming``), brings it (its types are checked before its workflows are in); None when there is neither, or
        it cannot be read."""
        got = self._active_workflow(wid)
        if got is None and self.pack and not self.db.workflow_versions.exists({"workflow_id": wid}):
            from . import workflows as wfmod
            coming = getattr(self, "_coming", None)   # of this thread's change
            src = next((p.workflow_sources[wid] for p in [*([coming] if coming else []), *self.pack.all_parts()]
                        if wid in p.workflow_sources), None)
            try:
                got = wfmod.parse(src) if src else None
            except DefinitionError:
                got = None
        return got

    def _instead_of_problems(self, rt) -> list[str]:
        """What is wrong with what a type itself says in ``instead_of``, in words: the workflow that gives way starts on an
        event of a type this one extends (one the organization does not use here gives way already), and the one that runs in
        its place is there, is about this type and starts on the same event of it."""
        return [f"instead_of: {p}" for old, new in rt.says_instead_of.items() if old not in rt.stands_by_workflow
                for p in self.in_place_problems(rt, old, self._workflow_at_hand(new), new)]

    def in_place_problems(self, rt, old: str, mine, new: str = "") -> list[str]:
        """Why the workflow ``mine`` (``new``: its id, where it is not at hand) cannot run in place of ``old`` for ``rt``."""
        out, new = [], new or mine.id
        theirs = self._workflow_at_hand(old)
        if (rt.workflow or {}).get("id") == old:
            out.append(f"{old} is the workflow that walks {schema.a_an(schema.mid_sentence(rt.label))}: name another "
                       f"with \"workflow\", not here")
        elif theirs is None:
            if not getattr(self, "_installing", False) and not self.db.workflow_versions.exists({"workflow_id": old}) \
                    and old not in (getattr(self.pack, "left_out", None) or {}).get("workflows", ()):
                out.append(f"there is no workflow {old!r}")
        elif self._parents_event(rt, theirs) is None:
            out.append(f"{old} does not start on an event of a type {rt.id} extends"
                       + (f" ({', '.join(rt.ancestors)})" if rt.ancestors else "")
                       + (f": it starts on {theirs.event}" if theirs.event else ": it starts on no event"))
        if mine is None:
            if not getattr(self, "_installing", False):   # checked again once the module's workflows are in
                out.append(f"no workflow {new!r} is in force to run in place of {old}")
        elif theirs is not None:
            out += self.stand_in_problems(rt, theirs, mine)
        return out

    @staticmethod
    def _parents_event(rt, wf) -> str | None:
        """What ``wf`` starts on, as the same event of ``rt`` (``record.updated:Page`` is ``record.updated:<rt>``; an event from
        outside about a record is itself), when that is an event of a type ``rt`` extends; else None."""
        said, _, about = (wf.event or "").partition(":")
        if said.startswith("record."):
            return f"{said}:{rt.id}" if about in rt.ancestors else None
        return wf.event if wf.event and wf.record in rt.ancestors else None

    def stand_in_problems(self, rt, theirs, mine) -> list[str]:
        """Why ``mine`` cannot run in place of ``theirs`` for the records of ``rt`` (the type that says ``instead_of``), in
        words: it is about another type, or would not start when ``theirs`` would. The workflow that walks the type's own
        records may stand in too: it is there from the record's first state."""
        if mine.record != rt.id:
            return [f"{mine.id} is about {mine.record or 'nothing'}, not {rt.id}: what runs in place of {theirs.id} is about the "
                    f"type itself"]
        event = self._parents_event(rt, theirs)
        if event is None or mine.event == event or (rt.workflow or {}).get("id") == mine.id:
            return []
        return [f"{mine.id} runs in place of {theirs.id}, so it starts on {event}; it starts on {mine.event or 'no event'}"]

    def stands_in_for(self, wid: str) -> list[tuple]:
        """``[(record type, workflow id)]``: each type that itself says ``wid`` runs in place of that workflow."""
        return [(rt, old) for rt in self.record_types().values() for old, new in rt.says_instead_of.items() if new == wid]

    def _module_reach(self, mid: str) -> set[str]:
        """The modules a module stands on: those it requires, and those they require (not itself)."""
        reach, todo = set(), [mid]
        while todo:
            for r in self.module_requires(todo.pop()):
                if r not in reach:
                    reach.add(r)
                    todo.append(r)
        return reach

    def _link_reach_problems(self, rt: schema.RecordType) -> list[str]:
        """Where a link of a module's type may point: at the core's types, its own module's and those of the modules
        it requires (as a type extends only those: ``_chain_problems``), never at any record (``*``). A link one
        module added to another's type by ``extends/`` is that module's, and reaches as far as it does. A link a type
        takes from its parent as it is, or narrows, was checked on the parent. An organization's own type points where it
        likes (an organization stands on every module it has)."""
        mine = self._owner_of("type", rt.id)
        if not mine:
            return []
        parent = self.record_type(rt.extends) if rt.extends and rt.extends not in schema.bases() else None
        had = {x["rel"]: x for x in parent.links} if parent else {}
        added = {rel: mid for mid, frag in definitions.additions(rt.source)
                 for rel in schema.link_rels(frag)}
        out = []
        for x in rt.links:
            old = had.get(x["rel"])
            if old and ("*" in old["to"] or set(x["to"]) <= set(old["to"])):
                continue
            who = added.get(x["rel"], mine)
            reach = {who} | self._module_reach(who)
            for t in x["to"]:
                if t == "*":
                    out.append(f"link {x['rel']!r}: to = [\"*\"] is for an organization's own types: a module's link names the "
                               f"record types it may point at")
                    continue
                theirs = None if t in schema.bases() or t == schema.ROOT else self._owner_of("type", t)
                if theirs is not None and theirs not in reach:
                    whose = f"the {theirs} module's" if theirs else "the organization's own"
                    out.append(f"link {x['rel']!r}: {t} is {whose}, and the {who} module stands on its own: its links "
                               f"point at the core's types, its own and those of the modules it requires")
        return out

    def _chain_problems(self, rt: schema.RecordType) -> list[str]:
        """Where a type under one of the hub's may be: a module's type is under the core's, its own module's or
        those of the modules it requires (a module stands on its own); and only in the hub's own store, which finds
        a family's records at once."""
        out = []
        if not hasattr(self.records, "number_fn"):
            out.append(f"extends: this organization keeps its records in a store of their own, where a "
                       f"type extends only the core's base types ({', '.join(sorted(schema.bases()))}), "
                       f"not {rt.extends}")
        mine, theirs = self._owner_of("type", rt.id), self._owner_of("type", rt.extends)
        if mine and theirs != mine:
            reach = self._module_reach(mine)
            if theirs not in reach:
                whose = f"the {theirs} module's" if theirs else "the organization's own"
                out.append(f"extends: {rt.extends} is {whose}, and the {mine} module stands on its own: its types "
                           f"extend the core's, its own and those of the modules it requires")
        return out

    def _descendant_problems(self, rt: schema.RecordType, but=()) -> list[str]:
        """Each type under this one (``but`` these), read again under it as checked: a new version that one of them would no longer
        hold under is refused. The types under those are read the same way, under them."""
        # per thread: a type being checked in one is no reason for another, checking a text of its own, to pass it unread
        checking = self.__dict__.setdefault("_rechecking", threading.local()).__dict__.setdefault("types", set())
        if rt.id in checking:
            return []
        checking.add(rt.id)
        out = []
        try:
            table, col, _ = DEFINITIONS["type"]
            for row in self.db[table].find({"status": "active"}):
                if row[col] == rt.id or row[col] in but or self._extends_of(row["source"]) != rt.id:
                    continue
                try:
                    schema.parse(row["source"], self, parent=rt)
                except DefinitionError as exc:
                    next_step = []
                    if not rt.lifecycle and {"lifecycle", "package"} & set(remarks.loads(row["source"])):
                        next_step = [f". {rt.label} no longer says states: take lifecycle and package out of {row[col]} (a workflow of its "
                                     f"own says its states and moves), have that approved, then upgrade again"]
                    out.append(specifications.reason(f"{row[col]} would no longer hold: ", *specifications.between("; ", exc.problems), *next_step))
        finally:
            checking.discard(rt.id)
        return out

    def _package_problems(self, rt: schema.RecordType, known: set) -> list[str]:
        """What ``[package]`` names must be so, checked from either side (types come in one by one, in any order, so a type
        not there yet is checked when it arrives): each contents type lists the package, or another of its contents,
        among its owners, so a record below the package can be of it; a package is not among the contents; and packages
        do not nest: no package type is owned by another package type, whichever way round (and a record of one is never
        below another's, which every write checks)."""
        out = []

        def held(pt: schema.RecordType, crt: schema.RecordType) -> None:
            """``crt`` is named as contents by the package type ``pt``."""
            if crt.package:
                out.append(f"package.contents: {crt.label} is a package itself: packages do not nest")
            owners = (crt.owner or {}).get("target") or []
            below = [c for c in pt.package["contents"] if c != crt.id and not crt.is_a(c)]
            if not any(o == pt.id or pt.is_a(o) or any(self.is_a(c, o) or self.is_a(o, c) for c in below) for o in owners):
                out.append(f"package.contents: {crt.label} is not owned by {pt.label} or by what it holds (its owner says "
                           f"{' or '.join(owners) or 'nothing'}), so none of its records is below one")
        if rt.package:
            for t in rt.package["contents"]:
                crt = self.record_type(t) if t != rt.id else None
                if crt is not None:
                    held(rt, crt)
        for pt in self.record_types().values():  # ... and this type, named as contents by a package already there
            if pt.package and pt.id != rt.id and any(rt.is_a(c) for c in pt.package["contents"]):
                held(pt, rt)
        if rt.package:
            for o in self.record_types().values():
                if o.package and o.id != rt.id:
                    for a, b in ((rt, o), (o, rt)):
                        if any(x == b.id or self.is_a(x, b.id) for x in (a.owner or {}).get("target", [])):
                            out.append(f"package: {a.label} is owned by {b.label}: packages do not nest")
        return list(dict.fromkeys(out))

    def _part_problems(self, rt: schema.RecordType, known: set) -> list[str]:
        """What a type says of other types must be so: a move's check reads parts that are part of it and records
        whose reference field points at it (``linked.<type>.<field>``). A type named but not readable yet (a pack
        installing its types one by one) is checked when it is."""
        out = []
        if rt.part_of and rt.slug in hooks.segments(self.pack):
            out.append(f"slug: {rt.slug!r} already follows a record's address here (pages a module answers): give this part "
                       f"another one")
        for t in (rt.lifecycle or {}).get("transition", []):  # a move's check reads parts of this type
            for c in t.get("check") or []:
                for pid in c["parts"]:
                    prt = self.record_type(pid) if pid != rt.id else None
                    where = f"lifecycle.transition to {t['to']!r}: check: parts.{pid}"
                    if pid not in known:
                        out.append(f"{where}: there is no record type {pid!r}")
                    elif prt is not None and not (prt.part_of and any(x == rt.id or rt.is_a(x)
                                                                      for x in prt.part_of["target"])):
                        out.append(f"{where}: {schema.a_an(schema.mid_sentence(prt.label))} is not part of {schema.a_an(schema.mid_sentence(rt.label))}")
                    elif prt is not None:
                        for src in (c.get("must"), c.get("when")):
                            for path in expr.paths(src) if src else []:
                                bits = path.split(".")
                                if bits[:2] == ["parts", pid] and len(bits) > 4 and prt.field(bits[4]) is None:
                                    out.append(f"{where}: {schema.a_an(schema.mid_sentence(prt.label))} has no field {bits[4]!r}")
                for key in c.get("linked") or []:  # and the records of a type whose reference field names this one
                    tid, fname = key.split(".", 1)
                    lrt = rt if tid == rt.id else self.record_type(tid)
                    f = lrt.field(fname) if lrt is not None else None
                    hand = f is None and lrt is not None and next((x for x in lrt.links if x["rel"] == fname), None)
                    where = f"lifecycle.transition to {t['to']!r}: check: linked.{key}"
                    if tid not in known:
                        out.append(f"{where}: there is no record type {tid!r}")
                    elif lrt is None:
                        continue
                    elif hand:  # a link its records make by hand: it must be one that may point at this type
                        if "*" not in hand["to"] and not any(rt.is_a(x) for x in hand["to"]):
                            out.append(f"{where}: {schema.a_an(schema.mid_sentence(lrt.label))}'s {hand['label'].lower()} does not point at a "
                                       f"{schema.mid_sentence(rt.label)}")
                    elif f is None or f["type"] != "reference":
                        out.append(f"{where}: {schema.a_an(schema.mid_sentence(lrt.label))} has no reference field {fname!r}")
                    elif not any(x in ("*", schema.ROOT) or x == rt.id or rt.is_a(x) for x in f["target"]):
                        out.append(f"{where}: {schema.a_an(schema.mid_sentence(lrt.label))}'s {f['label'].lower()} does not point at a "
                                   f"{schema.mid_sentence(rt.label)}")
                    else:
                        for src in (c.get("must"), c.get("when")):
                            for path in expr.paths(src) if src else []:
                                bits = path.split(".")
                                if bits[:3] == ["linked", tid, fname] and len(bits) > 5 and lrt.field(bits[5]) is None:
                                    out.append(f"{where}: {schema.a_an(schema.mid_sentence(lrt.label))} has no field {bits[5]!r}")
        return out

    # ------------------------------------------------------------------ screens
    def screen(self, sid: str, version: int | None = None) -> schema.Screen | None:
        """The shared screen ``sid`` in force (or a version of it), as written: no type's own field names yet."""
        return self._def_get("screen", sid, version)

    def screen_for(self, rt, name: str, rec: dict | None = None) -> schema.Screen | None:
        """Which screen has this name on this record: the one place that says so, for a form, a page, an export or an agent, and for
        what names a screen (a move, a state's work, a field of the record that holds the name). Its tabs, with the names of the
        type's own fields. None when none has the name: an action's form then shows every field, and whoever asked for another name
        says there is none. ``rt``: the record's type, or the type of one about to be made. ``rec``: the record, or as much
        as is known of one about to be made (what it is kept in): the record specification of its space may give its type another screen
        there (``specifications.screen_of``). Without it, what Standard names, else what the type's text still says. One that
        only stands for what the type draws is read from the type (``screen_rows.stands_for``)."""
        sid, _ = self.shared_screen_of(rt, name, rec)
        return self._screen_as(rt, name, sid)

    def _screen_written(self, rt, name: str) -> schema.Screen | None:
        """``screen_for`` by what the type's text says alone."""
        return self._screen_as(rt, name, rt.shared_screens.get(name))

    def _screen_as(self, rt, name: str, sid: str | None) -> schema.Screen | None:
        if sid is None:
            return rt.own_screen(name)
        sc = self.screen(sid)
        return screensmod.as_shown(rt, name, sc) if sc is not None else None

    def shared_screen_of(self, rt, name: str, rec: dict | None = None) -> tuple[str | None, bool]:
        """The shared screen that has this name on this record, by its id (None when the type draws its own, or none has the name), and
        whether the record's space chose it."""
        given = specifications.screen_of(self, rt, name, rec)
        if given and screen_rows.stands_for(self, rt, name, given):
            given = None
        return given or rt.shared_screens.get(name), bool(given) and rec is not None

    def screens_of(self, rt, rec: dict | None = None) -> dict[str, schema.Screen]:
        """A record's screens by name, the actions first (``screen_for``)."""
        names = dict.fromkeys([*schema.OPS, *self.screen_names(rt)])
        got = {name: self.screen_for(rt, name, rec) for name in names}
        return {name: sc for name, sc in got.items() if sc is not None}

    def screen_names(self, rt) -> list[str]:
        """The names the records of ``rt`` have screens under, the actions first: those its text says, those a specification gives it,
        and those a workflow it can be on asks for."""
        given = [g["action"] for g in specifications.screens_given(self) if g["type"] == rt.id and g["action"] != schema.BESIDE]   # (no form)
        return list(dict.fromkeys([*(n for n in schema.OPS if n in rt.screen_names or n in given), *rt.screen_names, *given,
                                   *self._asked_screen_names().get(rt.id, ()), *self._made_screen_names().get(rt.id, ())]))

    def _made_screen_names(self) -> dict[str, list[str]]:
        """The names the screens in force were made to be picked under, of each type (``screen_to_pick``): a specification may
        give one before any workflow that asks the name is in force."""
        def work():
            made: dict[str, list[str]] = {}
            for row in self.db[self.KINDS["screen"][0]].find({"status": "active"}, fields=["pick"]):
                if (p := row.get("pick")) and p["name"] not in (*schema.OPS, schema.BESIDE):
                    made.setdefault(p["type"], []).append(p["name"])
            return made
        return self._worked_out(("made screen names",), work)

    def _asked_screen_names(self) -> dict[str, list[str]]:
        """The names the workflows ask screens by, of each type they walk."""
        def work():
            asked: dict[str, list[str]] = {}
            for wf in (w["workflow"] for w in self.workflows()):
                if names := [n for _, _, asks in screensmod.flow_names(wf) for said in asks for n in screensmod.chosen(said)]:
                    for kin in self.types_walked(wf):
                        asked.setdefault(kin.id, []).extend(names)
            return asked
        return self._worked_out(("asked screen names",), work)

    def shown_as(self, sid: str) -> list[tuple[schema.RecordType, list[str]]]:
        """Where a shared screen is used: each record type in force that has it, with the names it has it under."""
        return [(rt, names) for rt in self.record_types().values()
                if (names := [n for n in rt.screen_names if rt.shared_screens.get(n) == sid])]

    def kept_screens(self) -> list[dict]:
        """The shared screens in force, as choices (``{value, label}``), by title."""
        def work():
            got = [sc for sid in self._def_ids("screen") if (sc := self.screen(sid)) is not None]
            return [{"value": sc.id, "label": sc.title, "about": sc.summary} for sc in sorted(got, key=lambda sc: (sc.title.casefold(), sc.id))]
        return self._worked_out(("kept screens",), work)

    def kept_screen_names(self) -> list[dict]:
        """What a space may give a screen for, as choices (``{value, label}``): the actions, then each other name that a type it may hold
        has a screen under."""
        def work():
            said = specifications.ACTIONS
            # (of a type no space holds, only what specifications give and workflows ask: no type is read for it)
            more = {n for t in self.kept_in_spaces() for n in self.screen_names(self.record_type(t))}
            more = {n for n in {*more, *(g["action"] for g in specifications.screens_given(self)),
                                *(x for names in [*self._asked_screen_names().values(), *self._made_screen_names().values()] for x in names)}
                    if n not in said}
            return [{"value": n, "label": f"{w[:1].upper()}{w[1:]}"} for n, w in said.items()] + [{"value": n, "label": n} for n in sorted(more)]
        return self._worked_out(("kept screen names",), work)   # (asked with every reading of the types, as the types a space may hold are)

    def given_as(self, sid: str) -> list[str]:
        """The specifications in force that give some type the shared screen ``sid``, by reference."""
        return list(dict.fromkeys(g["by"] for g in specifications.screens_given(self) if g["screen"] == sid))

    def used_as_view(self, sid: str) -> bool:
        """Whether a type in force, or a specification in force, has this shared screen as a record's page."""
        return any(rt.shared_screens.get("view") == sid for rt in self.record_types().values()) \
            or any(g["action"] == "view" and g["screen"] == sid for g in specifications.screens_given(self))

    def can_be_page(self, sc: schema.Screen) -> bool:
        """Whether a screen may be picked for a record's page: it says it is shown, or, written before it could say, it is one already."""
        return sc.shows if sc.shows is not None else self.used_as_view(sc.id)

    def screen_to_pick(self, sid: str, version: int, spec: str, tid: str, name: str) -> None:
        """A screen made for a space: the version remembers where it is to be picked, which is done once it is in force."""
        table = self.KINDS["screen"][0]
        with self._definitions_change():   # the names a type has screens under change with it (``_made_screen_names``)
            self.db[table].update({"_id": f"{sid}@{version}"}, {"$set": {"pick": {"spec": spec, "type": tid, "name": name}}})
            self._defs_reset()
        self._screen_picked(sid, version)   # (one that came into force as it was proposed)

    def _screen_picked(self, sid: str, version: int) -> None:
        """The screen version that was made for a type's name in a specification is in force: the specification's change says
        so, written as whoever made the screen, under the same checks as any change of theirs. One in force becomes a change that
        is sent for approval; a draft gets the line and is left to whoever writes it; one that waits for approval stays as it is,
        and so does any where the screen was not made by a person who is still here: the screen's page says where to pick it."""
        from .hub import HubError
        row = self.db[self.KINDS["screen"][0]].get(f"{sid}@{version}")
        pick = (row or {}).get("pick")
        if not pick or row["status"] != "active":
            return
        spec, tid, name = pick["spec"], pick["type"], pick["name"]
        rec = self.records.read(*spec.split("/", 1))
        who = next((m for m in self.members("person") if m["id"] == row["author"] and m["status"] == "active"), None)
        if not rec or not who or rec.get(approved.STATUS) not in (approved.DRAFT, approved.IN_FORCE):
            return
        rows = [r for r in rec.get("screens") or [] if (r["type"], r.get("action")) != (tid, name)]
        try:
            with self.db:
                was = rec[approved.STATUS]
                if was == approved.IN_FORCE:
                    self.move_record(who, spec, approved.DRAFT)
                self.update_record(who, spec, {"screens": [*rows, {"type": tid, "action": name, "screen": sid}]})
                if was == approved.IN_FORCE:
                    self.move_record(who, spec, approved.REVIEW)
        except (HubError, DefinitionError) as exc:
            logging.getLogger(__name__).warning("screen %s was not picked in %s: %s", sid, spec, type(exc).__name__)

    def screen_names_proposed(self, tid: str) -> list[str]:
        """The names screens that are proposed or in force were made for, of the type ``tid`` (``screen_to_pick``)."""
        table = self.KINDS["screen"][0]
        rows = self.db[table].find({"pick.type": tid, "status": {"$in": ["proposed", "active"]}}, fields=["pick"])
        return sorted({r["pick"]["name"] for r in rows} - {schema.BESIDE})   # (no form that a workflow could ask)

    def check_screen(self, sc: schema.Screen) -> list[str]:
        """Why a shared screen cannot come into force: each record type in force that uses it, or is given it by a specification,
        can show it. One that says what type it is for: there is such a type, and it has the fields."""
        out = []
        if sc.of_type == schema.ROOT:
            if not screen_widgets.any_record(sc):
                out = [f'for: a screen for {schema.ROOT} stands beside the page of any record, so it is shown ("shows": true) and holds lists that '
                       f'actions give, no fields']
        elif sc.of_type:
            of = self.record_type(sc.of_type)
            out = [f"for: there is no record type {sc.of_type!r} in force"] if of is None else [
                p for name in sc.suggested or ("",) for p in screensmod.misfits(of, name, sc)]
        out += screen_widgets.problems(self, sc)
        return out + [p for rt, names in self.shown_as(sc.id) for n in names for p in screensmod.misfits(rt, n, sc)] + [
            specifications.reason(specifications.Of(g["by"]), f" gives it to a type that can't show it: {p}") for g in specifications.screens_given(self)
            if g["screen"] == sc.id and (rt := self.record_type(g["type"])) is not None and not screen_rows.stands_for(self, rt, g["action"], sc.id)
            for p in screensmod.misfits(rt, g["action"], sc)]

    def _screen_problems(self, rt: schema.RecordType) -> list[str]:
        """The shared screens a type names (``screens``): each is one in force, and one the type can show."""
        out = []
        for name, sid in rt.shared_screens.items():
            sc = self.screen(sid)
            out += screensmod.misfits(rt, name, sc) if sc is not None else [f"screens: {name}: there is no screen {sid!r}"]
        if not rt.workflow and not out and rt.shared_screens:   # (else its workflow may ask it: a way out's screen)
            decided = schema.decided_by_move(self._asking(rt)) if rt.lifecycle else {}
            out += [schema.UNASKED.format(n) for n, moves in decided.items() if not moves]
        for g in specifications.screens_given(self):   # and those a specification gives it
            if g["type"] == rt.id and (sc := self.screen(g["screen"])) is not None and not screen_rows.stands_for(self, rt, g["action"], sc.id):
                out += [specifications.reason(f"the screen {sc.title}, which ", specifications.Of(g["by"]), f" gives it: {p}")
                        for p in screensmod.misfits(rt, g["action"], sc)]
        return out

    # ------------------------------------------------------------------ screens a workflow asks
    def types_walked(self, wf) -> list[schema.RecordType]:
        """The record types a workflow can be on: those of its ``record``'s family whose own it is (the one a type names, one a scope
        record may choose for it, one its records carry), or all of them when it is no type's own (work about a record)."""
        kin = [rt for t in (self.family(wf.record) if wf.record else []) if (rt := self.record_type(t)) is not None and not rt.abstract]
        return [rt for rt in kin if wf.id in self.own_workflows(rt)] or kin

    def given_screen_problems(self, rows: list[dict]) -> list[str]:
        """What would be wrong with the workflows in force on records that are given these screens (``rows`` of a specification that is
        not in force yet), beside what is wrong with them anyway."""
        given = {(r["type"], r["action"]): r["screen"] for r in rows if r.get("action") not in schema.OPS}
        return [f"{wf.title}: {p}" for w in (self.workflows() if given else ()) for wf in [w["workflow"]]
                if any((rt.id, n) in given for rt in self.types_walked(wf) for n in self.screen_names(rt))
                for held in [self._flow_screen_problems(wf)] for p in self._flow_screen_problems(wf, given) if p not in held]

    def screens_missing(self, wf) -> list[str]:
        """The names ``wf`` asks or shows a screen by that no screen has for a type it can be on, in words for whoever approves it:
        such a way asks only what it names itself, and what its gates need, and such an automation asks nobody. Not a refusal (#766)."""
        if not wf.record:
            return []
        out = []
        for _, e, asks in screensmod.flow_names(wf):
            for rt in self.types_walked(wf):
                for name in dict.fromkeys(n for said in asks for n in screensmod.chosen(said)):
                    if self.screen_for(rt, name) is None:
                        out.append(f"the screen “{name}” is missing for {schema.mid_sentence(rt.label)}: the way out {e['id']} asks only "
                                   f"what it names itself")
        for s in [*wf.steps, *wf.on_cancel]:
            name = str((s.params or {}).get("screen") or "").strip() if s.action == "screen.show" else ""
            if name and "{{" not in name and not (s.params or {}).get("ref"):
                out += [f"the screen “{name}” is missing for {schema.mid_sentence(rt.label)}: the step {s.id} asks nobody to fill it in, "
                        f"and what it holds is filled in on the record's own page" for rt in self.types_walked(wf) if self.screen_for(rt, name) is None]
        return list(dict.fromkeys(out))

    def flow_screen_problems(self, wf) -> list[str]:
        """``_flow_screen_problems`` on the types' usual screens, then on those each space gives them, said with whose they are."""
        out = self._flow_screen_problems(wf)
        by: dict[str, dict] = {}
        for rt in self.types_walked(wf):
            for ref, names in specifications.names_given(self, rt.id).items():
                by.setdefault(ref, {}).update({(rt.id, n): sid for n, sid in names.items()})
        return out + [specifications.reason(specifications.Of(ref), f": {p}") for ref, given in by.items()
                      for p in self._flow_screen_problems(wf, given) if p not in out]

    def type_following(self, rt, wf):
        """``rt`` as a record that follows ``wf`` would have it, in force or not: what a check of a workflow asks of the type it is
        about, before any record carries it."""
        base = _as_written(rt)
        named = (rt.workflow or {}).get("default") or (rt.workflow or {}).get("id")
        base.workflow = {**(rt.workflow or {"when": None}), "id": wf.id, "default": named}
        return self._with_workflow_moves(base, None, wf)

    def _flow_screen_problems(self, wf, given: dict | None = None) -> list[str]:
        """Why the screens a workflow asks on its ways out and of its work (``screen``) cannot be: for every type it can be on, the
        record has a screen of that name, which shows something a person gives and whatever the type says the move needs; a field is
        asked once, on the screen or by the work itself; and no move from any state goes round it. Nor may those its automations
        show (``shown.step_problems``). ``given``: the shared screens a space gives instead, by (type, name)."""
        def look(rt, name):
            sid = (given or {}).get((rt.id, name))   # (one that only stands for what the type draws is read from the type, as a record's is)
            sc = self.screen(sid) if sid and not screen_rows.stands_for(self, rt, name, sid) else None
            return screensmod.as_shown(rt, name, sc) if sc is not None else self.screen_for(rt, name)
        out = shownmod.step_problems(self, wf, look)
        asked = screensmod.flow_names(wf)
        if not asked:
            return out
        if not wf.record:
            return [*out, "screen: the workflow is about no record, so there is no screen of one to fill in"]
        for rt in self.types_walked(wf):
            on = self.type_following(rt, wf)
            for where, e, asks in asked:
                names = list(dict.fromkeys(n for said in asks for n in screensmod.chosen(said)))
                got = {n: look(rt, n) for n in names}   # (one that is missing asks nothing: ``screens_missing`` says so)
                out += [f"{where}: screen: when reads {p}, and {rt.label} has no such field" for said in asks if isinstance(said, list)
                        for c in said if c.get("when") for p in expr.paths(c["when"])
                        if p.startswith("record.") and p.split(".")[1] not in {"id", "meta", *(f["path"].split(".")[0] for f in rt.fields)}]
                if not all(got.values()):
                    continue
                every = screensmod.row_asked(rt, schema.move_row([], "", by="workflow", label="", screens=names), got)["asks"]
                if not every:
                    out.append(f"{where}: screen: nothing on it is a person's to fill in on {rt.label}")
                for t in (on.lifecycle or {}).get("transition", []):
                    if t.get("edge") == e["id"] or t.get("screens") and e["from"] in t["from"] and t["to"] == e["to"]:
                        for turn in screensmod.in_turn(asks):   # (each screen a condition may choose asks what the move needs)
                            on_it = every if turn == names else screensmod.row_asked(
                                rt, schema.move_row([], "", by="workflow", label="", screens=turn), got)["asks"]
                            if gone := screensmod.left_out(rt, t, on_it):
                                which = f"the {' and '.join(turn)} screen" if len(names) > len(turn) and turn else "the screen"
                                out.append(f"{where}: screen: {rt.label} needs {', '.join(gone)} to move to {t['to']!r}: {which} shows "
                                           f"{'it' if len(gone) == 1 else 'them'}, or the type's own move asks {'it' if len(gone) == 1 else 'them'}")
                    elif "*" in t["from"] and t["to"] == e["to"] and t["by"] != "workflow":
                        out.append(f"{where}: screen: {rt.label}'s own move to {t['to']!r} is made from any state, and would not ask it: "
                                   f"say in the type which states that move leaves")
                steps = [s for s in wf.steps if s.at_state == e["from"]]
                out += [f"step {s.id}: field {f['name']}: the screen asks it of the {schema.mid_sentence(rt.label)} itself: take it out of one of them"
                        for s in steps for f in s.fields if f["name"] in every or f["name"] in (screensmod.ANSWER, agent_screens.LEFT)]
        return list(dict.fromkeys(out))

    # ------------------------------------------------------------------ views
    def _person_path_problem(self, rt, path: str) -> str | None:
        """What is wrong with a view's path through a person a record of ``rt`` names (``assignee.manager``), or None."""
        try:
            views_query.resolve(self.record_type, rt, path)
        except ValueError as exc:
            return str(exc)
        return None

    def check_view(self, v: viewmod.View) -> list[str]:
        problems = []
        types, roles = self.type_ids(), self.role_ids()
        flows = set(self.db.workflow_versions.distinct("workflow_id", {"status": {"$in": ["active", "proposed"]}}))
        if self.pack:
            flows |= {wid for p in self.pack.all_parts() for wid in p.workflow_sources}
        for r in v.roles:
            if r not in roles:
                problems.append(f"roles: there is no group {r!r}")
        if v.of and v.of not in types:
            problems.append(f"of: there is no record type {v.of!r}")
        elif v.of and v.of not in self.subject_types():
            # a record of any other type: its widgets reach records through a field that points at it (``via``)
            sees = self.record_type(v.of)
            label = schema.mid_sentence(sees.label if sees else v.of)
            ties = [w for w in v.widgets if w.get("via") or w.get("under_of")   # a widget of what is anywhere under it
                    or w["kind"] in viewmod.UNSOURCED or schema.viewer_part(w["kind"])]                          # or one that lists nothing: links, or a picture, which says itself what it is of
            if not ties:
                problems.append(f"of: a view is of a record work is about ({', '.join(sorted(self.subject_types()))}); "
                                f"{v.of} is not one (or say via in a widget: the field of its records that points "
                                f"at one; or, of what is kept in one, a condition that says under of)")
            for i, w in enumerate(v.widgets if ties else []):
                if w["source"] == "signatures":
                    problems.append(f"widget {w['title'] or i + 1}: {schema.a_an(label)} is not a record work is about, so it "
                                    f"has no sign-offs of its own to show")
                elif any_record.is_any(w) and not w.get("under_of"):
                    problems.append(f"widget {w['title'] or i + 1}: {schema.a_an(label)} is not a record work is about, so a widget "
                                    f"of records of any type says what ties them to it: record.place under of")
                elif w["source"] == "records" and not w.get("via") and not w.get("under_of"):
                    problems.append(f"widget {w['title'] or i + 1}: {schema.a_an(label)} is not a record work is about, so a "
                                    f"widget of records reaches them through a field that points at it: say via = "
                                    f"that field")
        fixed = {"me": "", **({"of": {}} if v.of else {}),
                 **({"period": {"from": "2000-01-01", "through": "2000-01-01", "before": "1999-12-31"}}
                    if v.period else {})}
        for i, w in enumerate(v.widgets):
            where = f"widget {w['title'] or i + 1}"
            w = views_rows.resolved(self, w)
            if schema.viewer_part(w["kind"]):
                rt = self.record_type(v.of) if v.of in types else None
                if not v.of:
                    problems.append(f"{where}: a document viewer shows a file of the record a view is of (say \"of\" = the type)")
                elif rt is not None and (rt.field(w["of"]) or {}).get("type") != "attachment":
                    problems.append(f"{where}: {rt.label} has no field {w['of']!r} that holds a file")
                continue
            if w["kind"] == "picture":
                if w["closed"]:   # one the writer may not open, by its mark: put back as it was when the view is saved
                    continue
                kind = self.record_type(w["picture"].partition("/")[0])
                if kind is None or not kind.is_a(pictures.PICTURE):
                    problems.append(f"{where}: {w['picture'].partition('/')[0]!r} is not a type of picture")
                continue
            if w["source"] == "action":
                problems += [f"{where}: {p}" for p in list_actions.problems(self, w["action"], None)]
                continue
            worked = views_query.computed(self, w)  # its numbers worked out in the database: every path resolved
            hist = w["kind"] == "history"           # its own: every path resolved by views_history
            if any_record.is_any(w):
                problems += any_record.problems(self, w, where, v.of) + self._add_problems(w, v.of, types, where)
            elif w["source"] in ("records", "signatures") and w["type"] and w["type"] not in types:
                problems.append(f"{where}: there is no record type {w['type']!r}")
            elif w["source"] == "records" and w["type"]:
                rt = state_keys.viewed(self, w["type"]) if not hist else self.record_type(w["type"])
                if w.get("via") and rt is not None and v.of in types:  # the field that points at the viewed record
                    why = views_query.via_problem(self.record_type, rt, w["via"], v.of)
                    if why:
                        problems.append(f"{where}: {why}")
                if w.get("every_kind") and rt is not None and schema.tree_base(rt) is None:
                    problems.append(f"{where}: every_kind lists every kind of page in a type's tree, and {rt.label} "
                                    f"is in no tree of kinds (a type under the core's Page)")
                for q in ([{"where": w.get("where")}, *(w.get("quick") or [])] if rt else []):
                    try:
                        node = expr.Parser(q["where"]).parse() if q["where"] else None
                        why = node and (views_query.under_problem(self, rt, node, v.of) or finished.problem(self, rt, node))
                    except expr.ExprError:
                        continue  # said when the view is read
                    if why:
                        problems.append(f"{where}: where: {why}")
                names = {f["name"] for f in rt.fields} | rt.top_keys() | {"title"} if rt else set()  # (title: how a record is named)
                plain = [*w["columns"], *([{"path": w["sort"]}] if w.get("sort") else []),
                         *([{"path": w["group_by"]}] if w["group_by"] and not worked and not hist else []),
                         *([{"path": w["lanes"]}] if w.get("lanes") else [])]
                for c in plain:
                    if views_words.computed(c):
                        continue
                    if rt and person_paths.reaches(rt, c["path"]):
                        problems += [f"{where}: {why}" for why in [self._person_path_problem(rt, c["path"])] if why]
                    elif rt and c["path"].split(".")[0] not in names:
                        problems.append(f"{where}: {rt.label} has no field {c['path']!r} (its fields: "
                                        f"{', '.join(f['name'] for f in rt.fields)})")
                for i, q in enumerate(w.get("quick") or [], 1):  # a chip's condition names fields the type has
                    try:
                        read = expr.paths(q["where"])
                    except expr.ExprError:
                        continue  # said when the view is read
                    for p in read:
                        root, _, rest = p.partition(".")
                        if rt and root in ("record", "row") and person_paths.reaches(rt, rest):
                            continue  # said below
                        if rt and root in ("record", "row") and rest and rest not in (expr.WORK, expr.FORCE) and rest.split(".")[0] not in names:
                            problems.append(f"{where}: quick filter {i}: where: {rt.label} has no field "
                                            f"{rest.split('.')[0]!r} (its fields: "
                                            f"{', '.join(f['name'] for f in rt.fields)})")
                for cond in ([w["where"], *(q["where"] for q in w.get("quick") or [])] if rt else []):  # the people it reaches
                    try:
                        read = expr.paths(cond) if cond else []
                    except expr.ExprError:
                        continue
                    for p in dict.fromkeys(p.partition(".")[2] for p in read if p.partition(".")[0] in ("record", "row")):
                        if person_paths.reaches(rt, p):
                            why = "a record's versions don't say who had it, nor who asked for it" if hist else self._person_path_problem(rt, p)
                            problems += [f"{where}: where: {why}"] if why else []
                if rt:
                    problems += views_rows.problems(self.record_type, rt, w, where)
                    problems += views_words.problems(rt, w, views_rows.table(self, w), where)
                if rt and worked:
                    try:
                        views_query.columns_of(functools.partial(state_keys.viewed, self), rt, w)
                    except ValueError as exc:
                        problems.append(f"{where}: {exc}")
                edit = self.screen_for(rt, "edit") if rt and w.get("edit") else None
                if rt and w.get("edit") and not any(schema.in_place(rt, c["path"], edit) or schema.shows_state(rt, c["path"])
                                                          for c in viewmod.shown_columns(w)):
                    offers = ", ".join(f["name"] for f in schema.in_place_fields(rt, edit)) or "none"
                    problems.append(f"{where}: edit: none of its columns is a field of {rt.label} that is changed in a list "
                                    f"(those are: {offers})")
                if rt and w.get("order") and not schema.rank_field(rt):
                    problems.append(f"{where}: order = \"rank\" keeps the order people drag records to, and "
                                    f"{rt.label} has no field that holds it (a string field with rank = true)")
                if rt and w.get("sections"):
                    sf = rt.field(w["sections"])
                    if sf is None:
                        problems.append(f"{where}: sections: {rt.label} has no field {w['sections']!r} (its fields: "
                                        f"{', '.join(f['name'] for f in rt.fields)})")
                    elif sf["type"] != "reference" or sf.get("list") or "*" in sf["path"]:
                        problems.append(f"{where}: sections: {sf['label']} is not a reference to one record, so "
                                        f"a list cannot be split by it (a section is each record it may point at)")
                    elif w.get("sections_where"):  # the condition reads fields of the records a section may be
                        try:
                            read = expr.paths(w["sections_where"])
                        except expr.ExprError:
                            read = []
                        for t in sf["target"]:
                            st = self.record_type(t)
                            have = {f["name"] for f in st.fields} | st.top_keys() if st else None
                            for p in read:
                                root, _, rest = p.partition(".")
                                if have is not None and root in ("record", "row") and rest \
                                        and rest.split(".")[0] not in have:
                                    problems.append(f"{where}: sections: where: {st.label} has no field "
                                                    f"{rest.split('.')[0]!r} (its fields: "
                                                    f"{', '.join(f['name'] for f in st.fields)})")
                if rt and hist:
                    try:
                        views_history.history_columns(self.record_type, rt, w)
                    except ValueError as exc:
                        problems.append(f"{where}: {exc}")
                    ot = self.record_type(v.of) if v.of else None
                    if ot is not None:
                        problems += views_history.of_problems(self.record_type, ot, w, where)
                if rt and w["kind"] in ("timeline", "calendar"):
                    dates = [f["name"] for f in rt.fields if f["type"] in ("date", "datetime") and not f.get("list")
                             and "*" not in f["path"]]
                    for k in ("start", "end") if w["kind"] == "timeline" else ("date",):
                        f = rt.field(w[k]) if w.get(k) else None
                        if not w.get(k) or w[k] == views_query.CHANGED:
                            continue  # none: said by the widget; when it last changed: every record has it
                        if f is None:
                            problems.append(f"{where}: {k}: {rt.label} has no field {w[k]!r} (its date fields: "
                                            f"{', '.join(dates) or 'none'})")
                        elif f["name"] not in dates:
                            problems.append(f"{where}: {k}: {f['label']} is not a date or a time ({f['type']}): "
                                            + ("a timeline's start and end are date fields" if k != "date" else "a calendar's date is a date field")
                                            + f" (its date fields: "
                                            f"{', '.join(dates) or 'none'})")
                if rt and w.get("progress"):
                    problems += self._progress_problems(w["progress"], rt, types, where)
                problems += self._add_problems(w, v.of, types, where)
                if rt and w["kind"] == "board" and w["group_by"] in {f["name"] for f in person_paths.every(rt)}:
                    problems.append(f"{where}: a board's columns are the values of a field of {rt.label}: for a row for each "
                                    f"{w['group_by']}, say lanes = \"{w['group_by']}\"")
                if rt and w["kind"] in ("board", "timeline") and w["group_by"] and (w["group_by"].split(".")[0] in names or
                                                                                   person_paths.reaches(rt, w["group_by"])):
                    try:
                        if views_query.resolve(self.record_type, rt, w["group_by"]).hop:
                            problems.append(f"{where}: {schema.a_an(w['kind'])} groups by a field of its own records, not one a "
                                            f"reference reaches ({w['group_by']})")
                    except ValueError as exc:
                        problems.append(f"{where}: {exc}")
                if rt and w["kind"] == "board" and w.get("lanes") and (w["lanes"].split(".")[0] in names or
                                                                       person_paths.reaches(rt, w["lanes"])):
                    try:
                        if views_query.resolve(self.record_type, rt, w["lanes"]).hop:
                            problems.append(f"{where}: a board has a row for each value of a field of its own "
                                            f"records, not one a reference reaches ({w['lanes']})")
                    except ValueError as exc:
                        problems.append(f"{where}: {exc}")
            problems += self._board_column_problems(w, where)
            if w["source"] == "signatures" and worked:
                try:
                    views_query.signature_columns(w)
                except ValueError as exc:
                    problems.append(f"{where}: {exc}")
            if worked and w["source"] == "records" and w.get("where"):
                try:
                    views_query.Where("2000-01-01", lambda p: "$x", (lambda p: "$x") if w.get("rows_of") else None,
                                      fixed).cond(views_query.places_aside(expr.Parser(w["where"]).parse()))
                except views_query.Untranslatable as exc:
                    problems.append(f"{where}: where: {exc}")
                except expr.ExprError:
                    pass  # said when the view is read
            if w["workflow"] and w["workflow"] not in flows:
                problems.append(f"{where}: there is no workflow {w['workflow']!r}")
            if w["role"] and w["role"] not in roles:
                problems.append(f"{where}: there is no group {w['role']!r}")
        return list(dict.fromkeys(problems))

    def _add_problems(self, w, of: str | None, types, where: str) -> list[str]:
        """What is wrong with the type a widget adds by its title (``add``), in a view of an ``of``, or of nothing."""
        if not w.get("add"):
            return []
        if w["add"] == schema.ROOT:   # whatever kinds the record of the view keeps
            return [f"{where}: {viewmod.ANY_KEPT}"] if w.get("via") else []   # (that the view is of one: ``view_problems``, which knows its space)
        at = self.record_type(w["add"]) if w["add"] in types else None
        if at is None:
            return [f"{where}: add: there is no record type {w['add']!r}"]
        if at.abstract:
            return [f"{where}: add: {at.label} is a family of types, and a record is one of them"]
        if w.get("via") and of in types:
            why = views_query.via_problem(self.record_type, at, w["via"], of)
            return [f"{where}: add: {why}"] if why else []
        if of in types and not places.home_field(at, self.record_type(of)):
            return [f"{where}: add: {schema.a_an(schema.mid_sentence(at.label))} is not kept in "
                    f"{schema.a_an(schema.mid_sentence(self.record_type(of).label))}: say with via which of its fields names it"]
        return []

    def _progress_problems(self, p: dict, rt, types, where: str) -> list[str]:
        """What is wrong with a timeline's ``progress``: a type there is none of, a ``via`` that does not point at the
        timeline's records, a condition that names a field the counted type does not have."""
        if p["type"] not in types:
            return [f"{where}: progress: there is no record type {p['type']!r}"]
        pt = self.record_type(p["type"])
        why = views_query.via_problem(self.record_type, pt, p["via"], rt.id)
        out = [f"{where}: progress: {why}"] if why else []
        have = {f["name"] for f in pt.fields} | pt.top_keys()
        for k in ("done", "where"):
            try:
                read = expr.paths(p[k]) if p.get(k) else []
            except expr.ExprError:
                continue  # said when the view is read
            for path in read:
                root, _, rest = path.partition(".")
                if root in ("record", "row") and rest and rest.split(".")[0] not in have:
                    out.append(f"{where}: progress: {k}: {pt.label} has no field {rest.split('.')[0]!r} (its fields: "
                               f"{', '.join(f['name'] for f in pt.fields)})")
        return out

    def _board_column_problems(self, w: dict, where: str) -> list[str]:
        """What is wrong with a board's own columns: a limit that is not a positive whole number, a state in two
        columns, a state the cards cannot be in (a lifecycle board: the type's states; one grouped by a choice: its
        choices; any other board's values are whatever the records hold, so none is unknown)."""
        out, seen, known, what = [], {}, None, "state"
        rt = self.record_type(w["type"]) if w["source"] == "records" and w.get("type") else None
        if rt is not None and w["group_by"]:
            lc = rt.lifecycle
            f = next((x for x in rt.fields if w["group_by"] in (x["path"], x["name"])), None)
            if lc and w["group_by"] in (lc["path"], lc.get("field")):
                known = rt.states()
            elif f is not None and f["type"] == "choice":
                known, what = list(f.get("choices") or []), "value"
        for i, c in enumerate(w.get("board_columns") or []):
            named = f"{where}: column {c['label']!r}" if c["label"] else f"{where}: column {i + 1}"
            wip = c.get("wip")
            if wip is not None and (isinstance(wip, bool) or not isinstance(wip, int) or wip < 1):
                out.append(f"{named}: wip is a positive whole number: the most cards the column should hold "
                           f"(it is said, not enforced)")
            for st in c["states"]:
                if known is not None and st not in known:
                    out.append(f"{named}: {rt.label} has no {what} {st!r} (its {what}s: {', '.join(known)})")
                elif st in seen:
                    out.append(f"{named}: {st!r} is already in column {seen[st]}: {schema.a_an(what)} is in one column")
                else:
                    seen[st] = repr(c["label"]) if c["label"] else i + 1
        return out

    def view(self, vid: str, version: int | None = None) -> viewmod.View | None:
        found = self._def_get("view", vid, version) or (defaults.view(self, vid) if version is None else None)
        now = vid if found is not None else self.renamed_definition("view", vid)
        return found if now == vid else self.view(now, version)

    def view_ids(self) -> list[str]:
        """Every view id: the organization's own, then the generated defaults (``nova/defaults.py``) it has not replaced."""
        own = self._def_ids("view")
        return own + [i for i in defaults.generate(self) if i not in own]

    def views_for(self, member: dict) -> list[viewmod.View]:
        """The views of the whole organization that a member may open (records inside them are still filtered by what they may read)."""
        nav = [v for vid in self._def_ids("view") if (v := self.view(vid)) and v.nav]
        out = [v for v in self.views_open_to(member, nav) if not viewmod.shows_nothing(self, member, v)]
        return out + [v for v in defaults.nav_views(self) if v.id not in {x.id for x in out}]

    def record_views(self, member: dict, rtype: str) -> list[viewmod.View]:
        """The views of one record (``of``) a member sees as tabs on the page of a record of ``rtype``: those of a type
        it is, that the member may open (what they count still needs read access)."""
        tabs = [v for vid in self._def_ids("view") if (v := self.view(vid)) and v.of and self.is_a(rtype, v.of)]
        out = [v for v in self.views_open_to(member, tabs) if not viewmod.shows_nothing(self, member, v)]
        out += [v for v in defaults.owner_views(self, rtype) if v.id not in {x.id for x in out}]
        return sorted(out, key=lambda v: v.title.casefold())

    # ------------------------------------------------------------------ skills
    def skills_now(self) -> dict:
        """The skills the organization runs now: the active version of each (a pack's skill until it is changed)."""
        out = {}
        for sid in self._def_ids("skill"):
            sk = self._def_get("skill", sid)
            if sk:
                out[sid] = sk
        if self.pack:
            for sid, sk in self.pack.all_skills().items():
                if sid not in out and not self._ever_defined("skill", sid):
                    out[sid] = sk
        return out

    def skill(self, sid: str, version: int | None = None):
        if version is not None:
            return self._def_get("skill", sid, version) or self.skill(sid)
        found = self.skills_now().get(sid)
        now = sid if found is not None else self.renamed_definition("skill", sid)
        return found if now == sid else self.skill(now)

    def skill_version(self, sid: str) -> int | None:
        row = self._def_row("skill", sid)
        return row["version"] if row else None

    # ------------------------------------------------------------------ change control for types, views and skills
    def definitions(self, kind: str) -> list[dict]:
        """Every definition of a kind with an active or proposed version, for the catalog screens."""
        table, col, _ = DEFINITIONS[kind]
        out = []
        for did in self._def_ids(kind, ("active", "proposed")):
            row = self._def_row(kind, did)
            if kind == "view" and row:
                row = {**row, "module": self._owner_of("view", did)}
            if not row:
                row = self.db[table].find_one({col: did, "status": "proposed"}, sort=[("version", DESC)])
                row = {**row, "version": None}
            pending = len(self.waiting_view_changes(did)) if kind == "view" else self.db[table].count({col: did, "status": "proposed"})
            try:
                df, problem = self._def_parse(kind, row["source"]), None
            except DefinitionError as exc:  # stored before a check that now refuses it: listed, with why
                df, problem = None, str(exc)
            out.append({"id": did, "row": row, "proposed": pending, "definition": df, "problem": problem})
        return out

    def definition_versions(self, kind: str, did: str) -> list[dict]:
        table, col, _ = DEFINITIONS[kind]
        old = self.db[table].find({col: did}, sort=[("version", DESC)])
        if kind != "view" or not self.view_type():
            return old
        now = self._view_row(did)
        mine = [{**self._view_row_of(r["data"]), "status": "active" if now and r["version"] == now["version"] else "retired",
                 "author": r["actor"], "note": r.get("comment") or "", "created_at": r["at"]}
                for r in self.db.record_versions.find({"type": self.view_type(), "id": did}, sort=[("version", DESC)])]
        said = {r["version"] for r in mine}
        return mine + [{**r, "status": "retired" if r["status"] == "active" else r["status"]} for r in old if r["version"] not in said]

    def check_definition(self, kind: str, source: str, *, legacy: bool = False):
        """Parse a definition and check it against this organization; raises DefinitionError with every problem. A text
        with a ``#`` comment is refused (``remark = "..."`` says it instead), unless ``legacy``: a text already in
        force or already proposed, which an earlier Nova let carry comments, is read as it is."""
        if not legacy:
            no_comments(source)
        if kind == "workflow":
            return self.check_workflow(source, legacy=True)
        if kind == "block":
            from . import blocks as blockmod
            return blockmod.parse(source, self.pack)
        if kind == "action":
            from . import actions as actionsmod
            return actionsmod.check_definition(self, source)
        d = self._def_parse(kind, source, self)
        if kind == "skill" and d.check and (problems := self.check_problems(d.check, gates.ANSWER)):
            raise DefinitionError(problems)
        if kind == "type" and not legacy:
            problems = self.unmarked_problems(d) + agent_reads.filled_problems(self, d) + self._unsigned_package(d, source)
            if problems:
                raise DefinitionError(problems)
        return d

    def unmarked_problems(self, rt: schema.RecordType) -> list[str]:
        """The states of a type that no move leaves and that it does not say the work is finished in: a new version is refused
        for them; one in force is read as if it said so (``RecordType.is_terminal``). A state a workflow of the type has is
        that workflow's to mark (``Hub.check_workflow``). Nor is one asked whose states a workflow it does not name (yet) walks:
        an abstract type (its kinds' workflows), and one that says where stopped work leaves its records (``abandoned``). Nor of a
        value no record of it comes to: one of its parent's that its own workflow does not have."""
        lc = rt.lifecycle or {}
        left = lc.get("unmarked") or []
        if not left or rt.abstract or (lc["abandoned"] and not rt.workflow):
            return []
        wids = [(rt.workflow or {}).get("id"), *(self._scope_choices(rt, {rt.id: rt})[0] if schema.scope_of(rt) else [])]
        for wid in filter(None, wids):
            wf = self._active_workflow(wid)
            if wf is None:   # not in force: that is said elsewhere, and what it will say of its states is not known
                return []
            walked = {st["id"] for st in (wf.shape or {}).get("states", [])}
            left = [st for st in left if st not in walked]
        led_to = {*(t["to"] for t in lc["transition"]), *lc["starts"], *(to for st, to in lc["abandoned"].items() if to != st)}
        left = [st for st in left if st in led_to]
        return [f"lifecycle.terminal: no move leaves {st!r}: list it here, for the work on a record is finished there, or give it a "
                f"move out" for st in left]

    def with_module_additions(self, kind: str, source: str) -> str:
        """The organization's text for a definition with what modules added to the one in force put back after it;
        Invalid if the text adds, changes, removes or redefines a module's additions (the organization owns its own text
        only: a module's lines change with the module)."""
        from .hub import Invalid
        try:
            did = remarks.loads(schema.own_text(source)).get("id")
        except (remarks.TextError, AttributeError):
            did = None
        row = (self._view_row(did) if kind == "view" else self.db[DEFINITIONS[kind][0]].find_one(
            {DEFINITIONS[kind][1]: did, "status": "active"})) if isinstance(did, str) else None
        out, problems = schema.keep_module_additions(source, row["source"] if row else None)
        if problems:
            raise Invalid(f"the {DEFINITIONS[kind][2]} would change what a module added", problems)
        return out

    def propose(self, kind: str, actor: dict, source: str, note: str = "", based_on: int | None = None, *,
                shortcut: bool = True, extra: dict | None = None) -> dict:
        """Propose a version of a record type, screen, gate or skill. Agents may propose them (they are data, never code);
        only a person who is a policy owner, and not the author, approves. ``based_on``: the version still waiting for
        approval whose text this one carries on (its author is no second person for this one either).
        ``shortcut=False``: never put into force alone (a change from the chat); ``extra``: more for the event."""
        from .hub import Denied, Invalid
        if kind not in DEFINITIONS:
            raise Invalid(f"there is no kind of definition {kind!r}")
        if kind == "view":
            raise Invalid("a view is a record: it is saved, not proposed (Hub.save_view)")
        if actor.get("status") != "active":
            raise Denied("an inactive member cannot propose changes")
        source = self.with_module_additions(kind, source)
        try:
            d = self.check_definition(kind, source)
        except DefinitionError as exc:
            raise Invalid(f"the {DEFINITIONS[kind][2]} has problems", exc.problems) from None
        except (TypeError, ValueError, AttributeError, KeyError, IndexError) as exc:  # a shape the parser missed
            raise Invalid(f"the {DEFINITIONS[kind][2]} has problems",
                          [f"it is not shaped as expected ({type(exc).__name__}: {exc})"]) from None
        if kind == "type":
            self._not_renamed_away([d.id])
            if new := self._field_list_problems(d, self.record_type(d.id)):
                raise Invalid("the record type has problems", new)
            if new := self._new_checks(d, self.record_type(d.id)):
                raise Invalid("the record type has problems", new)
        return self._propose_edit(kind, actor, d.id, source, note, based_on=based_on, shortcut=shortcut, extra=extra)

    def _field_list_problems(self, rt, old) -> list[str]:
        """The fields of ``rt`` that would get an access list of their own with it (#782), in words. One that the type in force
        (``old``), or one it is under, keeps in that list already is read as before (``nova/field_schemes.py``)."""
        had = {(f["name"], f.get("data_class")) for t in (old, *map(self.record_type, rt.ancestors)) if t is not None for f in t.fields}
        return [f"field {f['name']}: who may read or change one field is said in a permission specification, so a field is given no "
                f"list of its own ({f['data_class']!r} here)" for f in rt.classed_fields if (f["name"], f["data_class"]) not in had]

    def _new_checks(self, rt, old) -> list[str]:
        """A record type has no checks (#768): what has to hold is asked by a gate, as a record moves. A check that the type in force
        (``old``), or one it is under, says already is asked as before; only one that would be new with ``rt`` is refused."""
        def said(t):
            moves = (t.lifecycle or {}).get("transition") or []
            return [*t.checks, *(c for m in moves for c in m.get("check") or [])]

        had = {(c.get("code"), c.get("must")) for t in (old, *map(self.record_type, rt.ancestors)) if t is not None for c in said(t)}
        new = [c for c in said(rt) if (c.get("code"), c.get("must")) not in had]
        if new and self.db.type_versions.exists({"type_id": rt.id, "status": {"$in": ["active", "retired"]}, "source": rt.source}):
            return []   # the text of a version that was in force, as going back from an upgrade proposes it
        return [f"check {c.get('code') or c['must']!r}: a record type has no checks. Put a gate on the way out in the workflow, "
                f"or on its start" for c in new]

    def approve(self, actor: dict, kind: str, did: str, version: int, meaning: str = "", alone: str = "", comment: str = "") -> dict:
        from .hub import Invalid
        row = self._approvable(kind, actor, did, version, alone, comment=comment)
        try:
            d = self.check_definition(kind, row["source"], legacy=True)
        except DefinitionError as exc:
            raise Invalid(f"the {DEFINITIONS[kind][2]} no longer validates", exc.problems) from None
        noun = DEFINITIONS[kind][2]
        title = getattr(d, "label", None) or getattr(d, "title", None) or did
        meaning = meaning or "; ".join([f"I approve version {version} of the {title} {noun}", *self.checked_by_words(kind, d)])
        before = self.record_type(did) if kind == "type" else None
        held = self._workflows_broken_by(kind, did)  # what is already wrong with them: not this change's to answer for
        with self._definitions_change():
            if kind == "type":
                self.give_workflows(did)  # what is there keeps the workflow it follows, whatever this version names
            was = self.setup_flow()
            if kind == setup_flow.KIND and d.id == setup_flow.FLOW:
                self._setup_flow_leaves(d, version)
            self._activate(kind, actor, did, version, row, meaning)
            self._defs_reset()
            if kind == "type":
                self._refuse_filled([did])
            if kind == setup_flow.KIND and d.id == setup_flow.FLOW:
                self._setup_flow_taken_up(was)
            broken = [p for p in self._workflows_broken_by(kind, did) if p not in held]
            if broken:
                raise Invalid(f"approving this {noun} would break workflows the organization runs", broken)
            if kind == "type":
                self._scopes_given(before, did)
                self._assignees_ready()
        if kind == "screen":
            self._screen_picked(did, version)
        if kind == "type":
            self.keep_own_types()
            self._upgrades_after(actor)   # what waited for this type: a pack upgrade (records of a merged type become this one), a shipped record
        return {f"{kind}_id": did, "version": version}

    def _refuse_filled(self, types: list[str]) -> None:
        """Asked again with what is being approved in force: no field of these types is filled from a file an action stands for."""
        from .hub import Invalid
        if problems := [p for t in types if (rt := self.record_type(t)) is not None for p in agent_reads.filled_problems(self, rt)]:
            raise Invalid("the record type has problems", problems)

    def keep_own_types(self, actor: dict | None = None) -> None:
        """What Nova makes itself where the organization's types ask for it: the type of the drawings where something is drawn with one,
        and what its spaces are set up by. When the hub opens, and after an install, an upgrade or an approval. Idempotent. One change:
        all of it is in force or none is, and what is in force is read once and not anew for each of them."""
        with self._definitions_change():
            drawings.keep(self, actor)
            kinds, spaces = specifications.keep(self, actor)
            old = bool(kinds) and specifications.unjoined(self)   # asked here, where what is in force is read once
            types = [self.record_type(t) for t in spaces] if kinds else []   # and the types of spaces, for the same
            unlooked = not old and bool(kinds) and plain.unlooked(self)   # asked here too, where what is in force is read once
            outgrown = not old and bool(kinds) and plain.outgrown(self)
            if not old:
                screen_rows.follow(self)  # what types still draw is a screen of its own too (#766), with what is read once here
                screen_rows.mend(self)    # and a specification that was given lines only Standard may have loses them
        for rt in types:   # each space by itself, as many as there are: one that has its specifications has them
            specifications.give(self, rt, old)
        if outgrown:
            plain.follow(self)
        if unlooked:
            plain.keep(self, actor)   # (after the change above: Standard's permission lines for a type that came are written by then)
        if old:   # what the workflow and screen specifications said goes into the record specifications (#785)
            specification_join.join(self)
        screen_rows.bring(self)   # and what the shipped screens are shown as goes into Standard (#766)
        if old:
            screen_rows.follow(self)

    def _scopes_given(self, before, did: str) -> None:
        """A type that is, or was, a scope or under one (``[access]``) has changed, or the owner a part
        type names did: the records get their ``scope`` column, in the approval's transaction (``give_scopes``: a record that no longer falls
        under a scope loses it), and the limits that their own fields say (``limits._limits_as_said``).
        A type's records are given them once, in chunks, whatever their number."""
        if not hasattr(self.records, "give_scopes"):
            return
        now = self.record_type(did)
        kinds = [x for x in (now, before) if x is not None]
        self._limits_as_said()
        if any(x.members or x.space or x.access for x in kinds):
            self.records.give_scopes()
            self.db.set_setting("records_scoped", reachmod.plan_stamp(self))
        elif any(x.part_of for x in kinds):
            self.records.give_scopes(types={did, *self.family(did)})
        self._limits_ready()   # and what they say of the limits above them, where the type says otherwise what they are kept under

    def withdraw(self, actor: dict, kind: str, did: str, version: int, reason: str = "") -> None:
        self._withdraw(kind, actor, did, version, reason)

    def impact(self, kind: str, did: str, version: int) -> list[str]:
        """What approving this version changes, for the approver to read."""
        row = self._def_row(kind, did, version)
        if not row:
            return []
        coming = workflow_says.waiting_rows(self, row["module"]) if kind == "type" and row.get("module") else None
        return self.impact_of(kind, did, self._def_get(kind, did), self._def_parse(kind, row["source"]), coming)

    def impact_of(self, kind: str, did: str, old, new, coming: list | None = None) -> list[str]:
        """What a definition ``new`` (parsed; not necessarily stored) would change from ``old`` (the one in force, or None
        for a new one), for the approver to read. ``impact`` is this over a stored version. ``coming``: ``new`` is a module's,
        and these are the workflows that come with it (``workflow_says.applied``)."""
        notes = []
        if kind == "type":
            if old is None:
                if new.data_class == schema.unsaid_scheme(new.id):
                    notes.append(f"A new record type, {new.label}: nobody may see or make its records until a permission specification says who.")
                elif permission_lines.written(self):
                    notes.append(f"A new record type, {new.label}.")
                else:
                    notes.append(f"A new record type, {new.label}, in the {new.data_class} scheme.")
                notes += permission_lines.would(self, [new.source])
            else:
                if old.data_class != new.data_class:
                    if permission_lines.written(self):
                        notes.append("Who may do what with its records is said by Standard, and stays as it is.")
                    else:
                        was, now = (rt.label + "'s own" if rt.data_class == schema.unsaid_scheme(rt.id) else rt.data_class for rt in (old, new))
                        notes.append(f"Its records move from the {was} to the {now} scheme: who may do what with them changes.")
                changes, after = type_changes.compare(old, new, self.screen_for), {f["name"]: f for f in new.fields}
                for n in sorted(changes.new):
                    apart = after[n].get("data_class") if after[n].get("data_class") != new.data_class else None
                    notes.append(f"New field {after[n]['label']}" + (f", in the {apart} scheme" if apart else "")
                                 + (" (required: existing records without it can no longer be saved until it is filled)"
                                    if after[n]["required"] else "") + ".")
                # a type that stops saying states hands them to its workflow: the field that held one stays on every record, and is shown
                given = bool(old.lifecycle) and not new.lifecycle and bool(workflow_says.applied(self, new, coming, old).workflow)
                for f in sorted(changes.removed, key=lambda f: f["name"]):
                    if given and f["path"] == old.lifecycle["path"]:
                        continue
                    notes.append(f"Field {f['label']} is removed" +
                                 (": records that hold it keep it; it is no longer shown or changed" if new.strict else "") + ".")
                    if f.get("data_class") not in (None, old.data_class) or any(
                            f["name"] in field_lines.limited(self).get(t, ()) for t in (old.id, *old.ancestors)):
                        notes.append(f"Fewer people read {f['label']} than read its records. What records hold in it stays read by them alone.")
                was = {f["name"]: f for f in old.fields}
                for n in sorted(changes.changed):
                    if "required" in changes.changed[n] and after[n]["required"]:
                        notes.append(f"{after[n]['label']} becomes required.")
                    if "type" in changes.changed[n]:
                        notes.append(f"{after[n]['label']} changes from {was[n]['type']} to {after[n]['type']}.")
                notes += who_changes.of_fields(old, new)
                if new.source:
                    notes += workflow_says.signing_changes(self, [("type", did, new.source)], shipped=coming is not None)
                notes += self._screens_impact(old, new)
                if given:
                    notes.append("It no longer says states or moves: its workflow says them. Each record keeps the state it is in, and it "
                                 "goes on being shown.")
                elif (old.lifecycle or {}) != (new.lifecycle or {}):
                    notes.append("Its lifecycle changes: check which moves only a workflow may make.")
                notes += self._workflow_impact(old, new, coming)
                notes += self._newly_unfilled(old, new)
            before = old.instead_of if old is not None else {}
            new = workflow_says.with_it(self, new)   # (what a workflow says of it is not in its text)
            notes += [f"The {wid} workflow does not start for its records: {mine} runs in its place. Work already under way goes on."
                      for wid, mine in new.instead_of.items() if before.get(wid) != mine]
            notes += [f"The {wid} workflow starts for its records again: {mine} no longer runs in its place."
                      for wid, mine in before.items() if wid not in new.instead_of]
            notes += self._reach_impact(old, new)
            n = self.db.records.count({"type": did})
            if n and new.abstract:
                notes.append(f"{n} {schema.mid_sentence(new.plural)} exist, and it becomes abstract: they are kept as they are, and "
                             f"change only by moving each to a type under it.")
            elif n:
                bad = sum(1 for r in self.records.search(did, limit=None, aside=True) if schema.validate(new, r, before=r))
                notes.append(f"{n} {schema.mid_sentence(new.plural)} exist" + (f"; {bad} of them would not pass this version"
                                                                   if bad else ", and all of them pass this version") + ".")
        elif kind == "skill":
            if old is None or old.instructions != new.instructions:
                notes.append("This version changes what agents are told to do. Agents whose profile lists "
                             f"{did!r} carry it out.")
            if old is not None and [f["name"] for f in old.output] != [f["name"] for f in new.output]:
                notes.append("The shape of the answer changes: steps that read it may need updating.")
        elif kind == "gate":
            asked = [w["workflow"].title for w in self.workflows() if did in gates.named_in(w["workflow"])]
            notes.append(f"Asked by {', '.join(asked)}: this version is what their moves are asked from now on, work under way "
                         f"too." if asked else "No workflow asks it yet.")
        elif kind == "screen":
            used = [f"{rt.label} ({', '.join(names)})" for rt, names in self.shown_as(did)] \
                + [specifications.reason("what ", specifications.Of(by), " gives it to") for by in self.given_as(did)]
            notes.append(specifications.reason("It is shown on ", *specifications.between(", ", used), ".") if used else
                         "No record type uses it yet: one does once a record specification picks it.")
            was, now = (sc.fields if sc is not None else [] for sc in (old, new))
            if old is not None and (more := [n for n in now if n not in was]):
                notes.append(f"It shows {', '.join(more)} too.")
            if gone := [n for n in was if n not in now]:
                notes.append(f"It no longer shows {', '.join(gone)}: a record keeps what it holds there.")
        elif kind == settings_forms.KIND:
            notes.append(f"Everybody here can read these settings. A policy owner proposes a change to a value, and {self.approver_of(RULES)} approves it.")
            was, now = ({f["name"]: f for f in (x.fields if x is not None else [])} for x in (old, new))
            if old is None:
                notes.append(f"A new page under Settings, {new.title}: {', '.join(f['label'] for f in new.fields)}.")
            else:
                if more := [now[n]["label"] for n in now if n not in was]:
                    notes.append(f"New: {', '.join(more)}.")
                if gone := [was[n]["label"] for n in was if n not in now]:
                    notes.append(f"No longer shown: {', '.join(gone)}. What a field holds is kept.")
                    notes += [f"The action {title} is given {name}: it is not run while that field is gone."
                              for title, _, name in self.setting_named_by(did, set(was) - set(now))]
        elif kind == setup_flow.KIND:
            notes += setup_flow.changes(self, old, new)
        elif kind == "view":
            if old is None:
                notes.append(f"A new screen, {new.title}" + (f", for {', '.join(new.roles)}" if new.roles else
                                                             ", for everyone") + ".")
            else:
                notes += who_changes.of_view(old, new, self.group_words)
        if old is not None:
            diff = list(difflib.unified_diff(old.source.splitlines(), new.source.splitlines(), lineterm="", n=0))
            changed = sum(1 for d in diff if d[:1] in "+-" and d[:3] not in ("+++", "---"))
            notes.append(f"{changed} line{'s' if changed != 1 else ''} change.")
        return notes

    def _screens_impact(self, old, new) -> list[str]:
        """What a type's new version does to its records' screens (``screens_of``), for the approver: a name that is new, gone or
        means another screen. What changes on the create form itself is said field by field (``type_changes``)."""
        was, now = self.screens_of(old), self.screens_of(new)
        words = lambda sc: sc.title or "one of its own"  # noqa: E731
        return ([f"Its {n} screen is {words(sc)}." for n, sc in now.items() if n not in was]
                + [f"Its {n} screen is {words(sc)}, instead of {words(was[n])}." for n, sc in now.items()
                   if n in was and (sc.id, sc.title) != (was[n].id, was[n].title)]
                + [f"It has no {n} screen of its own any more." for n in was if n not in now])

    def _workflow_impact(self, old, new, coming: list | None = None) -> list[str]:
        """What a type that names another workflow changes, for the approver: only the records made from then on, unless the
        one it named is not in force any more (``type_for``)."""
        was, now = ((x.workflow or {}).get("id") for x in (workflow_says.applied(self, old), workflow_says.applied(self, new, coming, old)))
        if was == now:
            return []
        clock = ([f"The {now} workflow starts by the clock in each space that uses it: it will start in every space that uses it."]
                 if (then := self._active_workflow(now)) is not None and then.in_spaces else [])
        if not was or self._active_workflow(was) is None:
            return clock + [(f"Its records follow the {now} workflow" if now else "Its records follow no workflow")
                    + (f" instead of the {was} workflow, which is not in force." if was else ".")]
        n = self.db.records.count({"type": {"$in": self.family(new.id)}, "workflow": was})
        one, many = schema.mid_sentence(new.label), schema.mid_sentence(new.plural)
        return clock + [f"New {many} follow {f'the {now} workflow' if now else 'no workflow'} instead of the {was} workflow."
                + (f" The {f'{n} {many} there are keep' if n != 1 else f'one {one} there is keeps'} {was}, and any open work goes on."
                   if n else "")]

    def _reach_impact(self, old, new) -> list[str]:
        """What a type that becomes a scope ([members]) or falls under one ([access]) changes, for the approver: who
        would lose sight of what. And what changes for one that was (``who_changes.of_records``)."""
        notes = []
        if new.access and not (old and old.access):
            n = self.db.records.count({"type": {"$in": self.family(new.id)}})
            loose = sum(1 for r in self.db.records.find({"type": {"$in": self.family(new.id)}}, fields=["data"])
                        if not schema.ref_of(schema.first(r["data"], new.field(new.access)["path"])))
            one = new.field(new.access)["label"].lower()
            notes.append(f"Its {n} records fall under the {one} each of them names: one in a {one} that is limited to some people is seen "
                         f"only by them, and by no one else who may read {new.data_class}"
                         + (f"; {loose} name none and stay open to every reader: file them" if loose else "") + ".")
        if new.members and not (old and old.members):
            rows = self.db.records.find({"type": {"$in": self.family(new.id)}}, fields=["data"])
            empty = sum(1 for r in rows if not [x for v in schema.get(r["data"], new.members.path)
                                                for x in (v if isinstance(v, list) else [v]) if x])
            limited = len(rows) if not new.members.restricted else sum(
                1 for r in rows if schema.first(r["data"], new.members.restricted_path) is True)
            notes.append(f"Its {len(rows)} records become scopes, each listing its members: {limited} are limited to "
                         f"them (the others stay open to every reader), {empty} list no member"
                         + (f"; override groups: {', '.join(new.members.override)}" if new.members.override else
                            "; no group reaches every one") + ".")
        return notes + (who_changes.of_records(
            old, new, self.group_words, lambda t: rt.label if (rt := self.record_type(t)) else t) if old is not None else [])

    def _workflows_broken_by(self, kind: str, did: str, apart=(), *, by_workflow: bool = False) -> list:
        """Active workflows that no longer validate after a change to a skill, record type, screen, block, gate or own action they depend on
        (a type's change is one to every type under it). ``apart``: the ids of those left out, checked elsewhere. ``by_workflow``: each as
        ``(the workflow, the words)``."""
        if kind not in ("skill", "type", "block", "action", "gate", "screen"):
            return []
        problems, kin = [], set(self.family(did)) if kind == "type" else set()
        for w in self.workflows():
            wf = w["workflow"]
            if wf.id in apart:
                continue
            asks = kind in ("type", "screen") and bool(screensmod.flow_names(wf) or any(s.action == "screen.show" for s in wf.steps))
            uses = ((kind == "screen" and asks) or (kind == "type" and asks and kin & {rt.id for rt in self.types_walked(wf)}) or
                    (kind == "skill" and any(s.skill == did for s in wf.steps)) or
                    (kind == "type" and wf.record in kin) or
                    # (one about a type above it, whose block takes a record of this one too)
                    (kind == "type" and wf.record and any(s.block for s in wf.steps) and self.is_a(did, wf.record)) or
                    # (one whose own action works on a type above one that is changed; a new type is asked where it is used)
                    (kind == "type" and wf.record and any(str(s.action or "").startswith(key_of("")) for s in wf.steps)
                     and self.is_a(did, wf.record) and self.db.type_versions.exists({"type_id": did, "status": "retired"})) or
                    (kind == "block" and any(s.block == did for s in wf.steps)) or
                    (kind == "gate" and did in gates.named_in(wf)) or
                    (kind == "action" and any(s.action == key_of(did) or context_actions.PREFIX + key_of(did) in s.context
                                              or did.removeprefix("provider.") != did and did[9:] in context_actions.providers_of(s)
                                              for s in (*wf.steps, *wf.on_cancel))))
            if not uses:
                continue
            try:
                self.check_workflow(w["row"]["source"], approving=True)
            except DefinitionError as exc:
                found = [specifications.reason(f"{wf.title}: ", p) for p in exc.problems]
                problems += [(wf, p) for p in found] if by_workflow else found
        return problems

    def broken_by_text(self, kind: str, did: str, source: str) -> list[str]:
        """Active workflows that approving ``source`` as the next version of this definition would break, said as
        ``approve`` would refuse it, without storing anything: the version is put in force inside a transaction that is
        undone, and what was already wrong with them is not counted. Only a record type's change, or a shared screen's, can break one."""
        if kind not in ("type", "screen"):
            return []
        held = self._workflows_broken_by(kind, did)
        with self._as_if_in_force([(kind, did, source)]):
            return [p for p in self._workflows_broken_by(kind, did) if p not in held]

    @contextlib.contextmanager
    def _definitions_apart(self):
        """For the length of the block, what this thread keeps of the definitions is its own (``_trial.kept``,
        ``_KeptOfDefinitions``), begun as a copy of what every thread has: no other thread is told of it, and it is gone when
        the block ends. Given to the block, for a change that is committed (``_definitions_change``)."""
        trial = self.__dict__.setdefault("_trial", threading.local())
        around = getattr(trial, "kept", None)
        has = _KeptOfDefinitions._of_all(self) if around is None else around  # what every thread has: this one's request may have begun before that
        own = {name: attr.own(self, has[name]) for name, attr in self.KEPT.items() if name in has}
        trial.kept = own
        self._request_forgets()  # and it reads the rows as they are
        try:
            yield own
        finally:
            trial.kept = around
            self._request_forgets()

    def changing_definitions(self) -> bool:
        """Whether this thread has definitions of its own: a change to them that is not committed, or a text that is tried."""
        return _KeptOfDefinitions._apart(self) is not None

    @contextlib.contextmanager
    def _definitions_change(self):
        """The transaction of a change to the definitions in force (an approval, a module that comes, changes or goes, a list
        of who may do what), and to the organization as it runs (``pack``: a module goes in or out of this thread's own copy).
        Until it is committed they are so for this thread only, and when it is undone nothing is left of
        them: what every other thread has meanwhile is not touched. Once it is committed, what this thread kept of them takes
        the place of what the others had, so nobody reads them again; another thread may be told what was in force until then
        up to that moment. The store's lock is held until that is done: of two changes, what the later one kept stands.
        Another process is told in the same transaction when the organization runs otherwise after it (``_told_what_runs``). What the
        standard permission specification says is put in step with it there too (``nova/permission_lines.py``), and open work goes on by the
        lists that hold then, whatever changed one: an approval, an upgrade, a module that comes or goes."""
        with self.db.lock:
            whole, outermost = False, _KeptOfDefinitions._apart(self) is None
            try:
                with self._definitions_apart() as own, self.db:
                    exits = self.exit_lists() if outermost and hasattr(self, "engine") else None
                    if outermost:
                        permission_lines.before_change(self)
                    yield
                    if outermost:
                        permission_lines.keep_in_step(self, exits, ended=True)
                        self._told_what_runs()
                    whole = True
            except BaseException:
                if whole:  # the commit failed, and the database cannot always say whether it was made: all is read anew
                    self._defs_reset()
                raise
            self._takes_the_place(own)

    def _told_what_runs(self) -> None:
        """At the end of a change's transaction: when it altered the organization as it runs (its modules, its overlay's code and
        settings, its connectors, a list of who may do what, whatever is kept on ``pack``), the mark the other processes on this
        database look at is changed with it, and they open the organization anew (``Hub.sync_modules``). Found by comparing the
        two, not said by whoever makes the change, so that none can be forgotten."""
        now, before = self.pack, _KeptOfDefinitions._of_all(self).get("pack")
        if not isinstance(now, Pack) or not isinstance(before, Pack) or now is before:
            return
        if {k: v for k, v in vars(now).items() if k[0] != "_"} != {k: v for k, v in vars(before).items() if k[0] != "_"}:
            self._modules_changed()

    def _takes_the_place(self, own: dict) -> None:
        """What a change that is committed kept takes the place of what every thread had, at once. Its thread's request, if there
        is one, goes on with it too."""
        around = _KeptOfDefinitions._apart(self)
        if around is None:
            self.db.steps_read_anew()  # first: what a step under way in another thread works out next is from the rows as they are
        has = _KeptOfDefinitions._of_all(self) if around is None else around
        now = {**has, **{k: v for k, v in own.items() if self.KEPT[k].stays}, "restrictions": Restrictions(self),
               "_sealed_ok": has["_sealed_ok"] | own["_sealed_ok"]}
        if around is not None:
            around.update(now)
        else:
            self.__dict__["_kept_for_all"] = now
            if (mine := _KeptOfDefinitions._of_request(self)) is not None:
                mine.update(now)
        self._request_forgets()
        if around is None:
            hooks.editor_follows(self)

    @contextlib.contextmanager
    def _as_if_in_force(self, texts, shipped: bool | str = False, keep: bool = False):
        """For the length of the block, in this thread, each of ``texts`` (``(kind, id, source)``) is the version in force
        of its definition (one whose source is None: gone): all are put there in one transaction that is always undone. Another thread that reads the
        database meanwhile waits for it to end (the store's lock), and what this one works out from the texts is kept apart
        (``_definitions_apart``) and dropped. A check that compares a type with the one in force finds that one in
        ``_trial.before``. ``shipped``: the texts are a part's, so each is read as its version (a new one as ``shipped``'s own when it names the part; what a module's version of a
        type lets go is read from the one before it, ``workflow_says._former``). ``keep``: the transaction is committed and what the
        block wrote stays (the specifications that name what is proposed, ``nova/files_in.py``), with the definitions as they were."""
        from .db import utcnow
        trial = self.__dict__.setdefault("_trial", threading.local())
        before = {did: self.record_type(did) for kind, did, _ in texts if kind == "type"}
        around = getattr(trial, "before", None)
        said_around = getattr(trial, "said", None)   # what the workflows in force said before any of these were put there
        signers_around = getattr(trial, "signers", None)
        said = said_around or workflow_says.rows(self)

        class Undone(Exception):
            pass
        try:
            with self._definitions_apart(), self.db:
                was_active, put = [], []
                for kind, did, source in texts:
                    table, col = self.KINDS[kind]
                    was_active += [(table, r["_id"]) for r in self.db[table].find({col: did, "status": "active"})] if keep else []
                    version = (self.db[table].max("version", {col: did}) or 0) + 1
                    was = self.db[table].find_one({col: did, "status": "active"}) if shipped is not False else None
                    # (a new one is its part's own, "" the organization's: what it may extend and link to is asked of that)
                    module = "" if shipped is False else (was.get("module") or "module") if was \
                        else "module" if shipped is True else shipped
                    self.db[table].update({col: did, "status": "active"}, {"$set": {"status": "retired"}}, many=True)
                    if source is None:
                        continue
                    put.append((table, f"{did}@{version}"))
                    self.db[table].insert({"_id": f"{did}@{version}", col: did, "version": version, "status": "active",
                                           "source": source, "author": "", "note": "", "created_at": utcnow(),
                                           "approved_by": None, "approved_at": None, "module": module,
                                           **({"moves_after": True} if kind == "workflow" else {})})
                    # nothing sealed it: it is read as if the track had
                    self._sealed_ok.add((kind, did, version, "active", hashlib.sha256(source.encode()).hexdigest()))
                self._defs_reset()
                trial.before, trial.said = before, said
                yield
                if not keep:
                    raise Undone
                for table, key in put:
                    self.db[table].delete({"_id": key})
                for table, key in was_active:
                    self.db[table].update({"_id": key}, {"$set": {"status": "active"}})
                self._defs_reset()
        except Undone:
            pass
        finally:
            trial.before, trial.said, trial.signers = around, said_around, signers_around

    def check_together(self, items: list[dict], during=None, member: dict | None = None) -> list[dict]:
        """What is wrong with several definitions meant to come into force at once, each checked as if all of them were
        (a new record type and the workflow that moves it; an own action and the workflow that uses it), with nothing stored. ``items``:
        ``{kind, id, source}`` each, of any kind of definition (a view is a record). For each, in the same order: ``{kind, id, source,
        problems, impact, broken}``: its text as it would be stored, what is wrong with it, what it would change (for
        the approver) and the workflows in force, none of them in ``items``, that it would break.

        Each text is read alone first: when one cannot be, only that is said, for what the others say of it would only
        repeat it. ``during``: called once with the answer while they still are as if in force (a page draws them then).
        ``member``: who asks (``check_workflow``)."""
        from . import actions, blocks
        from .hub import HubError, Invalid
        names = [(x["kind"], x["id"]) for x in items]
        if bad := [k for k, _ in names if k not in self.TOGETHER]:
            raise Invalid("a view is not checked with definitions: it is a record that nobody approves, made once they are in force"
                          if bad[0] == "view" else f"there is no kind of definition {bad[0]!r}")
        if twice := [n for i, n in enumerate(names) if n in names[:i]]:
            raise Invalid(f"the {twice[0][0]} {twice[0][1]} is named twice")
        out = {n: {"kind": n[0], "id": n[1], "source": x["source"], "problems": [], "impact": [], "broken": []}
               for n, x in zip(names, items, strict=True)}
        given = {}  # as written, before the writer's layout: a comment is refused there
        for (kind, did), got in out.items():
            try:
                said = remarks.raw(got["source"]).get("id")
                if said != did:
                    got["problems"].append(f"the text's id is {said!r}, not {did!r}")
                    continue
                given[kind, did] = self.with_module_additions(kind, got["source"]) if kind in DEFINITIONS else got["source"]
                got["source"] = self._written(given[kind, did])
            except (remarks.TextError, AttributeError) as exc:
                got["problems"].append(f"the text is not a JSON definition: {exc}")
            except Invalid as exc:
                got["problems"] += [str(exc), *(p for p in exc.problems if p != str(exc))]

        def problems_of(read) -> list[str]:
            try:
                read()
            except DefinitionError as exc:
                return list(exc.problems)
            except (TypeError, ValueError, AttributeError, KeyError, IndexError) as exc:  # a shape the parser missed
                return [f"it is not shaped as expected ({type(exc).__name__}: {exc})"]
            return []

        def in_force(kind, did):
            """The definition in force, read; None: none, or one that cannot be read."""
            try:
                if kind in DEFINITIONS:
                    return self._def_get(kind, did)
                return {"workflow": self.workflow, "block": self.block, "action": self.action}[kind](did)[0]
            except (HubError, DefinitionError):
                return None

        def impact(kind, did, new) -> list[str]:
            """What it would change, for the approver."""
            if kind in DEFINITIONS:
                return self.impact_of(kind, did, before[kind, did], self._def_get(kind, did))
            return {"workflow": self.agent_impact_of, "block": self.block_impact_of, "action": self.action_impact_of}[kind](
                before[kind, did], new)
        types = [did for kind, did in given if kind == "type"]
        flows = {did for kind, did in given if kind == "workflow"}
        with self._rows_for_a_walk():   # (also where this request has changed a definition, or tried some, before)
            before = {n: in_force(*n) for n in given}
            held = {n: self._workflows_broken_by(*n, flows) for n in given}
        trial = self.__dict__.setdefault("_trial", threading.local())
        # (who may sign is compared with what it is before any of these are in force: ``workflow_says.signing_changes``)
        signed_before = workflow_says.signers_now(self, tuple(flows)) if flows or types else None
        # (nothing below writes a definition, so each row is read once: with many of them a check reads the same few thousands of times)
        with self._as_if_in_force([(*n, out[n]["source"]) for n in given]), self._rows_for_a_walk():
            trial.signers = signed_before
            unread = {did: ps for did in types if (ps := problems_of(lambda: self._def_get("type", did)))}
            unread.update({did: got["problems"] for (kind, did), got in out.items() if kind == "type" and got["problems"]})
            for did, ps in unread.items():
                # one that cannot be read only because the one it extends cannot is not said again (types that extend one
                # another go on to the checks, which say so)
                if self._extends_of(out["type", did]["source"]) not in unread:
                    out["type", did]["problems"] = ps
            read = not any(got["problems"] for got in out.values())
            unasked = []   # (door checks that could not be made, for a definition they read does not parse)
            for (kind, did), got in out.items() if read else ():
                new = []
                if kind == "workflow":
                    got["problems"] = problems_of(lambda: new.append(self.check_workflow(given[kind, did], member=member)))
                    if new:  # a block counts only when it is approved: in force, or one of these
                        got["problems"] = self._block_problems(new[0], approving=True)
                elif kind == "action":
                    got["problems"] = problems_of(lambda: (actions.too_long(given[kind, did]),
                                                           new.append(self.check_definition(kind, given[kind, did]))))
                else:
                    got["problems"] = problems_of(lambda: new.append(self.check_definition(kind, given[kind, did])))
                    if kind == "type" and new:
                        got["problems"] = self._new_checks(new[0], before[kind, did])
                    if kind == "block" and new:
                        got["problems"] = blocks.types(new[0]).said
                if new:
                    try:
                        got["problems"] = [*got["problems"], *self._door_problems(kind, new[0], before[kind, did])]
                    except DefinitionError as exc:
                        unasked.append((got, exc.problems))
                if got["problems"]:
                    continue
                got["impact"] = impact(kind, did, new[0])
                got["broken"] = [p for p in self._workflows_broken_by(kind, did, flows) if p not in held[kind, did]]
            if unasked and not any(got["problems"] for got in out.values()):   # where another is refused for it, that says it
                for got, said in unasked:
                    got["problems"] = [f"it could not be checked: {p}" for p in said]
            if during:
                during(list(out.values()))
        return list(out.values())

    def _door_problems(self, kind: str, new, old) -> list[str]:
        """What proposing one alone refuses beside the check of its text (``propose``, ``propose_action``, ``propose_workflow``), asked
        of one that comes with others. ``new``: the text, read; ``old``: the one in force, or None."""
        from .hub import Invalid
        try:
            if kind == "type":
                self._not_renamed_away([new.id])
                return self._field_list_problems(new, old)
            if kind == "action":
                return self._gate_use_problems(new)
            if kind == "workflow":
                self._refuse_plain_copy(new, old)
        except Invalid as exc:
            return exc.problems or [str(exc)]
        return []

    # every kind (``Hub.KINDS``) is proposed together with others, in the order they are put in force: what a workflow uses before it. Not
    # Setup's own workflow, by which all of them go
    TOGETHER = ("type", "screen", "settings", "skill", "gate", "block", "action", "workflow")

    def rows_together(self, tid: str) -> list[tuple[str, dict]]:
        """The versions proposed together under this id, whatever became of them, as ``(kind, row)``, in the order of ``TOGETHER``."""
        return [(kind, row) for kind in self.TOGETHER
                for row in self.db[self.KINDS[kind][0]].find({"together": tid}, sort=[(self.KINDS[kind][1], ASC)])]

    def _together_name(self, kind: str, row: dict) -> str:
        """A proposed version by its own text's name, which one not yet in force has nowhere else."""
        name = remarks.meaning(row["source"]).get("label" if kind == "type" else "title")
        return f"the {name or row[self.KINDS[kind][1]]} {'record type' if kind == 'type' else kind}"

    def names_together(self, tid: str) -> str:
        """In words, every definition proposed together under this id."""
        from .hub import _and
        rows = self.rows_together(tid)
        return _and([*(self._together_name(k, r) for k, r in rows), *self._named_with(rows)])

    def named_in(self, rows: list[tuple[str, dict]]) -> dict | None:
        """The line of a workflow specification that is proposed with these versions (``nova/workflow_naming.py``), or None."""
        return next((r["named_in"] for _, r in rows if r.get("named_in")), None)

    def _named_with(self, rows: list[tuple[str, dict]]) -> list[str]:
        named = self.named_in(rows)
        return [specifications.called(self, named["ref"])] if named else []

    def _others_together(self, kind: str, row: dict) -> str:
        """In words, what this version was proposed together with."""
        from .hub import _and
        rows = self.rows_together(row["together"])
        return _and([*(self._together_name(k, r) for k, r in rows if (k, r["_id"]) != (kind, row["_id"])), *self._named_with(rows)])

    def stale_together(self, tid: str) -> list[tuple[str, str, int]]:
        """Those proposed together under this id that are stale (``stale_by``), as ``(kind, id, the version approved
        since)``: one is enough for none of them to be approved."""
        return [(kind, row[self.KINDS[kind][1]], newer) for kind, row in self.rows_together(tid)
                if (newer := self.stale_by(row)) is not None]

    def _fit_together(self, items: list[dict], refusal: str, member: dict) -> list[dict]:
        """``check_together``, refused with every problem, each said of its definition."""
        from .hub import Invalid
        got = self.check_together(items, member=member)
        problems = [specifications.reason(f"{'record type' if g['kind'] == 'type' else g['kind']} {g['id']}: ", p)
                    for g in got for p in [*g["problems"], *g["broken"]]]
        if problems:
            raise Invalid(refusal, problems)
        return got

    def propose_together(self, actor: dict, items: list[dict], note: str = "", naming: str | None = None, *, least: int = 2) -> dict:
        """Propose several definitions, of any kinds, as one change: all are stored or none is, and a policy owner
        approves them once (``approve_together``). ``items``: ``{kind, id, source}`` each, and optionally ``based_on`` (the
        version still waiting that its text carries on; when that one is part of a set, every one of the set is built on)
        and ``extra`` (more for its event). Each stays a version of its own definition; they share the ``together`` id
        this gives back.

        ``least``: one alone is taken where it waits with more than definitions (``nova/files_in.py``).

        ``naming``: a workflow specification whose next version, with a line that names the one workflow among ``items`` for its
        record type, is part of the change (``nova/workflow_naming.py``)."""
        from .hub import Denied, Invalid, _and
        if actor.get("status") != "active":
            raise Denied("an inactive member cannot propose changes")
        if len(items) < least and not naming:
            raise Invalid("two definitions or more are proposed together: one is proposed on its own")
        tid = ids.new("set-")
        for x in items:
            self._check_writer(x["kind"], actor, x["id"], x["source"])
            self._setup_sends(actor, x["kind"], x["id"], note)
        items = [{**x, "source": screen_widgets.kept(self, actor, x["id"], x["source"])} if x["kind"] == "screen" else x for x in items]
        with self.db:
            got = self._fit_together(items, "the definitions have problems together: nothing was proposed", actor)
            built_on = {(x["kind"], f"{x['id']}@{x['based_on']}") for x in items if x.get("based_on") is not None}
            for kind, key in sorted(built_on):
                under = self.db[self.KINDS[kind][0]].get(key)
                if not under or not under.get("together"):
                    continue
                if self.named_in(self.rows_together(under["together"])):
                    raise Invalid(f"{self._together_name(kind, under)} was proposed together with a line of a workflow specification: "
                                  f"withdraw that change first, then propose this one")
                if left := [self._together_name(k, r) for k, r in self.rows_together(under["together"])
                            if (k, r["_id"]) not in built_on]:
                    raise Invalid(f"{self._together_name(kind, under)} was proposed together with {_and(left)}: a change "
                                  f"built on it is proposed together with one built on each of them")
            out = []
            for item, x in sorted(zip(items, got, strict=True), key=lambda p: self.TOGETHER.index(p[1]["kind"])):
                unread = (agent_writes.told(self, self._parsed_workflow(x["source"]))
                          if x["kind"] == "workflow" else [])
                new = self._propose(x["kind"], actor, x["id"], x["source"], note, based_on=item.get("based_on"),
                                    extra={**(item.get("extra") or {}), **({"unread": unread} if unread else {})},
                                    together=tid)
                out.append({"kind": x["kind"], "id": x["id"], "version": new["version"]})
            if naming:
                workflow_naming.write(self, actor, naming, out)
            self._tell_of_together(actor, tid, note)
        return {"together": tid, "definitions": out}

    def join_together(self, actor: dict, versions: list[tuple[str, str, int]]) -> dict:
        """Make several changes a member proposed one by one, and that still wait, into one: from here on they are read, approved and
        declined together (``approve_together``). ``versions``: ``(kind, id, version)`` each. Each stays the version it is; only who
        proposed all of them says so. The notices about each one alone are closed, and the approvers get one about them all."""
        from .hub import Denied, Invalid
        if actor.get("status") != "active":
            raise Denied("an inactive member cannot propose changes")
        versions = list(dict.fromkeys(versions))
        if len(versions) < 2:
            raise Invalid("choose what it is approved together with")
        tid = ids.new("set-")
        with self.db:
            rows = []
            for kind, did, version in versions:
                row = self.db[self.KINDS[kind][0]].get(f"{did}@{version}") if kind in self.TOGETHER else None
                if row is None or row["status"] != "proposed":
                    raise Invalid(f"version {version} of {did} no longer waits for approval")
                if row["author"] != actor["id"] or row.get("module"):
                    raise Denied(f"{self._together_name(kind, row)} was proposed by somebody else: only who proposed all of them says "
                                 f"that they are approved as one")
                if row.get("together"):
                    raise Invalid(f"{self._together_name(kind, row)} is part of a larger change already, with {self._others_together(kind, row)}")
                if (newer := self.stale_by(row)) is not None:
                    raise Invalid(f"version {newer} of {self._together_name(kind, row)} was approved after this was proposed: propose it again")
                if later := self._later_waiting(kind, row):   # approving that one would take this out of the change
                    raise Invalid(f"version {later} of {self._together_name(kind, row)} was built on this one and waits too: choose that one")
                if row.get("takers"):   # (they are approved on the workflow's page alone, with this version and nothing more)
                    raise Invalid(f"{self._together_name(kind, row)} was proposed with who may take it: approve it on its own")
                rows.append((kind, did, row))
            self._fit_together([{"kind": kind, "id": did, "source": row["source"]} for kind, did, row in rows],
                               "they do not fit together: nothing was changed", actor)
            for kind, did, row in rows:
                self._settle_approval(self._waits(kind, row))
                self.db[self.KINDS[kind][0]].update({"_id": row["_id"], "status": "proposed"}, {"$set": {"together": tid, "stage": None}})   # looked at anew
                self.track.append(actor, f"{kind}.joined", f"{kind}:{did}", data={"version": row["version"], "together": tid})
            self._tell_of_together(actor, tid, "")
        return {"together": tid, "definitions": [{"kind": kind, "id": did, "version": row["version"]} for kind, did, row in rows]}

    def _later_waiting(self, kind: str, row: dict) -> int | None:
        """The version still waiting that was built on this one, if there is one."""
        table, col = self.KINDS[kind]
        later = self.db[table].find_one({col: row[col], "status": "proposed", "based_on": row["version"]})
        return later["version"] if later else None

    def joinable(self, member: dict, kind: str, row: dict) -> list[tuple[str, dict]]:
        """The other changes of theirs that a member may have approved as one with this one (``join_together``), as ``(kind, row)``."""
        if (row["author"] != member["id"] or row["status"] != "proposed" or row.get("together") or row.get("module")
                or self.stale_by(row) is not None or self._later_waiting(kind, row)):
            return []
        return [(k, r) for k in self.TOGETHER for r in self.db[self.KINDS[k][0]].find(
            {"status": "proposed", "author": member["id"]}, sort=[(self.KINDS[k][1], ASC), ("version", ASC)])
            if (k, r[self.KINDS[k][1]]) != (kind, row[self.KINDS[kind][1]]) and not r.get("together") and not r.get("module")
            and self.stale_by(r) is None and not self._later_waiting(k, r)]

    def _tell_of_together(self, actor: dict, tid: str, note: str) -> None:
        """One notice for the whole set, to each policy owner who may approve it (``_tell_of_proposal`` is one
        definition's)."""
        kind, row = self.rows_together(tid)[0]
        names = self.names_together(tid)
        author = self.db.members.get(actor["id"]) or {}
        to, refused, waits_in = self._told_of(kind, row)
        if waits_in:   # nothing is approved from there: whoever moves it on is told that it is there
            self._tell_approvers(actor, self.track.head()["seq"], set(), f"A change to {names} waits in {waits_in}",
                                 [notices.who(actor), " sent it there" + (f": {note}" if note else "") + ". It is moved on on its page."],
                                 f"/define/together/{tid}", waits=self._waits(kind, row), to=to)
            return
        self._tell_approvers(actor, self.track.head()["seq"], {author.get("sponsor") or ""} | refused,
                             f"A change to {names} waits for your approval",
                             [notices.who(actor), f" proposed a change to {names}, to come into force together"
                              + (f": {note}" if note else "") + f". {schema.sentence(self.who_approves_words())} approves it once, or "
                              "declines it, on its page."], f"/define/together/{tid}", waits=self._waits(kind, row))

    def approve_together(self, actor: dict, tid: str, meaning: str = "", alone: str = "", comment: str = "",
                         records_seen: dict[str, str] | None = None, specs_seen: dict[str, str] | None = None) -> dict:
        """Put everything proposed together under this id in force, or none of it. One approval signs an event for each
        definition, and each names them all. Who may approve is as for one (``approval_refusal`` answers for the whole set),
        and the owner's reason for approving alone is kept on each event. ``specs_seen``: the specifications brought in with it
        (``nova/files_in.py``), each by its digest as the approver read it."""
        from .hub import Invalid, NotFound
        found = [(kind, row[self.KINDS[kind][1]], row) for kind, row in self.rows_together(tid)]
        if not found:
            from . import files_in   # (which is written over this module)
            if not files_in.waiting(self, tid):
                raise NotFound(f"nothing was proposed together as {tid!r}")
            with self.db:   # specifications alone, brought in as files
                files_in.approve(self, actor, tid, specs_seen or {}, comment, alone)
            return {"together": tid, "definitions": []}
        rows = [(kind, did, self._approvable(kind, actor, did, row["version"], alone, together=tid, comment=comment))
                for kind, did, row in found]
        if stale := self.stale_together(tid):
            raise Invalid("what was proposed together is out of date, so none of it is approved: propose it again on "
                          "what is in force", [f"version {v} of the {'record type' if k == 'type' else k} {d} was approved "
                                               f"after this was proposed" for k, d, v in stale])
        whole = {"id": tid, "definitions": [{"kind": kind, "id": did, "version": row["version"],
                                             "source_sha256": self._sha(row["source"])} for kind, did, row in rows]}
        types = [did for kind, did, _ in rows if kind == "type"]
        named = self.named_in([(kind, row) for kind, _, row in rows])
        with self._definitions_change():
            self._fit_together([{"kind": kind, "id": did, "source": row["source"]} for kind, did, row in rows],
                               "the definitions no longer fit together", actor)
            if named and (why := workflow_naming.moved_on(self, named)):
                raise Invalid(why)
            # what is in force until now: once these are, it can no longer be asked for
            before = {did: self.record_type(did) for did in types}
            flows = {did: self._workflow_in_force(did) for kind, did, _ in rows if kind == "workflow"}
            for did in types:
                self.give_workflows(did)
            moving = []
            # read before any is in force, as all of them will be: one may name what only another brings, such as a state
            with self._as_if_in_force([(kind, did, row["source"]) for kind, did, row in rows]), self._rows_for_a_walk():
                read = {(kind, did): self._read_to_sign(kind, row["source"]) for kind, did, row in rows}
            for kind, did, row in rows:
                with self._rows_for_a_walk():   # (each one put in force forgets what was read)
                    said, extra = self._signs(kind, row, read[kind, did], meaning, self._others_together(kind, row), actor=actor)
                if kind == "workflow":
                    going, chose = state_moves.before_version(self, actor, did, row, read[kind, did],
                                                              (records_seen or {}).get(did))
                    extra = {**(extra or {}), **state_moves.said_of(chose)}
                    moving += [(did, row["version"], going, chose)] if going else []
                self._activate(kind, actor, did, row["version"], row, said, extra=extra or None, together=whole)
            self._defs_reset()
            self._refuse_filled(types)
            for wid, cur in flows.items():
                wf = self.workflow(wid)[0]
                self._check_hand_over(wf, cur)
                self._check_final_kept(wf, cur)
                self._sync_starters(wf)
            for did in types:
                self._scopes_given(before[did], did)
            for wid, n, going, chose in moving:
                state_moves.move(self, actor, going, chose["map"], lambda g: g.state, {"workflow": wid, "version": n})
            if named:   # after the workflow it names is in force, in the same transaction
                workflow_naming.approve(self, actor, named, next(r for _, _, r in rows if r.get("named_in")))
            from . import files_in   # (which is written over this module)
            files_in.approve(self, actor, tid, specs_seen or {}, comment, alone)
            if types:
                self._assignees_ready()
        if types:
            self.keep_own_types()
        for kind, did, row in rows:
            if kind == "screen":
                self._screen_picked(did, row["version"])
        self._upgrades_after(actor)  # once, for all of them
        return {"together": tid, "definitions": [{k: x[k] for k in ("kind", "id", "version")} for x in whole["definitions"]]}

    def _read_to_sign(self, kind: str, source: str):
        """A proposed text read for what approving it signs (``Hub._signs``); None where that is only its version."""
        if kind == "workflow":
            return self._parsed_workflow(source)
        return self.check_definition(kind, source, legacy=True) if kind in ("block", "action") else None

    # ------------------------------------------------------------------ retire and roll back, for every kind
    def workflow_module(self, did: str, row: dict | None = None) -> str | None:
        """The module a workflow comes with: the one its stored row says, or the one that provides a workflow of that id
        (the overlay's own copy of it, a changed version, is stored under no module)."""
        return (row or {}).get("module") or next((m.id for m in (getattr(self.pack, "modules", None) or [])
                                                  if did in (m.workflow_sources or {})), None)

    def retire(self, actor: dict, kind: str, did: str, reason: str = "") -> dict:
        """Propose to stop using a definition. Like any change it takes two people: another policy owner approves it
        (``approve_retirement``) and only then does it stop. Runs already under way finish on their pinned versions.
        A block or skill that an active workflow uses, or a record type a workflow is about, stays until those
        workflows change."""
        from .db import utcnow
        from .hub import Denied, Invalid
        if actor.get("kind") != "person":
            raise Denied("a definition is retired by a person, never an agent")
        self.require(actor, "policy_owner", "organization:main", f"retire {kind}s")
        row = self._retirable(kind, did)
        self._setup_retires(actor, kind, did, reason)
        # one a module provides is not retired: it is "not used here" (``propose_leave_out``), though the overlay's own
        # copy of it (a changed version) is stored under no module
        owner = self.workflow_module(did, row) if kind == "workflow" else None
        if owner:
            raise Invalid(f"the workflow {did} comes with the {owner} module, so it is not retired: say it is not used "
                          f"here instead (Not used here, on its page)")
        if self.retire_request(kind, did):
            raise Invalid(f"retiring the {kind} {did} is already proposed: another policy owner approves or withdraws it")
        req = {"version": row["version"], "by": actor["id"], "reason": reason, "at": utcnow(),
               "rule": self.retire_rule() if self._by_setup_flow(kind) else None}
        with self.db:
            self.db.set_setting(f"retire_request:{kind}:{did}", req)
            self.track.append(actor, f"{kind}.retire_proposed", f"{kind}:{did}",
                              data={"version": row["version"], "reason": reason})
        return {"kind": kind, "id": did, "proposed": True, **req}

    def retire_request(self, kind: str, did: str) -> dict | None:
        """A proposal to retire this definition, waiting for a second policy owner."""
        return self.db.get_setting(f"retire_request:{kind}:{did}")

    def approve_retirement(self, actor: dict, kind: str, did: str, alone: str = "") -> None:
        """A policy owner retires the definition: not the one who proposed it where Setup's workflow says so (the organization's
        owner alone, with a reason, where it says that too)."""
        from .hub import Denied, Invalid
        if actor.get("kind") != "person":
            raise Denied("a definition is retired by a person, never an agent")
        self.require(actor, "policy_owner", "organization:main", f"approve retiring {kind}s")
        req = self.retire_request(kind, did)
        if not req:
            raise Invalid(f"nobody has proposed retiring the {kind} {did}")
        two, may = self.second_person_asked({"rule": req.get("rule")})   # as Setup's workflow said when it was proposed
        own = two and bool(self.no_second_person(actor["id"], req["by"]))
        extra = self._alone_data(actor, alone, own and may)
        if own and not extra:
            raise Denied(self.held_words(actor["id"], req["by"]) or "a retirement is approved by a policy owner other than the one who proposed it")
        row = self._retirable(kind, did)
        self._setup_retires(actor, kind, did)
        if row["version"] != req["version"]:
            raise Invalid(f"the {kind} {did} changed since its retirement was proposed (version {req['version']}, now "
                          f"{row['version']}): propose it again")
        with self._definitions_change():
            self.db.del_setting(f"retire_request:{kind}:{did}")
            self._retire_now(actor, kind, did, req["reason"], proposed_by=req["by"], alone=extra)

    def withdraw_retirement(self, actor: dict, kind: str, did: str) -> None:
        """The proposer, or another policy owner, takes back a proposal to retire."""
        from .hub import Invalid
        req = self.retire_request(kind, did)
        if not req:
            raise Invalid(f"nobody has proposed retiring the {kind} {did}")
        if actor["id"] != req["by"]:
            self.require(actor, "policy_owner", "organization:main", f"withdraw retiring {kind}s")
        with self.db:
            self.db.del_setting(f"retire_request:{kind}:{did}")
            self.track.append(actor, f"{kind}.retire_withdrawn", f"{kind}:{did}", data={"version": req["version"]})

    def _retirable(self, kind: str, did: str, in_flight: bool = False, by_module: bool = False) -> dict:
        """The active row of a definition nothing active still uses. ``in_flight``: records that follow a workflow, and the
        types whose scope lists it, do not keep it (they are named by the caller): only another active definition does.
        ``by_module``: a module's own change retires it (the module's types and the work under way are dealt with by
        that change): a type that names a workflow, and the runs open on it, do not keep it."""
        from .hub import Invalid, NotFound
        table, col = self.KINDS[kind]
        row = self.db[table].find_one({col: did, "status": "active"})
        if not row:
            raise NotFound(f"there is no active {kind} {did!r}")
        users = self.retire_blockers(kind, did, in_flight=in_flight, by_module=by_module)
        if users:
            words = [t for t, _ in users]
            if kind in ("workflow", "screen", settings_forms.KIND) or any(w.startswith("the gate ") for w in words):
                raise Invalid(specifications.reason("it is still in use: ", *specifications.between("; ", words)))
            raise Invalid(words[0] if words[0].startswith("record types are under") else
                          f"active workflows still use it: {', '.join(words)}")
        return row

    def retire_blockers(self, kind: str, did: str, in_flight: bool = False, by_module: bool = False
                        ) -> list[tuple[str, str | None]]:
        """What keeps a definition from being retired, each as (words, a page that changes it, or None): a workflow
        that uses a block, skill, gate or record type; for a workflow, the types that name it, the records that follow it
        and the runs open on it; for a record type, the types under it; for a screen, the types that use it. ``retire`` and ``_retirable`` refuse while
        there is any."""
        users: list[tuple[str, str | None]] = []
        if kind == "type" and did in self.types_of_members():
            users.append(("Nova keeps a record of it for each member", None))
        if kind == "type" and did in self.fixed_types():
            users.append((f"Nova keeps its records of the {'modules' if did == MODULE_TYPE else 'connectors' if did == CONNECTOR_TYPE else 'definitions'} as it", None))
        if kind == setup_flow.KIND:
            users.append(("everything in Setup goes by it" if did == setup_flow.FLOW else "what it approves goes by it", None))
        if kind == "type" and did == self.view_type():
            users.append(("Nova keeps the organization's views in it", None))
        if kind == "type" and did == permission_lines.TYPE:
            users.append(("it says who may do what here", None))
        if kind == "workflow" and not in_flight:
            users += self._follow_notes(did, own=not by_module)
        elif kind == "workflow":   # what follows it already goes on as it is; a space would still start new records on it
            users += self._given_notes(did)
        if not (kind == "action" and self.replaced(did)):   # (retiring a version of a module's action puts the module's back under them)
            users += [(wf.title, f"/workflows/{wf.id}") for wf in self.workflows_using(kind, did)]
        if kind == settings_forms.KIND and not any(g["key"] == did for p in self.pack.all_parts() for g in getattr(p, "settings", None) or []):
            users += [(f"the action {title} is given {name}", f"/actions/{aid}") for title, aid, name in self.setting_named_by(did)]
        if kind == "action":
            users += [(f"the gate {g.title}", f"/define/gates/{g.id}") for g in self.gates_asking(did)]
            users += [(words, page) for words, page, _, _ in self.checks_asking(did) if (words, page) not in users]
            users += [u for _, title, page in context_actions.asking(self, did) if (u := (f"the workflow {title}", page)) not in users]
        if kind == "type":
            table, col = self.KINDS[kind]
            under = sorted(r[col] for r in self.db[table].find({"status": "active"})
                           if r[col] != did and self._extends_of(r["source"]) == did)
            if under and not users:
                users.append((f"record types are under it ({', '.join(under)}): retire those first, or move them "
                              f"under another type", f"/define/types/{under[0]}"))
            users += [(f"the gate {g.title}", f"/define/gates/{gid}") for gid in self._def_ids("gate")
                      if (g := self._def_get("gate", gid)) and did in g.types]
        if kind == "screen":  # (a module's own types stop naming it with the change that drops it)
            mine = self._owner_of("screen", did) if by_module else None
            users += [(f"the {rt.label} record type has it as its {' and '.join(names)} screen: change the type first",
                       f"/define/types/{rt.id}") for rt, names in self.shown_as(did)
                      if not (mine and self._owner_of("type", rt.id) == mine)]
            users += [(specifications.reason(specifications.Of(by), " names it: change that first"), f"/records/{by}") for by in self.given_as(did)]
        return users

    def setting_named_by(self, fid: str, fields: set[str] | None = None) -> list[tuple[str, str, str]]:
        """The actions in force that are given a field of the settings form ``fid`` (of ``fields``, or any), as ``(title, id, group.field)``."""
        out = []
        for row in self.db.action_versions.find({"status": "active"}, sort=[("action_id", ASC)]):
            said = remarks.meaning(row["source"])
            for name in (said.get("organization") or []) if isinstance(said, dict) else []:
                group, _, at = str(name).partition(".")
                if group == fid and (fields is None or at in fields):
                    out.append((str(said.get("title") or row["action_id"]), row["action_id"], name))
        return out

    def _retire_replaced(self, actor: dict, did: str, new: str, reason: str) -> None:
        """Retire a record type a module now has under another id (``replaces_types``), at once: the module change that
        renames it was reviewed by two people. The workflows that still name it are not a reason to keep it (the module's
        new versions name ``new``, and what says ``did`` means ``new`` meanwhile); a type under it is."""
        from .hub import Invalid
        table, col = self.KINDS["type"]
        row = self.db[table].find_one({col: did, "status": "active"})
        under = sorted(r[col] for r in self.db[table].find({"status": "active"})
                       if r[col] != did and self._extends_of(r["source"]) == did)
        if under:
            raise Invalid(f"record types are under {did} ({', '.join(under)}): they are moved under {new} first")
        with self.db:
            self.db[table].update({col: did, "status": "active"}, {"$set": {"status": "retired"}}, many=True)
            self._defs_reset()
            self.track.append(actor, "type.retired", f"type:{did}",
                              data={"version": row["version"], "reason": reason, "renamed_to": new},
                              signed={"type": did, "version": row["version"], "meaning": f"I retire the type {did}"})

    def _followed_by(self, wid: str, own: bool = True) -> list[str]:
        """What keeps a workflow in use that its types do not say, in words (``_follow_notes``)."""
        return [t for t, _ in self._follow_notes(wid, own)]

    def _follow_notes(self, wid: str, own: bool = True) -> list[tuple[str, str | None]]:
        """What keeps a workflow in use that its types do not say, each as (words, the page that changes it): a scope
        record's choice field that lists it (``workflow.from``), the records that follow it (``records.workflow``)
        and, with ``own``, a type that names it and the runs under way on any version of it: a workflow they are given
        or finish on is not retired."""
        out: list[tuple[str, str | None]] = []
        if own:
            usual = workflow_says.left_by(self, wid)
            for rt in self.record_types().values():
                if (rt.workflow or {}).get("id") == wid and not rt.workflow.get("from") and not workflow_says.usual_elsewhere(self, rt, wid):
                    out.append((workflow_says.kept_words(rt) if rt in usual else f"the {rt.label} record type names it: change the type first",
                                f"/define/types/{rt.id}"))
            out += [(f"it runs in place of {old} for the {rt.label} record type: change the type first", f"/define/types/{rt.id}")
                    for rt, old in self.stands_in_for(wid)]
        for rt in self.from_types():
            ids, _ = self._scope_choices(rt, {})
            if wid == rt.workflow["id"] or wid in ids:
                where = ", ".join(sorted({self.record_type(t).label for t in self.workflow_scope_types(rt)
                                          if t != "*" and self.record_type(t)}))
                out.append((f"the {rt.label} record type's scope ({where}) names it", f"/define/types/{rt.id}"))
        out += self._given_notes(wid)
        # a module's own change deals with its types' records, but for those of a type whose workflow a scope record chooses
        n = self.db.records.count({"workflow": wid, **({} if own else {"type": {"$in": [rt.id for rt in self.from_types()]}})})
        if n:
            out.append((f"{n} record{'s' if n != 1 else ''} follow{'' if n != 1 else 's'} it", None))
        n = self.db.runs.count({"workflow_id": wid, "status": "running", "resting": {"$ne": True}}) if own else 0
        if n:
            out.append((f"{n} run{'s are' if n != 1 else ' is'} open on it: let {'them' if n != 1 else 'it'} finish first",
                        None))
        return out

    def _given_notes(self, wid: str) -> list[tuple[str, str | None]]:
        """The specifications in force that give some type the workflow ``wid``, as ``_follow_notes`` says them."""
        return [(specifications.reason(specifications.Of(by), " names it: change that first"), f"/records/{by}")
                for by in dict.fromkeys(g["by"] for g in specifications.workflows_given(self) if g["workflow"] == wid)]

    def _retire_now(self, actor: dict, kind: str, did: str, reason: str = "", proposed_by: str | None = None,
                    in_flight: bool = False, by_module: bool = False, alone: dict | None = None, keep_start: bool = False) -> None:
        """Retire at once: after a second policy owner approved it, or when a module that brought it is removed or
        upgraded (the module change itself was reviewed by two people). ``in_flight``: the organization's own upgrade
        leaves it out (``Pack.left_out``), and what still follows it (records, runs under way) goes on as it is. ``keep_start``: the list of
        who might start a workflow is left, for the module that does its work another way to carry over (``carry_exit_lists``)."""
        table, col = self.KINDS[kind]
        row = self._retirable(kind, did, in_flight=in_flight, by_module=by_module)
        again = agent_reads.whole_again(self, did) if kind == "action" else ""
        with self.db:
            self.db[table].update({col: did, "status": "active"}, {"$set": {"status": "retired"}}, many=True)
            self.db.del_setting(f"retire_request:{kind}:{did}")
            if kind == "workflow" and not keep_start:
                self.authz.delete(self.authz.read(obj=f"workflow:{did}", relation="starter"))
            self._defs_reset()
            self.track.append(actor, f"{kind}.retired", f"{kind}:{did}",
                              data={"version": row["version"], "reason": reason,
                                    **({"proposed_by": proposed_by} if proposed_by else {}), **(alone or {})},
                              signed={kind: did, "version": row["version"],
                                      "meaning": (self._alone_meaning if alone else str)(f"I retire the {kind} {did}" + (f", after which {again}" if again else ""))})

    def roll_back(self, actor: dict, kind: str, did: str, version: int, note: str = "") -> dict:
        """Propose an earlier version again, as a new version: going back is a change like any other."""
        from .hub import NotFound
        table, col = self.KINDS[kind]
        row = self.db[table].find_one({col: did, "version": version})
        if not row:
            raise NotFound(f"there is no {kind} {did!r} version {version}")
        return self._propose_again(actor, kind, row["source"], note or f"Back to version {version}")

    def _propose_again(self, actor: dict, kind: str, source: str, note: str) -> dict:
        if kind == "workflow":
            return self.propose_workflow(actor, source, note)
        if kind == "block":
            return self.propose_block(actor, source, note)
        if kind == "action":  # code: a person proposes it, on the way back too
            return self.propose_action(actor, source, note)
        return self.propose(kind, actor, source, note)
