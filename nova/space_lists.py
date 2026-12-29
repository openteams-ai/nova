"""What a space lists beside what it holds: a record is kept in one place, which decides its key, its workflow and who may see it, and
another space may list it too.

That is a line in the space's list and nothing else: where in the list it is, the section it is under and the date the space needs it by.
The record is not copied and has no new version, its signatures stand, and nobody may open it who could not before (nor does listing it
open anything under it). It is in the collection ``space_lists``, a row for each space and record, never in the record.

- ``add_to_space`` and ``take_out_of_space`` are for whoever may edit the space: what it shows is the space's own. The record must be
  one they may open, not in the space already, and of a type the space offers (its record specification, ``nova/specifications.py``).
- ``spaces_listing`` is where a record is listed, for its page: the spaces the reader may open, and whether there are others.
- ``listed_by_space`` is what a space lists, for its page: the records the reader may open, and whether there are others. One that was
  deleted, or put aside, is not listed until it is back.

Both are on the track of the record (``record.listed``, ``record.unlisted``), and its History shows them with the space by name, to
whoever may open that space."""
from __future__ import annotations

from datetime import date

from . import ranks, schema, specifications, visibility
from .store import ASC, DESC, utcnow


class SpaceListsMixin:
    """``Hub`` is built on it."""

    # ------------------------------------------------------------------ what may be listed where
    def listable(self, rt) -> bool:
        """Whether a record of this type may be listed by a space: one that spaces hold (``kept_in_spaces``), so no space, no part of a
        record and nothing only a workflow makes."""
        return rt is not None and rt.id in self.kept_in_spaces()

    def list_refusal(self, member: dict, space: dict) -> str | None:
        """Why ``member`` may not change what ``space`` lists, in words, or None: whoever may edit the space may."""
        rt, ref = self.record_type(space["resourceType"]), f"{space['resourceType']}/{space['id']}"
        return self.edit_refusal(member, self.type_for(rt, space), ref, space)

    def spaces_to_list(self, member: dict, ref: str) -> list[dict]:
        """The spaces ``member`` may add the record to, by title: those they may edit, that offer its type and have it nowhere yet."""
        rec = self.records.read(*ref.split("/", 1))
        rt = self.type_for(self.record_type(ref.partition("/")[0]), rec) if rec else None
        if not self.listable(rt):
            return []
        home, there = specifications.space_of(self, rec), {r["space"] for r in self.db.space_lists.find({"ref": ref}, fields=["space"])}
        out = []
        for t in self.space_types():
            if not self.may_read(member, t) or not self._takes_kind(t, rt):
                continue
            for s in self.records.search(t, limit=None, **self._reach_arg(member, [t])):
                at = f"{t}/{s['id']}"
                if at not in there and not _same(s, home) and not self.is_gone(s) and not self.list_refusal(member, s) \
                        and not specifications.refusal(self, rt, s):
                    out.append(s)
        return sorted(out, key=lambda s: self.title(s).casefold())

    def _takes_kind(self, space_type: str, rt) -> bool:
        return rt.id in self.outline_kinds(space_type)

    def sections_of(self, space_ref: str) -> list[dict]:
        """The sections of a space, in their order: the records right in it of a type that some type's ``section`` field names."""
        kinds = {t for rt in self.record_types().values() for f in rt.fields if f.get("section") for t in self.concrete(f["target"])}
        refs = [r for r in self.owned_by_any([space_ref]) if r.partition("/")[0] in kinds] if kinds else []   # (parts of the space, most often)
        return self.in_order([r for r in self.records.read_many(refs).values() if not self.is_gone(r)])

    # ------------------------------------------------------------------ listing it, and taking it out
    def add_to_space(self, member: dict, ref: str, space: str, *, section: str | None = None, needed_by: str | None = None) -> dict:
        """The space lists the record too, last, or it is listed there otherwise (its section, the date it is needed by). Refused in words,
        and nothing is written. Returns the row."""
        from .hub import Denied, Invalid
        with self.db:
            ref, rec, rt = self._record_to_list(member, ref)
            at, there = self._space_to_list(member, space)
            if why := self.list_refusal(member, there):
                raise Denied(f"You cannot change what {self.title(there)} lists: {why}")
            if not self.listable(rt) or not self._takes_kind(there["resourceType"], rt):
                raise Invalid(f"A space lists no {schema.mid_sentence(rt.plural)}.")
            if _same(specifications.space_of(self, rec), there):
                raise Invalid(f"{self.title(rec)} is kept in {self.title(there)}: it is in its list already.")
            if why := specifications.refusal(self, rt, there):
                raise Invalid(why)
            before = self.db.space_lists.get(f"{at}|{ref}")
            row = {"_id": f"{at}|{ref}", "space": at, "ref": ref, "section": self._section_to_list(at, section), "needed_by": _day(needed_by),
                   "rank": before["rank"] if before else self._last_listed(at), "by": before["by"] if before else member["id"],
                   "at": before["at"] if before else utcnow()}
            if before and all(before.get(k) == row[k] for k in ("section", "needed_by")):
                return before
            (self.db.space_lists.replace if before else self.db.space_lists.insert)(row)
            self.track.append(member, "record.listed", ref, data={"space": at, "section": row["section"], "needed_by": row["needed_by"],
                                                                  **({"changed": True} if before else {})})
            return row

    def take_out_of_space(self, member: dict, ref: str, space: str) -> None:
        """The space no longer lists the record. The record stays where it is kept, as it is."""
        from .hub import Denied, NotFound
        with self.db:
            ref, _, _ = self._record_to_list(member, ref)
            at, there = self._space_to_list(member, space)
            if why := self.list_refusal(member, there):
                raise Denied(f"You cannot change what {self.title(there)} lists: {why}")
            if not self.db.space_lists.delete({"_id": f"{at}|{ref}"}):
                raise NotFound(f"{self.title(there)} does not list it.")
            self.track.append(member, "record.unlisted", ref, data={"space": at})

    def _record_to_list(self, member: dict, ref: str):
        from .hub import NotFound
        ref = self.resolve_ref(ref) or ref
        rec = self.read_record(member, ref, stored=True)   # refused as any record they may not open
        if self.is_gone(rec):
            raise NotFound(f"there is no {ref}")
        return ref, rec, self.type_for(self.record_type(ref.partition("/")[0]), rec)

    def _space_to_list(self, member: dict, space: str):
        from .hub import NotFound
        at = self.resolve_ref(space) or space
        if str(at).partition("/")[0] not in self.space_types():
            raise NotFound(f"there is no space {space}")
        there = self.read_record(member, at, stored=True)
        if self.is_gone(there):
            raise NotFound(f"there is no space {space}")
        return at, there

    def _section_to_list(self, at: str, section: str | None) -> str | None:
        from .hub import Invalid
        if not section:
            return None
        ref = self.resolve_ref(section) or section
        if ref not in {f"{r['resourceType']}/{r['id']}" for r in self.sections_of(at)}:
            raise Invalid("That is no section of this space.")
        return ref

    def _last_listed(self, at: str) -> str:
        last = self.db.space_lists.find_one({"space": at}, sort=[("rank", DESC)], fields=["rank"])
        try:
            return ranks.after(last["rank"]) if last else ranks.spread(1)[0]
        except ValueError:   # no room above it: they are given their ranks again
            rows = self.db.space_lists.find({"space": at}, sort=[("rank", ASC)], fields=["_id"])
            for row, rank in zip(rows, ranks.spread(len(rows))):
                self.db.space_lists.set(row["_id"], {"rank": rank})
            return ranks.after(ranks.spread(len(rows))[-1])

    # ------------------------------------------------------------------ reading
    def spaces_listing(self, member: dict, ref: str) -> tuple[list[dict], bool]:
        """The spaces that list the record beside its own: each ``{"space": the record, "section": its title or "", "needed_by"}``, by
        title, and whether there are some the member may not open."""
        out, hidden, home = [], False, specifications.space_of(self, self.records.read(*ref.split("/", 1)))
        for row in self.db.space_lists.find({"ref": ref}):
            there = self.records.read(*row["space"].split("/", 1))
            if there is None or self.is_gone(there) or _same(there, home):
                continue
            if not self._opens(member, row["space"]):
                hidden = hidden or not visibility.not_there(self.reach(member), row["space"])
                continue
            out.append({"space": self.face_of(member, there), "section": self._section_said(member, row["section"]), "needed_by": row.get("needed_by")})
        return sorted(out, key=lambda x: self.title(x["space"]).casefold()), hidden

    def listed_by_space(self, member: dict, space: str) -> tuple[list[dict], bool]:
        """What the space lists beside what it holds, in its order: each ``{"record", "section": the reference or None, "needed_by"}``,
        and whether there are some the member may not open. Who may open the space is asked by whoever calls."""
        out, hidden, there = [], False, self.records.read(*space.split("/", 1))
        rows = self.db.space_lists.find({"space": space}, sort=[("rank", ASC), ("_id", ASC)])
        recs = self.records.read_many([r["ref"] for r in rows])
        for row in rows:
            rec = recs.get(row["ref"])
            if rec is None or self.is_gone(rec) or _same(specifications.space_of(self, rec), there):
                continue
            if not self._opens(member, row["ref"]):
                hidden = hidden or not visibility.not_there(self.reach(member), row["ref"])
                continue
            out.append({"record": self.face_of(member, rec), "section": row["section"], "needed_by": row.get("needed_by")})
        return out, hidden

    def listed_refs(self, space: str) -> frozenset[str]:
        """The addresses of what the space lists beside what it holds, for the condition of a widget (``nova/any_record.py``): which of them
        a reader may open is asked of each, as of any record it finds."""
        return frozenset(r["ref"] for r in self.db.space_lists.find({"space": space}, fields=["ref"]))

    def lists(self, space: str, ref: str) -> bool:
        """Whether the space lists this record beside what it holds. (Who may open the record is asked of it, as anywhere.)"""
        return self.db.space_lists.get(f"{space}|{ref}") is not None

    def _listings(self, viewer: dict, ref: str, cut) -> list[dict]:
        """Each time a space listed the record, listed it otherwise or no longer did, for its History: ``{"kind": "listed", "how": "added",
        "changed" or "out", "from_label", "to_label", "needed_by"}``, the space by name to whoever may open it. None is a version."""
        events = self.db.events.find({"subject": {"$in": self.refs_of(ref)}, "action": {"$in": ["record.listed", "record.unlisted"]}},
                                     sort=[("seq", ASC)])
        out = []
        for ev in events:
            if cut and cut[1] is not None and ev["seq"] >= cut[1]:
                continue
            at, d = ev["data"]["space"], ev["data"]
            there = self.face_of(viewer, self.records.read(*at.split("/", 1))) if self._opens(viewer, at) else None
            if there is None and visibility.not_there(self.reach(viewer), at):
                continue
            name = self.title(there) if there else "a space you may not open"
            gone = ev["action"] == "record.unlisted"
            out.append({"seq": ev["seq"], "at": ev["at"], "actor": ev["actor"], "kind": "listed", "version": None, "space": name,
                        "how": "out" if gone else "changed" if d.get("changed") else "added", "from_label": name if gone else "",
                        "to_label": "" if gone else name, "needed_by": d.get("needed_by") if there else None,
                        "unread": False, "hide": None, "comment": None})
        return out

    @staticmethod
    def listing_words(c: dict) -> str:
        """One of them as a line of History."""
        if c["how"] == "out":
            return f"Taken out of {c['space']}"
        by = f", which needs it by {c['needed_by']}" if c["needed_by"] else ""
        return f"Added to {c['space']}{by}" if c["how"] == "added" else f"Listed otherwise in {c['space']}{by}"

    def _opens(self, member: dict, ref: str) -> bool:
        return self.may_read(member, ref.partition("/")[0]) and not self.kept_from(member, ref)

    def _section_said(self, member: dict, ref: str | None) -> str:
        rec = self.records.read(*ref.split("/", 1)) if ref and self._opens(member, ref) else None
        return self.title(self.face_of(member, rec)) if rec and not self.is_gone(rec) else ""


def _same(a: dict | None, b: dict | None) -> bool:
    return a is not None and b is not None and (a["resourceType"], a["id"]) == (b["resourceType"], b["id"])


def _day(text: str | None) -> str | None:
    """A day as it is kept, or None for none."""
    from .hub import Invalid
    if not str(text or "").strip():
        return None
    try:
        return date.fromisoformat(str(text).strip()).isoformat()
    except ValueError:
        raise Invalid(f"Needed by: {text} is not a date.") from None
