"""A module (or connector) renames one of its record types in an upgrade, and its records are kept.

``replaces_types = { NewType = "OldType" }`` in the module's ``[module]`` (a connector's ``[connector]``) says that the
records of ``OldType`` an older version left are ``NewType`` records from this version on. The upgrade turns each one
into the other in place: the same record id, the same key and number, the same links, versions and track, a sealed
record as well (retyping is not editing: nothing the record says changes, so nothing is signed again). One
``record.retyped`` event is written for each record, naming the ref it had.

What named the old type is rewritten where it stands now: the record rows, their versions, links, titles, mentions,
follows, live editing sessions, the document index, the work still under way and the runs that name them, the
saved filters of members, a numbering series, the code a key counter is held by. What is history stays as it was (the
track's events, the earlier versions of the records that pointed at them) and keeps resolving: ``renamed_type`` and
``refs_of`` read it back, a record read by the ref it had is found, and a signature a person gave covers the record
as before (``_own_digest`` reads the old id).

The core names no type here: the pairs come from the module's own text, and are kept (``type_renames``) so a later
read of an old ref, and a second rename of the same type, find their way.

A type of Nova's own whose records become those of the types under it (``Hub.split_types``: a ``Member``'s are a person's, an agent's or
a service's) goes the same way, each record to the type of its own (``split_type``). The type stays and takes in those under it, so naming it
means what it did, and a ref by its name finds the record in the family (``Hub.resolve_ref``)."""

from __future__ import annotations

import re
import threading
from contextlib import contextmanager

from . import schema
from .store import utcnow


def _swap_fn(renames: dict[str, str], *, anywhere: bool = False):
    """A function that rewrites the refs in a value: a string that is (or, with ``anywhere``, holds) ``Old/id`` becomes
    ``New/id``, in every dict and list under it. A string of free text that merely starts with the type's id is left
    alone: the id, a slash and then no space."""
    if not renames:
        return lambda v: v
    if anywhere:
        rx = re.compile(r"(?<![A-Za-z0-9_])(" + "|".join(map(re.escape, sorted(renames, key=len, reverse=True))) + r")/")
    else:
        rx = re.compile(r"\A(" + "|".join(map(re.escape, sorted(renames, key=len, reverse=True))) + r")/(?=\S+\Z)")

    def swap(v):
        if isinstance(v, str):
            return rx.sub(lambda m: renames[m.group(1)] + "/", v, count=0 if anywhere else 1) if "/" in v else v
        if isinstance(v, dict):
            return {k: swap(x) for k, x in v.items()}
        if isinstance(v, list):
            return [swap(x) for x in v]
        return v
    return swap


def _split_fn(old: str, into: dict[str, str], *, anywhere: bool = False):
    """The same for a type whose records became those of several others: ``into`` says which, by the record's id. A ref to a record it does not
    know is left as it is."""
    rx = re.compile((r"(?<![A-Za-z0-9_])" if anywhere else r"\A") + re.escape(old) + r"/([\w.-]*\w)" + ("" if anywhere else r"(?=\S*\Z)"))

    def swap(v):
        if isinstance(v, str):
            return rx.sub(lambda m: f"{into[m.group(1)]}/{m.group(1)}" if m.group(1) in into else m.group(0), v) if old in v else v
        if isinstance(v, dict):
            return {k: swap(x) for k, x in v.items()}
        if isinstance(v, list):
            return [swap(x) for x in v]
        return v
    return swap


def _parts(rows: list, n: int = 500) -> list[list]:
    """The rows in parts of ``n``, each asked for or written in one go: an organization has thousands, and one transaction a minute."""
    return [rows[i:i + n] for i in range(0, len(rows), n)]


def _put_anew(coll, rows: list[tuple[str, dict]]) -> None:
    """Each document in place of the one that had the id beside it (its own ``_id`` may be another)."""
    for some in _parts(rows):
        coll.delete({"_id": {"$in": [was for was, _ in some]}})
        coll.insert_many([doc for _, doc in some])


class RetypeMixin:
    RENAMES = "type_renames"  # setting: {a type id an older version had: the id it has now}
    SCHEME_RENAMES = "scheme_renames"  # setting: the same for a scheme a module handed over with a type (``nova/type_handover.py``)
    BORN_AS = "type_renames_born"  # setting: the records that had a type's id before an older one became it: never known by the older

    def type_renames(self) -> dict[str, str]:
        """The record type ids that were renamed here, each with the id it has now."""
        return self._worked_out(("type renames",), lambda: dict(self.db.get_setting(self.RENAMES) or {}))

    def renamed_type(self, tid: str) -> str:
        """The id a record type has now: ``tid`` itself unless a module renamed it."""
        return self.type_renames().get(tid, tid)

    def scheme_renames(self) -> dict[str, str]:
        """The same for the schemes that were handed over with a type."""
        return self._worked_out(("scheme renames",), lambda: dict(self.db.get_setting(self.SCHEME_RENAMES) or {}))

    def renamed_scheme(self, sid: str) -> str:
        """The id a scheme has now: ``sid`` itself unless it was handed over with a type."""
        return self.scheme_renames().get(sid, sid)

    def _not_renamed_away(self, tids) -> None:
        """Refuses to define a type anew under an id whose records became another type's: that id means the other type, everywhere."""
        from .hub import Invalid
        gone = [f"{t} is what {self.renamed_type(t)} was called here: its records are {self.renamed_type(t)} records now, and the old "
                f"name still leads to them" for t in tids if self.renamed_type(t) != t]
        if gone:
            raise Invalid("a record type cannot be defined under a name another one had", gone)

    def former_types(self, tid: str) -> list[str]:
        """The ids a record type had before it was renamed, oldest first, and that of the type its records were of before they became its own."""
        return [*(o for o, n in self.type_renames().items() if n == tid), *(o for o, kinds in self.split_types().items() if tid in kinds)]

    def types_called(self, text: str) -> list:
        """The record types ``text`` names, in any case, the best first: by its id, then by its label or its plural (the organization's own
        before a module's, and Nova's of the members last), and then by what a type was called before an upgrade renamed it. So what somebody wrote in a query or a condition
        goes on meaning the same type when an upgrade renames that, or brings another of the same name."""
        low, types = text.strip().lower(), self.record_types()
        words = [t for t, rt in types.items() if low in (str(rt.label).lower(), str(rt.plural).lower())]
        if len(words) > 1:
            words.sort(key=lambda t: (t in self.types_of_members(), bool(self._owner_of("type", t))))
        found = [*(t for t in types if low == t.lower()), *words, self._former_words().get(low)]
        return [types[t] for t in dict.fromkeys(found) if t in types]

    def _former_words(self) -> dict[str, str]:
        """What each renamed type was called, in small letters (its id, its label and its plural when it was renamed), with the id it has
        now."""
        def work():
            out: dict[str, str] = {}
            for old, new in self.type_renames().items():
                row = self.db.type_versions.find_one({"type_id": old, "status": "retired"}, sort=[("version", -1)], fields=["version"])
                rt = self._def_get("type", old, row["version"]) if row else None
                for word in (old, *((rt.label, rt.plural) if rt else ())):
                    out.setdefault(str(word).lower(), self.renamed_type(new))
            return out
        return self._worked_out(("former type words",), work)

    def refs_of(self, ref: str) -> list[str]:
        """The refs a record has had: itself, then the ones from before its type was renamed, then the ones it had
        before its kind was changed (``Hub.change_kind``: the same id under another type, each change on the track
        naming the ref it came from). A query of the track by a record asks for all of them."""
        if "/" not in (ref or ""):
            return [ref]
        t, rid = ref.split("/", 1)
        names = [ref, *(f"{o}/{rid}" for o in self.former_types(t))]
        changes = self._kind_changes()
        if not changes:  # no record's kind was ever changed: nothing more to look up (the usual case, asked per record)
            return names
        frontier = list(names)
        while frontier and len(names) < 32:  # a kind changed, and again: each change names where it came from
            came, frontier = [o for n in frontier for o in changes.get(n, [])], []
            for old in came:
                if old not in names:
                    names.append(old)
                    frontier.append(old)
        return names

    def row_of(self, ref: str) -> dict | None:
        """The stored row of the record that has the ref ``ref``, or had it (``refs_of``, the other way round): before its type was
        renamed, or its kind changed."""
        t, _, rid = ref.partition("/")
        row, now = self.db.records.get(ref), f"{self.renamed_type(t)}/{rid}"
        if row is None and now != ref:
            row = self.db.records.get(now)
        for kind in self.split_types().get(t, ()) if row is None else ():
            row = row or self.db.records.get(f"{kind}/{rid}")
        if row is None and rid:   # (a changed kind keeps the id: few rows are looked at)
            row = next((got for new in self._kind_changes() if new.partition("/")[2] == rid and ref in self.refs_of(new)
                        and (got := self.db.records.get(new)) is not None), None)
        return row

    def _kind_scope(self):
        """This thread's memo of the kind changes: ``[depth, the map or None]``."""
        local = self.__dict__.get("_kind_local")
        if local is None:
            local = self.__dict__.setdefault("_kind_local", threading.local())
        if not hasattr(local, "scope"):
            local.scope = [0, None]
        return local.scope

    @contextmanager
    def kind_changes_kept(self):
        """One look at the track's kind changes for everything asked inside (a request, a batch of records): ``refs_of``
        is asked for each record a page lists, and one query serves them all. Nothing is kept past it, nor between
        threads, so a kind changed by another process is seen by the next request."""
        scope = self._kind_scope()
        scope[0] += 1
        try:
            yield
        finally:
            scope[0] -= 1
            if scope[0] == 0:
                scope[1] = None

    def _kind_changes(self) -> dict[str, list[str]]:
        """``{the ref a record has now: the refs it came from}``, one for each kind change on the track
        (``Hub.change_kind``). Read from the track each time it is asked, except inside ``kind_changes_kept`` (one
        request, or one batch of records), where it is read once."""
        scope = self._kind_scope()
        if scope[0] and scope[1] is not None:
            return scope[1]
        seen: dict[str, list[str]] = {}
        for ev in self.db.events.find({"action": "record.converted", "data.kind_change": True},
                                      fields=["subject", "data.from"]):
            old = (ev.get("data") or {}).get("from")
            if old and old not in seen.setdefault(ev["subject"], []):
                seen[ev["subject"]].append(old)
        if scope[0]:
            scope[1] = seen
        return seen

    def _forget_kind_changes(self) -> None:
        """Called once a kind change is committed: what a memo of this thread read before it is read again."""
        self._kind_scope()[1] = None

    def _first_named(self, v):
        """A record's contents, or what a signature covers, with each renamed type read by the id it had first: a
        signature was hashed before the rename, and the record is as signed whatever its type is called now."""
        renames, back = self.type_renames(), {kind: old for old, kinds in self.split_types().items() for kind in kinds}
        if not renames and not back:
            return v
        for old, new in renames.items():
            back.setdefault(new, old)
        born = self._worked_out(("type renames born",), lambda: frozenset(self.db.get_setting(self.BORN_AS) or ()))
        older = _swap_fn(back)

        def swap(x):
            return x if x in born else older(x)

        def walk(x):
            if isinstance(x, dict):
                return {swap(k): (back.get(val, val) if k == "resourceType" and isinstance(val, str)
                                  and f"{val}/{x.get('id')}" not in born else walk(val)) for k, val in x.items()}
            if isinstance(x, list):
                return [walk(i) for i in x]
            return swap(x)
        return walk(v)

    def _forget_renames(self) -> None:
        for names in ("type renames", "scheme renames", "type renames born", "former type words"):
            self._defs.pop((names,), None)

    # ------------------------------------------------------------------ the upgrade
    def retype_records(self, actor: dict, renames: dict[str, str], cause: int | None = None) -> dict:
        """Turn every record of the old type ids in ``renames`` (``{new: old}``) into one of the new, in place. Returns
        ``{new id: how many records}``. Records of the same id under the new type are refused (an id is one record)."""
        todo = {new: old for new, old in renames.items() if self.db.records.exists({"type": old})}
        known = dict(self.type_renames())
        pairs = {old: new for new, old in renames.items()}
        counted: dict[str, int] = {}
        with self.db:
            # one name, all the way: A became B and now B is C, so A is C too
            for old, new in pairs.items():
                for k, v in list(known.items()):
                    if v == old:
                        known[k] = new
                known[old] = new
            self.db.set_setting(self.RENAMES, known)
            self._forget_renames()
            if not todo:
                self._rename_what_is_not_records(pairs)
                self._views_say_types(pairs)
                return counted
            swap_ref = _swap_fn({o: n for n, o in todo.items()})
            for new, old in sorted(todo.items()):
                counted[new] = self._retype_type(actor, new, old, swap_ref, cause)
            self._rename_what_is_not_records({o: n for n, o in todo.items()})
            self._views_say_types(pairs)   # (one may be of a type that has no record yet)
        return counted

    def _retype_type(self, actor: dict, new: str, old: str, swap, cause: int | None) -> int:
        moved: dict[str, str] = {}
        batch = 300
        while True:
            rows = self.db.records.find({"type": old}, limit=batch)
            if not rows:
                break
            for row in rows:
                rid = row["id"]
                old_ref, new_ref = f"{old}/{rid}", f"{new}/{rid}"
                if self.db.records.exists({"_id": new_ref}):
                    from .hub import Invalid
                    raise Invalid(f"there is {schema.a_an(new_ref)} already: {old_ref} cannot take its id")
                data = swap({**row["data"], "resourceType": new})
                fresh = {**swap({k: v for k, v in row.items() if k != "data"}), "_id": new_ref, "type": new, "data": data}
                if row.get("number_of") == old:
                    fresh["number_of"] = new
                index = getattr(self.records, "_indexed", None)
                if index is not None:
                    fresh.update(index(data))
                self.db.records.delete({"_id": old_ref})  # first: its key and number are unique
                self.db.records.insert(fresh)
                for v in self.db.record_versions.find({"type": old, "id": rid}):
                    self.db.record_versions.insert({
                        **swap({k: x for k, x in v.items() if k != "data"}), "_id": f"{new_ref}@{v['version']}",
                        "type": new, "data": swap({**v["data"], "resourceType": new})})
                    self.db.record_versions.delete({"_id": v["_id"]})
                moved[old_ref] = new_ref
                self._keys.pop(old_ref, None)
                key = (row.get("data") or {}).get("meta", {}).get("key")
                self.track.append(actor, "record.retyped", new_ref, cause=cause,
                                  data={"from": old_ref, **({"key": key} if key else {}),
                                        "summary": self.title_for_the_record(data)})
        self.repoint_work(moved)
        return len(moved)

    def split_type(self, actor: dict, old: str, into: dict[str, str], cause: int | None = None) -> dict[str, int]:
        """Turn each record of the type ``old`` into one of the type ``into`` says for its id, in place, as ``retype_records`` does, and what
        names it with it: ``{type: how many}``. In the caller's transaction. Many are written in one go, so that thousands take seconds."""
        swap, counted = _split_fn(old, into), {}
        with self.db:
            for some in _parts(sorted(into)):
                refs = [f"{old}/{rid}" for rid in some]
                rows = [r for r in self.db.records.get_many(refs) if r is not None]
                versions = self.db.record_versions.find({"type": old, "id": {"$in": [r["id"] for r in rows]}})
                self.db.records.delete({"_id": {"$in": [r["_id"] for r in rows]}})   # first: a key is unique
                self.db.record_versions.delete({"_id": {"$in": [v["_id"] for v in versions]}})
                index = getattr(self.records, "_indexed", None) or (lambda rec: {})
                self.db.records.insert_many([{**swap(r), "_id": f"{into[r['id']]}/{r['id']}", "type": into[r["id"]], "data": data, **index(data)}
                                             for r in rows for data in [swap({**r["data"], "resourceType": into[r["id"]]})]])
                self.db.record_versions.insert_many([
                    {**swap(v), "_id": f"{into[v['id']]}/{v['id']}@{v['version']}", "type": into[v["id"]],
                     "data": swap({**v["data"], "resourceType": into[v["id"]]})} for v in versions])
                for r in rows:
                    new, key = into[r["id"]], r.get("key")
                    self._keys.pop(r["_id"], None)
                    counted[new] = counted.get(new, 0) + 1
                    self.track.append(actor, "record.retyped", f"{new}/{r['id']}", cause=cause,
                                      data={"from": r["_id"], **({"key": key} if key else {}), "summary": self.title_for_the_record(r["data"])})
            self.repoint_work({f"{old}/{rid}": f"{t}/{rid}" for rid, t in into.items()})
            self._rename_what_is_not_records({}, old, into)
        return counted

    def _rename_what_is_not_records(self, pairs: dict[str, str], split: str = "", into: dict[str, str] | None = None) -> None:
        """Everything else that names the old ids: what points at a retyped record, the indexes beside the records, the
        runs, a member's saved filters, numbering series and key counters. ``split``: of a type whose records became those of several others,
        ``into`` by id; what names the type itself still means it."""
        if not pairs and not split:
            return
        db = self.db
        exact, anywhere = (_split_fn(split, into), _split_fn(split, into, anywhere=True)) if split else (_swap_fn(pairs), _swap_fn(pairs, anywhere=True))
        starts = "|".join(map(re.escape, pairs or [split]))
        rx = {"$regex": f"^({starts})/"}
        inside = {"$regex": f"(^|[^A-Za-z0-9_])({starts})/"}
        # the records and versions that point at a retyped one: the row as it stands, and the version it is at
        seen: set[tuple[str, str]] = set()
        for v in db.record_versions.find({"refs": rx}, fields=["type", "id"]):
            seen.add((v["type"], v["id"]))
        for x in db.links.find({"to_ref": rx}, fields=["from_ref"]):   # and one that was only moved there: a move makes no version
            seen.add(tuple(x["from_ref"].split("/", 1)))
        for some in _parts(sorted(seen)):
            rows = [r for r in db.records.get_many([f"{t}/{rid}" for t, rid in some]) if r is not None]   # (else one of the retyped records, already written anew)
            db.records.set_each({r["_id"]: new for r in rows
                                 if (new := {k: x for k, v in r.items() if k not in ("_id", "type", "key", "id") and (x := exact(v)) != v})})
            newest = db.record_versions.aggregate([
                {"$match": {"$or": [{"type": t, "id": {"$in": [r["id"] for r in rows if r["type"] == t]}} for t in sorted({r["type"] for r in rows})]}},
                {"$group": {"_id": {"type": "$type", "id": "$id"}, "at": {"$max": "$version"}}}]) if rows else []
            last = db.record_versions.get_many([f"{v['_id']['type']}/{v['_id']['id']}@{v['at']}" for v in newest])
            db.record_versions.set_each({v["_id"]: new for v in last
                                         if v and (new := {k: x for k in ("data", "refs") if (x := exact(v.get(k) or [])) != (v.get(k) or [])})})
        # the scope a row is in (``nova/reach.py``): a record deep in a folder names it nowhere else, and a scope of a type
        # that is not there reads as open
        for row in db.records.find({"scope": rx}, fields=["scope"]):
            db.records.set(row["_id"], {"scope": exact(row["scope"])})
        # and the limits it is under (``nova/limits.py``), on the renamed records and on what is under them
        for row in db.records.find({"$or": [{"limit": inside}, {"limit_above": rx}]}, fields=["limit", "limit_above"]):
            db.records.set(row["_id"], {k: anywhere(row[k]) for k in ("limit", "limit_above") if row.get(k)})
        # indexes and notes, kept by ref (or by a ref inside their id)
        for coll, fields in (("links", ("from_ref", "to_ref")), ("mention_names", ("from_ref",)), ("mentions", ("ref",)),
                             ("follows", ("ref",)), ("space_lists", ("space", "ref", "section")), ("office_drafts", ("ref",)), ("file_comments", ("ref",)), ("office_replies", ("ref",)),
                             ("live_sessions", ("ref",)),
                             ("live_comments", ("ref",)), ("shipped_records", ("_id",)), ("source_docs", ("ref",)), ("source_passages", ("ref",)),
                             ("portal_codes", ("record",)), ("portal_sessions", ("record",)),
                             ("live_ops", ("session",)), ("live_ended", ("_id",))):
            _put_anew(db[coll], [(row["_id"], {k: (anywhere(v) if isinstance(v, (str, list, dict)) else v) for k, v in row.items()})
                                 for row in db[coll].find({"$or": [{f: inside} for f in fields]})])
        now = lambda row, ref: pairs.get(row["type"]) or anywhere(ref).partition("/")[0]   # noqa: E731  (the type the record is of now)
        _put_anew(db.titles, [(row["_id"], {"_id": anywhere(row["_id"]), "type": now(row, row["_id"]), "key": row["key"]})
                              for row in db.titles.find({"type": {"$in": sorted(pairs or [split])}})])
        for some in _parts(db.mention_names.find({"type": {"$in": sorted(pairs or [split])}})):
            db.mention_names.set_each({row["_id"]: {"type": now(row, row["from_ref"])} for row in some})
        # runs (done ones too), and the work still going on
        for row in db.runs.find({"$or": [{"record": rx}, {"subject": rx}, {"refs": rx}]}):
            fixed = exact(row)
            if fixed != row:
                db.runs.replace(fixed)
        # a member's saved filters
        for m in db.members.find({"prefs.filters.type": {"$in": sorted(pairs)}}):
            prefs = dict(m.get("prefs") or {})
            prefs["filters"] = [{**f, "type": pairs.get(f.get("type"), f.get("type"))} for f in prefs.get("filters") or []]
            db.members.set(m["_id"], {"prefs": prefs})
        # numbering series ("number:<root type>:...") and the record that holds a key's code
        for row in db.counters.find({"_id": {"$regex": f"^number:({starts}):"}}) if pairs else ():   # (a series is its family's: a split leaves it)
            _, old, rest = row["_id"].split(":", 2)
            db.counters.delete({"_id": row["_id"]})
            db.counters.insert({**row, "_id": f"number:{pairs[old]}:{rest}"})
        for row in db.counters.find({"holder": rx}):
            db.counters.set(row["_id"], {"holder": exact(row["holder"])})
        walked = db.get_setting(self.WALKED) or {}
        if set(walked) & set(pairs):
            db.set_setting(self.WALKED, {pairs.get(k, k): v for k, v in walked.items()})
