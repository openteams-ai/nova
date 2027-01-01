"""Records a module ships (#554): a file of the module that is a record of the organization once it is installed.

``records/<Type>/<id>.json`` in a module, a connector or an overlay holds the fields of one record of ``Type``; its name is the
record's id (a module's starts with ``<module id>-``)::

    records/Checklist/yard-before-launch.json      {"name": "Before a launch", "steps": [{"what": "Check the slip"}]}

``extends/records/<Type>/<id>.json`` adds rows to a list of a record another part ships (``{"steps": [{...}]}``).

What the files say is carried out by ``ShippedRecordsMixin.keep_shipped``: after an install, an upgrade, a removal, an approval and
when the hub opens. It works from the files in force and from what it wrote before, so running it again changes nothing, and
one that could not be done yet (the type it needs is still proposed) is done the next time.

* A record that isn't there is made. One that nobody changed here takes the module's new text at once, as a new version.
* It begins where its workflow begins. A file may name a later state only when no move on the way there asks for a signature, an
  approval or somebody in particular (``nova/begins_at.py``): nobody signs for a part that says otherwise. Where only what the
  organization changed itself asks for more, an upgrade goes on and leaves the record out, and its review and its result say which
  and why, so that somebody makes it by hand. From then on where it stands is this organization's: a newer text
  of the module changes what the record says, never its state or what its moves wrote.
* One that was changed here stays as it is: its page offers the module's newer text beside it (``shipped_offer``), and someone who
  may edit the record takes it (``take_shipped``) or says to keep theirs (``keep_ours``).
* One that was deleted here isn't made again.
* What another module adds to it is put on whatever it says now, and is taken out when that module goes.
* One the module's new version no longer has is put aside if nobody changed it here, and is the organization's own if somebody did.
* When its module is removed the record is put aside, whoever changed it; it comes back with the module, or by hand.

Nova's own come first: what it keeps itself (``Hub.keep_groups``: the groups, the members and the definitions as records, the types it
makes, the first specifications of spaces) is there before any of these is written, so one may point at it. None of these is kept in
Setup: a definition is shipped as its own file, and what comes into force there does so by an approval, which nobody gives by
installing something.

``shipped_records`` keeps, for each, what was offered last (``text``), what the record last took of that (``took``), and what the record
said right after (``content``): a record is unchanged here while it still says that. Nova writes them, never whoever
installed the module: nobody gains a right to these records by installing something.

* A space's file may say which groups it is limited to (``"@limited_to": ["<group id>", ...]``), groups of the part's own or of the
  organization: never people, never everyone. It is private from its first write, whoever installs reads who will open it, and no
  later version touches that. A group that is not there refuses the install. Where a space of that name is there already, that one
  is left alone and this one is not made. Nova gives it the organization's specifications.

``nova/view_records.py`` ships views the same way."""
from __future__ import annotations

import copy
import hashlib
import json

from . import begins_at, permission_lines, schema, specifications
from .db import utcnow
from .people import is_member_type
from .setup_space import RULE
from .workflows import DefinitionError

NOVA = {"id": "hub", "kind": "automation", "name": "Nova", "status": "active"}
NAME_TAKEN = "a space of that name is there already: it is left alone, and this one is not made"


def canonical(x) -> str:
    return json.dumps(x, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def with_rows(data: dict, fragment: dict) -> dict:
    """``data`` with a fragment's rows after those of each list it names."""
    out = dict(data)
    for k, rows in fragment.items():
        out[k] = [*(out.get(k) or []), *copy.deepcopy(rows)]
    return out


def without_rows(data: dict, fragment: dict) -> dict:
    """``data`` without a fragment's rows, each taken out once and only as it was put in: a row changed here since stays."""
    out = dict(data)
    for k, rows in fragment.items():
        have = list(out.get(k) or [])
        for row in rows:
            at = next((i for i in range(len(have) - 1, -1, -1) if canonical(have[i]) == canonical(row)), None)
            if at is not None:
                have.pop(at)
        if have:
            out[k] = have
        else:
            out.pop(k, None)
    return out


class ShippedRecordsMixin:
    SHIPPED_SEEN = "shipped_records_seen"   # setting: what the files in force said when it was last carried out

    # ------------------------------------------------------------------ what the files say
    def _shipping_parts(self) -> list[tuple[str, object]]:
        """``[(part id, its Pack)]`` of the parts whose files are in force here, in the order they were put in: each module after
        those it builds on, the connectors, and the organization's own overlay ("") last."""
        have = set(self.installed_modules())
        out = [(m.id, m) for m in self._after_what_they_build_on(self.pack.modules) if m.id in have]
        attached = set(self.db.get_setting("connectors", []) or [])
        return [*out, *((c.id, c) for c in self.pack.connectors if c.id in attached), ("", self.pack)]

    def _shipped_text(self) -> dict[str, dict]:
        """``{ref: {"module", "version", "text", "added": {part: rows}}}`` of what the files in force ship. The organization's own
        file stands over a module's of the same id; two modules that ship one are refused (``clash``)."""
        out: dict[str, dict] = {}
        parts = self._shipping_parts()
        for pid, part in parts:
            for ref, text in {**part.record_sources, **self._view_files(part)}.items():
                held = out.get(ref)
                clash = held["module"] if held and pid else ""
                limit = part.record_limits.get(ref) or (held or {}).get("limit")   # (the overlay's file in place of a module's opens nothing)
                out[ref] = {**(held if clash else {"module": pid, "version": part.version, "text": text}), "added": {},
                            **({"clash": pid} if clash else {}), **({"limit": limit} if limit else {})}
        for pid, part in parts:
            for ref, rows in {**part.record_additions, **self._view_additions(part, pid)}.items():
                if ref in out:
                    out[ref]["added"][pid] = rows
        return out

    def _said_by_record(self, rt, rec: dict) -> dict:
        """What a record says, as a file could: its fields, without what Nova or its lifecycle keeps in it (nor whom a view is for: its limit)."""
        kept = self.own_standing(rt)
        return {k: v for k, v in (rec or {}).items() if k not in ("resourceType", "id", "meta") and k not in kept}

    def own_standing(self, rt) -> set[str]:
        """The top-level keys of a record of ``rt`` that say where it stands, not what somebody wrote in it (``_standing_paths``).
        Putting back an older version keeps them as they are, and so does a module's new text."""
        return {p.split(".")[0] for p in self._standing_paths(rt)}

    @staticmethod
    def _standing_paths(rt) -> list[str]:
        """Where a record of ``rt`` says where it stands: its place in its lifecycle, what only workflows and moves set, its number
        and where it is listed."""
        paths = [rt.lifecycle["path"]] if rt.lifecycle else []
        stamps = schema.stamped(rt)
        paths += [f["path"] for f in rt.fields if f.get("by") in ("workflow", "move") or f["name"] in stamps]
        paths += [*schema.listed_paths(rt), *(["groups"] if rt.is_a(schema.VIEW_BASE) else [])]   # (whom a view is for was said in it, and is its limit)
        return [*paths, *([rt.number["path"]] if rt.number else [])]

    def _where_it_stands(self, rt, rec: dict, data: dict) -> dict:
        """``data``, a change to the record ``rec`` from a file, with where the record stands left as it is."""
        def says(r, p):
            for k in p.split("."):
                r = r.get(k) if isinstance(r, dict) else None
            return r
        for p in self._standing_paths(rt):
            if "*" in p or says({**rec, **data}, p) == (held := says(rec, p)):
                continue
            *over, last = p.split(".")
            at = data = copy.deepcopy(data)
            for k in over:
                at[k] = at.get(k) or {}
                at = at[k]
            at.pop(last, None)
            if held is not None:
                at[last] = held
        return data

    # ------------------------------------------------------------------ carrying it out
    def keep_shipped(self, *, strict: bool | str = False, cause: int | None = None) -> dict:
        """Bring the records the parts in force ship to what their files say, as the top of this module has it. ``strict``: an
        install (True: of the organization; a module's id: of that one), where one that is refused refuses the whole; else it
        is left waiting, with why, and tried again the next time. Returns ``{"made", "updated", "aside", "waiting"}``: lists of references."""
        out: dict[str, list] = {"made": [], "updated": [], "aside": [], "waiting": []}
        if not self.pack or self.db.get_setting("pack") is None:
            return out
        want, loaded = self._shipped_text(), {p for p, _ in self._shipping_parts()}
        left = {self.view_ref(v) for v in self.left_out_effective(self.pack.left_out).get("views", ())}   # not used here (``leave_out``)
        installed = {*self.installed_modules(), *(self.db.get_setting("connectors", []) or []), ""}
        mark = hashlib.sha256(canonical([want, sorted(loaded), sorted(installed), sorted(left)]).encode()).hexdigest()
        if not strict and self.db.get_setting(self.SHIPPED_SEEN) == mark and not self.db.shipped_records.exists({"waiting": {"$ne": None}}):
            return out
        if want and self.db.in_transaction():   # (inside a change to the definitions: its end is too late for what is written now)
            permission_lines.say_what_came(self)
        with self.db:
            rows = {r["_id"]: r for r in self.db.shipped_records.find({})}
            for ref, w in self._those_named_first(want):
                must = strict is True or bool(strict) and strict in (w["module"], w.get("clash"), *w["added"])
                self._shipped_step(ref, w["module"], out, must, lambda ref=ref, w=w: self._ship_one(ref, w, rows.get(ref), cause))
            for ref, row in sorted(rows.items()):
                if ref in want or row["module"] in installed and row["module"] not in loaded:
                    continue   # (its module is installed and does not run here: nothing is known of its files)
                why = f"The {row['module']} module was removed" if row["module"] not in installed else \
                    "Not used here" if ref in left else ""
                self._shipped_step(ref, row["module"], out, False, lambda ref=ref, row=row, why=why: self._unship(ref, row, why, cause))
            self.db.set_setting(self.SHIPPED_SEEN, mark)
        return out

    def _shipped_step(self, ref: str, module: str, out: dict, strict: bool, step) -> None:
        """One record, all or none of it. What is refused refuses the install that asked (``strict``), else waits with why."""
        from .hub import HubError, Invalid
        try:
            with self.db:
                did = step()
        except (HubError, ValueError) as exc:
            why = "; ".join(getattr(exc, "problems", None) or []) or str(exc)
            if strict:
                raise Invalid(f"the record {ref} that {self._ships_words(module)} brings has problems", [why]) from None
            row = self.db.shipped_records.get(ref) or {"_id": ref, "module": module, "at": utcnow()}
            self.db.shipped_records.replace({**self.SHIPPED_EMPTY, **row, "waiting": why[:1000]})
            did = "waiting"
        if did:
            out[did].append(ref)

    # (``limited``, of a view: the limit Nova made of the groups its file names, ``ViewRecordsMixin._ship_limit``)
    SHIPPED_EMPTY = {"version": "", "text": None, "took": None, "content": None, "added": {}, "aside": None, "before": None,
                     "waiting": None, "limited": None}

    def _ships_words(self, module: str) -> str:
        return f"the {module} module" if module else "the organization's own files"

    def _those_named_first(self, want: dict) -> list[tuple[str, dict]]:
        """What the files ship, each after those of them it points at (a reference points at a record that exists)."""
        out, busy = [], set()

        def put(ref):
            if ref in busy:
                return
            busy.add(ref)
            rt = self.record_type(ref.split("/", 1)[0])
            for _, to in schema.links(rt, {"resourceType": rt.id, **(want[ref]["text"] or {})}) if rt is not None else []:
                if to in want:
                    put(to)
            out.append((ref, want[ref]))
        for ref in sorted(want):
            put(ref)
        return out

    def _ship_one(self, ref: str, w: dict, row: dict | None, cause: int | None) -> str | None:
        """One record a part in force ships. Returns the list of ``keep_shipped`` it goes on, None when nothing was written."""
        from .hub import Invalid
        rtype, rid = ref.split("/", 1)
        if w.get("clash"):
            raise Invalid(f"{self._ships_words(w['module'])} ships it already: {self._ships_words(w['clash'])} cannot ship another")
        rt = self.record_type(rtype)
        if rt is None or rt.abstract or is_member_type(rt):
            raise Invalid(f"there is no record type {rtype} here a module can ship a record of")
        if rt.id in self.types_not_automated() or rt.id in specifications.KINDS:
            raise Invalid(f"nobody ships {self.records_words(rt.id)}: {RULE}")
        text, added = w["text"], {p: r for p, r in w["added"].items() if r}
        for part, rows in added.items():
            if bad := [k for k in rows if not isinstance(text.get(k, []), list)]:
                raise Invalid(f"{self._ships_words(part)} adds to {', '.join(bad)}, which is not a list")
        now = {**self.SHIPPED_EMPTY, **(row or {}), "_id": ref, "module": w["module"], "version": w["version"], "text": text,
               "waiting": None}
        rec = self.records.read(rtype, rid)
        if rec is None and row is not None and row["content"] is not None:
            return self._note_shipped(row, now)   # (it is another kind's now: a person converted it, and it is theirs)
        if rec is None:
            whole = self._but_groups(rt, self._with_added(text, added))
            if why := begins_at.refusal(self, rt, {"resourceType": rtype, "id": rid, **whole}):
                raise Invalid(why)
            if limit := w.get("limit"):
                if not self.limited_as_made(rt):
                    raise Invalid(f"only a space may say who sees it: {schema.a_an(schema.mid_sentence(rt.label))} is not one that can")
                if gone := [g for g in limit if not self._role_known(g)]:
                    raise Invalid("; ".join(f"there is no group {g!r}" for g in gone))
                if self._space_called(whole.get("name")):   # the organization's own: not touched, and not doubled
                    now["waiting"] = NAME_TAKEN
                    self._note_shipped(row, now)
                    return "waiting"
                whole = {**self.space_defaults(rt.id, whole), **whole}   # (the organization's specifications, which no file of a part can name)
            self.create_record(NOVA, rtype, {**whole, "id": rid}, cause=cause, as_it_was=True,   # (what is asked on the way there was looked at just now)
                               limited_to=limit)
            rec = self.records.read(rtype, rid)
            now.update(took=text, added=added, content=self._said_by_record(rt, rec), aside=None, limited=None)
            self._ship_limit(rt, ref, now, cause)
            self._note_shipped(row, now)
            return "made"
        if now["aside"]:   # put aside with its module, which is back
            if (self.deleted_mark(rec) or {}).get("by") == NOVA["id"]:
                self._shipped_back(rt, ref, rec, w["module"], cause)
                rec = self.records.read(rtype, rid)
            now["aside"] = None
        if self.is_gone(rec, rt):
            return self._note_shipped(row, now)   # deleted here: it stays so, and has the newer text to offer once restored
        says = self._said_by_record(rt, rec)
        own = says
        for rows in now["added"].values():
            own = without_rows(own, rows)
        same_here = now["content"] is not None and canonical(says) == canonical(self._but_groups(rt, now["content"]))
        fresh = same_here and self._newer(rt, now)
        made = now["limited"]
        relimited = now["content"] is not None and self._ship_limit(rt, ref, now, cause)
        before = str((rec.get("meta") or {}).get("versionId", ""))
        if fresh:
            after = {**{k: None for k in now["took"] or {}}, **self._with_added(text, added)}
        elif canonical(added) != canonical(now["added"]):
            after = {**{k: None for k in own if k not in says}, **{k: None for rows in now["added"].values() for k in rows},
                     **self._with_added(own, added)}
        else:
            if relimited:   # its text is the same, and its file says another group may see it
                now["before"] = {"version": before, "of": w["version"], "wrote": before, "took": now["took"], "limited": made}
            self._note_shipped(row, now)
            return "updated" if relimited else None
        after = self._where_it_stands(rt, rec, after)
        self.update_record(NOVA, ref, after, cause=cause, comment=f"From {self._ships_words(w['module'])}, version {w['version']}",
                           wrote={"shipped": w["module"], "version": w["version"]})
        rec = self.records.read(rtype, rid)
        now["added"] = added
        if fresh:
            now.update(took=text, before={"version": before, "of": w["version"], "wrote": rec["meta"]["versionId"], "took": now["took"]})
        if relimited:
            now["before"] = {**(now["before"] if fresh else {"version": before, "of": w["version"], "wrote": rec["meta"]["versionId"], "took": now["took"]}), "limited": made}
        if same_here:
            now["content"] = self._said_by_record(rt, rec)
        self._note_shipped(row, now)
        return "updated"

    def _space_called(self, name) -> bool:
        """Whether a space of any type is called ``name``, however it is written, whoever may see it."""
        fold = lambda v: " ".join(str(v or "").split()).casefold()   # noqa: E731
        return bool(fold(name)) and any(fold(r.get("name")) == fold(name) and not self.is_gone(r)
                                        for t in self.space_types() for r in self.records.search(t, limit=None))

    def _private_words(self, m, groups: list[str]) -> str:
        """Who a space that the part ``m`` ships will be open to, by the names of the groups, those it brings among them."""
        names = {g["id"]: g["name"] for g in [*self.roles(), *m.needs_groups, *m.roles]}
        return f"made private: only {', '.join(f'{names.get(g, g)} ({g})' for g in groups)} may open it"

    def shipped_space_is(self, mid: str, ref: str) -> bool:
        """Whether ``ref`` is a space that the part ``mid``, as in force, ships with a limit, and that was made here from its files."""
        part = dict(self._shipping_parts()).get(mid)
        row = self.db.shipped_records.get(ref)
        if not (part and ref in part.record_limits and row and row["content"] is not None and not row["aside"]):
            return False
        rec = self.records.read(*ref.split("/", 1))
        return rec is not None and not self.is_gone(rec)

    def _newer(self, rt, row: dict) -> bool:
        """Whether the part's file says something else than the text that was taken of it (whom a view is for is beside its text)."""
        return canonical(self._but_groups(rt, row["text"])) != canonical(self._but_groups(rt, row["took"]))

    def _changed_here(self, rt, ref: str, rec: dict, row: dict) -> bool:
        """Whether somebody here changed a record a part ships, or who may see it, where it is a view."""
        return canonical(self._said_by_record(rt, rec)) != canonical(self._but_groups(rt, row["content"])) or rt.is_a(schema.VIEW_BASE) and self._limited_here(ref, row)

    @staticmethod
    def _with_added(text: dict, added: dict) -> dict:
        for rows in added.values():
            text = with_rows(text, rows)
        return text

    def _note_shipped(self, row: dict | None, now: dict) -> None:
        if row is None or {k: v for k, v in row.items() if k != "at"} != {k: v for k, v in now.items() if k != "at"}:
            self.db.shipped_records.replace({**now, "at": utcnow()})

    def _unship(self, ref: str, row: dict, removed: str, cause: int | None) -> str | None:
        """A record its module ships no more: the module was removed or the organization leaves the record out (``removed``: why, in
        words), or its new version is without it (""): then one that was changed here stays."""
        from .hub import Invalid
        rtype, rid = ref.split("/", 1)
        rt, rec = self.record_type(rtype), self.records.read(rtype, rid)
        if rt is None or rec is None or self.is_gone(rec, rt):
            if not removed and rt is not None:
                self.db.shipped_records.delete({"_id": ref})
            return None   # (its type left with the module, and its records stay to be read; or it was deleted here)
        if row["content"] is None or not removed and self._changed_here(rt, ref, rec, row):   # (None: nothing of the module's was written in it)
            self.db.shipped_records.delete({"_id": ref})   # changed here: the organization's own from now on
            return None
        why = removed or f"{self._ships_words(row['module']).capitalize()} no longer has it"
        try:
            self._check_deletable(NOVA, rt, ref, rec)
        except Invalid:   # something is kept in it, or work is open on it: it stays, as the organization's own
            self.db.shipped_records.delete({"_id": ref})
            return None
        self.records.set_deleted(rtype, rid, {"at": utcnow(), "by": NOVA["id"], "why": why})
        self._out_of_indexes(ref)
        self.track.append(NOVA, "record.deleted", ref, cause=cause, data={"why": why, "version": (rec.get("meta") or {}).get("versionId"),
                                                                          "shipped": row["module"]})
        self._note_shipped(row, {**row, "aside": why, "waiting": None})
        return "aside"

    def _shipped_back(self, rt, ref: str, rec: dict, module: str, cause: int | None) -> None:
        """The undoing of ``_unship``, by Nova: the record is in the lists again."""
        self._check_restorable(NOVA, rt, rec)
        said = self.deleted_said(rec, rt)
        self.records.set_deleted(*ref.split("/", 1), None)
        rec = self.records.read(*ref.split("/", 1))
        self._back_in_indexes(rt, rec)
        self.track.append(NOVA, "record.restored", ref, cause=cause, data={
            "why": f"{self._ships_words(module).capitalize()} is back", "deleted_by": said["by"], "deleted_at": said["at"],
            "deleted_because": said["why"]})

    def shipped_after(self, cause: int | None = None) -> None:
        """``keep_shipped`` after something else was done: what was done stands when it fails, and it is tried again at the next
        approval or start."""
        if self.db.in_transaction():
            return
        try:
            self.keep_shipped(cause=cause)
        except Exception as exc:  # noqa: BLE001
            self.track.append(NOVA, "organization.records_failed", f"organization:{(self.pack.organization or {}).get('id', self.pack.id)}",
                              data={"error": str(exc)[:500]})

    # ------------------------------------------------------------------ what a module's page and a record's page say
    def shipped_plan(self, m, mid: str | None = None) -> list[str]:
        """What putting the module ``m`` (as read from its files; the organization's overlay: ``mid`` "") in force does to the records it
        ships, a line for each that something happens to. For a view with whom it is for from then on, when that changes: whoever
        reviews the version approves that with it."""
        out = []
        rows = {r["_id"]: r for r in self.db.shipped_records.find({"module": m.id if mid is None else mid})}
        ships = {**m.record_sources, **self._view_files(m)}
        for ref, text in sorted(ships.items()):
            row, (_, rec) = rows.get(ref), self.resolve_record(ref)
            rt = self.record_type(ref.split("/", 1)[0])
            if rec is None or row is None:
                made = "made"
                if rec is None and (limit := m.record_limits.get(ref)):
                    made = f"not made: {NAME_TAKEN.partition(': ')[0]}, and it is left alone" if self._space_called(text.get("name")) \
                        else self._private_words(m, limit)
                out.append(f"{ref}: " + (made if rec is None else "there already: it stays, and is offered the module's text"))
            elif self.is_gone(rec):
                if row["aside"]:
                    out.append(f"{ref}: put back")
            elif canonical(text) != canonical(row["text"]):
                mine = rt is not None and canonical(self._said_by_record(rt, rec)) != canonical(self._but_groups(rt, row["content"]))
                newer = rt is None or self._newer(rt, {**row, "text": text})
                out.append(f"{ref}: " + ("takes the new text" if not mine else "changed here: it stays" + (", and is offered the new text" if newer else ""))
                           + (self._view_for_words(rt, row, text) if row["content"] is not None else ""))
        for ref, row in sorted(rows.items()):
            rt, rec = self.record_type(ref.split("/", 1)[0]), self.records.read(*ref.split("/", 1))
            if ref not in ships and rt is not None and rec is not None and not self.is_gone(rec, rt):
                mine = self._changed_here(rt, ref, rec, row)
                out.append(f"{ref}: no longer in it: " + ("changed here, so it stays as the organization's own" if mine else "put aside"))
        return out

    def shipped_refused(self, m, coming: list, *, upgrade: bool = True) -> tuple[list[str], list[str]]:
        """The records that the part ``m`` (as read from its files) would bring in and that may not begin as their files say, each with
        why: those that keep the part out, and those an upgrade goes on without, for only what the organization changed itself asks for
        more than the files say (an install, ``upgrade`` False, brings all of a part or none of it). ``coming``: its definitions that
        come into force with it, ``(kind, id, source)`` each."""
        new = {ref: data for ref, data in m.record_sources.items() if self.resolve_record(ref)[1] is None}
        why = self._begin_refused(new, coming) if new else {}
        known = self.role_ids() | {g["id"] for g in (*m.needs_groups, *m.roles)}
        no_group = {ref: "; ".join(f"there is no group {g!r}" for g in gone) for ref, limit in m.record_limits.items()
                    if ref in new and (gone := [g for g in limit if g not in known])}
        own = set(why) - set(self._begin_refused({ref: new[ref] for ref in why}, self._as_parts_say(m), own_choice=False)) if why and upgrade else set()
        return [f"{ref}: {w}" for ref, w in {**why, **no_group}.items() if ref not in own or ref in no_group], \
            [f"{ref}: {w}" for ref, w in why.items() if ref in own and ref not in no_group]

    def _begin_refused(self, records: dict, texts: list, **how) -> dict[str, str]:
        """``{reference: why}`` of those of ``records`` that may not begin as they say, were these definitions in force."""
        out = {}
        with self._as_if_in_force(texts):
            for ref, data in sorted(records.items()):
                rtype, rid = ref.split("/", 1)
                try:
                    rt = self.record_type(rtype)
                    if rt is None or rt.id in self.types_not_automated() or rt.id in specifications.KINDS:   # (refused where it is written)
                        continue
                    why = begins_at.refusal(self, rt, {"resourceType": rt.id, "id": rid, **data}, **how)
                except (DefinitionError, ValueError):   # it builds on something that is not here: that is said by itself, and keeps it out
                    continue
                if why:
                    out[ref] = why
        return out

    def _as_parts_say(self, m) -> list[tuple[str, str, str]]:
        """The types, workflows and gates without what the organization changed itself, ``(kind, id, source)`` each: those of ``m`` as its
        files have them, every other one as a part last put it into force."""
        kinds = ("type", "workflow", "gate")
        out = {(k, d): src for k, d, src in self._module_definitions(m) if k in kinds and (k, d) not in m.extensions}
        for kind in kinds:
            table, col = self.KINDS[kind]
            for did in self.db[table].distinct(col, {"module": {"$nin": ["", None]}}):
                row, src = self._active_row(kind, did), self._text_last_shipped(kind, did, None)
                if (kind, did) not in out and row is not None and src is not None and src != row["source"]:
                    out[kind, did] = src
        return [(kind, did, src) for (kind, did), src in out.items()]

    def overlay_records_refused(self, p) -> tuple[list[str], list[str]]:
        """``shipped_refused`` of the organization's own overlay ``p``."""
        return self.shipped_refused(p, self._comes_with(p, self.overlay_plan(p))) if p.record_sources else ([], [])

    def _say_left_out(self, out: dict) -> None:
        """In what a change to the parts gives back, by each part it put into force: ``records_left_out``, the records it ships that could
        not be written, ``"reference: why"`` each."""
        for part in [out, *(out.get("modules") or []), out.get("overlay") or {}, *(out.get("connectors") or [])]:
            of = part.get("module") or part.get("connector") or ("" if "pack" in part else None)
            said = [f"{ref}: {why}" for x in [of, *(part.get("along") or [])] for ref, why in self.shipped_waiting(x)] if of is not None else []
            if said:
                part["records_left_out"] = said

    def _comes_with(self, m, plan: dict) -> list:
        """The definitions of ``m`` that come into force with it, by what ``plan`` says becomes of each (``module_plan``, ``overlay_plan``)."""
        comes = {x for k in ("new", "changed", "remarked") for x in plan.get(k, ())}
        return [d for d in self._module_definitions(m) if f"{d[0]} {d[1]}" in comes]

    @staticmethod
    def _check_shipped(m, refused: list[str]) -> None:
        """Nobody signs for a part whose records cannot begin as its files say (``shipped_refused``)."""
        from .hub import Invalid
        if refused:
            raise Invalid(f"{m.organization.get('name', m.id)}, version {m.version}, brings records that cannot begin as their files say", refused)

    def shipped_waiting(self, module: str | None = None) -> list[tuple[str, str]]:
        """``[(reference, why)]`` of the records of this part (None: of every one) that could not be written yet."""
        return [(r["_id"], r["waiting"]) for r in self.db.shipped_records.find({"waiting": {"$ne": None}, **({} if module is None else {"module": module})},
                                                                               sort=[("_id", 1)])]

    def shipped_from(self, ref: str) -> dict | None:
        """``{"module", "version"}`` of the part whose files a record came from, None for one made here."""
        row = self.db.shipped_records.get(ref)
        return {"module": row["module"], "version": row["version"]} if row and row["text"] is not None else None

    def shipped_offer(self, ref: str) -> dict | None:
        """The newer text of the part that ships the record, which was changed here and so did not take it: ``{"module", "version",
        "data", "for"}`` (``data``: the fields as the record would have them, None for one it would lose; ``for``: the groups a view would then be for,
        none where that stays), or None."""
        row = self.db.shipped_records.get(ref)
        if not row or row["aside"] or row["text"] is None or canonical(row["text"]) == canonical(row["took"]):
            return None
        rec = self.records.read(*ref.split("/", 1))
        if rec is None or self.is_gone(rec) or not self._newer(self._type(rec["resourceType"]), row):
            return None
        data = {**{k: None for k in row["took"] or {}}, **self._with_added(row["text"], row["added"])}
        rt = self._type(rec["resourceType"])
        return {"module": row["module"], "version": row["version"], "data": self._where_it_stands(rt, rec, data), "for": self._offered_for(rt, ref, row)}

    def take_shipped(self, member: dict, ref: str, expected_version: str | None = None) -> dict:
        """Someone who may edit the record takes the text its module offers, in place of what was changed here."""
        from .hub import Invalid
        with self.db:
            self.read_record(member, ref)   # (whether there is a newer text is nothing to tell who may not read it)
            offer = self.shipped_offer(ref)
            if offer is None:
                raise Invalid("there is no newer text to take")
            out = self.update_record(member, ref, offer["data"], expected_version=expected_version,
                                     comment=f"Took version {offer['version']} of {self._ships_words(offer['module'])}")
            row, rec = self.db.shipped_records.get(ref), self.records.read(*ref.split("/", 1))
            now = {**row, "took": row["text"], "content": self._said_by_record(rt := self._type(rec["resourceType"]), rec)}
            self._take_shipped_limit(member, rt, ref, now)
            self._note_shipped(row, now)
        return out

    def keep_ours(self, member: dict, ref: str) -> None:
        """Someone who may edit the record keeps it as it was changed here: this text of the module is not offered again."""
        from .hub import Denied, Invalid
        with self.db:
            rec, offer = self.read_record(member, ref, raw=True), self.shipped_offer(ref)
            rt = self.type_for(self._type(rec["resourceType"]), rec)
            if not self.listed(member, "edit", rec):   # (a view: by its own answer)
                self.require_writer(member, rec, f"write {self.records_words(rt.id)}")
            if why := self.edit_by_refusal(member, rt, ref, rec):
                raise Denied(why)
            if offer is None:
                raise Invalid("there is no newer text to keep yours over")
            row = self.db.shipped_records.get(ref)
            self._note_shipped(row, {**row, "took": row["text"]})
            self.track.append(member, "record.kept_ours", ref, data={"module": offer["module"], "version": offer["version"]})

    # ------------------------------------------------------------------ going back
    def _roll_back_shipped(self, name: str, version: str, cause: int | None) -> list[str]:
        """The records the module's upgrade to ``version`` wrote, and nobody changed since, say again what they said before it."""
        out = []
        for row in self.db.shipped_records.find({"module": name}, sort=[("_id", 1)]):
            ref, was = row["_id"], row["before"] or {}
            rec = self.records.read(*ref.split("/", 1))
            if was.get("of") != version or rec is None or self.is_gone(rec) or rec["meta"]["versionId"] != was["wrote"]:
                continue
            old = self.db.record_versions.get(f"{ref}@{was['version']}")
            rt = self.record_type(ref.split("/", 1)[0])
            if old is None or rt is None:
                continue
            says, back = self._said_by_record(rt, old["data"]), f"Back to what it said before version {version} of the {name} module"
            if canonical(says) != canonical(self._said_by_record(rt, rec)):
                self.update_record(NOVA, ref, {**{k: None for k in self._said_by_record(rt, rec)}, **says}, cause=cause, comment=back)
            now = {**row, "took": was["took"], "before": None}   # (the text it went back from is offered)
            if "limited" in was and not self._limited_here(ref, row):
                self._limit_as_shipped(ref, now, was["limited"], back, cause)
                now["limited"] = {"for": (was["limited"] or {}).get("for") or [], "people": [], "groups": []}   # (somebody's choice from here on)
            self._note_shipped(row, now)
            out.append(ref)
        return out
