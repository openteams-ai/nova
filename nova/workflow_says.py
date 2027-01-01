"""What a workflow says of record types, which a type's text said itself before (#783):

* ``"only_makes": {"<Type>": "<words>"}``: nobody makes such a record but this workflow, and the words tell a person who
  would (a type's ``made_by``);
* ``"stands_in": {"<Type>": "<workflow>"}``: this workflow runs for such records in place of that one, which starts on an
  event of a type above it (a type's ``instead_of``);
* ``"change_kind_by": {"<Type>": {"fields": [...], "roles": [...]}}``: only they change such a record's kind (a type's
  ``change_kind_by``). It only narrows: who may not write the record changes no kind, whoever is named;
* ``"agent_drafts": true`` (or ``{"states": [...]}``, or false): whoever may say who has a record this workflow walks may ask
  an agent to write a draft beside them, in those states (a type's ``agent_drafts``, ``nova/agent_drafts.py``). It is of the
  workflow the record follows, not by type.

A kind of the type goes with it. A type's text may still say any of them, and is read as it did.

A type that let one go in a module's version goes on with it while no version of the named workflow ever in force has said
it: an organization's own version of the workflow keeps what the type said until one it approves says it."""

from __future__ import annotations

import collections
import copy

from . import remarks, schema
from .workflows import DefinitionError


def _said_in(row: dict, key: str) -> dict:
    """The ``key`` of a stored version of a workflow."""
    try:
        said = remarks.loads(row.get("source") or "").get(key)
    except (remarks.TextError, AttributeError):
        return {}
    return said if isinstance(said, dict) else {}


def rows(hub) -> list[dict]:
    """Every version of a workflow that is or was in force, as far as what it says of types goes."""
    return hub._worked_out(("workflow says", "rows"), lambda: list(hub.db.workflow_versions.find(
        {"status": {"$in": ["active", "retired"]}}, fields=["workflow_id", "version", "status", "source", "module"])))


def _said_by(rows, key: str) -> tuple[dict, frozenset]:
    """For a key said once of a type: ``({type id: (workflow id, what it says)}, {(workflow id, type id) ever said})``. Of each
    workflow the version in force says it; of one that was retired, its last, so that taking the workflow away lets nobody do
    what it kept them from."""
    read, ever = {}, set()
    for row in rows:
        wid, said = row["workflow_id"], _said_in(row, key)
        ever |= {(wid, t) for t in said}
        rank = (row["status"] == "active", row["version"])
        if wid not in read or rank > read[wid][0]:
            read[wid] = (rank, said)
    now = {}
    for wid, (_, said) in sorted(read.items(), key=lambda x: (x[1][0][0], x[0])):   # (one in force over one that was)
        now.update({t: (wid, what) for t, what in said.items()})
    return now, frozenset(ever)


def _by_type(hub, key: str) -> tuple[dict, frozenset]:
    return hub._worked_out(("workflows say", key), lambda: _said_by(rows(hub), key))


def _stands_in(hub) -> tuple[dict, frozenset]:
    """``({type id: {the workflow that gives way: the one in its place}}, {(workflow id, type id, gives way) ever said})``, by the
    versions in force: a workflow that is not runs in the place of none."""
    def work():
        now, ever = {}, set()
        for row in sorted(rows(hub), key=lambda r: r["workflow_id"]):
            wid, said = row["workflow_id"], _said_in(row, "stands_in")
            ever |= {(wid, t, str(old)) for t, old in said.items()}
            if row["status"] == "active":
                for t, old in said.items():
                    now.setdefault(t, {})[str(old)] = wid
        return now, frozenset(ever)
    return hub._worked_out(("stands in",), work)


def _former(hub, tid: str, key: str, inside: str | None = None) -> dict | None:
    """The ``key`` that a module's version of the type ``tid`` let go, or None; ``inside``: what it said under that name in ``key``."""
    from .hub import Invalid

    def work():
        after = None
        for row in hub._type_history().get(tid, []):
            try:
                hub._require_sealed("type", row)
                said = remarks.loads(row["source"]).get(key)
                if inside:
                    said = said.get(inside) if isinstance(said, dict) else None
            except (DefinitionError, remarks.TextError, Invalid):
                return None
            if said:
                kinds = str if inside else {"workflow": (dict, bool, str), "signature": list}.get(key, (dict, bool))
                # (a signature, and which one covers a package, is kept also where the module's text is proposed again: nothing
                # else the organization said is)
                let_go = after is not None and (modules_text(hub, tid, after) if key == "signature" or inside == "signed" else after.get("module"))
                return said if let_go and isinstance(said, kinds) else None
            after = row
        return None
    return hub._worked_out(("former", key, inside, tid), work)


def modules_text(hub, tid: str, row: dict) -> bool:
    """Whether the stored version ``row`` of the type ``tid`` says what a module's version does: it is one, or is a module's text
    proposed again (going back to what came with the module). A module's version counts also where it never came in: one that
    waits, or was withdrawn, beside the organization's own."""
    return bool(row.get("module")) or any(x.get("module") and remarks.same_meaning(x["source"], row["source"])
                                          for x in hub.db.type_versions.find({"type_id": tid}, fields=["module", "source"]))


def _doc(row: dict) -> dict:
    try:
        doc = remarks.loads(row.get("source") or "")
    except remarks.TextError:
        return {}
    return doc if isinstance(doc, dict) else {}


def _usual_by(rows) -> tuple[dict, frozenset]:
    """``({type id: the workflow whose version in force says it is the usual one}, {(workflow id, type id) ever said})``. One that
    the organization wrote wins over one a module brought."""
    now, ever = {}, set()
    for row in sorted(rows, key=lambda r: (bool(r.get("module")), r["workflow_id"])):
        doc = _doc(row)
        if doc.get("usual") is True and isinstance(tid := doc.get("record"), str):
            ever.add((row["workflow_id"], tid))
            if row["status"] == "active":
                now.setdefault(tid, row["workflow_id"])
    return now, frozenset(ever)


def _usual(hub) -> tuple[dict, frozenset]:
    return hub._worked_out(("usual",), lambda: _usual_by(rows(hub)))


def usual_line(hub, wid: str, tid) -> str:
    """For a page that shows the workflow ``wid``, which says it is the usual one of ``tid``: that in words, or "" where another is."""
    rt = hub.record_type(tid) if isinstance(tid, str) else None
    if rt is None or _usual(hub)[0].get(tid, wid) != wid:
        return ""
    return f"The usual workflow for new {schema.mid_sentence(rt.plural)}: a space's workflow specification may give another."


def ever_usual(hub, rt, wid: str) -> bool:
    """Whether the workflow ``wid`` was ever the usual one of the type, or of one above it."""
    return any((wid, t) in _usual(hub)[1] for t in _chain(rt))


def _says_workflow(hub, rt, tid: str) -> bool:
    """Whether the text of ``tid`` itself (of ``rt``'s own as it is read, else of the version in force) names a workflow."""
    row = {"source": rt.source} if tid == rt.id and rt.source else next(iter(hub._type_history().get(tid, [])), {})
    return _doc(row).get("workflow") is not None


def begins_of(hub, wid: str) -> dict | None:
    """The ``when`` and ``again`` that the workflow ``wid`` says of its start, by the version in force, or None where no version of
    it ever said any: then a type's say of it goes on."""
    def work():
        said, now = False, {}
        for row in rows(hub):
            if row["workflow_id"] == wid:
                start = _doc(row).get("start") or {}
                got = {k: start[k] for k in ("when", "again") if isinstance(start.get(k), str)}
                said = said or bool(got)
                if row["status"] == "active":
                    now = got
        return now if said else None
    return hub._worked_out(("begins", wid), work)


def _which(hub, rt: schema.RecordType, now: dict, ever: frozenset) -> tuple[bool, str | None]:
    """``(the text says, the workflow)`` of ``rt`` by the usual ones ``now``: what its own text names, and that of each type nearer
    than the one that says; else the usual one of the nearest type; else what a module's version of a type let go, while no version
    of that workflow says it is the usual one."""
    for tid in _chain(rt):
        if rt.workflow is not None and _says_workflow(hub, rt, tid):
            return True, rt.workflow.get("id")
        if tid in now:
            return False, now[tid]
        if (was := _former(hub, tid, "workflow")) and (was := was if isinstance(was, dict) else {"id": was}).get("id") \
                and (was["id"], tid) not in ever:
            return False, was["id"]
    return False, None


def _ever_began(hub, rt) -> bool:
    return any(isinstance(w := _doc(row).get("workflow"), dict) and ("when" in w or "again" in w)
               for tid in _chain(rt) for row in hub._type_history().get(tid, []))


def coming_rows(sources: dict) -> list[dict]:
    """The workflows ``sources`` (``{id: source}``) of a module's version, as rows that say what those in force say."""
    return [{"workflow_id": wid, "version": 0, "status": "active", "module": "module", "source": src} for wid, src in sources.items()]


def waiting_rows(hub, module: str) -> list[dict]:
    """:func:`coming_rows` of the versions of the module's workflows that wait for an approval."""
    return coming_rows({r["workflow_id"]: r["source"] for r in
                        hub.db.workflow_versions.find({"module": module, "status": "proposed"}, sort=[("version", 1)])})


def applied(hub, rt: schema.RecordType, coming: list | None = None, before: schema.RecordType | None = None) -> schema.RecordType:
    """``rt`` with the usual workflow of it (:func:`_which`), and which records start a run of it: as the workflow says, else as a
    type said of it. ``coming``: ``rt`` is a module's version that is being read, not one in force, and these rows are the
    workflows that come with it (its types and the workflows that say which is usual come together); where none says so,
    ``before``, the version in force, keeps the one it has (as :func:`_former` does once it is approved)."""
    said_in_text, wid = _which(hub, rt, *(_usual(hub) if coming is None else _usual_by([*rows(hub), *coming])))
    if said_in_text:
        return rt
    if wid is None and coming is not None and before is not None:
        wid = (applied(hub, before).workflow or {}).get("id")
    if wid is None:
        return rt
    said = begins_of(hub, wid)
    if said is None:   # (the history is read, and checked to be as approved, only where a version of it says any such thing)
        said = hub._said_of_workflow(_without(rt), wid) if _ever_began(hub, rt) else {}
    said = {"when": None, **said, "id": wid}

    def work():
        out = copy.copy(rt)
        out.workflow = said
        return rt, out
    return hub._worked_out(("usual applied", id(rt), repr(said)), work)[1]


def _without(rt):
    out = copy.copy(rt)
    out.workflow = None
    return out


def _chain(rt) -> list[str]:
    """The type and those above it that an organization keeps, nearest first."""
    return [t for t in (rt.id, *rt.ancestors) if t not in schema.bases()]


def _made_by(hub, rt) -> dict | None:
    """``{"workflow", "says"[, "lent"]}`` for a type whose text says nothing of who makes its records, or None."""
    now, ever = _by_type(hub, "only_makes")
    chain = _chain(rt)
    if tid := next((t for t in chain if t in now), None):
        return {"workflow": now[tid][0], "says": str(now[tid][1])}
    for tid in chain:
        if (was := _former(hub, tid, "made_by")) and not any((was["workflow"], t) in ever for t in chain):
            return {"workflow": was["workflow"], "says": was["says"], "lent": True}
    return None


def _keepers(rt, said: dict) -> dict:
    """What a workflow says of who changes a kind, as a type holds it. A field the type has no longer names nobody: the groups
    still hold, and where there are none, nobody is let through."""
    out = copy.copy(rt)
    out.change_kind_by = None
    schema._check_change_kind_by(out, said)
    return out.change_kind_by or {"fields": [], "roles": list(said.get("roles") or [])}


def _kind_keepers(hub, rt) -> dict | None:
    """``change_kind_by`` for a type whose text says nothing of who changes a record's kind, or None."""
    now, ever = _by_type(hub, "change_kind_by")
    chain = _chain(rt)
    said = next((now[t][1] for t in chain if t in now), None)
    if said is None and not any(t in chain for _, t in ever):   # no workflow has said it yet: what a module's version let go
        said = next((was for t in chain if (was := _former(hub, t, "change_kind_by"))), None)
    return None if said is None else _keepers(rt, said)


def _in_place(hub, rt) -> tuple[dict, dict, tuple]:
    """``(instead_of, says_instead_of, those a workflow alone says)`` of ``rt`` with what workflows say, and what a module's
    version let go. Of two that say it, the nearer the type the better, and a type's own text the best."""
    now, ever = _stands_in(hub)
    chain = _chain(rt)
    instead, own, alone = dict(rt.instead_of), dict(rt.says_instead_of), set()
    for tid in reversed(chain):
        was = _former(hub, tid, "instead_of") or {}
        lent = {old: new for old, new in was.items() if not any((new, t, old) in ever for t in chain)}
        for old, new in {**lent, **now.get(tid, {})}.items():
            if old in rt.says_instead_of:
                continue
            instead[old] = new
            if tid == rt.id:
                own[old] = new
                if old in now.get(tid, {}):
                    alone.add(old)
    return instead, own, tuple(sorted(alone))


def _says_drafts(row: dict) -> bool:
    try:
        return "agent_drafts" in remarks.loads(row.get("source") or "")
    except remarks.TextError:
        return False


def _drafts_lent(hub, chain: list[str], wid: str | None) -> bool:
    """Whether a type that said ``agent_drafts`` until a module's version let it go still does, for records that follow the
    workflow ``wid``: no version of that workflow has said anything of it."""
    return any(_former(hub, t, "agent_drafts") for t in chain) and not any(r["workflow_id"] == wid and _says_drafts(r) for r in rows(hub))


def _kept_out(hub, chain: list[str], wid: str | None, own: bool = False) -> bool:
    """Whether the organization took ``agent_drafts`` out of the type and has not since said it of the workflow ``wid``: a
    module's version of the workflow gives nothing back, one the organization wrote (``own``, or in force now or before) does."""
    return any(_taken_out(hub, t) for t in chain) and not own \
        and not any(r["workflow_id"] == wid and not r.get("module") and _says_drafts(r) for r in rows(hub))


def _taken_out(hub, tid: str) -> bool:
    """Whether the organization took ``agent_drafts`` out of the type ``tid`` in a version of its own."""
    def work():
        after = None
        for row in hub._type_history().get(tid, []):
            try:
                if "agent_drafts" in remarks.loads(row["source"]):
                    return after is not None and not after.get("module")
            except remarks.TextError:
                return False
            after = row
        return False
    return hub._worked_out(("taken out", "agent_drafts", tid), work)


def _states(said) -> frozenset | None:
    """What a workflow's ``agent_drafts`` lets: None, nobody asks; empty, in every state; else in these."""
    if isinstance(said, dict):
        return frozenset(said.get("states") or ())
    return frozenset() if said is True else None


def drafts(hub, rt: schema.RecordType, state: str | None = None) -> bool:
    """Whether an agent may be asked to write beside whoever has a record of ``rt`` (the type as the record follows it) that is
    in ``state`` (None: in any). The type's own text holds, as it did."""
    if "agent_drafts" in rt.doc:
        return rt.doc["agent_drafts"] is True
    wid = (rt.workflow or {}).get("id")
    if _kept_out(hub, _chain(rt), wid):
        return False
    wf = hub._active_workflow(wid) if wid else None   # (in force now, also for a record whose run goes on with an earlier one)
    said = wf.agent_drafts if wf is not None else None
    if said is None:
        return _drafts_lent(hub, _chain(rt), wid)
    states = _states(said)
    return states is not None and (state is None or not states or state in states)


def with_it(hub, rt: schema.RecordType) -> schema.RecordType:
    """``rt`` with what workflows say of it."""
    said = None if rt.made_by else _made_by(hub, rt)
    keepers = None if rt.change_kind_by else _kind_keepers(hub, rt)
    instead, own, alone = _in_place(hub, rt)
    if not said and not keepers and (instead, own) == (rt.instead_of, rt.says_instead_of):
        return rt

    def work():
        out = copy.copy(rt)
        out.made_by = said or rt.made_by
        out.change_kind_by = keepers or rt.change_kind_by
        out.instead_of, out.says_instead_of, out.stands_by_workflow = instead, own, alone
        return rt, out   # (the type it was made from is kept beside it: its id is never another's)
    return hub._worked_out(("workflow says of", id(rt), repr((said, keepers, instead, own, alone))), work)[1]


def problems(hub, wf, before=None) -> list[str]:
    """Why a workflow cannot say what its ``only_makes``, ``stands_in`` and ``change_kind_by`` say. ``before``: the version in force, at an
    approval: only what this one newly says is asked, so nothing in force is refused."""
    old_makes, old_stands, old_kinds = (before.only_makes, before.stands_in, before.change_kind_by) if before is not None \
        else ({}, {}, {})
    return (_usual_problems(hub, wf, before) + _only_makes_problems(hub, wf, [t for t in wf.only_makes if t not in old_makes])
            + _stands_in_problems(hub, wf, {t: o for t, o in wf.stands_in.items() if old_stands.get(t) != o})
            + _kind_problems(hub, wf, {t: v for t, v in wf.change_kind_by.items() if old_kinds.get(t) != v})
            + (_draft_problems(hub, wf) if before is None or before.agent_drafts != wf.agent_drafts else []))


def _draft_problems(hub, wf) -> list[str]:
    if _states(wf.agent_drafts) is None:
        return []
    rt = hub.record_type(wf.record) if wf.record else None
    if rt is None:
        return ["agent_drafts: the workflow is about no record that somebody has"]
    out = []
    if rt.assignee:
        out.append(f"agent_drafts: a field of {schema.with_article(schema.mid_sentence(rt.label))} says who has it (assignee), and "
                   f"an agent is asked beside the assignee the core keeps")
    known = {s["id"] for s in (wf.shape or {}).get("states") or []}
    if unknown := sorted(_states(wf.agent_drafts) - known):
        out.append(f"agent_drafts: there is no state {', '.join(map(repr, unknown))}")
    return out


def _usual_problems(hub, wf, before) -> list[str]:
    """One usual workflow for a type, and none taken from a type that would be left without."""
    others = [r for r in rows(hub) if r["workflow_id"] != wf.id]
    now = _usual_by(others)[0]
    before = before or hub._active_workflow(wf.id)   # (said when it is proposed, not only when it is approved)
    was = before.record if before is not None and before.usual else None
    if wf.usual:
        if (other := now.get(wf.record)) and was != wf.record:
            mine = any(r["workflow_id"] == other and r["status"] == "active" and not r.get("module") for r in others)
            # (a module's that arrives after the organization's own is no fault: the organization's stays)
            if not (mine and _of_module(hub, wf)):
                return [f"usual: the {other} workflow is already the usual one of {wf.record}"]
        return []
    if was and was not in now:
        return [f"usual: {kept_words(rt)}" for rt in left_by(hub, wf.id)]
    return []


def _of_module(hub, wf) -> bool:
    """Whether the text at hand is a version a module brought that waits (an organization's own version of the same workflow,
    proposed beside it, is none)."""
    return bool(hub.db.workflow_versions.count({"workflow_id": wf.id, "status": "proposed", "module": {"$nin": [None, ""]},
                                                "source": wf.source}))


def _signature_lists(hub, wid: str) -> list[list]:
    """Each state's ``signatures`` in the approved versions of the workflow ``wid``, as written."""
    def work():
        return [s["signatures"] for row in rows(hub) if row["workflow_id"] == wid and row["status"] in ("active", "retired")
                for s in _doc(row).get("state") or [] if isinstance(s, dict) and isinstance(s.get("signatures"), list)]
    return hub._worked_out(("signature lists", wid), work)


def said_who(hub, wid: str) -> frozenset:
    """The meanings an approved version of ``wid`` ever said who signs: from then on what it lists nowhere is given nowhere."""
    return frozenset(x["meaning"] for said in _signature_lists(hub, wid) for x in said if isinstance(x, dict) and x.get("meaning"))


def from_before_it_said(hub, wid: str, wf) -> bool:
    """Whether ``wf`` is a version of ``wid`` from before any said who signs, that says nothing of signatures: a record on it is
    signed as it was, as the type said."""
    if any("signatures" in s for s in wf.shape["states"]):
        return False

    def work():
        versions = [r for r in rows(hub) if r["workflow_id"] == wid]
        first = min((r["version"] for r in versions for s in _doc(r).get("state") or [] if isinstance(s, dict)
                     and any(isinstance(x, dict) for x in s.get("signatures") or [])), default=None)
        newest = max((r["version"] for r in versions if r["source"] == wf.source), default=None)   # (the same words written again are newer)
        return first is not None and newest is not None and newest < first
    return hub._worked_out(("before it said", wid, hub._sha(wf.source)), work)


def says_who(hub, wid: str) -> bool:
    return bool(said_who(hub, wid))


def answers_for_signing(hub, wid: str, own) -> bool:
    """Whether a record that follows ``wid``, read as ``own``, is signed as it says, not as its type's usual workflow does: it says
    who, or the version the record follows says somewhere that there is nothing to sign."""
    return says_who(hub, wid) or own.says_none


def _usual_said(hub, tid: str) -> list[tuple[dict, dict]]:
    """``(state, entry)`` for each signature the usual workflows of ``tid`` say who gives: of the one that is usual now first, then
    of any that was, each workflow's newest approved version first. Where none is or was usual, as at an install, where the types
    go in before the workflows, those a module or the overlay ships."""
    def work():
        now, ever = _usual(hub)
        wids = [*([now[tid]] if tid in now else []), *sorted(w for w, t in ever if t == tid and w != now.get(tid))]
        docs = [_doc(r) for wid in wids for r in sorted((x for x in rows(hub) if x["workflow_id"] == wid),
                                                        key=lambda x: (x["status"] == "active", x["version"]), reverse=True)]
        if not wids and hub.pack:
            docs = [d for p in hub.pack.all_parts() for src in p.workflow_sources.values()
                    if (d := _doc({"source": src})).get("usual") is True and d.get("record") == tid]
        return [(state, x) for doc in docs for state in doc.get("state") or []
                for x in (state.get("signatures") if isinstance(state, dict) else None) or []
                if isinstance(x, dict) and x.get("meaning") and x.get("by")]
    return hub._worked_out(("usual said", tid), work)


def _covers_lent(hub, rt) -> str | None:
    """Which signature covers what a package holds, where the text of ``rt`` does not say: what the usual workflow of it, or of a
    type above it, says; else what a module's version of one of them let go."""
    for tid in _chain(rt):
        said = next((x["meaning"] for _, x in _usual_said(hub, tid) if x.get("covers")), None) \
            or _former(hub, tid, "package", "signed")
        if said:   # (also one a kind drops: a package with no signature over what it holds is refused, ``_unsigned_package``)
            return said
    return None


def _said_signers(hub, tid: str) -> dict:
    """``{meaning: {"roles", "not_by"}}``: who the usual workflows of ``tid`` say signs (``_usual_said``): of each meaning what the
    first that says who of it says."""
    def work():
        out: dict = {}
        for _, x in _usual_said(hub, tid):
            out.setdefault(x["meaning"], {"roles": [] if "everyone" in x["by"] else list(x["by"]),
                                          "not_by": list(x.get("not_by") or [])})
        return out
    return hub._worked_out(("usual signers", tid), work)


def signatures_lent(hub, rt: schema.RecordType) -> schema.RecordType:
    """``rt`` with the signatures its text does not say: those the usual workflow of it, or of a type above it, says who signs (and,
    of a package, which of them covers what it holds); and those a module's version of one of them let go, as it said them, so that no meaning stops being one (a record with no
    signature at all is signed with any words). The nearest text comes first: what a type says counts until it no longer does."""
    have = {g["meaning"] for g in rt.signatures} | set(rt.dropped_signatures)
    lent: list = []
    for tid in _chain(rt):
        let_go = []
        for g in _former(hub, tid, "signature") or []:
            if isinstance(g, dict) and not (g.get("drop") or g.get("power") or g.get("moves_to") or g.get("readers")):
                by, states = g.get("roles") or [], g.get("states") or []
                let_go.append({"meaning": g.get("meaning"), "power": None, "moves_to": None, "readers": False,
                               "states": [states] if isinstance(states, str) else list(states),
                               "roles": [by] if isinstance(by, str) else list(by), "not_by": list(g.get("not_by") or [])})
        # (the states the type said count for a version that says nothing of signatures: ``from_before_it_said``)
        where = {g["meaning"]: g["states"] for g in let_go}
        here = [{"meaning": m, "power": None, "moves_to": None, "readers": False, "states": where.get(m, []), **x}
                for m, x in _said_signers(hub, tid).items()] + let_go
        new = [g for g in here if g["meaning"] not in have and not have.add(g["meaning"])]
        lent = new + lent   # (a type above signs first)
    covers = _covers_lent(hub, rt) if rt.package and not rt.package["signed"] else None
    if not lent and not covers:
        return rt

    def work():
        out = copy.copy(rt)
        out.signatures = [*lent, *rt.signatures]
        if covers:
            out.package = {**rt.package, "signed": covers}
        return rt, out
    return hub._worked_out(("signatures lent", id(rt), repr(lent), covers), work)[1]


def kept_words(rt) -> str:
    """Why the usual workflow of ``rt`` stays, where no text of a type names it."""
    return f"it is the usual workflow of {schema.mid_sentence(rt.plural)}, and no other says it is: let another say so in the same change"


def left_by(hub, wid: str) -> list:
    """The types that follow ``wid`` because it says it is their usual one, not because their text names it."""
    return [rt for rt in hub.record_types().values() if not rt.abstract and (rt.workflow or {}).get("id") == wid
            and not _which(hub, rt, *_usual(hub))[0]]


def usual_elsewhere(hub, rt, wid: str) -> bool:
    """Whether another workflow would be the usual one of ``rt`` if ``wid`` went."""
    said, other = _which(hub, rt, *_usual_by([r for r in rows(hub) if r["workflow_id"] != wid]))
    return not said and other not in (None, wid)


def _told_usual(hub, old, new, module: bool, member: dict | None) -> list[str]:
    """What approving ``new`` does to which workflow new records follow."""
    if not (new.usual or (old is not None and old.usual)):
        return []
    now = rows(hub)
    was = getattr(hub.__dict__.get("_trial"), "said", None) or now
    says = [r for r in now if r["workflow_id"] != new.id or r["status"] == "retired"]
    says.append({"workflow_id": new.id, "version": 0, "status": "active", "module": "module" if module else None,
                 "source": new.source})
    before, after = _usual_by(was), _usual_by(says)
    out = []
    for rt in sorted(hub.record_types().values(), key=lambda r: (r.id != new.record, r.id)):
        if rt.abstract or new.record not in _chain(rt) and (old is None or old.record not in _chain(rt)):
            continue
        said, x = _which(hub, rt, *before)
        if said:
            continue
        y = _which(hub, rt, *after)[1]
        name = schema.mid_sentence(rt.plural)
        if x != y and y:
            from_ = f" instead of {_title(hub, x)}" if x else ""
            to = "this one" if y == new.id else _title(hub, y)
            out.append(f"From then on new {name}, in every space whose workflow specification says nothing of them and in no "
                       f"space, follow {to}{from_}; records that are there keep theirs.{_reached(hub, rt, member)}")
        elif module and new.usual and x == y != new.id and new.record in _chain(rt) and not (hub._active_row("workflow", y) or {}).get("module"):
            out.append(f"{_title(hub, y)}, your organization's own, stays the usual workflow of {name}: this one does not take "
                       f"its place.")
    return list(dict.fromkeys(out))


def _title(hub, wid: str) -> str:
    wf = hub._active_workflow(wid)
    return wf.title if wf is not None else wid


def _reached(hub, rt, member: dict | None) -> str:
    """How many of the spaces ``member`` may open say nothing of ``rt``, in words, and that there are others where there are."""
    from . import specifications
    if member is None or rt.id not in hub.kept_in_spaces():
        return ""
    refs = [r["_id"] for r in hub.db.records.find({"type": {"$in": sorted(hub.space_types())}}, fields=["_id"])]
    gone = hub.gone_among(refs) if refs else set()
    refs = [r for r in refs if r not in gone and specifications.workflow_of(
        hub, rt, {"resourceType": rt.id, rt.owner["field"]: {"reference": r}}) is None]
    told_ = specifications._told(hub, member)
    seen = sum(1 for r in refs if told_(r))
    return f" {schema.sentence(schema.counted(seen, 'space'))} you may open {'is' if seen == 1 else 'are'} among them" \
        f"{', and there are others' if len(refs) > seen else ''}."


def _where_words(rt, states) -> str:
    return "while " + " or ".join(schema.mid_sentence(rt.state_label(x)) for x in states) if states else "in any state"


def _signing_words(hub, rt, g: dict) -> str:
    """Who may give the signature ``g`` on a record of ``rt``, and in which states, in words."""
    if g["states"] == [None]:
        return "nobody may sign it: no state of the workflow has it"
    who = " or ".join(hub.role_name(r) for r in g["roles"]) if g["roles"] else "anyone who may read it"
    kept = ["whoever wrote or changed it" if n == "record.editors" else f"whoever {n} names" for n in g.get("not_by") or []]
    return f"{who} may sign it {_where_words(rt, g['states'])}" + (f"; not {' or '.join(kept)}" if kept else "")


def who_signs_lines(hub, rt, wid: str) -> list[str]:
    """What the workflow ``wid`` says of who signs records of ``rt`` (the type as a record that follows it has it), where it says who."""
    from .catalog import _types_own   # (which imports this)
    if not says_who(hub, wid):
        return []
    return [f"“{g['meaning']}”: {_signing_words(hub, rt, g)}." for g in rt.signatures if not _types_own(g)]


def _wider(was: dict | None, now: dict) -> bool:
    """Whether somebody may give it by ``now`` who could not by ``was``, or somewhere they could not."""
    if now["states"] == [None]:
        return False
    if was is None:
        return True
    return bool(was["roles"] and (not now["roles"] or set(now["roles"]) - set(was["roles"]))
                or set(was.get("not_by") or []) - set(now.get("not_by") or [])
                or was["states"] and (not now["states"] or set(now["states"]) - set(was["states"])))


def signers_now(hub, also: tuple = ()) -> dict:
    """``{(type id, workflow id or None): {meaning: (who may sign it in words, the signature)}}``: the answers of
    ``Hub.signing_type`` for a record on the type's own workflow (None), and on each other that records of it are on, that a space
    gives it, or that is ``also`` asked about."""
    from . import specifications
    given, out = specifications.workflows_given(hub), {}
    for tid, rt in hub.record_types().items():
        if rt.abstract:
            continue
        on = {*hub.db.records.distinct("workflow", {"type": tid}), *(g["workflow"] for g in given if g["type"] == tid), *also}
        for wid in [None, *sorted(w for w in on if w)]:
            rec = {"resourceType": tid, "meta": {"workflow": wid}}
            typ = rt if wid is None else hub.signing_type(tid, rec)
            # (which signature covers a package is that of the workflow the record follows, whoever answers for who signs it)
            package = (typ if wid is None else hub.package_type_of(rt, rec)).package if rt.package else None
            out[tid, wid] = {g["meaning"]: (_signing_words(hub, typ, g), {**g, "covers": bool(package) and g["meaning"] == package["signed"]})
                             for g in typ.signatures}
    return out


def signing_changes(hub, texts: list, shipped: bool = False, old=None, new=None) -> list[str]:
    """Who may sign what once ``texts`` (``Catalog._as_if_in_force``; a text of None: that definition is gone) are in force, for
    whoever approves it: every type and meaning whose answer changes, whichever workflow its records follow, and those who may
    sign more than before first. ``new``: the version of a workflow that is being read (``old``: the one it replaces): where it,
    or an approved version, says who signs, what it says is said of the records that follow it even where nothing changes."""
    trial = hub.__dict__.get("_trial")
    before = getattr(trial, "signers", None)   # (inside ``check_together`` the texts are in force already)
    also = (new.id,) if new is not None else ()
    says = new is not None and (bool((new.shape or {}).get("signers")) or says_who(hub, new.id))
    lent = new is not None and (old is None or not (old.shape or {}).get("signers") and not says_who(hub, new.id))
    if before is None:
        before = signers_now(hub, also)
        with hub._as_if_in_force(texts, shipped=shipped):
            return _told_changes(hub, before, signers_now(hub, also), new, says, lent)
    return _told_changes(hub, before, signers_now(hub, also), new, says, lent)


def _told_changes(hub, before: dict, after: dict, new, says: bool, lent: bool) -> list[str]:
    from .catalog import _types_own   # (which imports this)
    types, found = hub.record_types(), {}   # (type, meaning, what is said of it) -> (rank, the workflows of the records it is so of)
    for (tid, wid), now in sorted(after.items(), key=lambda x: (x[0][0], x[0][1] or "")):
        rt = types[tid]
        own = (rt.workflow or {}).get("id")
        was_all = before.get((tid, wid), before.get((tid, None)))
        if was_all is None:   # a type that was not there: nothing of it changes
            continue
        # whether these are records that follow the version being read: then what it says of them is said, changed or not
        read = new is not None and new.record in _chain(rt) and (
            wid is None and own == new.id or wid == new.id and not (
                new.usual and own not in (None, new.id) and not hub.db.records.exists({"type": tid, "workflow": new.id})))
        if new is not None and wid == new.id and not read:
            continue
        for meaning in {**was_all, **now}:
            was, is_ = was_all.get(meaning), now.get(meaning)
            rank = 2
            if is_ and bool(was and was[1]["covers"]) != is_[1]["covers"]:   # a package: which signature covers what it holds
                found.setdefault((tid, meaning, "it now covers what is held in it: whoever wrote that counts as a writer of the record "
                                  "until it is signed." if is_[1]["covers"] else
                                  "it no longer covers what is held in it: a change there no longer asks for it again."), [1, []])[1].append(
                    None if wid is None else "" if new is not None and wid == new.id else wid)
            if is_ is None:
                if was is None:
                    continue
                said = ("the record has no signature of that meaning: whoever may edit it signs it in words of their own"
                        if not now else "nobody may sign it: the type has it no longer") + f" (until now: {was[0]})."
                rank = 0 if not now else 2
            elif _types_own(is_[1]):   # (who gives these stays the type's: a workflow says only where)
                nowhere, was_nowhere = is_[1]["states"] == [None], was is not None and was[1]["states"] == [None]
                if nowhere == was_nowhere:
                    continue
                if read and nowhere and tid == new.record and any("signatures" in s for s in new.shape["states"]):
                    continue   # (``catalog.holds_unsaid`` says it)
                rank = 1 if _wider(was and was[1], is_[1]) else 2
                if not nowhere:
                    said = f"it may be signed again, {_where_words(rt, is_[1]['states'])}."
                elif is_[1].get("power") or is_[1].get("moves_to"):
                    said = "no state of this workflow has it, so it is signed only by the move that asks for it."
                else:
                    said = "nobody can sign it any more: no state of this workflow has it."
            else:
                changed = was is None or was[0] != is_[0]
                nowhere, was_nowhere = is_[1]["states"] == [None], was is not None and was[1]["states"] == [None]
                if not changed and not (read and (says or nowhere != was_nowhere)):
                    continue
                if read and not says and nowhere == was_nowhere:
                    continue
                said = is_[0]
                if changed:
                    kind = f", as the {rt.label} record type said" if read and lent and was else ""
                    said += f" (until now: {was[0] if was else 'nobody by this name'}{kind})"
                said += "."
                if _wider(was and was[1], is_[1]):
                    rank = 0 if not is_[1].get("roles") else 1
            on = found.setdefault((tid, meaning, said), [rank, []])[1]
            on.append(None if wid is None else "" if new is not None and wid == new.id else wid)
    several = collections.Counter((tid, meaning) for tid, meaning, _ in found)
    out = []
    for (tid, meaning, said), (rank, on) in found.items():
        rt = types[tid]
        others = [_title(hub, w) for w in on if w]
        name = schema.a_an(schema.mid_sentence(rt.label))
        if None in on:
            name += f" and those on {' and on '.join(others)}" if others else ""
        elif others:
            name += f" on {' and on '.join(others)}"
        elif several[tid, meaning] > 1:
            name += f" on {_title(hub, new.id)}"
        out.append((rank, f"“{meaning}” on {name}: {said}"))
    return [line for _, line in sorted(out, key=lambda x: x[0])]


def _told_signatures(hub, old, new, module: bool) -> list[str]:
    """``signing_changes`` of approving ``new`` in place of ``old``, where either version could change who signs."""
    shapes = [w.shape for w in (old, new) if w is not None and w.shape]
    if not (says_who(hub, new.id) or new.usual or (old is not None and old.usual)
            or any("signatures" in s or shape.get("signers") for shape in shapes for s in shape["states"])):
        return []
    return signing_changes(hub, [("workflow", new.id, new.source)], shipped=module, old=old, new=new)


def told(hub, old, new, module: bool = False, member: dict | None = None) -> list[str]:
    """What approving ``new`` in place of ``old`` (the version in force, or None) does to what people may do, for the
    approver to read: who makes records by hand, who may sign what, who changes their kind, and whether an agent is asked for drafts. ``module``:
    the version is a module's."""
    return _told_usual(hub, old, new, module, member) + _told_signatures(hub, old, new, module) + _told_makes(hub, old, new) + _told_kinds(hub, old, new) + _told_drafts(hub, old, new, module)


def _told_drafts(hub, old, new, module: bool) -> list[str]:
    was, says = old.agent_drafts if old is not None else None, new.agent_drafts
    if not new.record:
        return []
    labels = {s["id"]: s.get("label") or s["id"] for s in (new.shape or {}).get("states") or []}
    out = []
    for rt in sorted(hub.record_types().values(), key=lambda r: (r.id != new.record, r.id)):
        if rt.abstract or new.record not in _chain(rt) or "agent_drafts" in rt.doc:
            continue
        chain = _chain(rt)
        lent = frozenset() if _drafts_lent(hub, chain, new.id) else None
        before = None if _kept_out(hub, chain, new.id) else _states(was) if was is not None else lent
        after = _states(says) if says is not None else (None if was is not None else lent)
        if _kept_out(hub, chain, new.id, own=says is not None and not module):
            after = None
        if before == after:
            continue
        name = schema.mid_sentence(rt.plural)
        if after is None:
            out.append(f"Nobody asks an agent to write a draft of {name} any more.")
        else:
            while_ = f", while one is {' or '.join(labels.get(x, x) for x in sorted(after))}" if after else ""
            out.append(f"Whoever may say who has one of the {name} may ask an agent to write a draft of it{while_}.")
    return list(dict.fromkeys(out))


def _telling(hub, new, key: str):
    """For what an approver reads of ``key``: ``(said before, ever said before, said by the others now)``. "Before" is what was
    in force before this version, and before any that is proposed with it (``Hub._as_if_in_force``), so that a set which only
    moves a line from one workflow to another says nothing."""
    now = rows(hub)
    was = getattr(hub.__dict__.get("_trial"), "said", None) or now
    said, ever = _said_by(was, key)
    return said, {t for _, t in ever}, _said_by((r for r in now if r["workflow_id"] != new.id), key)[0]


def _told_kinds(hub, old, new) -> list[str]:
    was, says = old.change_kind_by if old is not None else {}, new.change_kind_by
    changed = [t for t in {**was, **says} if was.get(t) != says.get(t)]
    if not changed:
        return []
    said, ever, others = _telling(hub, new, "change_kind_by")
    out = []
    for rt in sorted(hub.record_types().values(), key=lambda r: (r.id not in changed, r.id)):
        chain = _chain(rt)
        if rt.abstract or not set(chain) & set(changed) or rt.doc.get("change_kind_by"):
            continue
        before = next((said[t][1] for t in chain if t in said), None)
        lent = None
        if before is None and not ever & set(chain):
            lent = before = next((got for t in chain if (got := _former(hub, t, "change_kind_by"))), None)
        after = next((says[t] for t in chain if t in says), next((others[t][1] for t in chain if t in others), None))
        if after is None and not set(chain) & set(was):
            after = lent
        before, after = (None if x is None else _keepers(rt, x) for x in (before, after))
        if before == after:
            continue
        name = schema.mid_sentence(rt.plural)
        if after is None:
            out.append(f"Whoever may write {name} and the other kind may change their kind again.")
        else:
            who = [rt.field(n)["label"].lower() for n in after["fields"]] + [f"{hub.group_words(r)} group" for r in after["roles"]]
            out.append(f"Only the {' or the '.join(who)} may change the kind of {name}.")
    return list(dict.fromkeys(out))


def _told_makes(hub, old, new) -> list[str]:
    was, says = old.only_makes if old is not None else {}, new.only_makes
    changed = [t for t in says if t not in was] + [t for t in was if t not in says]
    if not changed:
        return []
    said, ever, others = _telling(hub, new, "only_makes")
    added, freed = [], []
    for rt in sorted(hub.record_types().values(), key=lambda r: (r.id not in changed, r.id)):
        chain = _chain(rt)
        if rt.abstract or not set(chain) & set(changed) or rt.doc.get("made_by"):
            continue
        lent = not ever & set(chain) and any(_former(hub, t, "made_by") for t in chain)
        before = lent or any(t in said for t in chain)
        after = any(t in says or t in others for t in chain) or (lent and not set(chain) & set(was))
        name = schema.mid_sentence(rt.plural)
        if after and not before:
            added.append(name)
        elif before and not after:
            freed.append(name)
    return ([f"Nobody makes {n} by hand any more: only this workflow does." for n in dict.fromkeys(added)]
            + [f"People may make {n} by hand again." for n in dict.fromkeys(freed)])


def _kind_problems(hub, wf, says) -> list[str]:
    out = []
    now = _by_type(hub, "change_kind_by")[0]
    for tid, said in says.items():
        rt = hub.record_type(tid)
        if rt is None:
            out.append(f"change_kind_by: there is no record type {tid!r}")
            continue
        other = now.get(tid, (None,))[0]
        if other and other != wf.id and hub._active_workflow(other) is not None:
            out.append(f"change_kind_by: the {other} workflow already says who changes the kind of "
                       f"{schema.a_an(schema.mid_sentence(rt.label))}")
        out += schema._check_change_kind_by(copy.copy(rt), said)
        if roles := [r for r in said.get("roles") or [] if r not in hub.role_ids()]:
            out.append(f"change_kind_by: there is no group {', '.join(map(repr, roles))}")
    return out


def _only_makes_problems(hub, wf, said) -> list[str]:
    out = []
    now = _by_type(hub, "only_makes")[0]
    for tid in said:
        rt = hub.record_type(tid)
        if rt is None:
            out.append(f"only_makes: there is no record type {tid!r}")
            continue
        other = (rt.made_by or {}).get("workflow") if not (rt.made_by or {}).get("lent") else None
        other = now.get(tid, (None,))[0] or other
        if other and other != wf.id and hub._active_workflow(other) is not None:
            out.append(f"only_makes: the {other} workflow already says that only it makes {schema.mid_sentence(rt.plural)}")
        if rt.keep:
            out.append(f"only_makes: {tid}: its text keeps an agent's answer as a record (keep), which is made by hand")
    return out


def _stands_in_problems(hub, wf, said) -> list[str]:
    out = []
    now = _stands_in(hub)[0]
    for tid, old in said.items():
        rt = hub.record_type(tid)
        if rt is None:
            out.append(f"stands_in: there is no record type {tid!r}")
            continue
        other = now.get(tid, {}).get(old) or (rt.says_instead_of.get(old) if old not in rt.stands_by_workflow else None)
        if other and other != wf.id and hub._active_workflow(other) is not None:
            out.append(f"stands_in: the {other} workflow already runs in place of {old} for {schema.mid_sentence(rt.plural)}")
        elif old == wf.id:
            out.append(f"stands_in: {old!r} cannot run in place of itself")
        elif not rt.ancestors:
            out.append(f"stands_in: {tid} extends no type, so no workflow of another type starts for its records")
        else:
            out += [f"stands_in: {p}" for p in hub.in_place_problems(rt, old, wf)]
    return out
