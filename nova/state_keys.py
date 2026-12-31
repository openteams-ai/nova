"""The states of many records gathered together, as one reader is told them (#768): a list, a board, a search, a count, a chart.

A record's states are its type's, or its workflow's where those are its own (``catalog.takes_states``), and nothing matches states
across workflows by name or id. So wherever records are gathered a state of the type's own is known by its id, as ever, and one that
is a workflow's own by ``<workflow>/<state>``: its **key**. A query, a filter, a board's column and a group all hold keys. Where no
record a reader may see follows a workflow with states of its own, every key is the state's id.

A type that used to list states keeps one thing of that list: a workflow whose states were all on it still shares them, so its records are
known by the state's id, as they were (``listed_before``)."""

import copy
import re

from . import expr, schema

# ``record.state`` and ``row.state`` in a condition, outside quoted words
_STATE = re.compile(r"""'[^']*'|"[^"]*"|(?<![\w.])(record|row)\.state(?![\w.])""")


class Ambiguous(ValueError):
    """A word that names a state of more than one workflow, and none of the type's own."""


class Flows:
    """The workflows with states of their own that records of ``types`` (their ids) that ``member`` may see follow (``of``), and the
    states such records are still in that the version in force of their workflow has not (``left``: each keeps what was said of it,
    ``Hub._state_left``). A type the member may not read, and a record out of their reach, says nothing here."""

    def __init__(self, hub, member, types):
        self.hub, self.member = hub, member
        self.of: dict[str, dict] = {}   # type id -> {workflow id: the type as the records under it have it}
        self.left: dict[str, dict] = {}   # type id -> {(workflow id, or None for the type's own; state): the type as those records have it}
        self.types = {t: rt for t in dict.fromkeys(types) if (rt := hub.record_type(t)) is not None and hub.may_read(member, t)}
        db = getattr(hub.records, "db", None)
        if db is None or not self.types:
            return
        self._given()
        kin = sorted(self.types)
        with hub.definitions_read_once():
            # where each type keeps a state: ``status``, but for the few that say otherwise
            elsewhere = [{"case": {"$eq": ["$type", t]}, "then": f"$data.{rt.lifecycle['path']}"}
                         for t, rt in sorted(self.types.items()) if rt.lifecycle and rt.lifecycle["path"] != schema.STATE_KEY]
            at = {"$switch": {"branches": elsewhere, "default": f"$data.{schema.STATE_KEY}"}} if elsewhere else f"$data.{schema.STATE_KEY}"

            def stored(match: dict) -> list:
                return [(r["_id"]["t"], r["_id"]["w"], r["_id"].get("s")) for r in db.records.aggregate(
                    [{"$match": match}, {"$group": {"_id": {"t": "$type", "w": "$workflow", "s": at}}}])
                    if isinstance(r["_id"].get("w"), str)]
            carried = hub._row_once(("carried by type", tuple(kin)), lambda: [(r["_id"]["t"], r["_id"].get("w")) for r in db.records.aggregate(
                [{"$match": {"type": {"$in": kin}}}, {"$group": {"_id": {"t": "$type", "w": "$workflow"}}}])])
            with_own: dict = {}   # (type, workflow) -> the type as the version in force has it, or None where that is the type itself
            shared: dict = {}   # (type, workflow) -> the type as it has it, where it has states the type no longer lists itself
            for t, w in sorted(x for x in carried if isinstance(x[1], str)):
                rt = self.types[t]
                now = hub._as_followed(rt, {"resourceType": t, "meta": {"workflow": w}})
                if now is not rt and now.states_by or rt.states_by and w == (rt.workflow or {}).get("id"):
                    own = now if now is not rt and now.states_by else None
                    if own is not None and shares(hub, rt, own):
                        if set(own.states()) - set(rt.states()):
                            shared[t, w] = own
                    else:
                        with_own[t, w] = own
            if shared:
                kin_of, theirs = sorted({t for t, _ in shared}), sorted({w for _, w in shared})
                reached = {(x, y) for x, y, _ in stored({"$and": [{"type": {"$in": kin_of}, "workflow": {"$in": theirs}},
                                                                  hub.there_filter(member, kin_of, aside=True)]})}
                for (t, w), own in sorted(shared.items()):
                    if (t, w) in reached:
                        for state in own.states():
                            if state not in self.types[t].states():
                                self.left.setdefault(t, {})[None, state] = own
            if not with_own:   # (as nearly everywhere: no record's state has been read)
                return
            some, theirs = sorted({t for t, _ in with_own}), sorted({w for _, w in with_own})
            every = hub._row_once(("states by workflow", tuple(some), tuple(theirs)),
                                  lambda: stored({"type": {"$in": some}, "workflow": {"$in": theirs}}))
            could: dict = {}   # (type, workflow) -> (the same; the states records are in that the version in force has not)
            for (t, w), own in with_own.items():
                rt = self.types[t]
                gone = {s for x, y, s in every if (x, y) == (t, w) and isinstance(s, str) and s and s not in (own or rt).states()}
                if own is not None or gone:
                    could[t, w] = own, gone
            if not could:
                return
            some = sorted({t for t, _ in could})
            seen = set(stored({"$and": [{"type": {"$in": some}, "workflow": {"$in": sorted({w for _, w in could})}},
                                        hub.there_filter(member, some, aside=True)]}))
            for (t, w), (own, gone) in could.items():
                if not any(x == t and y == w for x, y, _ in seen):
                    continue
                if own is not None:
                    self.of.setdefault(t, {})[w] = own
                rt = self.types[t]
                for state in sorted(gone):
                    if (t, w, state) not in seen:
                        continue
                    rec = schema.put({"resourceType": t, "meta": {"workflow": w, "versionId": "1"}},
                                     (rt.lifecycle or {}).get("path", schema.STATE_KEY), state)
                    self.left.setdefault(t, {})[w if own is not None else None, state] = hub.type_for(rt, rec)

    def _given(self) -> None:
        """A type that lists no states has, before any record of it, those of the workflow each space the member may open gives it."""
        from . import specifications
        hub, member = self.hub, self.member
        bare = {t: rt for t, rt in self.types.items() if not rt.lifecycle}
        if not bare or not any(g["type"] in bare for g in specifications.workflows_given(hub)):
            return
        spaces = [s for t in sorted(hub.space_types()) if hub.may_read(member, t) for s in hub.search_records(member, t, limit=None)]
        for t, rt in bare.items():
            for wid in sorted({w for s in spaces if (w := specifications.workflow_of(hub, rt, s))}):
                if own := followed(hub, rt, wid):
                    self.of.setdefault(t, {})[wid] = own

    def dropped(self) -> set[str]:
        """The keys of the states that only records left in them have."""
        return {f"{wid}/{s}" if wid else s for by in self.left.values() for wid, s in by}

    def states(self, rt) -> list[tuple]:
        """``(key, the type as it has it, state id)`` for each state of the records of ``rt``: its type's own, then each workflow's."""
        by = [("", None, rt), *((f"{w}/", w, own) for w, own in sorted(self.of.get(rt.id, {}).items()))]
        out = [(pre + s, own, s) for pre, _, own in by if own.lifecycle for s in own.states()]
        return out + [((f"{w}/{s}" if w else s), own, s) for (w, s), own in self.left.get(rt.id, {}).items()]

    def __bool__(self) -> bool:
        return bool(self.of or self.left)

    # ---------------------------------------------------------------- one record
    def flow(self, rec: dict, rtype: str | None = None) -> str | None:
        """The workflow whose own states ``rec`` is in, or None for its type's own."""
        wid = (rec.get("meta") or {}).get("workflow")
        return wid if wid in self.of.get(rec.get("resourceType") or rtype, ()) else None

    def key(self, rec: dict, state, rtype: str | None = None):
        wid = self.flow(rec, rtype)
        return f"{wid}/{state}" if wid and state not in (None, "") else state

    # ---------------------------------------------------------------- the database
    def path(self, rt) -> str | None:
        """Where the records of ``rt`` keep their state; None for a type none of whose records have one."""
        lc = rt.lifecycle or next((own.lifecycle for own in self.of.get(rt.id, {}).values()), None)
        return lc["path"] if lc else None

    def expression(self, value):
        """``value`` (a record's state, as an aggregation reads it off the record) as its key."""
        ways = [{"case": {"$and": [{"$eq": ["$type", t]}, {"$eq": ["$workflow", wid]}]}, "then": {"$concat": [f"{wid}/", value]}}
                for t, flows in sorted(self.of.items()) for wid in sorted(flows)]
        return {"$switch": {"branches": ways, "default": value}} if ways else value

    # ---------------------------------------------------------------- keys and words
    def _title(self, rt) -> str:
        wf = self.hub._own_workflow(rt)
        return wf.title if wf is not None else rt.label

    def _entries(self, types=None) -> list[tuple]:
        """``(key, own words, the type as it has it, state id, a workflow's own)`` for the states of ``types`` (all of these, when
        none are named): each type's own, then each workflow's."""
        ids = [rt.id for rt in types] if types is not None else list(self.types)
        mine = [rt for t in ids if (rt := self.types.get(t)) is not None and rt.lifecycle]
        out = [(s, rt.state_label(s), rt, s, False) for rt in mine for s in rt.states()]
        out += [(s, own.state_label(s), own, s, False) for t in ids for (wid, s), own in self.left.get(t, {}).items() if not wid]
        out += [(f"{wid}/{s}", own.state_label(s), own, s, True)
                for t in ids for wid, own in sorted(self.of.get(t, {}).items()) for s in own.states()]
        out += [(f"{wid}/{s}", own.state_label(s), own, s, True)
                for t in ids for (wid, s), own in self.left.get(t, {}).items() if wid]
        seen: set = set()
        return [x for x in out if (x[0], x[1]) not in seen and not seen.add((x[0], x[1]))]

    def options(self, types=None) -> list[tuple[str, str, object, str]]:
        """``(key, words, the type as it has it, state id)`` for each state. Words two different states share, one of them a
        workflow's own, each say whose they are."""
        entries = self._entries(types)
        shared: dict[str, set] = {}
        for key, words, _, _, flow in entries:
            shared.setdefault(words.lower(), set()).add((key, flow))
        out = []
        for key, words, rt, s, _ in entries:
            same = shared[words.lower()]
            if len({k for k, _ in same}) > 1 and any(flow for _, flow in same):
                words = f"{words} ({self._title(rt)})"
            out.append((key, words, rt, s))
        return out

    def words(self, types=None) -> dict[str, str]:
        """The words for each key."""
        out: dict = {}
        for key, words, _, _ in self.options(types):
            out.setdefault(key, words)
        return out

    def resolve(self, text: str, types=None) -> list[str]:
        """The keys ``text`` names: a key; else a state of a type's own, by its id or its words; else one state of one workflow, by
        the words a page says it in or by its id. Raises :class:`Ambiguous` for a word two workflows' states have."""
        low = str(text).strip().lower()
        entries = list(zip(self._entries(types), self.options(types)))
        for hits in ([k for (k, *_), _ in entries if k.lower() == low],
                     [k for (k, plain, _, _, flow), (_, words, _, _) in entries
                      if not flow and low in (plain.lower(), words.lower())]):
            if hits:
                return list(dict.fromkeys(hits))
        for hits in ([k for (k, *_, flow), (_, words, _, _) in entries if flow and words.lower() == low],
                     [k for (k, plain, _, s, flow), _ in entries if flow and low in (plain.lower(), str(s).lower())]):
            hits = list(dict.fromkeys(hits))
            if len(hits) > 1:
                raise Ambiguous(f"more than one workflow has a state {text!r}: say {' or '.join(hits)}")
            if hits:
                return hits
        return []


def listed_before(hub, rt) -> list[str]:
    """The states ``rt`` (or the type above it that said them) listed before it listed none; empty where it never did."""
    former = next((got for tid in (rt.id, *reversed(rt.ancestors)) if (got := hub._former_states(tid))), None)
    return former[0].lifecycle["states"] if former else []


def shares(hub, rt, own) -> bool:
    """Whether the states of ``own`` (a type as a record under a workflow has it) are still those of ``rt``, known by their ids: all
    were on the list ``rt`` had."""
    had = listed_before(hub, rt)
    return bool(had) and set(own.states()) <= set(had)


def known_by_id(hub, rt, own) -> bool:
    """Whether a state of ``own`` is known by its id among the records of ``rt``: the type's own, or one its workflow still shares."""
    return not own.states_by or shares(hub, rt, own)


def key_of(hub, rt, own, state):
    """``state`` of one record of ``rt`` that has it as ``own`` says, as its key."""
    theirs = state and own.states_by and own.states_by != rt.states_by and not shares(hub, rt, own)
    return f"{own.states_by}/{state}" if theirs else state


def type_states(hub, rt) -> list[str]:
    """The states of ``rt``'s records that are known by their id, in order: the type's, placed as they were listed before."""
    had, now = listed_before(hub, rt), rt.states()
    if not had:
        return now
    kept = {s for own in hub.states_by_workflow(rt) if shares(hub, rt, own) for s in own.states()}
    return [s for s in had if s in now or s in kept] + [s for s in now if s not in had]


def followed(hub, rt, wid: str):
    """The type ``rt`` as a record of it under the workflow ``wid`` has it, where its states are that workflow's own; else None."""
    own = hub._as_followed(rt, {"resourceType": rt.id, "meta": {"workflow": wid}})
    return own if own is not rt and own.states_by else None


def viewed(hub, tid):
    """The type ``tid`` as a view reads it. Where its records keep a state that no field of it says, it has a field for it
    (``status``); a type that lists no states has it when a workflow its records follow, or a space gives it, has some. Such a
    type's lifecycle names no state of its own: the words and tones of each key are looked up there, and which states a reader
    is offered is ``of``'s to say."""
    rt = hub.record_type(tid) if tid else None
    if rt is None or rt.id == schema.ROOT:
        return rt

    def read():
        lc = rt.lifecycle
        if not lc:
            from . import specifications
            given = specifications.workflows_given(hub)
            own = [o for t in hub.family(rt.id) if (krt := hub.record_type(t)) is not None
                   for w in sorted(hub.carried_workflows(krt) | {g["workflow"] for g in given if g["type"] == t})
                   if (o := followed(hub, krt, w))]
            if not own:
                return rt
            keys = [(f"{o.states_by}/{s}", o, s) for o in own for s in o.states()]
            lc = {**own[0].lifecycle, "states": [], "initial": None, "locked": [], "terminal": [], "in_use": None,
                  "labels": {k: o.state_label(s) for k, o, s in keys},
                  "tones": {k: tone for k, o, s in keys if (tone := o.lifecycle["tones"].get(s))}}
        top = lc["path"].split(".")[0]
        if any(f["path"].split(".")[0] == top or f["name"] == lc.get("field") for f in rt.fields):
            return rt
        out = copy.copy(rt)
        out.lifecycle = lc
        out.fields = [*rt.fields, {"name": lc["path"], "path": lc["path"], "label": "Status", "type": "choice", "choices": []}]
        return out
    return hub._row_once(("viewed type", rt.id), read)


def spelled(hub, w: dict) -> dict:
    """A records widget with ``state`` written as the field its type keeps a state in, as a search takes either. A type
    with a field of its own called ``state`` means that field."""
    if w.get("source", "records") != "records" or not w.get("type"):
        return w
    rt = viewed(hub, w["type"])
    if rt is None or not rt.lifecycle or any("state" in (f["name"], f["path"].split(".")[0]) for f in rt.fields):
        return w
    path = rt.lifecycle["path"]

    def named(text):
        return _STATE.sub(lambda m: f"{m.group(1)}.{path}" if m.group(1) else m.group(0), text) if text else text
    out = {**w, "where": named(w.get("where"))}
    out.update({k: path for k in ("sort", "group_by", "lanes", "x", "series") if w.get(k) == "state"})
    if w.get("columns"):
        out["columns"] = [{**c, "path": path} if c["path"] == "state" else c for c in w["columns"]]
    if w.get("quick"):
        out["quick"] = [{**q, "where": named(q.get("where"))} for q in w["quick"]]
    return out


def of(hub, member, rt) -> Flows:
    """For the records of ``rt`` and of every type under it, read once in a request for each reader (the very ``member`` asked for:
    a model that acts for a person reaches less than they do)."""
    got = hub._row_once(("flows", id(member), rt.id), lambda: Flows(hub, member, hub.family(rt.id)))
    return got if got.member is member else Flows(hub, member, hub.family(rt.id))


def label(hub, rt, key) -> str:
    """The words for ``key`` among the records of ``rt`` where no reader is asked about: a sort's or a column's, never a choice."""
    if key is None:
        return ""
    wid, _, state = str(key).rpartition("/")
    if wid:
        own = next((x for x in hub.states_by_workflow(rt) if x.states_by == wid), None)
    else:   # (a state the type does not list itself now, which a workflow still shares)
        own = next((x for x in hub.states_by_workflow(rt) if state in x.states()), None) if state not in rt.states() else None
    return own.state_label(state) if own is not None else rt.state_label(key)


def all_keys(hub, rt) -> list[str]:
    """Every key the records of ``rt`` may have, in order: the type's states, then each workflow's. For the order of what is already
    shown, never for what is offered."""
    return type_states(hub, rt) + [f"{own.states_by}/{s}" for own in hub.states_by_workflow(rt) for s in own.states()]


def word_problems(hub, member, tid: str, condition: str) -> list[str]:
    """Why ``condition``, over records of the type ``tid``, can never read a state it compares with, where they follow workflows
    with states of their own: a word that more than one of those has, which names none of them, or one that no state has. A word
    is read as a view reads it (``Flows.resolve``), over the workflows ``member`` is told of."""
    rt = viewed(hub, tid)
    if rt is None or rt.id == schema.ROOT:
        return []
    paths = [rt.lifecycle["path"], rt.lifecycle.get("field")] if rt.lifecycle else [schema.STATE_KEY]
    states = {f"{root}.{p}" for root in ("record", "row") for p in paths if p}
    words = [w for w in _compared(expr.Parser(condition).parse(), states) if w.strip() and "/" not in w]
    if not words:
        return []
    kin = [t for t in hub.family(rt.id) if hub.record_type(t) is not None]
    flows = Flows(hub, member, kin)
    listed = {s.lower() for t in kin for s in listed_before(hub, hub.record_type(t))}
    out = []
    for word in dict.fromkeys(words):
        if word.strip().lower() in listed:
            continue
        try:
            named = flows.resolve(word)
        except Ambiguous as exc:
            out.append(str(exc))
            continue
        if not named and flows.of:
            has = sorted(k for k, *_ in flows.options())
            out.append(f"no record of {rt.label} can have the state {word!r}: say {' or '.join(has)}")
    return out


def _compared(node, states: set):
    """The words that the condition ``node`` compares a state (a path of ``states``) with."""
    if not isinstance(node, tuple) or not node:
        return
    if node[0] == "cmp" and node[1] in ("==", "!=", "in") and node[2][0] == "path" and node[2][1] in states:
        for lit in node[3][1] if node[3][0] == "list" else [node[3]] if node[1] != "in" else []:
            if lit[0] == "lit" and isinstance(lit[1], str):
                yield lit[1]
        return
    for child in node[1:]:
        yield from _compared(child, states)
