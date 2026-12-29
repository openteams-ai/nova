"""What a person has: the open records they are the assignee of, in their Your work, and the notice that tells them of one.

A record given to a person needs no workflow step to reach them. It is in their Your work from the moment they have it
(``nova/assignees.py``) until the work on it is finished (``Hub.finished``: a state its workflow or its type marks), it is
deleted, or someone else has it. A record there is no work in is not listed: one of a type that goes through no stages, or
whose stages say of none that the work is finished there, such as a space or a folder; and never a person's own record
(``schema.MEMBER_BASE``), which says who they are, nor a definition's (``nova/definition_records.py``): whoever looks after a workflow
has nothing to finish there, and what waits for an approval is in the work of the people who may approve it. A type says which of its dates a record
is due by (``due``); past it (a date: the end of that day in the organization) it is urgent to whoever has it.

They are told once, as it is given to them, by a notice of the built-in ``given-notice`` workflow (as a followed record's
change is told, ``nova/following.py``). It names the record by its key and whoever gave it. Nobody is told of what they gave
themselves, by hand or through what their own act set going; of a record they may not read; of one that is finished already; of
one that came to them because they have what is above it; or of the records an import or an upgrade brings in. What someone who
left had is told in one notice, however many they are (:meth:`Given.passed_on`).

A package stands for what is in it (``Hub.package_of``): while a person has a package they may open and the work on it is not
finished, what they have in it is said on its line, not listed one by one, and what was made with it, in the same run, is told
with it. A record in it that is given to someone else, or to them later, is told as any is.

A record shows once and is told once. Work a workflow step gives the person on it stands for it: that work is listed in
its place (:meth:`Given.of`, ``inbox``), and the step's own notice is the one they get. The notice is done when the
record goes to someone else, is finished or is deleted, or when the person acknowledges it.
"""

from __future__ import annotations

from . import clock, schema
from . import views_query as vq
from .definition_records import is_definition_type
from .module_records import is_module_type
from .store import utcnow
from .workflows import acts_only_source

GIVEN_WORKFLOW = "given-notice"
GIVEN_SOURCE = acts_only_source(
    GIVEN_WORKFLOW, "A record given to you", "Someone was named as the person who has a record.", "look",
    "See what it asks")


class Given:
    def __init__(self, hub):
        self.hub = hub
        self.db = hub.db

    @staticmethod
    def has_work(rt) -> bool:
        """Whether there is work in a record of the type: it goes through stages, and the work is finished in one of them. Never
        in a member's own record, whatever stages an organization gives it, nor in a definition's or a module's."""
        return bool(rt is not None and not rt.abstract and rt.stages and rt.stages.get("terminal") and not rt.is_a(schema.MEMBER_BASE)
                    and not is_definition_type(rt) and not is_module_type(rt))

    def due_at(self, rt, rec: dict) -> str | None:
        """When the record is due, as a track time (a date at the end of that day); None when it says no date."""
        when = self.hub.engine.due_moment(schema.first(rec, rt.due)) if rt.due else None
        return clock.stamp(when, self.hub.engine.zone()) if when else None

    # ------------------------------------------------------------------ what a person has
    def of(self, member: dict, inbox=()) -> list[dict]:
        """The open records ``member`` has, the first due first: ``{"ref", "rt", "rec" (as they may read it), "state",
        "due_at", "parts"}``. Only what they may read. ``inbox``: their work (``Engine.inbox``); a record a piece of it is about is
        left out, for that work already says it is with them. ``parts``: what they have in the record, when it is a package, as
        ``(ref, its type)`` each; none of it is listed itself, and the package is due by the first of it."""
        hub = self.hub
        types = [t for t, rt in sorted(hub.record_types().items()) if self.has_work(rt)]
        if not types or not hasattr(hub.records, "assign"):
            return []
        besides = {i.get("record") for i in inbox if i["kind"] in ("task", "gate") and i.get("eligible", True)}
        # what they finished long ago is not read again on every page; a record that follows another workflow than its type names now
        # (its scope chose it, or the type has changed since) is asked below, by its own
        over = []
        for rt in (hub.record_type(t) for t in types):
            if not (rt.workflow or {}).get("from"):
                over.append({"$and": [{"$eq": ["$type", rt.id]},
                                      {"$in": [{"$ifNull": ["$workflow", None]}, [None, (rt.workflow or {}).get("id")]]},
                                      {"$in": [vq._walk("$data", rt.lifecycle["path"], index=False),
                                               {"$literal": list(rt.lifecycle["terminal"])}]}]})
        recs = hub.search_records(member, types, limit=None, match={
            "$and": [{"$eq": ["$assignee", member["id"]]}, *([{"$not": [{"$or": over}]}] if over else [])]})
        recs = [r for r in recs if f"{r['resourceType']}/{r['id']}" not in besides]
        done, out = hub.finished(recs), {}
        for rec in recs:
            ref = f"{rec['resourceType']}/{rec['id']}"
            if ref not in done:
                rt = hub.type_for(hub.record_type(rec["resourceType"]), rec)
                out[ref] = {"ref": ref, "rt": rt, "rec": rec, "state": rt.state_of(rec), "due_at": self.due_at(rt, rec), "parts": []}
        for ref, package in self._within_theirs(member, [g["rec"] for g in out.values()]).items():
            whole = out.get(package)
            if whole is None and (out[ref]["due_at"] or package not in besides):
                continue   # work on the package stands for the package, and does not say when this is due
            part = out.pop(ref)
            if whole is not None:
                whole["parts"].append((ref, part["rt"]))
                whole["due_at"] = min(filter(None, (whole["due_at"], part["due_at"])), default=None)
        return sorted(out.values(), key=lambda g: (g["due_at"] or "~", schema.first(g["rec"], "meta.key") or "", g["ref"]))

    def _within_theirs(self, member: dict, recs: list[dict]) -> dict[str, str]:
        """Those of ``recs`` that are in a package that is in ``member``'s own work (they have it, may open it, and it is not
        finished): ``{ref: the package}``."""
        hub = self.hub
        kinds = hub._package_content_types()
        hub._warm_owners(r for r in recs if r["resourceType"] in kinds)
        inside = {f"{r['resourceType']}/{r['id']}": pk.ref for r in recs
                  if r["resourceType"] in kinds and (pk := hub.package_of(r)) is not None}
        if not inside:
            return {}
        wholes = {ref: rec for ref, rec in hub.records.read_many(set(inside.values())).items()
                  if hub.assignee_of(rec) == member["id"] and hub.following.may_read(member, ref)
                  and self.has_work(hub.type_for(hub.record_type_for_reading(rec["resourceType"]), rec))}
        open_ = set(wholes) - hub.finished(list(wholes.values()))
        return {ref: package for ref, package in inside.items() if package in open_}

    def _made_with(self, package: str, cause: int | None) -> bool:
        """Whether the run that made a record (``cause``, on the track) made the package it is in too."""
        made = self.db.events.find_one({"seq": cause}, fields=["run_id"]) if cause else None
        return bool(made and made.get("run_id") and self.db.events.find_one(
            {"subject": package, "action": "record.created", "run_id": made["run_id"]}, fields=["seq"]))

    # ------------------------------------------------------------------ telling them
    def changed(self, actor: dict, ref: str, was: str | None, cause: int | None, *, tell: bool = True) -> list[str]:
        """Someone else than ``was`` has the record now: the notice of whoever had it is done, and whoever has it is told
        (not ``tell``: a step's own notice does, or nobody gave it to them). Returns the ids told (one, or none)."""
        hub = self.hub
        rec = hub.records.read(*ref.split("/", 1))   # (what the write set going may have passed it on already)
        now = hub.assignee_of(rec)
        if was and was != now:
            self.close(ref, actor, cause, "the record is with someone else now")
        if not tell or not now or now == was or not self.has_work(hub.type_for(hub.record_type(ref.split("/", 1)[0]), rec)):
            return []
        giver = self._giver(actor, cause)
        if (giver or {}).get("id") == now or not hub.following.may_read(hub.member(now), ref) or self._has_step(now, ref) \
                or hub.finished([rec]):
            return []
        package = self._within_theirs(hub.member(now), [rec]).get(ref)
        if package and was is None and self._made_with(package, cause):
            return []   # it came with the package, which they are told of
        name = hub.following._named(ref)
        where = f"{name} is in {hub.following._named(package)}, which you have." if package else \
            f"{name} is in Your work until it is finished or given to someone else."
        self._tell(actor, now, cause, f"{giver['name']} gave you {name}." if giver else f"{name} is yours.",
                   {"summary": where, "about": ref}, ref, name)
        hub.track.append(actor, "given.told", ref, cause=cause, data={"told": [now]})
        return [now]

    def passed_on(self, actor: dict, name: str, went: dict[str, str], cause: int | None, *, limited: bool = False) -> None:
        """``name`` was switched off (``limited``: may not open them any more), and the records ``went`` ({ref: who has it now}) with whoever
        has what is above each: those people are told how many are theirs now, once each, whoever did it aside."""
        hub, theirs = self.hub, {}
        for rec in hub.records.read_many(went).values():
            ref = f"{rec['resourceType']}/{rec['id']}"
            if self.has_work(hub.record_type(rec["resourceType"])) and hub.following.may_read(hub.member(went[ref]), ref):
                theirs.setdefault(went[ref], []).append(rec)
        for mid, recs in sorted(theirs.items()):
            n = len(recs) - len(hub.finished(recs))
            if n and mid != actor.get("id"):
                it, them, they = ("record", "it", "it is") if n == 1 else ("records", "them", "they are")
                why = f"{name} may not open {them} any more, so {they} in Your work." if limited else \
                    f"{name} was switched off. You have what is above {them}, so {they} in Your work."
                self._tell(actor, mid, cause, f"{n} open {it} of {name}'s {'is' if n == 1 else 'are'} yours now.", {"summary": why})

    def _giver(self, actor: dict, cause: int | None) -> dict | None:
        """Who gave the record: whoever wrote it, or, when an automation did, the member whose act set it going; None when none
        did (a schedule)."""
        if actor.get("kind") != "automation":
            return actor
        mid = self.hub.set_going_by(cause)
        return self.hub.member(mid) if mid and self.db.members.get(mid) else None

    def _has_step(self, mid: str, ref: str) -> bool:
        """Whether a step of a workflow about the record is with the person already: they were told of that work."""
        runs = [r["_id"] for r in self.db.runs.find({"record": ref, "status": "running"}, fields=["_id"])]
        return bool(runs) and self.db.items.find_one(
            {"run_id": {"$in": runs}, "kind": {"$in": ["task", "gate"]}, "status": {"$in": ["open", "claimed", "held"]},
             "$or": [{"assignee": mid}, {"claimed_by": mid}]}, fields=["_id"]) is not None

    def _tell(self, actor: dict, mid: str, cause: int | None, words: str, output: dict, ref: str | None = None, name: str = "") -> None:
        from .engine import _item_doc, _new_id, home_run
        run_id = home_run(self.hub, GIVEN_WORKFLOW, title="A record given to you" + (f": {name}" if name else ""),
                          started_by=actor.get("id") or "hub", cause=cause, record=ref, ctx={"given": ref} if ref else {})
        self.db.items.insert(_item_doc(
            self.hub, id=_new_id("item"), run_id=run_id, step_id="look", kind="notice", role=None, assignee=mid, persons_only=1,
            status="open", cause=cause, title=words, output=output, **({"given": ref} if ref else {})))

    def close(self, ref: str, actor: dict, cause: int | None, why: str, member: str | None = None) -> list[str]:
        """The open notices that gave the record to someone (to ``member`` alone, when named) are done. Each closing is on
        the track with why."""
        rows = self.db.items.find({"kind": "notice", "status": {"$in": ["open", "claimed"]}, "given": ref,
                                   **({"assignee": member} if member else {})}, fields=["run_id"], sort="n")
        for row in rows:
            self.db.items.set(row["_id"], {"status": "done", "updated_at": utcnow()})
            self.hub.track.append(actor, "notice.closed", f"item:{row['_id']}", run_id=row.get("run_id"), cause=cause,
                                  data={"why": why})
        return [row["_id"] for row in rows]


def parts_words(types) -> str:
    """How many records of each of ``types`` (one for each record) there are: "15 controlled documents and 1 note"."""
    kinds: dict[str, list] = {}
    for rt in types:
        kinds.setdefault(rt.id, []).append(rt)
    return " and ".join(schema.counted(len(v), schema.mid_sentence(v[0].label), schema.mid_sentence(v[0].plural)) for v in kinds.values())


def given_of(hub) -> Given:
    g = getattr(hub, "_given", None)
    if g is None:
        g = hub._given = Given(hub)
    return g
