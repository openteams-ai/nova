"""What is under a record: the records kept in it, those kept in them, and so on down, as one member may see them.

A record is under the one its tree shows it in (``places.kept_at``): the record its parent names, else its owner. The parts of a
record (a visit's notes) are not under it: its page has a section for each kind of them. A record that was put aside (deleted, or
in a state its lifecycle puts it aside in) is not there, nor is what is under it.

``Hub.under`` walks down from a record a level at a time, only through what the member may open. What they may not is left out, and
the answer says that there is some (``hidden``), never how much or where. How far the work is counts every level
(``RecordType.progress``, as a board of records of any type has it): the records of a type whose work can be done, each by the
state its page shows. One whose state is kept from the member is not counted, for the number would tell it; nor is one whose work was
never to be done (``lifecycle.uncounted``), nor what a package holds that is only a pattern (a template's documents), which is nobody's
work. What the record's type asks to have added up (``totals``) is over every level too: a field of that name in whatever types have it,
but of a pattern's records, and never a value the member may not read (``partial`` then says so)."""
from __future__ import annotations

from . import clock, decimals, schema, visibility
from .places import kept_at

MAX_UNDER = 5000   # the most records the walk goes through; past it the lower levels are left, and so is how far the work is


class Under:
    """What :meth:`UnderMixin.under` found: ``kids`` ({ref: the refs right under it}, in no order), ``progress`` ({"todo", "doing",
    "done": how many}, None when it wasn't worked out), ``deep`` (whether some of those counted are further down than right under it),
    ``hidden`` (whether something under it is kept from the member), ``refs`` (all that was found) and ``totals`` (what its type asks to
    have added up: each its ``label``, its ``values`` ({the unit: a number}, or {None: a day}) and ``partial``, whether a value was left
    out as it is kept from the member)."""
    __slots__ = ("ref", "kids", "progress", "deep", "hidden", "refs", "totals")

    def __init__(self, ref: str):
        self.ref, self.kids, self.progress, self.deep, self.hidden, self.refs = ref, {}, dict.fromkeys(schema.PROGRESS, 0), False, False, set()
        self.totals: list[dict] = []

    @property
    def total(self) -> int:
        """How many records there is work in, at every level."""
        return sum((self.progress or {}).values())


class UnderMixin:
    """``Hub`` is built on it."""

    def kept_types(self) -> dict[str, dict]:
        """The types whose records are kept in others, each with the links and the fields that say where, and the types that hold them."""
        def work() -> dict[str, dict]:
            out = {}
            for t, rt in self.record_types().items():
                fields = [] if rt.abstract or rt.part_of else [f for f in (rt.field(rt.parent) if rt.parent else None,
                                                                           rt.field(rt.owner["field"]) if rt.owner else None) if f]
                if fields:
                    out[t] = {"rels": {f["rel"] or f["name"] for f in fields}, "fields": fields,
                              "in": {x for f in fields for x in self.concrete(f["target"])}}
            return out
        return self._worked_out(("kept types",), work)

    def may_hold_records(self, rtype: str) -> bool:
        """Whether records may be under one of this type."""
        return any(rtype in k["in"] for k in self.kept_types().values())

    def under(self, member: dict, ref: str) -> Under:
        """What is under the record ``ref`` for ``member``, to the bottom. It reads the links and a few fields of each record, a query or
        two for each level."""
        from . import views_access
        out, kept = Under(ref), self.kept_types()
        rels = sorted({r for k in kept.values() for r in k["rels"]})
        layer, seen, kinds, patterns = [ref], {ref}, {}, set()
        rt = self.record_type(ref.partition("/")[0])   # (none: a record whose type was taken out, whose page still opens)
        out.totals = [{**x, "values": {}, "partial": False} for x in (rt.totals if rt else ())]
        asked = {x["field"] for x in out.totals}

        def kind(t: str) -> dict:   # what is asked of a type once: whether its place or its state is hidden from the member, and whether its work is counted
            if t not in kinds:
                rt = self.record_type(t)
                hidden = {f["path"] for f in visibility.hidden_fields(self, member, rt)}
                counted = bool(rt.stages) and rt.lifecycle["path"] not in hidden and any(
                    own.progress(s) == "done" for own in (rt, *self.states_by_workflow(rt)) for s in own.states() if own.counts(s))
                kinds[t] = {"rt": rt, "shut": bool(hidden & {f["path"] for f in kept[t]["fields"]}), "counted": counted, "hidden": hidden}
            return kinds[t]
        while layer:
            of = {name: r for r in layer if self.may_hold_records(r.partition("/")[0]) for name in self._names_at(r)}
            names, found = sorted(of), {}
            for i in range(0, len(names), 1000):
                for row in self.db.links.find({"to_ref": {"$in": names[i:i + 1000]}, "rel": {"$in": rels}}, fields=["from_ref", "rel"]):
                    r, t = row["from_ref"], row["from_ref"].partition("/")[0]
                    if r not in seen and t in kept and row["rel"] in kept[t]["rels"]:
                        found[r] = None
            if not found:   # the last level, or nothing at all: a record's page with nothing under it costs this one query
                break
            if ref in layer and self._in_pattern(ref):
                patterns.add(ref)
            here = {}
            for r, rec in self._standing(found, asked).items():
                at = of.get(kept_at(kind(r.partition("/")[0])["rt"], rec))   # where it is now, not what a link remembers
                if at and not self.is_gone(rec):
                    here[r] = (at, rec)
            shut = views_access.closed(self, member, here) | {r for r in here if kind(r.partition("/")[0])["shut"]}
            out.hidden = out.hidden or bool(shut and visibility.kept_quiet(self.reach(member), shut))
            told = {r: rec for r, (_, rec) in here.items() if r not in shut}
            for r in told:
                out.kids.setdefault(here[r][0], []).append(r)
            masks = self._masks(member, told)
            withheld = self._withheld_states(masks)
            patterns |= {r for r in told if here[r][0] in patterns or self._is_pattern(r)}
            seen.update(here)
            out.refs.update(told)
            if len(seen) > MAX_UNDER:
                out.progress, out.totals = None, []
                return out
            shown = self._as_added(member, told) if asked else {}
            for r, rec in shown.items():
                if here[r][0] not in patterns and r not in patterns:
                    self._add_up(out.totals, rec, kind(r.partition("/")[0]), masks.get(r))
            work = {r: rec for r, rec in told.items() if r not in withheld and here[r][0] not in patterns and kind(r.partition("/")[0])["counted"]}
            for r, col in self._how_far(work).items():
                if col is None:   # it won't be done
                    continue
                out.progress[col] += 1
                out.deep = out.deep or here[r][0] != ref
            layer = [r for r in told if withheld.get(r) != "whole"]
        return out

    def _revised(self, recs: dict[str, dict]) -> list[str]:
        """Those of ``recs`` ({ref: record}) that are being revised."""
        out = []
        for r, rec in recs.items():
            lc = self.as_held(self.record_type(r.partition("/")[0]), rec).lifecycle or {}
            if lc.get("in_use") and schema.first(rec, lc["path"]) in lc.get("revising", []):
                out.append(r)
        return out

    def _as_added(self, member: dict, recs: dict[str, dict]) -> dict[str, dict]:
        """``recs`` ({ref: record}) as their pages show them to ``member``, for what is added up: of one being revised whose draft they are
        not shown, what its version in use holds (``Hub.as_shown``)."""
        revised = self._revised(recs)
        whole = self.as_shown(member, self.records.read_many(revised).values()) if revised else ()
        return {**recs, **{f"{x['resourceType']}/{x['id']}": x for x in whole}}

    def _add_up(self, totals: list[dict], rec: dict, k: dict, mask: dict | None) -> None:
        """One record's part of each of ``totals``: numbers of one unit together, as units are not added to each other, and a date or a time
        by its day here."""
        kept = set(k["hidden"]) | {f["path"] for f in (mask or {}).get("fields") or ()}
        for x in totals:
            f = k["rt"].field(x["field"])
            if f is None or f.get("list") or "*" in f["path"] or f["type"] not in (("number", "decimal") if x["fn"] == "sum" else (
                    "number", "decimal", "date", "datetime")):
                continue
            if mask and mask["whole"] or f["path"] in kept:
                x["partial"] = True
                continue
            v = schema.first(rec, f["path"])
            day = f["type"] in ("date", "datetime")
            v = (clock.shown(v, self.engine.zone())[:10] or None) if day else decimals.number(v)
            if v is None:
                continue
            at = None if day else str(f.get("unit") or "")
            had = x["values"].get(at)
            x["values"][at] = v if had is None else had + v if x["fn"] == "sum" else (min if x["fn"] == "min" else max)(had, v)

    def _is_pattern(self, ref: str) -> bool:
        return bool((getattr(self.package_types().get(ref.partition("/")[0]), "package", None) or {}).get("pattern"))

    def _in_pattern(self, ref: str) -> bool:
        """Whether the record is a package that is only a pattern, or below one."""
        if self._is_pattern(ref):
            return True
        pk = self.package_of(self.records.read(*ref.split("/", 1)))
        return pk is not None and bool(pk.rt.package.get("pattern"))

    def _standing(self, refs, asked=()) -> dict[str, dict]:
        """The records at ``refs`` with what says where each is kept and how far it is, the fields named ``asked``, and nothing else of
        them."""
        refs = sorted(refs)
        if not hasattr(self.records, "reindex"):   # another store than Nova's own
            return self.records.read_many(refs)
        paths: set[str] = {"meta"}
        for rt in map(self.record_type, {r.partition("/")[0] for r in refs}):
            paths |= {p for p in ((rt.owner or {}).get("path"), rt.parent and rt.field(rt.parent)["path"], (rt.lifecycle or {}).get("path"),
                                  *(f["path"].split(".*")[0] for f in map(rt.field, asked) if f)) if p}
        fields = ["_id", *sorted(f"data.{p}" for p in paths if not any(p.startswith(f"{q}.") for q in paths))]
        out = {}
        for i in range(0, len(refs), 1000):
            for row in self.db.records.find({"_id": {"$in": refs[i:i + 1000]}}, fields=fields):
                t, _, rid = row["_id"].partition("/")
                out[row["_id"]] = {**(row.get("data") or {}), "resourceType": t, "id": rid}
        return out

    def _masks(self, member: dict, refs) -> dict[str, dict]:
        """What a restriction asked for by their subject withholds from the member, of those of ``refs`` it withholds anything of."""
        if not self.restrictions.any():
            return {}
        return {r: m for r, rec in self.records.read_many(list(refs)).items() if (m := self.restrictions.mask(member, rec))}

    def _withheld_states(self, masks: dict[str, dict]) -> dict[str, str]:
        """The records whose state is withheld (``_masks``): "whole", or "state"."""
        out = {}
        for r, m in masks.items():
            path = (self.record_type(r.partition("/")[0]).lifecycle or {}).get("path")
            if m["whole"] or path in {f["path"] for f in m["fields"]}:
                out[r] = "whole" if m["whole"] else "state"
        return out

    def _how_far(self, recs: dict[str, dict]) -> dict[str, str | None]:
        """How far each of ``recs`` ({ref: record}) is (``RecordType.progress``), by the state its page shows: one being revised while a
        version of it is in use is where that is. None where its type doesn't count that state (``lifecycle.uncounted``)."""
        revising = self._revised(recs)
        in_use = self.in_force_states(list(self.records.read_many(revising).values())) if revising else {}
        out = {}
        for r, rec in recs.items():
            rt = self.record_type(r.partition("/")[0])
            if (rec.get("meta") or {}).get("workflow") not in (None, (rt.workflow or {}).get("id")):
                rt = self.type_for(rt, rec)   # it follows another workflow than its type names now
            st = in_use.get(r) or schema.first(rec, rt.lifecycle["path"])
            out[r] = rt.progress(st) if rt.counts(st) else None
        return out
