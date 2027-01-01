"""What a view's condition says of the work on a record: ``record is open`` and ``record is finished`` (``expr.WORK``).

Both are asked of records of any type, whatever its states are called and coloured: the type and the workflow of each record mark the
states its work is finished in (``RecordType.is_terminal``), and the answer is ``Hub.finished``'s. A list asks it of the rows it read
(:meth:`Finished.of`); a number worked out in the database, and a list of any type, have it as an expression
(:meth:`Finished.expression`). Both are made from the same two things, so they never differ: the states that count, by type and by
the workflow a record carries, and the few records that are asked one by one, since their status alone does not say it (one at a
stop of its work that is no status, or on an earlier version of its workflow that marks other states).

It is neither open nor finished when its type has no states to go through, or its status is withheld from the reader. A reader who
isn't shown the draft of a document being revised is answered by the version in force (``Hub.faces``), so no list or number tells
them there is a draft.
"""

from __future__ import annotations

from . import expr, schema, visibility

OPEN, FINISHED = "open", "finished"
# how the view editor offers it: a condition of its own, beside the fields of a type
FIELD = {"name": expr.WORK, "path": expr.WORK, "label": "The work on it", "type": "choice", "ops": ["=="],
         "choices": [OPEN, FINISHED], "labels": {OPEN: "open", FINISHED: "finished"}, "filter": True}


def staged(hub, tid: str) -> bool:
    """Whether records of the type, or of one under it, go through states, so that the work on one is open or finished."""
    return any(rt is not None and rt.stages for rt in map(hub.record_type, hub.family(tid)))


def problem(hub, rt, node) -> str | None:
    """What is wrong with asking it of records of ``rt``, in words."""
    if not expr.asks_work(node) or staged(hub, rt.id):
        return None
    return f"{schema.a_an(rt.label)} goes through no states, so the work on it is neither open nor finished"


class Finished:
    """The answer for one reader and records of ``kinds`` (types, each by its own id)."""

    def __init__(self, hub, member, kinds):
        self.hub = hub
        self.types = {t: rt for t in kinds if (rt := hub.record_type(t)) is not None and rt.lifecycle and not rt.only_aside}
        # by type: the states that count, as the workflow the type names has them (None), and as another one its records carry has them
        self.states: dict[str, dict] = {}
        self.idle: dict[str, dict] = {}   # the same of the states there is no work in: neither open nor finished
        self.apart: dict[str, str] = {}   # by reference: the answer for a record that is asked by itself
        with hub.definitions_read_once():
            for t, rt in self.types.items():
                types = {None: rt, **{w: hub.type_for(rt, {"resourceType": t, "meta": {"workflow": w}})
                                      for w in sorted(hub.carried_workflows(rt)) if w != (rt.workflow or {}).get("id")}}
                said = {w: (self._states(x), self._idle(x)) for w, x in types.items()}
                by = {w: s for w, s in said.items() if w is None or s != said[None]}
                self.states[t] = {w: s[0] for w, s in by.items()}
                self.idle[t] = {w: s[1] for w, s in by.items()}
            refs = sorted({ref for t, rt in self.types.items() for ref in self._asked_alone(t, rt)})
            for i in range(0, len(refs), 1000):
                recs = [r["data"] for r in hub.db.records.find({"_id": {"$in": refs[i:i + 1000]}}, fields=["data"])]
                done = hub.finished(recs)
                for r in recs:
                    ref, own = f"{r['resourceType']}/{r['id']}", hub.type_for(self.types[r["resourceType"]], r)
                    self.apart[ref] = FINISHED if ref in done else OPEN if own.counts(own.state_of(r)) else None
            for ref, row in hub.faces(member, list(self.types)).items():
                t = ref.partition("/")[0]
                rt = hub.as_held(self.types[t], row["data"])
                mine = self.states[t]
                said = mine.get((row["data"].get("meta") or {}).get("workflow"), mine[None])
                self.apart[ref] = self._answer(t, row["data"], rt.state_of(row["data"]))

    @staticmethod
    def _states(rt) -> tuple:
        return tuple(st for st in rt.states() if rt.is_terminal(st))

    @staticmethod
    def _idle(rt) -> tuple:
        return tuple(st for st in rt.states() if not rt.is_terminal(st) and not rt.counts(st))

    def _answer(self, t: str, rec: dict, st) -> str | None:
        """What the state says of a record that follows the workflow ``rec`` carries."""
        wid = (rec.get("meta") or {}).get("workflow")
        mine, idle = self.states[t], self.idle[t]
        if st in mine.get(wid, mine[None]):
            return FINISHED
        return None if st in idle.get(wid, idle[None]) else OPEN

    def _asked_alone(self, t: str, rt) -> set[str]:
        """The records of the type whose status doesn't say it alone, by the runs of its own workflows: those at a stop that is no
        status, and those under way on a version that marks other states than the one in force."""
        hub, flows = self.hub, sorted(self.hub.own_workflows(rt))
        if not flows:
            return set()
        out, versions = set(), {}
        for wid in flows:
            now = hub.db.workflow_versions.find_one({"workflow_id": wid, "status": "active"}, fields=["version"])
            for run in hub.db.runs.find({"workflow_id": wid, "status": "running", "version": {"$ne": (now or {}).get("version")}},
                                        fields=["record", "version"]):
                ref = run.get("record") or ""
                if ref.partition("/")[0] != t:
                    continue
                at = wid, run["version"]
                if at not in versions:   # one record on it says it for all
                    on = hub.type_for(rt, {"resourceType": t, "id": ref.partition("/")[2], "meta": {"workflow": wid}})
                    versions[at] = self._states(on) != self.states[t].get(wid, self.states[t][None])
                if versions[at]:
                    out.add(ref)
        for wid in flows:   # in a state its workflow has no longer: what the version it is read by says of it
            own = hub.type_for(rt, {"resourceType": t, "meta": {"workflow": wid}})
            if own.states_by:
                left = hub.db.records.find({"type": t, "workflow": wid, f"data.{own.lifecycle['path']}": {"$nin": [None, *own.states()]}},
                                           fields=["_id"])
                out |= {row["_id"] for row in left}
        if hub.has_stops(rt):
            stops: dict[tuple, list] = {}   # the workflows by the states that are no stop of theirs
            for wid in flows:
                own = hub.type_for(rt, {"resourceType": t, "meta": {"workflow": wid}})
                stops.setdefault(tuple((own if own.states_by else rt).states()), []).append(wid)
            for states, some in stops.items():
                out |= {run["record"] for run in hub.db.runs.find({"workflow_id": {"$in": some}, "status": {"$in": ["running", "completed"]},
                                                                   "at": {"$nin": [None, *states]}}, fields=["record"])
                        if str(run.get("record")).partition("/")[0] == t}
        return out

    def of(self, rec: dict) -> str | None:
        """``open`` or ``finished``, of a record as the reader is shown it; None for neither."""
        t = rec.get("resourceType")
        rt = self.types.get(t)
        if rt is None or schema.first(rec, rt.lifecycle["path"]) is None and visibility.withheld(rec):
            return None
        ref = f"{t}/{rec.get('id')}"
        return self.apart[ref] if ref in self.apart else self._answer(t, rec, rt.state_of(rec))

    def expression(self, masked) -> dict:
        """The same of a stored record, for the database. ``masked(value, rt, path)``: the value at a path of a record of ``rt``, or
        null where it is withheld from the reader."""
        from .views_query import _walk
        said: dict[str, list] = {}   # each way a type says its status: most say it in the one field, so the database tries few
        for t, rt in self.types.items():
            path = rt.lifecycle["path"]
            e = masked({"$ifNull": [_walk("$data", path, index=False), rt.lifecycle.get("initial") or ""]}, rt, path)
            said.setdefault(repr(e), [e, []])[1].append(t)
        if not said:
            return {"$literal": None}
        ends = [{"$and": [{"$eq": ["$type", t]}, {"$in": ["$$st", list(states)]},
                          {"$eq": ["$workflow", w]} if w else {"$not": [{"$in": ["$workflow", [x for x in by if x]]}]}]}
                for t, by in self.states.items() for w, states in by.items() if states]
        idle = [{"$and": [{"$eq": ["$type", t]}, {"$in": ["$$st", list(states)]},
                          {"$eq": ["$workflow", w]} if w else {"$not": [{"$in": ["$workflow", [x for x in by if x]]}]}]}
                for t, by in self.idle.items() for w, states in by.items() if states]
        apart = {a: sorted(ref for ref, said_ in self.apart.items() if said_ == a) for a in (FINISHED, OPEN, None)}
        return {"$let": {
            "vars": {"st": {"$ifNull": [{"$switch": {"branches": [{"case": {"$in": ["$type", ts]}, "then": e} for e, ts in said.values()],
                                                     "default": None}}, None]}},
            "in": {"$switch": {"branches": [
                {"case": {"$eq": ["$$st", None]}, "then": None},
                *({"case": {"$in": ["$_id", {"$literal": refs}]}, "then": a} for a, refs in apart.items() if refs),
                *([{"case": {"$or": ends}, "then": FINISHED}] if ends else []),
                *([{"case": {"$or": idle}, "then": None}] if idle else [])], "default": OPEN}}}}
