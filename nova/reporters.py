"""Who asked for a record: its reporter.

Every record has one beside its assignee (``nova/assignees.py``), whatever its type, and it is kept the same way: the core's,
not a field, so changing it writes no version and signatures stand. It is a person, never an agent, and it gives no right.

- It is whoever made the record. A chat acting for someone counts as that person. For what an automation or an agent made it is
  the person whose act set that going, else whoever has the record above it, else who the agent works for, and last the
  organization's owner (``_first_reporter``).
- It stays when the record changes hands, state or kind, and when the person leaves: they still asked for it.
- Only a person who manages members changes it (``set_reporter``): who a gate or a step asks for (``reporter.manager``) is
  read from it, so nobody else may point it at someone. The track has ``record.reported``, and History shows it.

A record of a store other than Nova's own has none.
"""
from __future__ import annotations

from .store import ASC


class ReportersMixin:
    """Who asked for each record. ``Hub`` is built on it."""

    @staticmethod
    def reporter_of(rec: dict | None) -> str | None:
        """The id of the person who asked for the record; None for one in another store."""
        return ((rec or {}).get("meta") or {}).get("reporter")

    def _person(self, mid: str | None) -> bool:
        return bool(mid) and (self.db.members.get(mid) or {}).get("kind") == "person"

    def _first_reporter(self, rt, rec: dict, actor: dict | None, cause: int | None, run_id: str | None = None) -> str | None:
        """Who asked for a record that ``actor`` makes."""
        if not hasattr(self.records, "report"):
            return None
        if (actor or {}).get("kind") == "person":
            return actor["id"]
        return next((m for m in self._who_asked(rt, rec, actor, cause, run_id) if self._person(m)), None) \
            or next((m["id"] for m in self._answering_people()), None)

    def _who_asked(self, rt, rec: dict, actor: dict | None, cause: int | None, run_id: str | None):
        who = self.set_going_by(cause, run_id)
        yield who
        if who:   # an agent's act: the person it works for, after whoever has the record above
            yield from self._above_and_behind(rt, rec, {"id": who}, None, None)
        yield from self._above_and_behind(rt, rec, actor, None, None)

    def _with_reporter(self, rt, rec: dict, actor: dict, cause: int | None, run_id: str | None) -> dict:
        """What the write that makes a record gives the store: ``{"reporter": id}``, or nothing."""
        who = self._first_reporter(rt, rec, actor, cause, run_id)
        return {"reporter": who} if who else {}

    # ------------------------------------------------------------------ changing it
    def reporter_refusal(self, member: dict, rec: dict) -> str | None:
        """Why ``member`` may not say who asked for the record, or None."""
        if not hasattr(self.records, "report"):
            return "it is kept in a store that does not say who asked for a record"
        if self.deleted_mark(rec):
            return "it was deleted"
        if member.get("kind") != "person" or not self.can(member, "member_admin", "organization:main"):
            return "only a person who manages members does"
        return None

    def set_reporter(self, member: dict, ref: str, to: str) -> dict:
        """The person ``to`` asked for the record. No version is written. Refused in words, and nothing is written. Returns the
        record as the member may read it."""
        from .hub import Denied, Invalid, NotFound
        ref = self.resolve_ref(ref) or ref
        rtype, _, rid = ref.partition("/")
        to = str(to or "").removeprefix("member:")
        with self.db:
            before = self.records.read(rtype, rid)
            if not before or not self.following.may_read(member, ref):
                raise NotFound(f"there is no {ref}")
            why = self.reporter_refusal(member, before)
            if why:
                raise (Invalid if self.deleted_mark(before) else Denied)(f"You cannot say who asked for this: {why}")
            who = self.db.members.get(to) or {}
            if who.get("kind") != "person" or who.get("status") != "active":
                raise Invalid(f"{who.get('name') or to} is {'not a person' if who.get('kind') != 'person' else 'switched off'}: "
                              f"name a person who works here.")
            was = self.reporter_of(before)
            if was != to:
                self.records.report(rtype, rid, to)
                self.track.append(member, "record.reported", ref, data={"from": was, "to": to})
        return self.face_of(member, self.records.read(rtype, rid))

    # ------------------------------------------------------------------ records from before
    def _reporters_ready(self, chunk: int = 500) -> int:
        """Give a reporter to each record that has none: who made its first version. No version, and nothing on the track: it was so
        all along. How many were given one. Run when the hub opens, after ``_assignees_ready``."""
        if not hasattr(self.records, "report") or not self.db.records.exists({"reporter": None}) or not self._answering_people():
            return 0
        people = {m["id"] for m in self.db.members.find({"kind": "person"}, fields=["id"])}
        n, last = 0, ""
        while True:
            rows = self.db.records.find({"_id": {"$gt": last}, "reporter": None}, fields=["_id", "type", "id"], sort=[("_id", ASC)],
                                        limit=chunk)
            if not rows:
                return n
            with self.db:
                first = {f"{v['type']}/{v['id']}": v["actor"] for v in self.db.record_versions.find(
                    {"_id": {"$in": [f"{r['_id']}@1" for r in rows]}}, fields=["type", "id", "actor"])}
                made: dict[str, list[str]] = {}
                for r in rows:
                    who = first.get(r["_id"])
                    made.setdefault(who if who in people else self._reporter_before(r, who) or "", []).append(r["_id"])
                for who, refs in made.items():
                    if who:
                        self.db.records.update({"_id": {"$in": refs}}, {"$set": {"reporter": who, "data.meta.reporter": who}}, many=True)
                        n += len(refs)
            last = rows[-1]["_id"]

    def _reporter_before(self, row: dict, actor: str | None) -> str | None:
        """Who asked for a record from before that no person made: its first version is an agent's or an automation's, or it carries
        its history from another record."""
        if actor is None:
            v = self.db.record_versions.find_one({"type": row["type"], "id": row["id"]}, sort=[("version", ASC)], fields=["actor"])
            actor = (v or {}).get("actor")
        made = self.db.events.find_one({"subject": row["_id"], "action": "record.created"}, fields=["cause", "run_id"]) or {}
        rec, rt = self.records.read(row["type"], row["id"]), self.record_type_for_reading(row["type"])
        maker = self.db.members.get(actor) if actor else None
        return self._first_reporter(rt, rec, maker or {"id": actor, "kind": "automation"}, made.get("cause"),
                                    made.get("run_id"))
