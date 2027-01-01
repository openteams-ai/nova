"""The records that are there when the workflow they follow is changed (#768): which they are, what one reader may be told of them,
and moving them by a mapping of states.

The mapping belongs to the change. Two changes carry one: a new version of a workflow (``moves`` on its proposed row, by state id of
the version before it), and a line of a specification that chooses another workflow for a type (rows of its ``moves`` field, from
``<workflow>/<state>``). Whoever makes the change says what becomes of the records: move them by the mapping, or leave them on what they
follow. A change that says nothing leaves them. They move when the change comes into force, in its transaction: all of them or none."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from . import acting, approved, closed_spaces, schema, specifications, written_for
from .db import utcnow
from .reach import Reach
from .store import DESC

LEAVE = "leave"   # the ``from`` of the one row of a specification's ``moves`` that says to leave them
MOVES = "moves"   # the field of a specification, and the key of a proposed workflow version
CHUNK = 1000
# How many records may have work started where they go: the change is one transaction, which the database ends after 60 seconds, and
# starting a record's work is the slow part of it (as many as an upgrade takes in one step, ``Hub.ONE_STEP``).
MOST_WORK = 300


@dataclass
class Group:
    """The records of one type that are in one state of one workflow, and where a change may take them. ``was`` and ``then``: the type
    as they have it now and as they would."""
    type: str
    wid: str
    state: str
    new: str   # the workflow they would follow
    was: object
    then: object
    path: str
    refs: list = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.wid}/{self.state}"

    def match(self) -> dict:
        """The condition of a search for them (``Hub.count_records``: an aggregation expression)."""
        return {"$and": [{"$eq": ["$type", self.type]}, {"$eq": ["$workflow", self.wid]},
                         {"$eq": [f"$data.{self.path}", {"$literal": self.state}]}]}


def excluded(rt) -> bool:
    """A package keeps to its own states (``Hub.other_workflow_problems``), and a type whose scope record chooses its workflow is not
    moved by a change here."""
    return rt is None or bool(rt.package or schema.scope_of(rt)) or not rt.lifecycle and not rt.owner


def _type_with(hub, tid: str, wf):
    written = hub._def_get("type", tid)
    return hub.type_following(written, wf) if written is not None and wf is not None else hub.record_type(tid)


def _rows(hub, flt: dict) -> list[dict]:
    return hub.db.records.find({"$and": [flt, {"data.meta.deleted": None}]}, fields=["_id", "type", "workflow", "data"])


def _grouped(hub, rows, target) -> list[Group]:
    """``rows`` by type, workflow and state. ``target(type, workflow)``: ``(new workflow id, it parsed)``, or None to leave them."""
    out, kinds = {}, {}
    for row in rows:
        t, wid, data = row["type"], row.get("workflow"), row["data"]
        if (t, wid) not in kinds:
            to = target(t, wid)
            rt = hub.record_type(t)
            kinds[t, wid] = None if to is None or excluded(rt) else (to, _type_with(hub, t, to[1]))
        if (kind := kinds[t, wid]) is None:
            continue
        (new, _), then = kind
        rt = hub.record_type(t)
        path = (rt.lifecycle or then.lifecycle or {}).get("path", schema.STATE_KEY)
        state = schema.first(data, path)
        if not isinstance(state, str) or not state or rt.package is None and hub.package_types() and hub._governed(rt, data):
            continue
        g = out.get((t, wid, state))
        if g is None:
            g = out[t, wid, state] = Group(t, wid, state, new, hub.type_for(rt, data), then, path)
        g.refs.append(row["_id"])
    return [out[k] for k in sorted(out)]


def of_version(hub, wid: str, wf) -> list[Group]:
    """The records that follow ``wid``, for a new version ``wf`` of it: those of types whose states are the workflow's, before or after."""
    def target(t, _):
        now = hub._active_workflow(wid)
        rt = hub.record_type(t)
        if rt is None or not any(_type_with(hub, t, x).states_by == wid for x in (now, wf) if x is not None):
            return None
        return wid, wf
    return _grouped(hub, _rows(hub, {"workflow": wid}), target)


def changed_lines(hub, ref: str, data: dict) -> dict[str, str]:
    """The types that ``data``, as the next version of the specification ``ref``, gives another workflow than the one in force does,
    each with that workflow: by a line, or by a line taken out, which leaves the type its usual one."""
    said = specifications.says(hub, ref) or {}
    before = {r["type"]: r.get("workflow") for r in said.get("workflows") or [] if r.get("type")}
    now = {r["type"]: r.get("workflow") for r in data.get("workflows") or [] if r.get("type")}
    # (a record specification that no longer says workflows keeps the lines it had, which nothing follows)
    if ref.partition("/")[0] != specifications.kind_of(hub, specifications.WORKFLOWS):
        before = {}
    out = {}
    for t in dict.fromkeys([*now, *before]):
        rt = hub.record_type(t)
        if rt is None:
            continue
        usual = (rt.workflow or {}).get("id")
        wid = now.get(t) or usual
        if wid and wid != (before.get(t) or usual):
            out[t] = wid
    return out


def of_specification(hub, ref: str, data: dict) -> list[Group]:
    """The records in the spaces that use ``ref`` whose type it gives another workflow, and that follow another than that one."""
    if ref.partition("/")[0] == specifications.SPACE:
        return _of_space_specification(hub, ref, data)
    lines = {t: w for t, w in changed_lines(hub, ref, data).items() if hub._active_workflow(w) is not None}
    if not lines:
        return []
    return _grouped(hub, _there(hub, ref, data, lines), lambda t, wid: (lines[t], hub._active_workflow(lines[t])))


def _there(hub, ref: str, data: dict, lines: dict[str, str]) -> list[dict]:
    """The records in the spaces that use ``ref`` whose type is one of ``lines`` and that follow another workflow than its line there."""
    held: dict = {}
    takes = set(specifications.takes_on(hub, ref, data))   # spaces that have none and come to use it when it is approved (#785)

    def uses(row) -> bool:
        rt = hub.record_type(row["type"])
        owner = hub.direct_owner(row["data"], rt)
        if owner not in held:
            space = specifications.space_of(hub, row["data"]) if takes else None
            held[owner] = specifications.holding(hub, specifications.WORKFLOWS, row["data"]) == ref \
                or space is not None and f"{space['resourceType']}/{space['id']}" in takes
        return held[owner]

    return [r for r in _rows(hub, {"type": {"$in": sorted(lines)}}) if r.get("workflow") and r["workflow"] != lines[r["type"]] and uses(r)]


def would_ask(hub, ref: str, tid: str, wid: str) -> bool:
    """Whether a line of the specification ``ref`` giving the type the workflow ``wid``, in force or not yet, is one that says what
    becomes of records that are there."""
    return bool(_there(hub, ref, specifications.says(hub, ref) or {}, {tid: wid}))


def of_space(hub, ref: str, was: dict, now: dict) -> list[Group]:
    """The records kept in the space ``ref`` whose type is given another workflow when the space, which says ``was``, says ``now`` (each its
    type and what it says of its specifications), and that follow another than that one."""
    said = lambda data: specifications.said_for(hub, specifications.WORKFLOWS, data)   # noqa: E731
    return _kept_in(hub, [ref], said(was), said(now))


def _of_space_specification(hub, ref: str, data: dict) -> list[Group]:
    """The same in every space that names the space specification ``ref``, for ``data`` as its next version: one question for all the
    types whose workflow changes, whatever it names otherwise. Nothing of a space that nobody can open is asked, so what is there stays."""
    was = specifications.says(hub, ref)
    if was is None:   # a new one: no space names it
        return []
    name = specifications.NAMES[specifications.kind_of(hub, specifications.WORKFLOWS)]
    old, new = schema.ref_of(was.get(name)), schema.ref_of(data.get(name))
    if old == new:
        return []

    def said(to):   # (one never in force is approved with this change: it says what it does as it is written)
        if not to:
            return {}
        return specifications.says(hub, to) or (hub.records.read(*to.split("/", 1)) if written_for.unborn(hub, to) else None) or {}
    spaces = [s for s in specifications.spaces_using(hub, ref) if not closed_spaces.why(hub, s)]
    return _kept_in(hub, spaces, said(old), said(new))


def _kept_in(hub, spaces: list[str], was: dict, now: dict) -> list[Group]:
    """The records kept in ``spaces`` whose type follows, by the lines of ``now``, another workflow than by those of ``was``, and that
    follow another than that one. A type with no line follows its usual one; where it has none, its records stay on theirs."""
    flows = lambda said: {r["type"]: r.get("workflow") for r in said.get("workflows") or [] if isinstance(r, dict) and r.get("type")}   # noqa: E731
    before, after = flows(was), flows(now)

    def target(t, wid):
        rt = hub.record_type(t)
        if rt is None or not rt.owner or schema.scope_of(rt):
            return None
        usual = (rt.workflow or {}).get("id")
        new = after.get(t) or usual
        if new == (before.get(t) or usual) or new == wid or (wf := hub._active_workflow(new) if new else None) is None:
            return None
        return new, wf

    rows = []
    for ref in spaces if before != after else ():
        def there(row, ref=ref) -> bool:
            space = specifications.space_of(hub, row["data"])
            return space is not None and f"{space['resourceType']}/{space['id']}" == ref
        under = Reach(hub, None).under(ref)
        rows += [r for r in _rows(hub, {"scope": {"$in": under}, "workflow": {"$ne": None}}) if there(r)]
    return _grouped(hub, rows, target)


# ------------------------------------------------------------------------------------------------ what a change says
def choice_of_rows(rows) -> dict | None:
    """What the ``moves`` rows of a specification say: None (nothing), ``{"move": False}``, or ``{"move": True, "map": {(type, from): to}}``."""
    rows = [r for r in rows or [] if isinstance(r, dict) and r.get("from")]
    if not rows:
        return None
    if any(r["from"] == LEAVE for r in rows):
        return {"move": False}
    return {"move": True, "map": {(r.get("type"), r["from"]): r.get("to") or "" for r in rows}}


def rows_of_choice(groups: list[Group], move: bool, picked: dict) -> list[dict]:
    """The rows to keep for a choice. ``picked``: ``{(type, from): to}``."""
    if not move:
        return [{"type": groups[0].type, "from": LEAVE, "to": ""}] if groups else []
    return [{"type": t, "from": frm, "to": to} for (t, frm), to in sorted(picked.items()) if to]


def shut(hub, member: dict, wid: str) -> bool:
    """Whether the workflow is not for ``member`` to open, so that nothing told them names it."""
    ref = hub.definition_ref("workflow", wid)
    return bool(hub.definition_types()) if ref is None else not hub.may(member, "view", ref, reach=hub.reach(member))


def said_state(hub, member: dict, g: Group) -> str:
    if shut(hub, member, g.wid):
        return "a state of a workflow you may not open"
    wf = hub._active_workflow(g.wid)
    return f"“{g.was.state_label(g.state)}” ({wf.title if wf is not None else g.wid})"


def state_words(hub, tid: str, wid: str, state: str) -> str:
    """A state of a workflow in words: by the version in force, or, for one it has no longer, by the last version that had it."""
    for wf in (hub._active_workflow(wid), *(hub._active_workflow(wid, r["version"]) for r in hub.db.workflow_versions.find(
            {"workflow_id": wid, "status": "retired"}, sort=[("version", DESC)], fields=["version"]))):
        for st in (getattr(wf, "shape", None) or {}).get("states") or []:
            if st["id"] == state and st.get("label"):
                return st["label"]
    rt = hub.record_type(tid)
    return rt.state_label(state) if rt is not None else schema.state_words(state)


def problems(hub, member: dict, groups: list[Group], mapping, key) -> list[str]:
    """What keeps the records of ``groups`` from being moved by ``mapping`` (``key(group)``: where their target is said there), as
    ``member`` is told it."""
    out = []
    for g in groups:
        to = mapping.get(key(g))
        if not to:
            out.append(f"say where the {schema.mid_sentence(g.was.plural)} in {said_state(hub, member, g)} go")
        elif to not in g.then.states():
            out.append(f"{said_state(hub, member, g)} is mapped to a state the new workflow has not: {to!r}")
    return out


def refuse_unmapped(hub, member, groups, mapping, key) -> None:
    from .hub import Invalid
    if wrong := problems(hub, member, groups, mapping, key):
        raise Invalid("the records that are there cannot be moved: " + "; ".join(wrong), wrong)


# ------------------------------------------------------------------------------------------------ what a reader is told
def counts(hub, member: dict, g: Group) -> tuple[int, bool]:
    """How many records of the group ``member`` may open, and whether there are others."""
    seen = hub.count_records(member, g.type, match=g.match())
    return seen, len(g.refs) > seen


def effects(g: Group, to: str) -> tuple[bool, bool]:
    """Whether records of the group moved to ``to`` come into force without an approval of their own, and whether they leave a lock."""
    comes = to in g.then.marked("in_force") and g.state not in g.was.marked("in_force")
    leaves = g.state in g.was.marked("locked") and to not in g.then.marked("locked")
    return comes, leaves


# ------------------------------------------------------------------------------------------------ moving them
def move(hub, actor: dict, groups: list[Group], mapping: dict, key, change: dict, cause: int | None = None) -> int:
    """``change``: what moves them, ``{"workflow" or "specification": which, "version": n}``. Move the records of ``groups``, in the transaction of the change that comes into force: each record's state and workflow, an
    event of its own that says the change, the work that was open closed and the new state's work started. How many were moved."""
    from .hub import Invalid
    refuse_unmapped(hub, actor, groups, mapping, key)
    # (one that stays in its state under the same workflow is moved only where work of an earlier version is under way on it)
    still = [ref for g in groups if g.new == g.wid and mapping[key(g)] == g.state for ref in g.refs]
    running = {(r["record"], r["workflow_id"]) for r in hub.db.runs.find(
        {"record": {"$in": still}, "status": "running"}, fields=["record", "workflow_id"])} if still else set()
    going = {ref: (g, mapping[key(g)]) for g in groups for ref in g.refs
             if not (g.new == g.wid and mapping[key(g)] == g.state and (ref, g.wid) not in running)}
    if not going:
        return 0
    refs, worked = sorted(going), 0
    unread = [r["_id"] for r in hub.db.records.find({"_id": {"$in": refs}, "data.meta.unread": {"$exists": True}}, fields=["_id"])]
    if waiting := [ref for ref in unread if going[ref][0].then.is_marked(going[ref][1], "in_force")]:
        raise Invalid(f"{len(waiting)} of these records would be put into force with what an agent wrote into them that nobody has read: "
                      f"have a person read them first, or leave them where they are")
    with hub.db:
        for i in range(0, len(refs), CHUNK):
            part = refs[i:i + CHUNK]
            _stop(hub, actor, part, going, cause)
            _write(hub, actor, part, going, change, cause)
        hub._request_forgets()
        for ref, g, to in _with_more_to_do(hub, going):
            hub._power_follows(actor, g.then, ref, (g.state, to), hub.records.read(*ref.split("/", 1)), cause)
            if _has_work(hub, g, to):
                if (worked := worked + 1) > MOST_WORK:
                    raise Invalid(f"more than {MOST_WORK} of these records have work to start where they go, more than one change "
                                  f"can do: leave them on what they follow")
                hub._starts_handed(actor, hub.record_type(g.type), ref, g.wid, g.new, to, cause)
    return len(going)


def _has_work(hub, g: Group, to: str) -> bool:
    """Whether work starts on a record that comes to the state ``to``."""
    wf = hub._active_workflow(g.new)
    return wf is not None and (not hub._rests(g.then, to) or any(s.at_state == to for s in wf.steps))


def _with_more_to_do(hub, going):
    """The records moved for which something follows: work that starts, or an approval that waits or no longer does."""
    for ref in sorted(going):
        g, to = going[ref]
        if _has_work(hub, g, to) or g.was.lifecycle and hub.power_moves(g.was, g.state) or hub.power_moves(g.then, to):
            yield ref, g, to


def _stop(hub, actor, refs, going, cause) -> None:
    for run in hub.db.runs.find({"record": {"$in": refs}, "status": "running"}, fields=["id", "record", "workflow_id"]):
        g, _ = going[run["record"]]
        if run["workflow_id"] == g.wid:
            hub.engine.stop(actor, run["id"], f"the workflow of this {schema.mid_sentence(g.was.label)} changed", cause)


def _write(hub, actor, refs, going, change, cause, comment: str = "") -> None:
    """A version of each with its state and workflow, and the events of it. ``change``: the change that moves them, or None with a
    ``comment`` of its own, for one whose state is said as it moves to another space (``nova/move_space.py``)."""
    rows = hub.db.records.find({"_id": {"$in": refs}})
    at, written, versions, events = utcnow(), [], [], []
    # (no title is written: the history says who and what in words for whoever reads it, ``StateMovePages.moved_words``)
    if change is not None:
        of = str(change.get("specification") or "").partition("/")[0]
        what = schema.mid_sentence(specifications.KINDS[of].label) if of else "workflow"
        comment = f"Moved as a {what} changed (version {change['version']})"

    for row in rows:
        g, to = going[row["_id"]]
        data = schema.put(row["data"], g.path, to)
        n = row["version"] + 1
        meta = {**(data.get("meta") or {}), "versionId": str(n), "lastUpdated": at, "workflow": g.new}
        meta.pop("then_workflow", None)
        data["meta"] = meta
        written.append((row, data, n))
        rtype, rid = row["type"], data["id"]
        versions.append({"_id": f"{row['_id']}@{n}", "type": rtype, "id": rid, "version": n, "data": data,
                         "refs": _refs(data), "actor": actor["id"], "run_id": None, "at": at, "comment": comment})
        if change is not None:
            events.append(("record.workflow_changed", row["_id"], {
                "change": change, "from_workflow": g.wid, "from_state": g.state, "to_workflow": g.new, "to_state": to,
                "approved_by": actor["id"]}))
        # each version has the event of its write, and a change of state the event of its move: the history reads both
        events.append(("record.updated", row["_id"], {"changed": [g.path.split(".")[0]] if to != g.state else []}))
        if to != g.state:
            events.append(("record.transitioned", row["_id"], {"from": g.state, "to": to}, 1))
    hub.records.restate_many(written)
    hub.db.record_versions.insert_many(versions)
    hub.track.append_many(actor, events, cause=cause)


def _refs(data: dict) -> list:
    from .hub import _refs_in
    return _refs_in(data)


# ------------------------------------------------------------------------------------------------ a new version of a workflow
def seen_of(row: dict) -> str:
    """What a proposed version says of the records, as its page gives it back with the approval: what is approved is what was read."""
    return hashlib.sha256(json.dumps(row.get(MOVES), sort_keys=True).encode()).hexdigest()


def may_say(hub, member: dict, row: dict) -> bool:
    """Whether ``member`` may say what becomes of the records: whoever wrote the version, or one who may approve it."""
    return member.get("kind") == "person" and member.get("status") == "active" and not acting.is_model(member) \
        and (row["author"] == member["id"] or hub.is_policy_owner(member))


def say_for_version(hub, member: dict, wid: str, version: int, move: bool, picked: dict) -> None:
    """Keep with a proposed version what becomes of the records that follow the workflow: ``picked``, ``{state before: state}``."""
    from .hub import Denied, Invalid
    table, col = hub.KINDS["workflow"]
    with hub.db:
        row = hub.db[table].find_one({col: wid, "version": version})
        if not row or row["status"] != "proposed":
            raise Invalid("only a proposed version says what becomes of the records")
        if not may_say(hub, member, row):
            raise Denied("whoever wrote this change, or one who may approve it, says what becomes of the records")
        if move:
            refuse_unmapped(hub, member, of_version(hub, wid, hub.workflow_of(row)[0]), picked, lambda g: g.state)
        said = {"move": move, "by": member["id"], **({"map": {k: v for k, v in sorted(picked.items()) if v}} if move else {})}
        hub.db[table].set(row["_id"], {MOVES: said})
        hub.track.append(member, "workflow.records_said", f"workflow:{wid}", data={"version": version, **said})


def before_version(hub, actor: dict, wid: str, row: dict, wf, seen: str | None) -> tuple[list[Group], dict | None]:
    """Asked before a version is put in force: the records to move then, and by which choice (None: nothing to move). Refused where
    the version should say what becomes of the records and does not."""
    from .hub import Invalid
    if seen is not None and seen != seen_of(row):
        raise Invalid("what becomes of the records was changed since you read it: read it again, then approve")
    said = row.get(MOVES)
    if said is not None and not said["move"]:
        return [], said
    groups = of_version(hub, wid, wf)
    if not groups:
        return [], said
    if said is None:
        if row.get("asks_records"):
            raise Invalid("say first what happens to the records that follow this workflow: move them, or leave them as they are")
        return [], None
    if seen is None:
        raise Invalid("this version moves records that are there: it is approved on its page, where that is read first")
    refuse_unmapped(hub, actor, groups, said["map"], lambda g: g.state)
    return groups, said


def said_of(said: dict | None) -> dict:
    """The same for the approval's event, which its signature covers."""
    return {} if said is None else {"records": "moved" if said["move"] else "left",
                                    **({"mapping": said["map"]} if said["move"] else {})}


# ------------------------------------------------------------------------------------------------ a line of a specification
def of_line_change(hub, actor: dict, ref: str, after: dict, old: str, to: str) -> tuple | None:
    """A specification that says workflows, moving from ``old`` to ``to``, as ``after`` would be written: the records to move with their mapping
    when it comes into force so (else None). It is not sent on while nothing says what becomes of them."""
    from .hub import Invalid
    if to in (approved.DRAFT, approved.RETIRED):
        return None
    choice = choice_of_rows(after.get(MOVES))
    if choice is not None and not choice["move"]:
        return None
    groups = of_specification(hub, ref, after)
    if choice is None:   # (one sent on before anything asked, and records that came since, stay as they are)
        if groups and old == approved.DRAFT:
            raise Invalid("say first what happens to the records that are there: move them, or leave them on what they follow")
        return None
    refuse_unmapped(hub, actor, groups, choice["map"], lambda g: (g.type, g.key))
    return (groups, choice["map"]) if to == approved.IN_FORCE and groups else None
