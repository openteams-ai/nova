"""What a proposed workflow changes from the version in force: in words for its approver, and as the marks its graph
draws (``assets.py``). Read from the two versions' text alone, so it says nothing the page's own diff does not.

Parts are matched by their id: a part whose id changed is one removed and one new. Remarks and layout are no change
(``remarks.loads`` drops them), and order is a change only where the order is what runs: the work and ways out of an
automated stage, and the automations on a way. Every line is plain text: the page escapes it.
"""

from __future__ import annotations

from .. import remarks
from ..states import _additions

# a key of the text, by the words the editor's form heads it with; a key not here is said as it is written
WORDS = {
    **dict.fromkeys(("assign_to", "default_to", "people_role"), "who gets it"),
    **dict.fromkeys(("due", "priority", "escalate_to"), "when it is due"),
    **dict.fromkeys(("risk", "skill", "persons_only", "from_their_chat", "not_by"), "who may do it"),
    **dict.fromkeys(("meaning", "meanings", "meanings_if_did", "signer", "agent_criteria", "say_why", "why_words",
                     "unsigned", "checked"), "the decision and signature"),
    **dict.fromkeys(("instructions", "review_of"), "instructions"),
    **dict.fromkeys(("context", "context_note", "own_record_only"), "what it reads"),
    **dict.fromkeys(("fields", "fields_from"), "what it produces"), "subtasks": "its sub-tasks", "save": "what keeps its answer",
    "in_order": "whether its work is done in order",
    **dict.fromkeys(("until", "for", "at", "timeout"), "what it waits for"),
    **dict.fromkeys(("action", "block", "params", "for_each", "where", "unread", "in_parts", "reads", "writes", "as", "tells_agent", "through"), "what it does"),
    **dict.fromkeys(("to", "on_fail"), "where the record goes"), "refuses": "whether it may refuse the answer",
    **dict.fromkeys(("after", "run_anyway"), "what it waits for"),
    **dict.fromkeys(("internet", "internet_optional", "sources", "sources_for"), "what an agent may search"),
    "when": "only when", "gates": "the gates on it", "reassign_by": "who may reassign it", "scratch": "the scratchpad", "warn": "the warning",
    "screen": "the screen it asks",
    "by_hand": "whether it is taken by hand", "stamp": "the fields it stamps", "confirm": "what is asked before it",
    "comment": "whether it asks a comment", "sign": "what it is signed with",
    "moves": "moves by hand", "requires_links": "the links it needs", "label": "name", "open": "the record it opens", "makes": "the record it makes",
    "terminal": "whether the work is finished there", "in_force": "whether it is in force there",
    "locked": "whether it is locked there", "put_aside": "whether a record is put aside there", "final": "whether it is final there",
    "edit_by": "who may edit it there", "comment_by": "who may comment there",
    "contents": "what it does to what is kept in the record", "contents_go_on": "whether what is kept in the record goes on meanwhile",
    "signatures": "which signatures may be given there", "signers": "who may sign what", "out_of_use": "whether a record that takes it is out of use",
    "drop_revision": "whether it drops a revision", "escalation": "whether the escalation group may take it", "writes": "what it does",
    "uncounted": "whether it counts in the work above it", "within": "the state it is a step inside", "by_automation": "whether only Nova takes it", "on": "when Nova takes it",
}
SETTINGS = {"summary": "the summary", "record": "what it is about", "trigger": "how it starts",
            "input": "what the starter gives", "new_record": "the record it makes", "on_cancel": "what cancelling does",
            "cancel_by": "who may cancel it",
            "usual": "whether it is the usual workflow of its type",
            "only_makes": "which records only it makes",
            "stands_in": "which workflow it runs in place of",
            "change_kind_by": "who changes a record's kind",
            "agent_drafts": "whether an agent may be asked for a draft"}
DEFAULTS = {"risk": "low", "priority": "normal", "signer": "any"}
KINDS = {"task": "task", "gate": "decision", "automation": "automation", "wait": "wait"}


def _part(table: dict, **defaults) -> dict:
    """A part as it is compared: without what says nothing (empty, or the default)."""
    return {k: v for k, v in {**defaults, **table}.items()
            if k not in ("id", "added_by") and v not in (None, "", [], {}, False) and DEFAULTS.get(k) != v}


def _listed(value) -> list:
    return [value] if isinstance(value, dict) else list(value or [])


def _name(part: dict, pid: str, key: str = "label") -> str:
    return str(part.get(key) or pid.replace("-", " ").capitalize())


class _Flow:
    """One version, each part by its id."""

    def __init__(self, source: str):
        self.doc = remarks.loads(source)
        states, edges = _additions(_listed(self.doc.get("state")), _listed(self.doc.get("edge")), [])
        self.start = dict(self.doc.get("start") or {})
        self.states, self.work, self.edges, self.do = {}, {}, {}, {}  # work and do: id -> (owner, part)
        for s in states:
            sid = str(s.get("id"))
            self.states[sid] = _part({k: v for k, v in s.items() if k != "work"})
            for w in _listed(s.get("work")):
                self.work[str(w.get("id"))] = (sid, _part(w, kind="task"))
        for e in [{**self.start, "id": "start"}, *edges]:
            eid = str(e.get("id"))
            if eid != "start":
                self.edges[eid] = _part({k: v for k, v in e.items() if k != "do"})
            for a in _listed(e.get("do")):
                self.do[str(a.get("id"))] = (eid, _part(a, kind="automation"))
        self.start = _part({k: v for k, v in self.start.items() if k != "do"})

    def stage(self, sid) -> str:
        return _name(self.states.get(sid, {}), str(sid))

    def way(self, eid) -> str:
        return _name(self.edges.get(eid, {}), str(eid))

    def on(self, eid) -> str:
        return "the way a record enters" if eid == "start" else self.way(eid)

    def automated(self, sid) -> bool:
        kinds = {w.get("kind") for owner, w in self.work.values() if owner == sid}
        return bool(kinds) and kinds <= {"automation", "wait"}


def _differ(old: dict, new: dict) -> list[str]:
    return [k for k in {**old, **new} if old.get(k) != new.get(k)]


def _said(keys) -> str:
    return ", ".join(dict.fromkeys(WORDS.get(k, k.replace("_", " ")) for k in keys))


def _moved_about(old: list, new: list) -> bool:
    """Whether what both lists hold comes in another order."""
    return [x for x in old if x in new] != [x for x in new if x in old]


def _merged(old: dict, new: dict) -> list:
    """The ids of both, in the new order, each one that is gone after the one it followed."""
    out, before = list(new), None
    for x in old:
        if x not in new:
            out.insert(out.index(before) + 1 if before in out else 0, x)
        before = x
    return out


def compare(in_force: str | None, proposed: str, duration=str) -> tuple[list[str], dict]:
    """``(lines, marks)``: what ``proposed`` changes from ``in_force`` (the text of each), in the order of the flow,
    and ``{"state"|"work"|"edge"|"do": {id: "New"|"Changed"}, "start": "Changed"}`` for its graph. ``duration``: how a
    person says one. With nothing in force there is one line and no mark: it is all new."""
    if in_force is None:
        return ["No version is in force: everything in this one is new."], {}
    old, new = _Flow(in_force), _Flow(proposed)
    lines: list[str] = []
    marks: dict = {"state": {}, "work": {}, "edge": {}, "do": {}}

    # ---- the workflow itself
    a, b = old.doc, new.doc
    if a.get("title") != b.get("title"):
        lines.append(f"The title is now “{b.get('title', '')}” (was: “{a.get('title', '')}”).")
    lines += [f"Changed: {words}." for key, words in SETTINGS.items() if (a.get(key) or None) != (b.get(key) or None)]
    was, now = a.get("deadline") or {}, b.get("deadline") or {}
    if was.get("within") != now.get("within"):
        said = [duration(d.get("within")) if d.get("within") else "no deadline" for d in (now, was)]
        lines.append(f"Done within is now {said[0]} (was: {said[1]}).")
    if was.get("escalate_to") != now.get("escalate_to"):
        lines.append("Changed: who is told when it is late.")

    # ---- the flow: where a record enters, then each stage, its work, its ways out and what runs on them
    def parts(kind, ids_old, ids_new, owner, place):
        """The work of a stage, or the automations of a way: ``ids_*`` as each version has them there."""
        mine_old, mine_new = getattr(old, kind), getattr(new, kind)
        for pid in _merged(dict.fromkeys(ids_old), dict.fromkeys(ids_new)):
            if pid not in mine_new:
                part = mine_old[pid][1]
                lines.append(f"Removed {KINDS.get(part.get('kind'), 'work')} {place}: {_name(part, pid, 'title')}.")
                continue
            if pid not in ids_new:
                continue  # it moved: said where it is now
            part = mine_new[pid][1]
            title = _name(part, pid, "title")
            if pid not in mine_old:
                marks[kind][pid] = "New"
                lines.append(f"New {KINDS.get(part.get('kind'), 'work')} {place}: {title}.")
                continue
            from_, before = mine_old[pid]
            changed = _said(_differ(before, part))
            if from_ != owner:
                marks[kind][pid] = "Changed"
                lines.append(f"{title} moved to {place.split(' ', 1)[1]} from "
                             f"{old.stage(from_) if kind == 'work' else old.on(from_)}.")
            if changed:
                marks[kind][pid] = "Changed"
                lines.append(f"Changed: {title}: {changed}.")

    def of(table, owner):
        return [pid for pid, (o, _) in table.items() if o == owner]

    def lost(kind, owner):
        return any(pid not in getattr(new, kind) for pid in of(getattr(old, kind), owner))

    def runs(eid, place):
        parts("do", of(old.do, eid), of(new.do, eid), eid, f"on {place}")
        if _moved_about(of(old.do, eid), of(new.do, eid)):
            lines.append(f"Changed: the automations on {place} run in a different order.")

    if old.start.get("to") != new.start.get("to"):
        lines.append(f"A record now enters at {new.stage(new.start.get('to'))} "
                     f"(was: {old.stage(old.start.get('to'))}).")
    rest = [k for k in _differ(old.start, new.start) if k != "to"]
    if rest:
        lines.append(f"Changed: where a record enters: {_said(rest)}.")
    if _differ(old.start, new.start) or lost("do", "start"):
        marks["start"] = "Changed"
    runs("start", "the way a record enters")

    for sid in _merged(old.states, new.states):
        if sid not in new.states:
            lines.append(f"Removed stage: {old.stage(sid)}, with its work and ways out.")
            continue
        name = new.stage(sid)
        if sid not in old.states:
            marks["state"][sid] = "New"
            near = [{e.get(end) for e in new.edges.values() if e.get(other) == sid}
                    for end, other in (("from", "to"), ("to", "from"))]
            between = (f", between {new.stage(min(near[0]))} and {new.stage(min(near[1]))}"
                       if all(len(n) == 1 for n in near) and near[0] != near[1] else "")
            lines.append(f"New stage: {name}{between}.")
        else:
            keys = _differ(old.states[sid], new.states[sid])
            if keys or lost("work", sid):
                marks["state"][sid] = "Changed"
            if "label" in keys:
                lines.append(f"Stage {old.stage(sid)} is now called {name}.")
                keys.remove("label")
            if keys:
                lines.append(f"Changed: stage {name}: {_said(keys)}.")
        parts("work", of(old.work, sid), of(new.work, sid), sid, f"in {name}")
        if new.automated(sid) and _moved_about(of(old.work, sid), of(new.work, sid)):
            lines.append(f"Changed: the work of {name} is in a different order.")

        out_old = [i for i, e in old.edges.items() if e.get("from") == sid]
        out_new = [i for i, e in new.edges.items() if e.get("from") == sid]
        for eid in _merged(dict.fromkeys(out_old), dict.fromkeys(out_new)):
            if eid not in new.edges:
                lines.append(f"Removed way out of {name}: {old.way(eid)}, to {old.stage(old.edges[eid].get('to'))}.")
                continue
            if eid not in out_new:
                continue  # it leaves another stage now: said there
            e, way = new.edges[eid], new.way(eid)
            if eid not in old.edges:
                marks["edge"][eid] = "New"
                lines.append(f"New way out of {name}: {way}, to {new.stage(e.get('to'))}.")
            else:
                before = old.edges[eid]
                keys = _differ(before, e)
                if keys or lost("do", eid):
                    marks["edge"][eid] = "Changed"
                if "label" in keys:
                    lines.append(f"Way out {old.way(eid)} is now called {way}.")
                if "from" in keys:
                    lines.append(f"Way out {way} now leaves {name} (was: {old.stage(before.get('from'))}).")
                if "to" in keys:
                    lines.append(f"Way out {way} now goes to {new.stage(e.get('to'))} "
                                 f"(was: {old.stage(before.get('to'))}).")
                other = [{"when": "offered only when", "main": "whether it is the main button"}.get(k, k) for k in keys if k not in ("label", "from", "to")]
                if other:
                    lines.append(f"Changed: way out {way}: {_said(other)}.")
            runs(eid, way)
        if new.automated(sid) and _moved_about(out_old, out_new):
            lines.append(f"Changed: the ways out of {name} are tried in a different order.")

    gone_and_new = any(set(o) - set(n) and set(n) - set(o) for o, n in
                       ((old.states, new.states), (old.work, new.work), (old.edges, new.edges), (old.do, new.do)))
    if gone_and_new:
        lines.append("Parts are matched by their id: one given a new id shows as one removed and one new.")
    return lines or ["Nothing it does changes: only remarks, order or layout."], marks
