"""The states of many records gathered together, as one reader is told them (#768): a list, a board, a search, a count, a chart.

A record's states are its type's, or its workflow's where those are its own (``catalog.takes_states``), and nothing matches states
across workflows by name or id. So wherever records are gathered a state of the type's own is known by its id, as ever, and one that
is a workflow's own by ``<workflow>/<state>``: its **key**. A query, a filter, a board's column and a group all hold keys. Where no
record a reader may see follows a workflow with states of its own, every key is the state's id."""

class Ambiguous(ValueError):
    """A word that names a state of more than one workflow, and none of the type's own."""


class Flows:
    """The workflows with states of their own that records of ``types`` (their ids) that ``member`` may see follow. A type the member
    may not read, and a record out of their reach, says nothing here."""

    def __init__(self, hub, member, types):
        self.hub, self.member = hub, member
        self.of: dict[str, dict] = {}   # type id -> {workflow id: the type as the records under it have it}
        self.types = {t: rt for t in dict.fromkeys(types) if (rt := hub.record_type(t)) is not None and hub.may_read(member, t)}
        db = getattr(hub.records, "db", None)
        if db is None or not self.types:
            return
        kin = sorted(self.types)

        def pairs(match: dict) -> list:
            return [(r["_id"]["t"], r["_id"]["w"]) for r in db.records.aggregate(
                [{"$match": match}, {"$group": {"_id": {"t": "$type", "w": "$workflow"}}}]) if isinstance(r["_id"].get("w"), str)]
        with hub.definitions_read_once():
            could: dict = {}
            for t, w in sorted(hub._row_once(("carried by type", tuple(kin)), lambda: pairs({"type": {"$in": kin}}))):
                rt = self.types[t]
                own = hub._as_followed(rt, {"resourceType": t, "meta": {"workflow": w}})
                if own is not rt and own.states_by:
                    could[t, w] = own
            if not could:
                return
            some = sorted({t for t, _ in could})
            seen = set(pairs({"$and": [{"type": {"$in": some}, "workflow": {"$in": sorted({w for _, w in could})}},
                                       hub.there_filter(member, some, aside=True)]}))
        for (t, w), own in could.items():
            if (t, w) in seen:
                self.of.setdefault(t, {})[w] = own

    def __bool__(self) -> bool:
        return bool(self.of)

    # ---------------------------------------------------------------- one record
    def flow(self, rec: dict, rtype: str | None = None) -> str | None:
        """The workflow whose own states ``rec`` is in, or None for its type's own."""
        wid = (rec.get("meta") or {}).get("workflow")
        return wid if wid in self.of.get(rec.get("resourceType") or rtype, ()) else None

    def key(self, rec: dict, state, rtype: str | None = None):
        wid = self.flow(rec, rtype)
        return f"{wid}/{state}" if wid and state not in (None, "") else state

    def held(self, rt, rec: dict):
        """``rt`` as ``rec`` has it, where its states are its workflow's own."""
        t = rec.get("resourceType") or rt.id
        return self.of.get(t, {}).get((rec.get("meta") or {}).get("workflow")) or self.types.get(t, rt)

    # ---------------------------------------------------------------- the database
    def path(self, rt) -> str | None:
        """Where the records of ``rt`` keep their state; None for a type none of whose records have one."""
        lc = rt.lifecycle or next((own.lifecycle for own in self.of.get(rt.id, {}).values()), None)
        return lc["path"] if lc else None

    def expression(self, value):
        """``value`` (a record's state, as an aggregation reads it off the record) as its key."""
        for t, flows in sorted(self.of.items()):
            for wid in sorted(flows):
                value = {"$cond": [{"$and": [{"$eq": ["$type", t]}, {"$eq": ["$workflow", wid]}]},
                                   {"$concat": [f"{wid}/", value]}, value]}
        return value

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
        out += [(f"{wid}/{s}", own.state_label(s), own, s, True)
                for t in ids for wid, own in sorted(self.of.get(t, {}).items()) for s in own.states()]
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


def of(hub, member, rt) -> Flows:
    """For the records of ``rt`` and of every type under it."""
    return Flows(hub, member, hub.family(rt.id))


def label(hub, rt, key) -> str:
    """The words for ``key`` among the records of ``rt`` where no reader is asked about: a sort's or a column's, never a choice."""
    if key is None:
        return ""
    wid, _, state = str(key).rpartition("/")
    own = next((x for x in hub.states_by_workflow(rt) if x.states_by == wid), None) if wid else None
    return own.state_label(state) if own is not None else rt.state_label(key)


def all_keys(hub, rt) -> list[str]:
    """Every key the records of ``rt`` may have, in order: the type's states, then each workflow's. For the order of what is already
    shown, never for what is offered."""
    return rt.states() + [f"{own.states_by}/{s}" for own in hub.states_by_workflow(rt) for s in own.states()]

