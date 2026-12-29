"""The order of the records under one parent, arranged by hand: every record under another has a rank there, whatever its type
(``nova/ranks.py``: the arithmetic, and where it is kept). It is part of a record's place, so ``Hub.place`` writes it, with
no version. Nobody has to give a rank: the records of a parent nobody has put in order are read by title, and the first
one placed there by hand gives each of them a rank in the order they were in. From then on a new one comes last.

``in_order`` is the one function that puts records in order: the outline of a space, the tree, a record's own page and the
navigator ask it, and a list or a board that wants the same order asks it too."""
from __future__ import annotations

from . import ranks
from .natural import natural_key
from .places import kept_at
from .store import ASC, DESC


def _id(ref: str | None) -> str:
    """The id a reference names: it may name a type above the record's own."""
    return (ref or "").partition("/")[2]


class OrderMixin:
    """The order of the records under a parent. ``Hub`` is built on it."""

    def order_parent(self, rec: dict | None, types: dict | None = None) -> str | None:
        """The parent ``rec`` has an order under, as it names it: where it is kept (``places.kept_at``). None: nowhere, or it is a
        part of its owner, which is read on its owner's page and in no tree. ``types``: the types already read, by id, for a
        caller that asks of many records (each is read once and added to it)."""
        t, types = (rec or {}).get("resourceType") or "", {} if types is None else types
        if t not in types:
            types[t] = self.record_type_for_reading(t)
        rt = types[t]
        return kept_at(rt, rec) if rt is not None and not rt.part_of else None

    def in_order(self, items, by=None, rec=lambda x: x) -> list:
        """Records in the order they are read in: sorted by ``by`` (a key of the record; None: its title, the numbers in it by
        value), then those under one parent that somebody has put in order by their rank there, one with no rank last. Records of
        several parents may be given at once: each parent's stay in the positions its own have. ``rec``: the record of an item,
        when the items are not records."""
        by = by or (lambda r: natural_key(self.title(r)))
        out = sorted(items, key=lambda x: by(rec(x)))
        under: dict[str, list[tuple[int, str | None]]] = {}
        types: dict = {}
        for i, x in enumerate(out):
            up = self.order_parent(rec(x), types)
            if up:
                under.setdefault(_id(up), []).append((i, ranks.under(rec(x), up)))
        for held in under.values():
            if any(at for _, at in held):
                there = [out[i] for i, _ in sorted(held, key=lambda h: (h[1] is None, h[1] or ""))]
                for (i, _), x in zip(held, there):
                    out[i] = x
        return out

    def folders_first(self, rec: dict) -> tuple:
        """The key a space's tree is sorted by until somebody puts a parent's records in order: its folders, then the rest, each by title."""
        return not self.is_a(rec["resourceType"], "Folder"), natural_key(self.title(rec))

    def records_under(self, ref: str) -> list[dict]:
        """Every record kept under ``ref``, of whatever type (parts aside), in no order: the ones a reader is not shown too. A
        deleted one is not among them."""
        t, _, rid = ref.partition("/")
        rt = self.record_type_for_reading(t)
        names = [f"{x}/{rid}" for x in dict.fromkeys([t, *(rt.ancestors if rt else ())])]
        found = self.records.read_many(list(self.db.links.distinct("from_ref", {"to_ref": {"$in": names}})))
        types: dict = {}
        return [r for r in found.values() if _id(self.order_parent(r, types)) == rid]

    def last_under(self, rt, rec: dict) -> dict | None:
        """The rank of a record that comes under its parent with no place among the others said (a new one, one moved there): after
        the last. None where nobody has put that parent's records in order: they are read by title."""
        up = kept_at(rt, rec) if not rt.part_of else None
        parent = self.resolve_ref(up) if up else None
        last = self._rank_beside(parent, {}, DESC) if parent else None
        if last is None:
            return None
        try:
            return {"in": parent, "at": ranks.after(last)}
        except ValueError:   # no room is left above it: the parent's records are given their ranks again
            self._give_ranks(parent)
            return {"in": parent, "at": ranks.after(self._rank_beside(parent, {}, DESC))}

    def _rank_beside(self, parent: str, at: dict, way: int, but: str | None = None) -> str | None:
        """The first rank under ``parent`` that meets ``at``, from the way it is asked (``but``: a record left out), or None."""
        row = self.db.records.find_one({ranks.IN: parent, **({ranks.AT: at} if at else {}), **({"_id": {"$ne": but}} if but else {})},
                                       sort=[(ranks.AT, way)], fields=["data.meta.rank"])
        return row["data"]["meta"]["rank"]["at"] if row else None

    def _give_ranks(self, parent: str) -> int:
        """Give every record under ``parent`` a rank in the order it is read in now, evenly apart, so that one can be put
        between any two. How many there were."""
        kids = self.in_order(self.records_under(parent), self.folders_first)
        self.records.rank({f"{r['resourceType']}/{r['id']}": {"in": parent, "at": at} for r, at in zip(kids, ranks.spread(len(kids)))})
        return len(kids)

    def _put_in_order(self, member: dict, rt, ref: str, rec: dict, parent: str, after: str | None, before: str | None) -> dict:
        """``Hub.place`` of a record where it is already kept, between two others: only its rank changes (``record.placed`` on the
        track; ``first``: how many records were given their rank because it is the first one placed there by hand)."""
        from .hub import Denied, Invalid
        why = self.edit_by_refusal(member, rt, ref, rec)
        if why:
            raise Denied(why)
        held = self.package_lock(rec, rt)
        if held is not None:
            raise Invalid(self.package_lock_words(held, member))
        rank, first = self._rank_between(member, ref, parent, after, before)
        if rank is None:
            return self.redact(member, rec)
        self.records.rank({ref: rank})
        self.track.append(member, "record.placed", ref, data={"in": parent, "from": ranks.under(rec, parent), "to": rank["at"],
                                                              **({"first": first} if first else {})})
        return self.face_of(member, self.records.read(*ref.split("/", 1)))

    def _rank_between(self, member: dict, ref: str, parent: str, after: str | None, before: str | None) -> tuple[dict | None, int]:
        """The rank of ``ref`` put between two records under ``parent``: ``after`` (the one above it) and ``before`` (the one below
        it), either None. Returns ``({"in", "at"}, how many were given their first rank for it)``, the rank None when it is
        there already.

        The transactions of the hub are one after the other, so of two people who order at once the second is placed among the
        records as the first left them. One of the two neighbours is enough: the other may have been moved since the member
        read the list, or hidden records may be between them, and the record goes next to the one it was put after. Neither
        there, or no longer in that order: a ``Conflict``, in words, and nothing is written."""
        from .hub import Conflict, Invalid
        above, below = (self._neighbour(member, ref, parent, n) for n in (after, before))
        if not (above or below):
            raise Conflict("The records it was put between are no longer there: someone moved them since this page was read. "
                           "Nothing was changed. Reload the page and place it again.")
        now = lambda r: ranks.under(self.records.read(*r.split("/", 1)), parent) if r else None  # noqa: E731
        first = 0
        for _ in range(2):
            low, high, here = now(above), now(below), now(ref)
            if (low or not above) and (high or not below) and (low is None or low != high):
                if low and high and low > high:
                    raise Conflict("The two records it was put between are no longer in that order: someone placed them since this page "
                                   "was read. Nothing was changed. Reload the page and place it again.")
                floor = low or self._rank_beside(parent, {"$lt": high}, DESC, but=ref) or ""
                ceiling = self._rank_beside(parent, {"$gt": floor}, ASC, but=ref) if low else high
                if here and floor < here and not ((high or ceiling) and here >= (high or ceiling)):
                    return ({"in": parent, "at": here} if first else None), first
                try:
                    return {"in": parent, "at": ranks.between(floor, ceiling) if ceiling else ranks.after(floor)}, first
                except ValueError:
                    pass   # split too many times: every one is given its rank again
            given = self._give_ranks(parent)
            first = 0 if low or high else given
        raise Invalid("It cannot be placed there.")

    def _neighbour(self, member: dict, ref: str, parent: str, name: str | None) -> str | None:
        """The record ``name``, when it is under ``parent`` now and the member may read it; None else."""
        from .hub import Invalid
        got, rec = self.resolve_record(name)
        if got == ref:
            raise Invalid("A record is put between two others, not beside itself.")
        there = rec is not None and not self.is_gone(rec) and _id(self.order_parent(rec)) == _id(parent)
        return got if there and self.may_read(member, rec["resourceType"]) and not self.kept_from(member, got) else None
