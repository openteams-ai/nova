"""What a record's own history may say of other records.

Much of what happens to a record is done by work about another one: its package's workflow releases it, a template's makes it. So its
history (by stage, nova/journey.py, and as rows, nova/history.py) names other records, whose work it was and who set it going; and
a reader may be allowed to open this record and not that one. Every such thing is asked for here, and a record the reader may not
open is said nothing of: no name, no work, no person, and not that something was left out."""
from __future__ import annotations

from . import keylinks, schema, visibility
from .activity import said_of
from .store import ASC

class Elsewhere:
    """What one viewer may be told, on the page of the record ``ref``, of what happened to other records, whose work may have
    written this one. One build of a history asks here; each record, run and member is read once."""

    def __init__(self, hub, viewer: dict, ref: str, reach=None):
        self.hub, self.viewer, self.ref, self._reach = hub, viewer, ref, reach   # (worked out when first asked)
        self.members: dict = {}
        self._known: dict = {}
        self._runs: dict = {}

    def known(self, ref: str | None) -> bool:
        """Whether what happened to the record ``ref`` may be said here (``Hub.may_know_of``): this one's own always."""
        if not ref or ref == self.ref:
            return True
        if ref not in self._known:
            self._reach = self._reach or self.hub.reach(self.viewer)
            self._known[ref] = self.hub.may_know_of(self.viewer, ref, self._reach)
        return self._known[ref]

    def run(self, run_id) -> dict | None:
        if run_id not in self._runs:
            self._runs[run_id] = self.hub.db.runs.get(run_id) if run_id else None
        return self._runs[run_id]

    def run_known(self, run_id) -> bool:
        """Whether a run is about this record, or one the viewer may open. What any other did here is told as automation's, and
        not as which work it was or whose."""
        return self.known((self.run(run_id) or {}).get("record"))

    def event_known(self, ev: dict) -> bool:
        subject = str(ev.get("subject") or "")
        if subject != self.ref and "/" in subject and self.hub.record_type_for_reading(subject.partition("/")[0]) and not self.known(subject):
            return False
        return self.run_known(ev.get("run_id"))

    def member(self, mid) -> dict | None:
        """The row of a member who acts for themselves (a person, an agent or a service), else None."""
        if mid not in self.members:
            self.members[mid] = self.hub.db.members.get(mid) if mid else None
        row = self.members[mid]
        return row if (row or {}).get("kind") in ("person", "agent", "service") else None

    def version(self, row: dict) -> dict:
        """A version of this record as it is given (``Hub.record_history``): one that work about a record the viewer may not open wrote
        is automation's, with neither that run nor what set it going. A member who wrote it stays named: this record is what they wrote."""
        if self.run_known(row.get("run_id")):
            return row
        return {**{k: v for k, v in row.items() if k != "via"}, "run_id": None, "actor": row["actor"] if self.member(row["actor"]) else "hub"}

    def acts_behind(self, vias: set) -> dict:
        """The act of a member behind each event in ``vias``, as that member's event, or None. An automated step follows on from the
        one before it (``action.ran``), so each is followed back past those to what set the first of them going; a wait that ended, a
        time that came, is no one's, and what was done to a record the viewer may not open is not said. One read for each step of the
        way, however many writes there are."""
        events: dict = {}
        at = {v: v for v in vias}
        going = dict(at)
        while going:
            want = {s for s in going.values() if s not in events}
            events.update({s: None for s in want})
            events.update({e["seq"]: e for e in self.hub.db.events.find({"seq": {"$in": sorted(want)}}, fields=[
                "seq", "action", "actor", "cause", "run_id", "subject", "data.step"])} if want else {})
            going = {v: e["cause"] for v, s in going.items() if (e := events[s]) and e["action"] == "action.ran"
                     and isinstance(e.get("cause"), int) and e["cause"] < s and not self.member(e["actor"])}
            at.update(going)
        return {v: e if (e := events[s]) and self.member(e["actor"]) and self.event_known(e) else None for v, s in at.items()}

    def making(self, run_id, seq: int) -> dict | None:
        """What the work of another record says of this one, which it made (the write at ``seq``, by its run ``run_id``): ``{"by", "work",
        "said"}``, the person the work was started for, its title, and the words of the step that made it (``activity.said_of``: "JOB-3
        Harbour works made from TPL-2 Site pack revision 4"). None when no such work made it, and for a viewer who may not know of
        what the work was about, or of every record the step made or names."""
        run = self.run(run_id)
        if run is None or run.get("record") == self.ref or not self.run_known(run_id):
            return None
        view = visibility.Viewer(self.hub, self.viewer)
        wf = view.workflow_of_run(run_id)
        if wf is None or view.run_withheld(run) or view.run_names_kept(run):
            return None
        ran = self.hub.db.events.find({"run_id": run_id, "action": "action.ran", "seq": {"$gt": seq}}, sort=[("seq", ASC)], limit=1,
                                      fields=["data.step"])
        sid = ran[0]["data"].get("step") if ran else None   # a step's event follows what it wrote
        if not sid or not view.step_visible(wf, sid)[0]:
            return None
        output = view.step_output(wf, run, sid)
        said = said_of(output)
        if not all(self.known(r) for r in self.named(output, said or "")):
            return None
        by = self.member(run.get("started_by"))
        return {"by": by and by["id"], "work": wf.title, "said": said}

    def named(self, output, words: str) -> set[str]:
        """The records a step's ``output`` names by reference, and those its ``words`` name by their keys."""
        out, stack = set(), [output]
        while stack:
            v = stack.pop()
            if isinstance(v, dict):
                stack += v.values()
            elif isinstance(v, (list, tuple)):
                stack += v
            elif isinstance(v, str) and schema.REF_TEXT.fullmatch(v) and self.hub.record_type_for_reading(v.partition("/")[0]):
                out.add(v)
        keyed = (self.hub.find_key(None, k) for k in set(keylinks.KEY.findall(words)))
        return out | {k["ref"] for k in keyed if k and k.get("ref")}

    def writers(self, changes: list[dict]) -> dict[int, str]:
        """Who wrote what the work of another record saved here (a package's, filling what it holds), as ``{seq of the write: member}``:
        the first its version names, else the member whose act set the step going, a person or an agent. As ``Owners.writers_of``
        has it, a decision writes no one's words; and a time that came is no one's. ``changes``: the record's
        (``Hub._record_changes``). Nothing for work on a record the viewer may not open."""
        rows = [c for c in changes if c["kind"] in ("edit", "same") and c.get("by_run") and not self.member(c["actor"])
                and (self.run(c["by_run"]) or {}).get("record") not in (None, self.ref) and self.run_known(c["by_run"])]
        behind = self.acts_behind({c["via"] for c in rows if c.get("via") is not None and not c["authors"]})
        out = {}
        for c in rows:
            act = behind.get(c.get("via")) if not c["authors"] else None
            who = act["actor"] if act and act["action"] != "gate.decided" else next((a for a in c["authors"] if self.member(a)), None)
            if who:
                out[c["seq"]] = who
        return out
