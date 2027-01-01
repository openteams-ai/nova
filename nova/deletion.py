"""Deleting any record, and restoring it.

A record is never erased: deleting it puts it aside. It leaves every list, search, tree, board, count, picker and export; its
versions, its history and its signatures stay, and it opens by its link, marked as deleted, for whoever could read it before.

There are two ways, behind one function (``Hub.delete_record``), which the page, the HTTP API and the tools all call:

- a type whose lifecycle has a state to put a record aside in (``gone``: a draft document is discarded, a folder removed) keeps
  that move, with its checks, its signature and its ``only_by``;
- any other type gets a mark, ``meta.deleted`` (``{at, by, why}``). It is written as a move to another place is: no new version,
  and nothing the record says changes.

Both ask for a reason and are for the Delete list of the type's scheme. ``record.deleted`` and ``record.restored`` are on the
track (a lifecycle's own move is ``record.transitioned``, as any move is).

What hides a marked record: the record store leaves it out of every search and count (``LocalRecordStore._filter``), its links
leave the link index and its title the title index while it is deleted (``_out_of_indexes``), and ``Hub.is_gone`` says so of a
record already read.

Mixed into Hub."""
from __future__ import annotations

import re

from . import acting, hooks, reach as reachmod, schema, shown as shownmod, visibility
from .db import utcnow
from .store import ASC, DESC
from .view_records import is_view_type


class DeletionMixin:
    DELETE_WHY_MAX = 500   # characters of a reason: what the comment of a version keeps
    DELETED_SHOWN = 200    # how many records the Deleted list shows, the last deleted first

    # ------------------------------------------------------------------ what is deleted
    @staticmethod
    def deleted_mark(rec: dict | None) -> dict | None:
        """``{at, by, why}`` of a record deleted by its mark, or None (one its lifecycle put aside has none: ``is_gone``)."""
        return ((rec or {}).get("meta") or {}).get("deleted") or None

    def refuse_deleted(self, rec: dict | None, what: str = "changed") -> None:
        """A deleted record is not changed, moved, signed, linked, commented on or worked on: it is restored first. ``what``:
        the act, for the refusal. A pack upgrade carries the record over as it is."""
        if self.deleted_mark(rec) and not getattr(self, "_upgrading", False):
            from .hub import Invalid
            raise Invalid(f"{self.title(rec)} was deleted: it is not {what} unless it is restored first")

    def deleted_said(self, rec: dict, rt=None) -> dict | None:
        """What is said of a record put aside, on its page and in the Deleted list: ``{"by" (a member's id), "name", "at", "why",
        "from"}`` (``from``: the state its lifecycle's move took it out of, None for one deleted by its mark). None for a
        record that is there."""
        rt = rt or self.record_type_for_reading(rec.get("resourceType") or "")
        if not self.is_gone(rec, rt):
            return None
        mark = self.deleted_mark(rec)
        if mark:
            got = {"by": mark.get("by"), "at": mark.get("at"), "why": mark.get("why") or "", "from": None}
        else:
            lc, state = rt.lifecycle, schema.first(rec, rt.lifecycle["path"])
            ev = self.db.events.find_one({"subject": {"$in": self.refs_of(f"{rec['resourceType']}/{rec['id']}")},
                                          "action": "record.transitioned", "data.to": state}, sort=[("seq", DESC)]) or {}
            data = ev.get("data") or {}
            was = data.get("from") or lc["initial"]
            t = rt.transition(was, state)
            n = self.why_field(rt, t) if t else None   # (put aside by the move's own page, the reason is in the field it asks)
            got = {"by": ev.get("actor"), "at": ev.get("at") or (rec.get("meta") or {}).get("lastUpdated"), "from": was,
                   "why": data.get("comment") or str(schema.first(rec, rt.field(n)["path"]) or "" if n else "")}
        by = got["by"] if got["by"] != "hub" else None   # (Nova itself: a record its module took with it, nova/shipped.py)
        return {**got, "name": (self.db.members.get(by or "") or {}).get("name") or by or "Nova"}

    def gone_among(self, refs) -> set[str]:
        """Those of ``refs`` that are put aside, by the mark or by their lifecycle, found in one query: for what reads the link index,
        which keeps the links of a record its lifecycle put aside."""
        refs = sorted(set(refs))
        asks = [{"data.meta.deleted": {"$type": "object"}}, *self._aside_asks(sorted({r.split("/", 1)[0] for r in refs}))]
        return {row["_id"] for i in range(0, len(refs), 1000) for row in
                self.db.records.find({"_id": {"$in": refs[i:i + 1000]}, "$or": asks}, fields=["_id"])}

    def gone_ids(self, types: list[str], aside: bool = False) -> set[str]:
        """The ids of the records of these types that are put aside, by the mark or (unless ``aside``) by their lifecycle: what a
        chart made of the kept versions leaves out."""
        asks = [{"data.meta.deleted": {"$type": "object"}}, *([] if aside else self._aside_asks(types))]
        return {r["id"] for r in self.db.records.find({"type": {"$in": list(types)}, "$or": asks}, fields=["id"])}

    def _aside_asks(self, types) -> list[dict]:
        """The database condition, per type of ``types``, of a record its lifecycle put aside."""
        rts = ((t, self.record_type_for_reading(t)) for t in types)
        return [{"type": t, f"data.{rt.lifecycle['path']}": {"$in": list(rt.lifecycle["gone"])}}
                for t, rt in rts if rt is not None and (rt.lifecycle or {}).get("gone")]

    def without_gone(self, recs) -> list[dict]:
        """``recs`` without those put aside (``is_gone``)."""
        return [r for r in recs if not self.is_gone(r)]

    def _linked_there(self, where: dict, end: str) -> int:
        """How many links ``where`` finds whose ``end`` (``from_ref`` or ``to_ref``) is not put aside."""
        ends = [x[end] for x in self.db.links.find(where, fields=[end])]
        gone = self.gone_among(ends)
        return sum(1 for r in ends if r not in gone)

    def there_among(self, rows: list[dict]) -> list[dict]:
        """``rows`` of ``records`` or ``titles`` that share a number or a title: those that are there, or all when every one is put aside.
        A number or a title taken again names the record that has it now, and one nothing has taken still opens the old one."""
        gone = self.gone_among(r["_id"] for r in rows) if len(rows) > 1 else set()
        return [r for r in rows if r["_id"] not in gone] or rows

    def there_filter(self, member: dict | None, kin: list[str] | None, aside: bool = False) -> dict:
        """The database condition of a query made on ``records`` directly, not through the record store's search: what is in the
        member's reach and is not put aside, by the mark or (unless ``aside``) by its lifecycle."""
        frag = self._listed_where(member, kin, None, aside)
        there = {"data.meta.deleted": None}
        return {"$and": [there, frag]} if frag else there

    @staticmethod
    def asks_for_gone(rt, where) -> bool:
        """Whether a condition over records of ``rt`` (a view's ``where``, a list's filter as text) asks for the ones its lifecycle put
        aside: it names that state (``record.status == 'discarded'``)."""
        gone = ((rt.lifecycle if rt is not None else None) or {}).get("gone") or []
        return any(re.search(rf"[\"']{re.escape(g)}[\"']", str(where or "")) for g in gone)

    def _move_list(self, rt, data: dict) -> str:
        """Which list lets someone make the move ``data`` writes: Delete, for one that puts the record aside, else Move."""
        lc = rt.lifecycle or {}
        return "delete" if lc and schema.first(data, lc["path"]) in (lc.get("gone") or []) else "move"

    # ------------------------------------------------------------------ what a record holds
    def holds(self, ref: str) -> dict[str, int]:
        """The records kept in ``ref`` that are not put aside, counted by type: what it owns, its parts, and what sits under it
        in its tree."""
        rt = self.record_type_for_reading(ref.split("/", 1)[0])
        below = set(self.owned_directly(ref))
        for t in (self.tree_types(rt.id) if rt is not None and rt.parent else []):
            krt = self.record_type(t)
            rel = krt.field(krt.parent)["rel"] or krt.parent
            below |= {x["from_ref"] for x in self.db.links.find(
                {"to_ref": ref, "rel": rel, "from_ref": {"$regex": f"^{re.escape(t)}/"}}, fields=["from_ref"])}
        out: dict[str, int] = {}
        for rec in (self.records.read_many(sorted(below)) if below else {}).values():
            if not self.is_gone(rec):
                out[rec["resourceType"]] = out.get(rec["resourceType"], 0) + 1
        return out

    def holds_words(self, ref: str) -> str:
        """``It still holds 1 controlled document and 2 document folders. Move or delete them first.``, or "" when it holds
        nothing."""
        held = self.holds(ref)
        if not held:
            return ""
        words = []
        for t in sorted(held):
            rt = self.record_type_for_reading(t)
            words.append(f"{held[t]} "
                         f"{schema.mid_sentence(rt.label if held[t] == 1 else rt.plural or rt.label) if rt else t}")
        said = ", ".join(words[:-1]) + (" and " if len(words) > 1 else "") + words[-1]
        return f"It still holds {said}. Move or delete {'it' if sum(held.values()) == 1 else 'them'} first."

    # ------------------------------------------------------------------ who may, and why not
    def aside_move(self, rt, raw: dict) -> dict | None:
        """The move by hand that puts the record aside from where it is, when its lifecycle has one."""
        lc = rt.lifecycle or {}
        st = rt.state_of(raw) if lc else None
        return next((t for t in lc.get("transition") or [] if t["to"] in (lc.get("gone") or []) and t["to"] != st
                     and t["by"] != "workflow" and not t.get("entry") and schema.leaves(lc, t, st)), None)

    @staticmethod
    def why_field(rt, t: dict, given=()) -> str | None:
        """The field a move's dialog asks the reason in (words, one it requires before one it does not), but not one of
        ``given``; None when it asks for none, and the reason is the move's comment."""
        words = [n for n in t["asks"] if n not in given and (rt.field(n) or {}).get("type") in ("string", "text", "markdown")]
        return next((n for n in words if n in t["requires"]), words[0] if words else None)

    def _check_said_why(self, rt, moved, after: dict, comment: str | None, member: dict, run_id: str | None) -> None:
        """A move (``(from, to)``, or None) that puts a record aside, or pulls a finished one back, says why, in its comment or in the
        field its dialog asks it in; one by hand whose edge says ``comment``, in its comment. Asked last, of what would be written otherwise; a workflow, an automation and an upgrade are not asked."""
        if not moved or run_id is not None or member.get("kind") == "automation" or getattr(self, "_upgrading", False):
            return
        from .hub import Invalid
        if why := self.comment_refusal(rt, rt.transition(*moved) or {}, comment):   # a by-hand edge that says ``comment``
            raise Invalid(why)
        aside = moved[1] in (rt.lifecycle.get("gone") or [])
        if not (aside or rt.pulls_back(*moved)):
            return
        t = rt.transition(*moved) or {"asks": [], "requires": []}
        n = self.why_field(rt, t)
        if not aside and n not in t["requires"]:   # words it only offers to ask need not say why
            n = None
        if not ((comment or "").strip() or n and str(schema.first(after, rt.field(n)["path"]) or "").strip()):
            raise Invalid(f"Say why it is {'deleted' if aside else 'opened again'}: the reason is kept with the record.")

    def delete_refusal(self, member: dict, ref: str) -> str | None:
        """Why ``member`` may not delete the record ``ref`` as it is now, as a sentence, or None. The page's dialog asks it
        before anyone types a reason; ``delete_record`` checks the same."""
        from .hub import HubError
        rec = self.records.read(*ref.split("/", 1))
        if rec is None:
            return "It is not there."
        rt = self.type_for(self._type(rec["resourceType"]), rec)
        if why := self.kept_record_refusal(rt, "deleted"):
            return _sentence(why)
        if not is_view_type(rt) and not self.listed(member, "delete", rec):   # (a view: ``_check_deletable`` says why)
            return _sentence(self._who_words("delete", self.lists_or_none(rt.id, rec),
                                             f"deleting {schema.with_article(schema.mid_sentence(rt.label))}"))
        if why := self.change_limit_refusal(member, rec, f"delete this {self._label_of(rt.id)}"):
            return why
        if self.is_gone(rec, rt):
            return "It was deleted already."
        if not (rt.lifecycle or {}).get("gone"):
            try:
                self._check_deletable(member, rt, ref, rec)
            except HubError as exc:
                return _sentence(str(exc))
            return None
        t = self.aside_move(rt, rec)
        if t is None:
            return _kept(rt, rt.state_of(rec))
        moved = schema.put(dict(rec), rt.lifecycle["path"], t["to"])
        why = self.move_refusal(member, rt, ref, moved, t, bare=True)
        return _sentence(why) if why else None

    def _check_deletable(self, member: dict, rt, ref: str, rec: dict) -> None:
        """Refuses, in words, to put aside a record its type has no state for: one that is released (now, or once), final or
        locked, one below a package or a record that holds it as it is, one that was signed, a limit on a file that is in
        force, one that still holds records, and one with work open on it."""
        from .hub import Denied, Invalid
        if why := self.kept_record_refusal(rt, "deleted") or self.automation_refusal(rt, member, None):   # whichever way it is asked: the Delete list does not matter
            raise Denied(why)
        self._check_view_write(member, rt, rec, None)
        lc = rt.lifecycle or {}
        st = rt.state_of(rec) if lc else None
        if st is not None and (schema.sealed(rt, st) or st in (lc.get("locked") or []) or st == lc.get("in_use")):
            raise Invalid(_kept(rt, st))
        if lc.get("in_use") and self.db.record_versions.find_one(   # a draft of what people work by: that version is still in use
                {"type": rt.id, "id": rec["id"], f"data.{lc['path']}": lc["in_use"]}, fields=["version"]):
            raise Invalid(f"It was {schema.mid_sentence(rt.state_label(lc['in_use']))} once, so it is kept: take it out of use instead.")
        if rt.package and self.package_hold(self.package_type_of(rt, rec), st) != "editable":
            raise Invalid(_kept(rt, st))
        pkg = self.package_of(rec, rt) if self.package_types() and not rt.package else None
        if pkg is not None and pkg.hold != "editable":
            name, state = self._package_name(pkg, member), schema.mid_sentence(pkg.rt.state_label(pkg.state))
            raise Invalid(self.package_lock_words(pkg, member) if pkg.governs else
                          f"{name} is {state}: what it holds is deleted only while it is a draft." if self.package_told(pkg, member) else
                          f"What {name} holds is deleted only while that is a draft.")
        if rt.is_a("Restriction") and self.project(rec).get("active") is not False:
            raise Invalid("It limits who sees a file, and it is in force: end it first.")
        signed = next((s for s in self._signatures_of(ref, rec) if s["valid"] and s["current"]), None)   # it covers what it says now
        if signed:
            raise Invalid(f"{signed['name']} signed it ({signed['outcome'] or signed['meaning']}): a signed record is kept.")
        held = self.holds_words(ref)
        if held:
            raise Invalid(held)
        for run in self.db.runs.find({"record": ref, "status": "running"}, fields=["id", "title", "workflow_id", "version"]):
            if shownmod.is_shown(run):   # a screen to fill in holds nothing up: it is not asked any more (``delete_record``)
                continue
            item = self.db.items.find_one({"run_id": run["id"], "kind": {"$ne": "notice"},
                                           "status": {"$in": ["open", "claimed", "held", "waiting"]}})
            seen = item and visibility.may_see_item(self, member, {**item, "id": item.get("id") or item["_id"]},
                                                    self.engine.run(run["id"]))
            raise Invalid((f"“{item['title']}” is still open on it." if seen else "Work on it is still open.")
                          + " Finish or cancel that work first.")

    # ------------------------------------------------------------------ deleting
    def delete_record(self, member: dict, ref: str, why: str, *, values: dict | None = None, signature=None,
                      expected_version: str | None = None) -> dict:
        """Put the record aside, for the reason ``why``: the one way of deleting, whoever asks (the page, the API, a tool). A type
        whose lifecycle has a state for it (``gone``) makes that move, by ``move_record`` and all it checks: the reason is
        the move's comment, and fills the text its dialog asks for (``values``: any other field it asks for; ``signature``: as
        ``move_record`` takes it). Any other record is marked (``_check_deletable`` says when it is refused). For the Delete
        list of the type's scheme. Returns the record as the member may read it."""
        from .hub import Conflict, Denied, Invalid, NotFound
        ref = self.resolve_ref(ref) or ref
        rtype, _, rid = ref.partition("/")
        rt = self._type(rtype)
        why = " ".join(str(why or "").split())
        if kept := self.kept_record_refusal(rt, "deleted"):   # the same for everybody, so said before who may delete
            raise Denied(kept)
        if not is_view_type(rt):   # (a view's own answer is asked once it is read: its space, or the lists)
            self.require_writer(member, ref, f"delete {self.records_words(rtype)}", action="delete")
        rec = self.read_record(member, ref, raw=True)
        self._check_reach_before(member, rt, ref, rec)   # (a limit on who may change it)
        rt = self.type_for(rt, rec)
        if self.is_gone(rec, rt):
            raise Invalid("It was deleted already.")
        if not why:
            raise Invalid("Say why it is deleted: the reason is kept with the record.")
        if len(why) > self.DELETE_WHY_MAX:
            raise Invalid(f"The reason is at most {self.DELETE_WHY_MAX} characters.")
        if (rt.lifecycle or {}).get("gone"):
            self._check_view_write(member, rt, rec, None)
            return self._delete_by_move(member, rt, ref, rec, why, values, signature, expected_version)
        self._check_deletable(member, rt, ref, rec)   # before an office editor is asked to save anything
        if any(f["type"] == "attachment" for f in rt.fields):
            for commit in hooks.commits(self.pack):   # what people have typed in an open file is made a version first, as a move does
                commit(self, member, ref)
        with self.db:
            rec = self.records.read(rtype, rid)
            if not rec:
                raise NotFound(f"there is no {ref}")
            if self.is_gone(rec, rt):
                raise Invalid("It was deleted already.")
            now = str((rec.get("meta") or {}).get("versionId", ""))
            if expected_version is not None and str(expected_version) != now:
                raise Conflict(f"This record was changed since you read it (it is now version {now}). Nothing was deleted: "
                               f"open it again, then delete it.")
            self._check_deletable(member, rt, ref, rec)
            self.records.set_deleted(rtype, rid, {"at": utcnow(), "by": member["id"], "why": why})
            self.db.chat_asks.delete({"ref": ref})   # what a chat asked about it goes with it (nova/chat_asks.py)
            self._out_of_indexes(ref)
            ev = self.track.append(member, "record.deleted", ref, data={"why": why, "version": now})
            self.given.close(ref, member, ev, "the record was deleted")
            self._power_follows(member, rt, ref, (rt.state_of(rec), None), rec, ev)
            self.following.changed(member, ref, rec, cause=ev)
            shownmod.finished(self.engine, [ref], member, ev, f"the {schema.mid_sentence(rt.label)} was deleted")
        self._restrictions_changed(rt)
        return self.face_of(member, self.records.read(rtype, rid))

    def _delete_by_move(self, member: dict, rt, ref: str, rec: dict, why: str, values, signature, expected_version) -> dict:
        from .hub import Invalid
        t = self.aside_move(rt, rec)
        if t is None:
            raise Invalid(_kept(rt, rt.state_of(rec)))
        values = dict(values or {})
        n = self.why_field(rt, t, given=values)
        if n:
            values[n] = why
        return self.move_record(member, ref, t["to"], values, signature, comment=why, expected_version=expected_version)

    def _out_of_indexes(self, ref: str) -> None:
        """A deleted record is no longer found through what points at what: its own links leave the index (they are in the record,
        and are read again when it is restored), its title is free for another page to be named by, and the links people made by
        hand, to it and from it, which are nowhere else, are kept with it."""
        hand = {r["_id"]: r for r in [*self.db.links.find({"from_ref": ref, "hand": True}),
                                      *self.db.links.find({"to_ref": ref, "hand": True})]}
        for i in hand:
            self.db.links.delete({"_id": i})
        if hand:
            self._keep_links(ref, list(hand.values()))
        self.db.links.delete({"from_ref": ref})
        self.db.mention_names.delete({"from_ref": ref})
        self.db.titles.delete({"_id": ref})

    def _keep_links(self, ref: str, rows: list[dict]) -> None:
        kept = (self.db.records.get(ref) or {}).get("links_kept") or []
        self.db.records.set(ref, {"links_kept": [*kept, *({k: r[k] for k in ("from_ref", "rel", "to_ref")} for r in rows)]})

    def _back_in_indexes(self, rt, rec: dict) -> None:
        """The undoing of ``_out_of_indexes``. A link by hand to a record that is itself deleted now waits with that one."""
        ref = f"{rt.id}/{rec['id']}"
        self._retitle(rt, rec)
        self._relink(rt, rec)
        kept = (self.db.records.get(ref) or {}).get("links_kept") or []
        if not kept:
            return
        self.db.records.update({"_id": ref}, {"$unset": {"links_kept": ""}})
        for x in kept:
            ends = {k: self.resolve_ref(x[k]) for k in ("from_ref", "to_ref")}
            other = ends["to_ref"] if ends["from_ref"] == ref else ends["from_ref"]
            if not other or ref not in ends.values():
                continue
            row = {**ends, "rel": x["rel"]}
            if self.deleted_mark(self.records.read(*other.split("/", 1))):
                self._keep_links(other, [row])
            else:
                self.db.links.replace({"_id": f"{row['from_ref']}|{row['rel']}|{row['to_ref']}", **row, "hand": True})

    def _deleted_follow_scope(self, was: str | None) -> None:
        """A record that changed scope took what it owns with it, found by the link index, which holds no link of a deleted record:
        each deleted one that was in the scope ``was`` too is given the scope its owner is in now, with whatever it owns. Else it would
        stay open to who could reach the old scope, and come back so."""
        plan = reachmod.plan_of(self)
        for row in self.db.records.find({"scope": was, "type": {"$in": sorted(set(plan.scoped) - set(plan.scopes))},
                                         "data.meta.deleted": {"$type": "object"}}, fields=["data"]):
            now = reachmod.scope_ref(self, row["data"], plan, strict=True)
            for ref in [row["_id"], *self.owned_below(row["_id"])] if now != was else []:
                self.db.records.update({"_id": ref}, {"$set": {"scope": now}})

    def _restrictions_changed(self, rt) -> None:
        if rt.is_a("Restriction"):
            self._directives_changed()

    # ------------------------------------------------------------------ restoring
    def may_restore(self, member: dict) -> bool:
        """Whether the member may restore a deleted record and see the Deleted list: an organization owner or an administrator of
        the organization (a policy owner, who changes its settings), a person. A model acting for one is held as everywhere: a policy
        owner through a group a model holds, never by the owner's mark."""
        if member.get("kind") != "person" or member.get("status") != "active":
            return False
        return self.is_policy_owner(member) or not acting.is_model(member) and self.is_organization_owner(member)

    def restore_in_words(self, member: dict, ref: str) -> str:
        """Why ``member`` does not restore ``ref``. A model acting for somebody whose standing it does not hold whole (the owner's
        mark, a group for people only) is told to have it done on the page."""
        words = "only an organization owner or a policy owner restores a deleted record"
        if acting.is_model(member) and (self.is_organization_owner(member) or any(
                self.role_shut_to_chat(o.split(":", 1)[1]) for o, r, _ in self.authz.read(subject=f"member:{member['id']}")
                if r == "member" and o.startswith("group:"))):
            words += (f". From a chat neither the owner's mark nor a group for people only counts: do it on the record's page, "
                      f"/records/{ref}")
        return words

    def deleted_records(self, member: dict) -> dict:
        """Every record put aside that the member may read, the last deleted first: ``{"rows": [{"ref", "rec", "rt", "by", "name",
        "at", "why", "from", "refusal"}], "n" (how many there are), "hidden" (whether some are of a type they may not read)}``.
        ``refusal``: why it is not restored now, in words, or None. A chat is told only of those it may open, and not that there
        are others. Nothing is said of one out of their reach (in a private place that does
        not list them, or withheld by a directive), not even that there is one."""
        from .hub import Denied
        if not self.may_restore(member):
            raise Denied("only an organization owner or a policy owner sees what was deleted")
        asks = [{"data.meta.deleted": {"$type": "object"}}, *self._aside_asks(self.record_types())]
        reach, rows, hidden = self.reach(member), [], False
        for row in self.db.records.find({"$or": asks}, fields=["type", "data"]):
            ref, rt = row["_id"], self.record_type_for_reading(row["type"])
            if self.kept_from(member, ref, reach=reach):
                continue
            if rt is None or not self.may_read(member, rt.id):
                hidden = True
                continue
            rows.append({"ref": ref, "rec": self.redact(member, row["data"]), "rt": rt, **self.deleted_said(row["data"], rt)})
        last = {e["subject"]: e["seq"] for e in self.db.events.find(   # (nothing of a record moves after it is deleted)
            {"subject": {"$in": [r["ref"] for r in rows]}, "action": {"$in": ["record.deleted", "record.transitioned"]}},
            sort=[("seq", ASC)], fields=["subject", "seq"])}
        rows.sort(key=lambda r: (str(r["at"] or ""), last.get(r["ref"], 0)), reverse=True)   # two in one second: as the track has them
        n, rows = len(rows), rows[:self.DELETED_SHOWN]
        for r in rows:
            r["refusal"] = self.restore_refusal(member, r["ref"])
        return {"rows": rows, "n": n, "hidden": hidden and not acting.is_model(member)}

    def restore_refusal(self, member: dict, ref: str) -> str | None:
        """Why the deleted record is not restored now, as a sentence, or None."""
        from .hub import HubError
        rec = self.records.read(*ref.split("/", 1))
        rt = self.record_type((rec or {}).get("resourceType") or "")
        if rec is not None and rt is None:
            return "Its kind of record belongs to a module that was removed: install the module again first."
        if rec is None or not self.is_gone(rec, rt):
            return "It is not deleted."
        if why := self.change_limit_refusal(member, rec, f"restore this {self._label_of(rt.id)}"):
            return why
        try:
            self._check_restorable(member, rt, rec)
        except HubError as exc:
            return _sentence("; ".join(getattr(exc, "problems", None) or []) or str(exc))
        return None

    def _check_restorable(self, member: dict, rt, rec: dict) -> None:
        """A record comes back where it was, so that place must be there and open to it, and what it holds alone (a unique value, a
        booked time) must still be free."""
        from .hub import Invalid
        for path in dict.fromkeys(p for p in ((rt.owner or {}).get("path"), rt.parent and rt.field(rt.parent)["path"]) if p):
            up = schema.ref_of(schema.first(rec, path))
            above = self.resolve_record(up)[1]   # (also one whose kind was changed since)
            if up and above is None:
                raise Invalid("What it was kept in is not there any more.")
            if above is not None and self.is_gone(above):
                readable = self.may_read(member, above["resourceType"]) and not self.kept_from(member, up)
                raise Invalid(f"{self.title(above)}, which it was kept in, is deleted too: restore that first." if readable else
                              "What it was kept in is deleted too: that is restored first.")
        pkg = self.package_of(rec, rt) if self.package_types() and not rt.package else None
        if pkg is not None and pkg.hold != "editable":
            raise Invalid(self.package_lock_words(pkg, member) if pkg.governs else self.package_closed_words(pkg, member))
        self._check_unique(rt, rec, None, member)
        if self.booking_clashes(rt, rec):
            raise Invalid("Its time is taken by another booking now.")

    def restore_record(self, member: dict, ref: str, why: str = "") -> dict:
        """Undo a deletion: the record is back where it was, as it was. One deleted by its mark loses the mark (no new version); one
        its lifecycle put aside goes back to the state it was in, in a version of its own, without what that move's dialog wrote
        in it, and its workflow takes it up there. ``record.restored`` on the track says who, why, and whose deletion it undoes."""
        from .hub import Denied, Invalid, NotFound
        ref = self.resolve_ref(ref) or ref
        rtype, _, rid = ref.partition("/")
        if not self.may_restore(member):
            self.db.surviving(lambda: self.track.append(member, "access.denied", ref, data={"what": "restore a deleted record"}))
            raise Denied(self.restore_in_words(member, ref))
        why = " ".join(str(why or "").split())[:self.DELETE_WHY_MAX]
        rt = self._type(rtype)
        self._check_reach_before(member, rt, ref, self.read_record(member, ref, raw=True))   # refused as opening it is, and as changing it
        with self.db:
            rec = self.records.read(rtype, rid)
            if not rec:
                raise NotFound(f"there is no {ref}")
            said = self.deleted_said(rec, rt)
            if said is None:
                raise Invalid("It is not deleted.")
            self._check_restorable(member, rt, rec)
            told = {"why": why, "deleted_by": said["by"], "deleted_at": said["at"], "deleted_because": said["why"]}
            if self.deleted_mark(rec):
                self.records.set_deleted(rtype, rid, None)
                rec = self.records.read(rtype, rid)
                self._back_in_indexes(rt, rec)
                ev = self.track.append(member, "record.restored", ref, data=told)
            else:
                rec, ev = self._back_to_its_state(member, rt, ref, rec, said["from"], why, told)
            back = self.type_for(rt, rec)
            self._power_follows(member, back, ref, (None, back.state_of(rec)), rec, ev)
            self.following.changed(member, ref, rec, cause=ev)
        self._restrictions_changed(rt)
        return self.redact(member, rec)

    def _back_to_its_state(self, member: dict, rt, ref: str, rec: dict, to: str, why: str, told: dict) -> tuple[dict, int]:
        """The record out of the state its lifecycle put it aside in, which no move leaves: back to ``to``, with each field that move
        asked for or stamped as it was before. Written as any change is (a version, ``record.updated``,
        ``record.transitioned``), after ``record.restored``."""
        path, gone = rt.lifecycle["path"], schema.first(rec, rt.lifecycle["path"])
        to = to if to in rt.states() and to not in rt.lifecycle["gone"] else rt.lifecycle["initial"]
        before = next((v["data"] for v in self.db.record_versions.find({"type": rt.id, "id": rec["id"]},
                                                                       sort=[("version", DESC)])
                       if schema.first(v["data"], path) != gone), {})
        t = rt.transition(to, gone) or {}
        after = schema.put(dict(rec), path, to)
        for f in (rt.field(n) for n in [*t.get("asks", []), *t.get("stamp", [])]):
            if f:
                after = schema.put(after, f["path"], schema.first(before, f["path"]))
        after = {k: v for k, v in after.items() if v is not None}
        self._check_record(rt, after, rec, member)
        now = self.records.update(rt.id, rec["id"], after)
        said = f"Restored: {why}" if why else "Restored"
        self._write_version(rt, now, member, None, comment=said)
        ev = self.track.append(member, "record.restored", ref, data={**told, "from": gone, "to": to})
        changed = sorted(k for k in set(rec) | set(now) if k != "meta" and rec.get(k) != now.get(k))
        ev = self.track.append(member, "record.updated", ref, cause=ev, data={"changed": changed})
        ev = self.track.append(member, "record.transitioned", ref, cause=ev, data={"from": gone, "to": to,
                                                                                   "comment": said})
        rt = self.type_for(rt, now)
        if (rt.workflow or {}).get("id") and self.record_workflow(rt) == rt.workflow["id"]:
            self._pick_up(rt, ref, now, member, ev, again=True)
        return now, ev


def _sentence(words: str) -> str:
    words = str(words).strip()
    return words[:1].upper() + words[1:] + ("" if words[-1:] in ".!?" else ".")


def _kept(rt, st) -> str:
    """Why a record in this state is not deleted: ``A template that is released is not deleted: it is kept.``"""
    return _sentence(f"{schema.a_an(schema.mid_sentence(rt.label))} that is {schema.mid_sentence(rt.state_label(st))} is not "
                     f"deleted: it is kept")
