"""Ownership declared on the type (``owner = "Project"``, ``owner = ["Space", "DocumentFolder"]``): which record owns a
record, up the chain to its root, and what follows the owner: the key (``key = { from = "owner" }``: the code of the
root owner, up the chain, starts the key: WEB-42 for a record three owners down from the record coded WEB), the
workflow (``workflow = { id = ..., from = "owner" }``: the one the nearest owner that lists some chooses), and the
records below an owner when it changes (a record moved to another owner, an owner choosing another workflow).

The schema makes the field (``owned_by``, required, a reference to the owner types) and the checks every write already
has refuse a record with no owner or one of another type; this file is what the hub does with the chain. No type is
named here: a module says what owns what."""
from __future__ import annotations

import re

from . import schema, shown as shownmod, specifications
from .definition_records import type_of
from .module_records import CONNECTOR_TYPE, MODULE_TYPE
from .natural import natural_key
from .setup_space import SETUP_REF, SETUP_TYPE, is_setup_type, kept_in
from .store import ASC


class Package:
    """The package a record is below: ``ref``, ``rt`` (its type), ``state`` and ``hold`` (``editable``, ``locked``,
    ``frozen`` or ``let_go``, from its type's ``[package]``). ``holder`` (who holds it: the assignee of the open work of
    a run about it, else its keeper, as a name) and ``contents`` (the refs below it that it governs) are read when asked."""
    __slots__ = ("ref", "rt", "state", "hold", "_hub")

    def __init__(self, hub, ref: str, rt, state, hold: str):
        self._hub, self.ref, self.rt, self.state, self.hold = hub, ref, rt, state, hold

    @property
    def governs(self) -> bool:
        """Whether it governs what is below it now (``Hub.package_governs``)."""
        return self._hub.package_governs(self.rt, self.state)

    @property
    def holder(self) -> str | None:
        return self._hub.package_holder(self)

    @property
    def contents(self) -> list[str]:
        return self._hub.package_contents(self.ref)

    def __repr__(self) -> str:
        return f"Package({self.ref}, {self.state}, {self.hold})"


MAX_PLACES = 20000    # the most places a walk down from one goes through (``places_under``)
MAX_OWNER_DEPTH = 16  # the longest chain of owners there is: one that would be longer is refused as it is written (``too_deep``)


def deep_words(rt) -> str:
    what = schema.a_an(schema.mid_sentence(rt.label))
    return f"{what[0].upper()}{what[1:]}, with what is under it, is kept at most {MAX_OWNER_DEPTH} levels deep: keep it higher up."


class OwnersMixin:
    """Walking the owners of a record. ``Hub`` is built on it."""

    def direct_owner(self, rec: dict | None, rt=None) -> str | None:
        """The record that owns ``rec`` (``Type/id``, as the record it names is stored), or None: its type has no owner,
        or it names none that exists. ``rt``: its type, for a record not made yet (it has no ``resourceType``)."""
        return self._owner_record(rec, rt)[0]

    def _owner_record(self, rec: dict | None, rt=None) -> tuple[str | None, dict | None]:
        """``direct_owner`` and the owner record itself, read once: ``(ref, record)``, or ``(None, None)``."""
        rt = rt or self.record_type_for_reading((rec or {}).get("resourceType") or "")
        if rt is None or not rt.owner:
            return None, None
        return self.resolve_record(schema.ref_of(schema.first(rec, rt.owner["path"])))

    def put_in_setup(self, rt, data: dict) -> dict:
        """``data``, of a record of a kind that is kept in Setup, with the place said: it is there without anyone choosing it. A record from
        before its kind was kept there says so from its next change on, so what was signed stays as it was."""
        if kept_in(rt, SETUP_TYPE) and self.setup_type() is not None and not schema.first(data, rt.owner["path"]):
            return schema.put(data, rt.owner["path"], {"reference": SETUP_REF})
        return data

    def place_problems(self, rt, record: dict, member: dict | None = None) -> list[str]:
        """Where a record that is kept in folders may be kept, asked of every write of it: one in a folder is owned by the
        folder, and one at the top of the tree by a space, or by what else its type may be kept in that is no folder of the
        tree. A package is kept in a space or a folder that is not below another package, and a folder moved below one holds none: a package holds documents and folders, never another package. The
        write already fills one from the other (``owner_follows_parent``), so only a disagreement reaches here, such as an
        owner given by hand that is not the folder it sits in. ``member``: whom the words are for (``package_told``)."""
        if not (rt.owner and rt.parent and not rt.part_of) or rt.parent == rt.owner["field"] \
                or not any(self.is_a(s, t) for s in self.space_types() for t in rt.owner["target"]) \
                or not all(self.is_a(t, "Folder") for t in rt.field(rt.parent)["target"]):
            return []
        owner = schema.ref_of(schema.first(record, rt.owner["path"])) or ""
        up = schema.ref_of(schema.first(record, rt.field(rt.parent)["path"])) or ""
        out = []
        if up:
            if owner != up:
                out.append("A document or folder in a folder is kept in it: change its folder, not only where it is kept.")
        elif (kept := self.record_type_for_reading(owner.split("/", 1)[0])) is not None and kept.id not in self.space_types() \
                and any(kept.is_a(t) for t in rt.field(rt.parent)["target"]):   # (an owner the tree can't name is no folder of it)
            out.append("A document or folder at the top is kept in a space: pick the space, or the folder it goes in.")
        if out or "/" not in owner:
            return out
        held_by = self.records.read(*owner.split("/", 1))
        if held_by is not None and self.is_gone(held_by):
            told = bool(member) and self.may_know_of(member, owner)
            return [f"{self.title(held_by) if told else 'The folder it is kept in'} was removed: keep it in another folder."]
        inside = self.package_of(record, rt, any_kind=True)
        if inside is None:
            return out
        if rt.package:
            return [f"{(rt.label or rt.id)} is not kept below {self._package_name(inside, member)}: a package holds documents and folders, "
                    f"never another template or document package. Keep it in a space or a folder outside it."]
        if rt.is_a("Folder") and record.get("id"):   # a folder moved below a package that holds one
            for r in self.owned_below(f"{rt.id}/{record['id']}"):
                below = self.record_type_for_reading(r.split("/", 1)[0])
                if below is not None and below.package:
                    told = bool(member) and self.may_know_of(member, r)
                    into = f"into {self._package_name(inside, member)}" if self.package_told(inside, member) else "there"
                    return [f"This folder holds {(self.key_of(r) or r) if told else 'a package'}, so it is not moved {into}: a "
                            f"package holds documents and folders, never another package."]
        return out

    def owner_follows_parent(self, rt, before: dict | None, data: dict) -> dict:
        """A type that is owned and in a tree, whose owner may be a record of the tree (``owner = ["Space",
        "DocumentFolder"]``, ``parent`` a page): a record under another of the tree sits in that record's tree and is owned by
        it, so the two are one record and naming one names the other. Under a record of the tree and no new owner: the
        owner is that record. Owned by a record of the tree and no new parent: it sits under it. Moved to an owner
        outside the tree (a space), it sits at the top. Both changed, or an owner and a parent given that disagree, is left
        as it is: the type's own check refuses what does not fit."""
        data = self.put_in_setup(rt, data)
        if not (rt.owner and rt.parent and not rt.part_of) or rt.parent == rt.owner["field"]:
            return data
        pf, op = rt.field(rt.parent), rt.owner["path"]
        pp = pf["path"]
        up_before = schema.ref_of(schema.first(before, pp)) if before else None
        own_before = schema.ref_of(schema.first(before, op)) if before else None
        up, own = schema.ref_of(schema.first(data, pp)), schema.ref_of(schema.first(data, op))

        def tree_kind(ref):  # whether the record is of a type that sits in this tree and may own this type
            ort = self.record_type_for_reading((ref or "").split("/", 1)[0])
            return ort is not None and any(ort.is_a(x) for x in pf["target"]) and any(ort.is_a(x) for x in rt.owner["target"])
        if up != up_before and own == own_before:
            if up and tree_kind(up):
                return schema.set_in(data, op.split("."), schema.first(data, pp))
        elif own != own_before and up == up_before:
            if own and tree_kind(own):
                return schema.set_in(data, pp.split("."), schema.first(data, op))
            if up_before and up_before == own_before:  # it sat under its old owner: it sits at the top of the new one
                return schema.set_in(data, pp.split("."), None)
        return data

    def owners_up(self, rec: dict | None, rt=None):
        """The owners of ``rec`` with each one's record, as ``owner_chain`` names them: ``(ref, record)``, the owner first
        and the root last, each record read once and only as far as the caller goes."""
        seen: set[str] = set()
        ref, owner = self._owner_record(rec, rt)
        while ref and ref not in seen and len(seen) < MAX_OWNER_DEPTH:
            seen.add(ref)
            yield ref, owner
            ref, owner = self._owner_record(owner)

    def owner_chain(self, rec: dict | None, rt=None) -> list[str]:
        """The records that own ``rec``, its owner first and the root last. It stops where a type has no owner, a record
        names none that exists, or an owner is met twice."""
        return [ref for ref, _ in self.owners_up(rec, rt)]

    def owner_scope(self, rec: dict | None, field: str | None, rt=None) -> tuple[str, dict, dict] | None:
        """(its ref, the record, its type) of the nearest owner up the chain whose type has the field ``field`` (the
        code a key starts with, the choice that lists workflows); the type's ``key_code`` field when ``field`` is None."""
        for ref, owner in self.owners_up(rec, rt):
            ort = self.record_type_for_reading(ref.split("/", 1)[0])
            if owner is not None and ort is not None and (ort.field(field) if field else ort.code_field):
                return ref, owner, ort
        return None

    def is_gone(self, rec: dict | None, rt=None) -> bool:
        """Whether ``rec`` is put aside: deleted (``meta.deleted``, ``Hub.delete_record``), or in a state its type's
        lifecycle puts a record aside in (``gone``: a draft discarded). Such a record is still a record (it opens by its
        link, its history shows), but trees, the navigator, outlines, a package's contents and what is counted of them
        leave it out."""
        if ((rec or {}).get("meta") or {}).get("deleted"):
            return True
        rt = rt or self.record_type_for_reading((rec or {}).get("resourceType") or "")
        lc = (rt.lifecycle if rt is not None else None) or {}
        return bool(lc.get("gone")) and schema.first(rec, lc["path"]) in lc["gone"]

    def owned_directly(self, ref: str) -> list[str]:
        """The records whose owner is ``ref`` (of the types that name an owner), by reference, in no order."""
        rt = self.record_type_for_reading(ref.split("/", 1)[0])
        names = [f"{t}/{ref.split('/', 1)[1]}" for t in dict.fromkeys([ref.split("/", 1)[0], *(rt.ancestors if rt else ())])]
        candidates: list[str] = []
        for row in self.db.links.find({"to_ref": {"$in": names}}):
            ft = row["from_ref"].split("/", 1)[0]
            frt = self.record_type_for_reading(ft)
            f = frt.field(frt.owner["field"]) if frt is not None and frt.owner else None
            if f is None or row["rel"] != f["rel"] or row["from_ref"] in candidates:
                continue
            candidates.append(row["from_ref"])
        got = self.records.read_many(candidates) if candidates else {}   # all the candidates in one read
        exists: bool | None = None
        out = []
        for cand in candidates:
            rec = got.get(cand)
            if rec is None:
                continue
            crt = self.record_type_for_reading(rec.get("resourceType") or "")
            named = schema.ref_of(schema.first(rec, crt.owner["path"])) if crt is not None and crt.owner else None
            if named == ref:   # it names ``ref`` as it is stored: it owns it when that record is there (read once)
                if exists is None:
                    exists = self.records.read(*ref.split("/", 1)) is not None
                if exists:
                    out.append(cand)
            elif self.direct_owner(rec) == ref:
                out.append(cand)
        return out

    def owned_by_any(self, refs) -> list[str]:
        """The records whose owner is one of ``refs``, by reference: :meth:`owned_directly` of many in a few queries, for a
        walk down a tree a level at a time."""
        of: dict[str, str] = {}   # each name an owner may be known by (its own type, and those above it): the owner
        for ref in refs:
            t, _, rid = ref.partition("/")
            rt = self.record_type_for_reading(t)
            of.update({f"{x}/{rid}": ref for x in dict.fromkeys([t, *(rt.ancestors if rt else ())])})
        names, found = sorted(of), {}
        for i in range(0, len(names), 1000):
            for row in self.db.links.find({"to_ref": {"$in": names[i:i + 1000]}}, fields=["from_ref", "to_ref", "rel"]):
                frt = self.record_type_for_reading(row["from_ref"].split("/", 1)[0])
                f = frt.field(frt.owner["field"]) if frt is not None and frt.owner else None
                if f is not None and row["rel"] == f["rel"]:
                    found.setdefault(row["from_ref"], of[row["to_ref"]])
        out = []
        for ref, rec in self.records.read_many(found).items():   # what it names now, not what a link remembers
            rt = self.record_type_for_reading(rec.get("resourceType") or "")
            named = schema.ref_of(schema.first(rec, rt.owner["path"])) if rt is not None and rt.owner else None
            if named in of:
                out.append(ref)
        return out

    def place_types(self, rt=None) -> list[str]:
        """The types a record of ``rt`` may be kept in, right there or further up (None: a record of any type)."""
        out: dict[str, None] = {}
        todo = [rt] if rt is not None else list(self.record_types().values())
        while todo:
            x = todo.pop(0)
            for t in self.concrete(x.owner["target"]) if x.owner else ():
                if t not in out:
                    out[t] = None
                    todo.append(self.record_type(t))
        return list(out)

    def places_under(self, member: dict, refs) -> frozenset[str] | None:
        """The places ``member`` may open at ``refs`` and anywhere below them: what is kept in one of these is anywhere under
        ``refs``. Each by every name an owner field may give it (its own type's, and those above it), so that a record is asked
        by its own field alone, in Python and in the database alike. It is walked a level at a time by the links, and only
        through records that may hold others: what lies in a place closed to the member, or put aside, is not found through it.
        Empty: none of ``refs`` is there for them; None: there are more than :data:`MAX_PLACES`."""
        owned = {t: rt.field(rt.owner["field"])["rel"] for t, rt in self.record_types().items() if rt.owner}
        held = {x for t in owned for x in self.record_type(t).owner["target"]}
        kinds = [t for t in owned if any(self.is_a(t, x) for x in held)]   # what is kept somewhere, and holds others itself
        layer = self._places_there(member, refs)
        seen = dict.fromkeys(layer)
        while layer and kinds:
            names, below = [n for r in layer for n in self._names_at(r)], {}
            for i in range(0, len(names), 1000):
                for row in self.db.links.find({"to_ref": {"$in": names[i:i + 1000]}, "rel": {"$in": sorted(set(owned.values()))},
                                               "from_ref": {"$regex": f"^({'|'.join(map(re.escape, kinds))})/"}}, fields=["from_ref", "rel"]):
                    if row["from_ref"] not in seen and row["rel"] == owned.get(row["from_ref"].partition("/")[0]):
                        below[row["from_ref"]] = None
            layer = self._places_open(member, below)
            seen.update(dict.fromkeys(layer))
            if len(seen) > MAX_PLACES:
                return None
        return frozenset(n for r in seen for n in self._names_at(r))

    def place_names(self, member: dict, refs) -> frozenset[str]:
        """The places among ``refs`` that ``member`` may open, by every name an owner field may give each."""
        return frozenset(n for r in self._places_there(member, refs) for n in self._names_at(r))

    def _places_there(self, member: dict, refs) -> list[str]:
        """Those of ``refs`` that are there and open to the member, each as the record it names is stored."""
        return self._places_open(member, dict.fromkeys(ref for ref, _ in map(self.resolve_record, refs) if ref))

    def _places_open(self, member: dict, refs) -> list[str]:
        from . import views_access
        shut = views_access.closed(self, member, refs) | self.gone_among(refs)
        return [r for r in refs if r not in shut]

    def _names_at(self, ref: str) -> list[str]:
        """A record's reference by its own type, and by each type above it: a field may name it by any."""
        t, _, rid = ref.partition("/")
        rt = self.record_type_for_reading(t)
        return [f"{x}/{rid}" for x in dict.fromkeys([t, *(rt.ancestors if rt else ())])]

    def open_under(self, ref: str) -> list[dict]:
        """The records under ``ref`` whose work is not finished (``finished``), at every level: what sits under it in its tree, what it
        owns, and what is under those. One that is deleted or put aside is not counted, nor is what is under it, nor one there is
        no work in (a type with no state in which the work is finished, a folder; a state that doesn't count, ``uncounted``): what is under that is. Asked for Nova itself, so it
        holds what a reader may not be told of."""
        seen, layer, out = {ref}, [ref], []
        for _ in range(MAX_OWNER_DEPTH):
            below = [r for r in dict.fromkeys([*self.owned_by_any(layer), *self.sitting_under(layer)]) if r not in seen]
            if not below:
                break
            seen.update(below)
            recs = [r for r in self.records.read_many(below).values() if not self.is_gone(r)]
            done = self.finished(recs)
            for r in recs:
                rt = self.record_type_for_reading(r["resourceType"])
                own = self.type_for(rt, r) if rt is not None and rt.stages else None
                if own is not None and own.stages.get("terminal") and own.counts(own.state_of(r)) and f"{r['resourceType']}/{r['id']}" not in done:
                    out.append(r)
            layer = [f"{r['resourceType']}/{r['id']}" for r in recs]
        return out

    def sitting_under(self, refs) -> list[str]:
        """The records whose place in their tree is under one of ``refs``, by reference: as ``owned_by_any``, by ``parent``."""
        of = {n for r in refs for n in self._names_at(r)}
        names, found = sorted(of), set()
        for i in range(0, len(names), 1000):
            for row in self.db.links.find({"to_ref": {"$in": names[i:i + 1000]}}, fields=["from_ref", "rel"]):
                rt = self.record_type_for_reading(row["from_ref"].split("/", 1)[0])
                f = rt.field(rt.parent) if rt is not None and rt.parent else None
                if f is not None and row["rel"] == (f["rel"] or rt.parent):
                    found.add(row["from_ref"])
        return [r for r, rec in self.records.read_many(found).items()
                if self.parent_of(self.record_type_for_reading(rec["resourceType"]), rec) in of]

    def held_by_patterns(self) -> list[str]:
        """The records held by a package that is only a pattern, which :meth:`without_patterns` leaves out of rows in hand:
        by reference, for a search that pages and counts in the database."""
        tops = [t for t, rt in self.package_types().items() if rt.package.get("pattern")]
        layer = [r["_id"] for r in self.db.records.find({"type": {"$in": tops}}, fields=["_id"])] if tops else []
        below: dict[str, None] = {}
        for _ in range(MAX_OWNER_DEPTH):
            layer = [r for r in self.owned_by_any(layer) if r not in below] if layer else []
            below.update(dict.fromkeys(layer))
            if not layer:
                break
        rows = list(self.records.read_many(below).values())
        kept = {id(r) for r in self.without_patterns(rows)}
        return [f"{r['resourceType']}/{r['id']}" for r in rows if id(r) not in kept]

    def places(self, me: dict | None = None):
        """An index of the places a record may be kept in (``nova/places.py``): read once, asked for paths, packages and why a
        place refuses a record. ``me``: the member whose reach the paths and the offer follow; None: everything."""
        from .places import Places
        return Places(self, me)

    def owned_below(self, ref: str) -> list[str]:
        """Every record under ``ref``, its own records and theirs, to the bottom, nearest first."""
        seen: set[str] = {ref}
        out: list[str] = []
        layer = [ref]
        for _ in range(MAX_OWNER_DEPTH):
            nxt = []
            for r in layer:
                for child in self.owned_directly(r):
                    if child not in seen:
                        seen.add(child)
                        nxt.append(child)
            out += nxt
            layer = nxt
            if not layer:
                break
        return out

    def levels_below(self, ref: str) -> int:
        """How many levels of records are under ``ref``: 0 when it holds none."""
        seen, layer = {ref}, [ref]
        for n in range(MAX_OWNER_DEPTH):
            layer = [r for r in self.owned_by_any(layer) if r not in seen]
            if not layer:
                return n
            seen.update(layer)
        return MAX_OWNER_DEPTH

    def too_deep(self, rt, rec: dict, ref: str | None = None) -> str:
        """Why ``rec`` is not kept where it says, in words, or "": its chain of owners, with what is under the record already made
        (``ref``), would be longer than a chain is read to (:data:`MAX_OWNER_DEPTH`). What is past that would be in no space:
        without its key, in none of its lists, and private to nobody."""
        chain = self.owner_chain(rec, rt)
        cut = len(chain) == MAX_OWNER_DEPTH and self._owner_record(self.records.read(*chain[-1].split("/", 1)))[0] is not None
        return deep_words(rt) if cut or ref and len(chain) + self.levels_below(ref) > MAX_OWNER_DEPTH else ""

    # ------------------------------------------------------------------ a package: a folder that governs what is below it
    def package_types(self) -> dict:
        """The record types that are packages (``[package]``), by id, those that were retired too: a package holds what is below it
        as it did."""
        return self._worked_out(("package types",), lambda: {t: rt for t, rt in self.record_types_for_reading().items() if rt.package})

    def _package_content_types(self) -> frozenset:
        """The types of the records some package governs when below it (a type under a contents type is one too)."""
        def work():
            held = {c for rt in self.package_types().values() for c in rt.package["contents"]}
            return frozenset(t for t, rt in self.record_types_for_reading().items() if any(rt.is_a(c) for c in held))
        return self._worked_out(("package content types",), work)

    def package_type_of(self, prt, rec: dict | None):
        """The package type ``prt`` as the package ``rec`` has it: with what the states of the workflow it follows do to what is
        below it (``Hub.type_for``)."""
        return self._on_run_version(self._as_followed(prt, rec), rec)

    @staticmethod
    def package_hold(prt, state) -> str:
        """The hold a package type, as the record has it, puts what is below it under when it is in ``state`` (none: where it
        begins). A state the workflow it is read by has, and says nothing of, leaves it ``editable``; a state it has not, ``locked``
        (``package_unsaid``)."""
        if OwnersMixin.package_unsaid(prt, state):
            return "locked"
        if state is None:
            state = prt.lifecycle.get("initial")
        return prt.package["hold"].get(state, "editable")

    @staticmethod
    def package_unsaid(prt, state) -> bool:
        """Whether nothing says what ``state`` does to what is below a package of this type: the workflow it is read by has no such
        state, or no workflow is in force for it."""
        return not prt.lifecycle or state is not None and state not in prt.states()

    @staticmethod
    def package_governs(prt, state) -> bool:
        """Whether a package of this type governs what is below it when it is in ``state``: the workflows of what it holds are
        suspended, and it alone moves them. It does in every state but one that lets go (``let_go``) and one in which they
        follow their own workflows while it is still being made (``own_workflows``)."""
        if state is None and prt.lifecycle:
            state = prt.lifecycle.get("initial")
        return OwnersMixin.package_hold(prt, state) != "let_go" and (OwnersMixin.package_unsaid(prt, state)
                                                                   or state not in prt.package["own_workflows"])

    def package_of(self, rec: dict | None, rt=None, *, any_kind: bool = False) -> Package | None:
        """The package ``rec`` is below, or None: the nearest record up its owner chain whose type has ``[package]``,
        when ``rec`` is of one of the types that package governs. ``rec`` need not be stored yet (a record being made or
        moved is read by the owner it names). A package itself is below none, unless ``any_kind`` (whatever the type, as
        the check that packages do not nest asks)."""
        if not self.package_types():
            return None
        rt = rt or self.record_type_for_reading((rec or {}).get("resourceType") or "")
        if rt is None or not rt.owner or (not any_kind and rt.id not in self._package_content_types()):
            return None
        for ref, owner in self.owners_up(rec, rt):
            prt = self.package_types().get((owner or {}).get("resourceType") or "")
            if prt is None:
                continue
            if not any_kind and not any(rt.is_a(c) for c in prt.package["contents"]):
                return None   # what it does not govern
            prt = self.package_type_of(prt, owner)
            state = schema.first(owner, prt.lifecycle["path"]) if prt.lifecycle else None
            return Package(self, ref, prt, state, self.package_hold(prt, state))
        return None

    def without_patterns(self, rows: list[dict]) -> list[dict]:
        """``rows`` without the records held by a package that is only a pattern (``package.pattern``): what such a
        package holds is its own content, to make others from, so a list or a view does not count it among the records
        in use."""
        if not any(rt.package.get("pattern") for rt in self.package_types().values()):
            return rows
        out = []
        self._warm_owners(r for r in rows if (r or {}).get("resourceType") in self._package_content_types())
        for r in rows:
            pk = self.package_of(r) if (r or {}).get("resourceType") in self._package_content_types() else None
            if pk is None or not pk.rt.package.get("pattern"):
                out.append(r)
        return out

    def _warm_owners(self, recs) -> None:
        """Read the owners of these records, and theirs up the chain, a level at a time in one query each (``Collection.get_many``),
        so the walk up each record's chain that follows (``owners_up``) is served from the memo, where there is one."""
        level = []
        for rec in recs:
            rt = self.record_type_for_reading((rec or {}).get("resourceType") or "")
            if rt is not None and rt.owner:
                ref = schema.ref_of(schema.first(rec, rt.owner["path"]))
                if ref:
                    level.append(ref)
        for _ in range(MAX_OWNER_DEPTH):
            level = list(dict.fromkeys(level))
            if not level:
                return
            rows = self.db.records.prefetch(level)
            if rows is None:  # nothing keeps what is read here: the walk reads each owner as it goes
                return
            level = []
            for row in rows:
                data = (row or {}).get("data")
                rt = self.record_type_for_reading((data or {}).get("resourceType") or "") if data else None
                if rt is not None and rt.owner:
                    ref = schema.ref_of(schema.first(data, rt.owner["path"]))
                    if ref:
                        level.append(ref)

    def owner_over_time(self, ref: str) -> list[tuple[str | None, dict, dict | None]]:
        """Which record owned the record ``ref``, over time, oldest first: ``(owner, since, until)``, each bound ``{"seq", "at"}``
        on the track (``since``: 0 and None for a record nothing says was made; ``until``: None while it still does). Read
        from the changes themselves, as a record moved to another place (``place``) has no version that says so."""
        found, rec = self.resolve_record(ref)
        rt = self.record_type_for_reading((found or "").split("/", 1)[0]) if found else None
        if rt is None or not rt.owner:
            return []
        since, out, gave = {"seq": 0, "at": None}, [], False
        for e in self.db.events.find({"subject": {"$in": self.refs_of(found)},
                                      "action": {"$in": ["record.created", "record.owner_changed", "record.moved"]}},
                                     sort=[("seq", ASC)], fields=["seq", "at", "action", "data.from", "data.to"]):
            here, data = {"seq": e["seq"], "at": e["at"]}, e.get("data") or {}
            if e["action"] == "record.created":
                if not since["seq"]:   # (a record made again under its id is the same one: its first making counts)
                    since = here
                continue
            out.append((owner if gave else data.get("from"), since, here))
            owner, since, gave = data.get("to"), here, True
        return [*out, (self.direct_owner(rec, rt), since, None)]

    def package_spans(self, ref: str) -> list[dict]:
        """Each package the record ``ref`` was below, from when to when, oldest first: ``{"package": its ref, "since", "until"}``,
        the bounds as ``owner_over_time`` gives them (an event of the track is inside when ``since.seq <= seq < until.seq``;
        ``until`` None: it is still there). Its own moves count and those of every folder above it, so a folder moved out of a
        package took what it holds with it then. Only packages that govern its type, as ``package_of`` says of today's."""
        rtype = ref.split("/", 1)[0]
        rt = self.record_type_for_reading(rtype) if self.package_types() else None
        if rt is None or not rt.owner or rt.id not in self._package_content_types():
            return []
        out: list[dict] = []

        def up(one: str, lo: dict, hi: dict | None, depth: int) -> None:
            for owner, since, until in self.owner_over_time(one):
                a = since if since["seq"] > lo["seq"] else lo
                b = until if hi is None or (until is not None and until["seq"] < hi["seq"]) else hi
                if owner is None or b is not None and b["seq"] <= a["seq"]:
                    continue
                owner = self.resolve_record(owner)[0]
                prt = self.package_types().get((owner or "").split("/", 1)[0])
                if prt is None:
                    if owner and depth < MAX_OWNER_DEPTH:
                        up(owner, a, b, depth + 1)
                elif any(rt.is_a(c) for c in prt.package["contents"]):
                    last = out[-1] if out else None
                    if last and last["package"] == owner and last["until"] and last["until"]["seq"] == a["seq"]:
                        last["until"] = b   # it moved from one folder of the package to another
                    else:
                        out.append({"package": owner, "since": a, "until": b})
        up(ref, {"seq": 0, "at": None}, None, 1)
        return out

    def package_contents(self, ref: str) -> list[str]:
        """The records a package governs: those of its ``contents`` types below it, at any depth, nearest first, leaving out
        those put aside (``is_gone``)."""
        prt = self.package_types().get(ref.split("/", 1)[0])
        if prt is None:
            return []
        out = []
        for below in self.owned_below(ref):
            crt = self.record_type_for_reading(below.split("/", 1)[0])
            if crt is not None and any(crt.is_a(c) for c in prt.package["contents"]):
                if (crt.lifecycle or {}).get("gone") and self.is_gone(self.records.read(*below.split("/", 1)), crt):
                    continue   # put aside (a draft discarded): not part of what the package holds
                out.append(below)
        return out

    def package_holder(self, pkg: Package) -> str | None:
        """Who holds a package, by name: the assignee of the open work of a run about it, else its keeper."""
        for run in self.db.runs.find({"record": pkg.ref, "status": "running"}, fields=["id", "workflow_id", "version"]):
            if shownmod.is_shown(run):   # whoever is to fill in a screen of it doesn't hold it
                continue
            for item in self.db.items.find({"run_id": run["id"], "kind": {"$ne": "notice"},
                                            "status": {"$in": ["open", "claimed"]}}):
                who = item.get("claimed_by") if item.get("status") == "claimed" else item.get("assignee")
                row = self.db.members.get(who) if who else None
                if row:
                    return row.get("name") or None
        rec = self.records.read(*pkg.ref.split("/", 1))
        f = pkg.rt.base_field("keeper")
        who = schema.first(rec, f["path"]) if rec and f and f["type"] == "member" else None
        row = self.db.members.get(str(who).removeprefix("member:")) if who else None
        return (row or {}).get("name") or None

    def writers_of(self, row: dict) -> list[str]:
        """Who wrote a version (or an event of a change): the members it names as its ``authors`` (several wrote it
        together, or it was made from what they wrote), else its ``actor``. A change a run's automation wrote, the person
        whose action set it going wrote too (the move or answer that caused it: ``via``, followed through its events),
        and where none is found, whoever started the run (the person it was done for), but not for what a decision set going
        (a return writes no one's words): a workflow does not
        launder who wrote what, and a long-lived run (a document's, over every revision) does not credit its starter
        with what another person's move set going."""
        if row.get("commented"):  # a save that only added comments in the file wrote none of the record
            return []
        out = list(row.get("authors") or [row.get("actor")])
        run = self.db.runs.get(row["run_id"]) if row.get("run_id") else None
        who = str(row.get("actor") or "")
        if run and (who.startswith("workflow:") or (self.db.members.get(who) or {}).get("kind") == "automation"):
            behind = self._person_behind(row.get("via"))
            by = behind if behind is not None else (run or {}).get("started_by")  # "" : a decision set it going, nobody wrote it
            if by and (self.db.members.get(by) or {}).get("kind") == "person" and by not in out:
                out.append(by)
        return [a for a in out if a]

    def _person_behind(self, seq: int | None) -> str | None:
        """The person whose move or answer set the event ``seq`` going (following each event's ``cause`` to the nearest
        person's); "" when a decision (an approval, a return) set it going: it judges what others wrote, it does not write it;
        None when no person's event is found (the caller then falls back to whoever started the run)."""
        for _ in range(200):
            ev = self.db.events.find_one({"seq": seq}, fields=["seq", "action", "actor", "actor_kind", "cause"]) \
                if isinstance(seq, int) else None
            if ev is None:
                return None
            if ev.get("actor_kind") == "person" and self.db.members.get(ev["actor"]):
                return "" if ev["action"] == "gate.decided" else ev["actor"]
            seq = ev.get("cause")
        return None

    def record_writers(self, ref: str) -> list[str]:
        """Everyone who wrote any version of a record (``writers_of``), in the order they first did."""
        rtype, rid = ref.split("/", 1)
        out: list[str] = []
        versions = self.db.record_versions.find({"type": rtype, "id": rid}, sort=[("version", ASC)])
        self.db.runs.prefetch(v["run_id"] for v in versions if v.get("run_id"))   # each run its version names, read in one query
        self.db.members.prefetch(a for v in versions for a in [v.get("actor"), *(v.get("authors") or ())] if a)
        for v in versions:
            out.extend(a for a in self.writers_of(v) if a not in out)
        return out

    def package_writers(self, ref: str, since_version: int | None = None, *, since_at: str | None = None,
                        since: dict | None = None) -> list[str]:
        """The members who wrote any record a package governs (made it, or changed anything but where it is in its
        lifecycle) since the package record was at ``since_version``, or since ``since_at`` (a time, as the track and
        the versions keep them; None for both: ever), in the order they first did. ``since``: the signature to count
        from (``Hub._released_at``): exact, by the version each record had in the manifest it signed (what the signing
        run itself wrote after is its decision, not a writer's), where a time reads only to the second; it also counts
        whoever moved a record the manifest names out of the package since, or put it aside. The two-person rule over a whole package
        reads it (``not_by``: ``record.editors``, since its last release signature)."""
        rtype, rid = ref.split("/", 1)
        at = since_at
        if since_version and not at:
            row = self.db.record_versions.find_one({"type": rtype, "id": rid, "version": since_version}, fields=["at"])
            at = (row or {}).get("at")
        manifest = (since or {}).get("manifest")
        if since and manifest is None:
            at = since["at"]
        out: list[str] = []

        def add(names: list[str]) -> None:
            out.extend(a for a in names if a not in out)
        contents = self.package_contents(ref)
        for c in contents:
            ctype, cid = c.split("/", 1)
            crt = self.record_type_for_reading(ctype)
            lc = crt.lifecycle if crt else None
            bookkeeping = self.workflow_only_keys(crt)
            floor = ((manifest or {}).get(c) or {}).get("version", 0)
            prev = None
            for v in self.db.record_versions.find({"type": ctype, "id": cid}, sort=[("version", ASC)]):
                d = v["data"]
                strip = lambda x: {k: val for k, val in x.items() if k != "meta" and k not in bookkeeping  # noqa: E731
                                   and not (lc and k == lc["path"].split(".")[0])}
                wrote = prev is None or strip(d) != strip(prev)
                prev = d
                if not wrote:
                    continue
                if manifest is not None:
                    after = v["version"] > floor and not (since.get("run") and v.get("run_id") == since["run"])
                else:
                    after = at is None or v["at"] > at
                if after:
                    add(self.writers_of(v))
        if manifest:  # what was moved out of it since: whoever did, wrote what it holds now
            held = {ref, *manifest}
            for gone in (c for c in manifest if c not in contents):
                rec = self.records.read(*gone.split("/", 1))
                for e in self.db.events.find({"action": "record.owner_changed",
                                              "subject": {"$in": [gone, *(self.owner_chain(rec) if rec else [])]},
                                              "seq": {"$gt": since["seq"]}}, sort=[("seq", ASC)]):
                    if (e.get("data") or {}).get("from") in held:
                        add(self.writers_of(e))
                if rec is not None and self.is_gone(rec):   # put aside below it (a folder removed): what it holds changed
                    ctype, cid = gone.split("/", 1)
                    was = False
                    for v in self.db.record_versions.find({"type": ctype, "id": cid, "version": {"$gt": manifest[gone]["version"]}},
                                                          sort=[("version", ASC)]):
                        now = self.is_gone(v["data"])
                        if now and not was:   # (it may have been restored and put aside again: each who did)
                            add(self.writers_of(v))
                        was = now
                    mark = ((rec.get("meta") or {}).get("deleted") or {}).get("by")
                    if mark:
                        add([mark])
        if since is not None:   # what was put back since is held again: whoever did
            for e in self.db.events.find({"action": "record.restored", "subject": {"$in": contents}, "seq": {"$gt": since["seq"]}},
                                         sort=[("seq", ASC)]):
                add(self.writers_of(e))
        return out

    def _owner_workflow_choice(self, rt, rec: dict) -> str | None:
        """The workflow the nearest owner that lists some chooses for ``rec`` (``workflow.from = "owner"``): what its
        choice field holds, the type's default when it holds none the type lists. None: no owner has the field."""
        scope = schema.scope_of(rt)
        found = self.owner_scope(rec, scope[1], rt) if scope else None
        if found is None:
            return None
        _, owner, ort = found
        field = ort.field(scope[1])
        value = schema.first(owner, field["path"])
        return value if isinstance(value, str) and value in (field.get("choices") or []) else None

    def _owned_follow(self, member: dict, ref: str, rec: dict, before: dict | None, cause: int | None) -> None:
        """What changed about a record that owns others reaches them: if it moved to another owner, or its own choice
        of workflow changed, each record below it that follows its owner's workflow and now has another is handed over
        (``Hub._hand_over``: its open run stopped, the new workflow started where the record is), all or none: one that
        the new workflow has no state for refuses the change, in words. Nothing is read unless the type's own owner
        or the field some record's workflow is chosen by changed."""
        rt = self.record_type_for_reading(ref.split("/", 1)[0])
        if rt is None:
            return
        chosen = {schema.scope_of(u)[1] for u in self.from_types() if (u.workflow or {}).get("owner")}
        moved = before is not None and rt.owner and not rt.part_of and \
            schema.ref_of(schema.first(before, rt.owner["path"])) != schema.ref_of(schema.first(rec, rt.owner["path"]))
        changed = before is not None and any(
            (f := rt.field(c)) is not None and schema.first(before, f["path"]) != schema.first(rec, f["path"])
            for c in chosen)
        if not (chosen and (moved or changed)):
            return
        todo = []
        for below in self.owned_below(ref):
            row = self.db.records.get(below)
            if row is None:
                continue
            crt = self.record_type_for_reading(row["type"])
            if crt is None or not crt.lifecycle or not (crt.workflow or {}).get("owner"):
                continue
            crt = self.type_for(crt, row["data"])
            new = self._chosen_workflow(crt, row["data"])
            old = (row["data"].get("meta") or {}).get("workflow") or crt.workflow.get("default") or crt.workflow["id"]
            if new == old or schema.sealed(crt, schema.first(row["data"], crt.lifecycle["path"])):
                continue
            why = self._hand_over_refusal(crt, row["data"], new, whose=self.title(row["data"]))
            if why:
                from .hub import Invalid
                raise Invalid(f"{why}, then change {self.title(rec)}")
            todo.append((crt, below, row["data"], old, new))
        for crt, below, data, old, new in todo:
            self._hand_over(member, crt, below, data, old, new, cause)

    def _check_owner_kept(self, rt, ref: str, before: dict, after: dict) -> None:
        """A record may be given to another owner (one change, ``_note_owner_changed``), but never to itself or to
        a record it owns, at any depth: its owner chain would run in a loop. A type whose records are reached only
        through their owner (``hidden``) stays with the owner it was made in (``update_record`` says so)."""
        if not rt.owner or rt.part_of:
            return
        now = self.resolve_ref(schema.ref_of(schema.first(after, rt.owner["path"])))
        if now is None or now == schema.ref_of(schema.first(before, rt.owner["path"])):
            return
        from .hub import Invalid
        if now == ref or ref in self.owner_chain(self.records.read(*now.split("/", 1))):
            word = schema.mid_sentence(rt.label)
            raise Invalid(f"{schema.a_an(word)} is not owned by itself or by what it owns: pick another {rt.field(rt.owner['field'])['label'].lower()}",
                          [f"{rt.field(rt.owner['field'])['label']}: it sits under this {word}"])
        if deep := self.too_deep(rt, after, ref):
            raise Invalid(deep)

    def _note_owner_changed(self, member: dict, rt, ref: str, before: dict, rec: dict, cause: int | None,
                            run_id: str | None) -> int | None:
        """A record given to another owner is one change on the track (``record.owner_changed``: who owned it, who owns
        it now), in the write that made it: its key and workflow follow the new owner as the write already says
        (``record.rekeyed``, ``record.handed_over``), and what it owns follows too (``_owned_follow``). Returns the
        event to carry on from."""
        if not rt.owner or rt.part_of:
            return cause
        was = schema.ref_of(schema.first(before, rt.owner["path"]))
        now = schema.ref_of(schema.first(rec, rt.owner["path"]))
        if was == now:
            return cause
        return self.track.append(member, "record.owner_changed", ref, cause=cause, run_id=run_id,
                                 data={"from": was, "to": now, "field": rt.owner["field"]})

    # ------------------------------------------------------------------ the outline of a space type
    def space_types(self) -> list[str]:
        """The types whose records are spaces, as each says itself (``"space": true``), whether or not anything here can be
        kept in one yet. The list of a space type is drawn as an outline (``outline``). So are the owners of a tree of pages that are not in
        the tree themselves, as a type's ``navigator`` says them (``_navigator_spaces``): a type written before there was the
        key. No type is named here. Setup (``nova/setup_space.py``) is none of them: nobody works in it, chooses it for a record or gives it
        specifications, so nothing that is offered of spaces has it."""
        def work():
            types = self._types_by_name()
            out = [t for t, rt in types.items() if rt.space and not rt.abstract and not is_setup_type(rt)]
            for t, rt in types.items():
                if rt.abstract or rt.part_of or not rt.owner or not (rt.navigator or {}).get("says_tops"):
                    continue
                out += [s for s in self._navigator_spaces(rt, t) if s not in out]
            return tuple(out)
        return list(self._worked_out(("space types",), work))   # (asked for each place a tree draws, and for each type offered there)

    def space_defaults(self, space_type: str, data: dict | None = None) -> dict:
        """What code that makes a space of the type gives it beside its name and its people: Nova's own first specifications
        (``specifications.for_code``), by which it works as the organization's types say. ``data``: what the code itself says of the space,
        which these go beside and never over. A space is not made without any."""
        return specifications.for_code(self, self.record_type(space_type), data or {})

    def outline_kinds(self, space_type: str) -> list[str]:
        """The concrete types whose records a space holds, at any depth: those that name the space type (or a type
        above it) as an owner, then those that name any of those (a folder in a space, a document in a folder)."""
        owners, kinds, grew = {space_type}, [], True
        while grew:
            grew = False
            for t, rt in sorted(self._types_by_name().items()):
                if t in kinds or rt.abstract or rt.part_of or not rt.owner:
                    continue
                if any(self.is_a(o, x) for o in owners for x in rt.owner["target"]):
                    kinds.append(t)
                    owners.add(t)
                    grew = True
        return kinds

    def kept_in_spaces(self) -> dict[str, str]:
        """The concrete types whose records some space holds, at any depth (``outline_kinds`` of every space type), each with its label,
        in the order of the labels: those a space is set up with, so not one that only a workflow makes. Worked out once for the
        definitions as they are: a specification's list of types is read from it with every reading of the types (``kept-types``)."""
        return self._chosen_types()[0]

    def screen_types(self) -> dict[str, str]:
        """The types a screen specification may be asked to name: those a space may hold, then every other type of record, which only
        Standard names where no space holds it, then every record (``schema.ROOT``), which is no type that is read. Nova's own
        (definitions, specifications, Setup) are left out."""
        return self._chosen_types()[1]

    def _chosen_types(self) -> tuple[dict[str, str], dict[str, str]]:
        """:meth:`kept_in_spaces` and :meth:`screen_types`, from one walk of the types."""
        def work():
            types = self._types_by_name()   # (no type is read by itself: providers ask this with every reading of the types)
            held = {k for s in self.space_types() for k in self.outline_kinds(s) if not types[k].made_by}
            kept = {t: types[t].label for t in sorted(held, key=lambda t: types[t].label.casefold())}
            ours = {*map(type_of, self._kinds_kept()), *specifications.KINDS, MODULE_TYPE, CONNECTOR_TYPE, SETUP_TYPE}
            more = sorted((t for t, rt in types.items() if t not in kept and not rt.abstract and t not in ours),
                          key=lambda t: types[t].label.casefold())
            return kept, {**kept, **{t: types[t].label for t in more}, schema.ROOT: specifications.EVERY_RECORD}
        return self._worked_out(("chosen types",), work)

    def side_tree_types(self) -> frozenset:
        """The types a side tree draws (``navigator``), so a record of one is moved by its row there: those in the tree of a type
        whose ``navigator`` names the tops, kept (at any depth) in one of its spaces where it has some."""
        def work():
            drawn: set[str] = set()
            for t, rt in self.record_types().items():
                if rt.abstract or rt.part_of or not (rt.navigator or {}).get("says_tops"):
                    continue
                spaces = self._navigator_spaces(rt, t)
                held = {k for s in spaces for k in self.outline_kinds(s)}
                drawn |= {k for k in self.tree_types(t) if not spaces or k in held}
            return frozenset(drawn)
        return self._worked_out(("side tree types",), work)

    def outline(self, member: dict, space_type: str) -> list[dict] | None:
        """Every space of a type and what it holds, as nested nodes for the member (``held_in``). None: the type is no space
        (``space_types``) or they may not read it."""
        if space_type not in self.space_types() or not self.may_read(member, space_type):
            return None
        return self.held_in(member, [space_type])

    def held_in(self, member: dict, space_types: list[str], where=None) -> list[dict]:
        """Every space of the types and what it holds, whatever kinds of record that is, as nested nodes for the member:
        ``{"ref", "rec", "kids", "n"}`` (``n``: how many records are below it, to the bottom). One read of the store for all of them,
        however many kinds there are and never one per record, through the member's own reading: a type their data classes do not give
        them is absent, so are the records out of their reach and those in the states a type's navigator hides or its lifecycle puts
        aside (``gone``), and a record whose owner they may not see is not shown. ``where``: which records are shown, in place of
        that question about their states. Spaces by title, then in each space and folder the folders first, each by title (the numbers
        in it by value), or in the order somebody has given what is in it (``in_order``)."""
        refof = lambda r: f"{r['resourceType']}/{r['id']}"
        tops = [t for t in space_types if self.may_read(member, t)]
        types = [t for t in dict.fromkeys([*tops, *(k for t in tops for k in self.outline_kinds(t))]) if self.may_read(member, t)]
        if not tops:
            return []
        hidden = {}
        for t in types:
            rt = self.record_type(t)
            hide = set((rt.navigator or {}).get("hide") or ()) | set((rt.lifecycle or {}).get("gone") or ())
            if hide and rt.lifecycle:
                hidden[t] = (rt.lifecycle["path"], hide)

        def in_sight(r) -> bool:
            path, hide = hidden.get(r["resourceType"]) or (None, ())
            return path is None or schema.first(r, path) not in hide
        got = self.reachable(self.redact_all(member, self.records.search(types, limit=None, **self._reach_arg(member, types))))
        roots, owned, read_types = [], [], {}
        nodes: dict[str, dict] = {}   # by the record's id: an owner's reference may name a type above its own
        for r in filter(where or in_sight, got):
            node = {"ref": refof(r), "rec": r, "kids": [], "n": 0}
            nodes[r["id"]] = node
            if r["resourceType"] in tops:
                roots.append(node)
            else:
                own = schema.ref_of(schema.first(r, self.record_type(r["resourceType"]).owner["path"]))
                owned.append((node, [(x or "").partition("/")[2] for x in (self.order_parent(r, read_types), own)]))
        for node, ups in owned:   # under the record it sits under, where that is shown, else under the one that owns it
            if up := next((nodes[u] for u in ups if u in nodes and nodes[u] is not node), None):
                up["kids"].append(node)

        def settle(node: dict, seen: frozenset) -> int:
            node["kids"] = self.in_order(node["kids"], self.folders_first, rec=lambda k: k["rec"])
            node["kids"] = [k for k in node["kids"] if k["ref"] not in seen]   # a loop no write lets in is cut, never looped on
            node["n"] = sum(1 + settle(k, seen | {k["ref"]}) for k in node["kids"])
            return node["n"]
        for root in roots:
            settle(root, frozenset({root["ref"]}))
        return sorted(roots, key=lambda n: natural_key(self.title(n["rec"])))
