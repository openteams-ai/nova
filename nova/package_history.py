"""What a record's package did to it: the moves the package made while the record was below it.

A package (a type with ``[package]``, nova/owners.py) is sent on, returned, approved and let go as one, and its own workflow
moves what it holds. So a record in it is moved by work that is about another record: its package. ``Hub.package_moves`` gives
those moves for the record's own history, by stage (nova/journey.py) and as rows (nova/history.py): every move of the package
while the record was below it (``Hub.package_spans``), and each signature given over the package that covers the record (its
manifest names it).

Nothing stores them: they are the package's own journey, read for the same reader, so what they may not know of the package's
work they are not told here either. A package they may not open gives them nothing at all: no move, no name, no count, and
nothing that says something was left out (``Hub.packages_told``).

No type is named here: a package is called what its type is called, a move what its edge or its transition is called.
"""
from __future__ import annotations

from . import naming, schema
from .journey import _Journey
from .store import ASC


def words(move: dict, noun: str) -> tuple[str, str, str]:
    """A move of a package in words, in three parts around the package's name: what happened, how the package comes into it, and
    what follows its name ("Approve", ", with its document package ", "; signed “…”, which covers this document"). ``noun``:
    what the reader's record is called, in the middle of a sentence."""
    kind = schema.mid_sentence(move["package"]["label"])
    signed = move.get("signed")
    covers = f", which covers this {noun}" if move["covers"] else ""
    if move["to"] is None:   # a signature that moved nothing
        return f"Signed “{signed['meaning']}”", f" over its {kind} ", covers
    return move["label"] or "Moved on", f", with its {kind} ", f"; signed “{signed['meaning']}”{covers}" if signed else ""


class PackageHistoryMixin:
    def packages_told(self, viewer: dict, ref: str) -> list[dict]:
        """``package_spans`` of the record ``ref`` without the packages the viewer may not open: one of a type they may not read,
        or out of their reach. What asks here says nothing of those, not even that there are some."""
        spans = self.package_spans(ref)
        if not spans:
            return []
        reach = self.reach(viewer)
        return [s for s in spans if self.may_know_of(viewer, s["package"], reach)]

    def may_know_of(self, member: dict, ref: str, reach=None) -> bool:
        """Whether what happened to the record ``ref`` may be said to the member on another record's page: they may read its type,
        and it is not out of their reach (a scope they are not in, a directive on whose file it is)."""
        return naming.may_be_told(self, member, ref, reach)

    def package_moves(self, viewer: dict, ref: str) -> list[dict]:
        """What the packages of the record ``ref`` did while it was below them, as the viewer may know it, oldest first::

            {"seq", "at", "by": {"id", "name", "kind"} | None (no one: the workflow), "run", "package": {"ref", "name" (its key and
             title), "label" (its type's)}, "label" (the move's name; None when it may not be told), "from_label", "to",
             "to_label", "note": {"by", "text"} | None, "signed": {"meaning", "by"} | None, "covers"}

        ``covers``: the signature names the record (a package's signature says what it was given over). A signature that moved
        nothing is one too, with no ``label`` and no ``to``. ``seq``: the event that set the move going, the decision or the
        move by hand, so what the package's workflow then wrote on the record comes after it. A reader who has no part in a
        draft of the record is told what happened before it, as of the record's own moves (``_told_through``)."""
        told = self.packages_told(viewer, ref)
        if not told:
            return []
        cut = self._told_through(viewer, ref)
        end = cut[1] if cut else None
        moves: dict[str, list[dict]] = {}
        out = []
        for s in told:
            if s["package"] not in moves:
                moves[s["package"]] = self._moves_of_package(viewer, s["package"], self.refs_of(ref))
            until = min((x for x in (end, (s["until"] or {}).get("seq")) if x is not None), default=None)
            out += [m for m in moves[s["package"]] if s["since"]["seq"] <= m["seq"] and (until is None or m["seq"] < until)]
        return sorted(out, key=lambda m: m["seq"])

    def _moves_of_package(self, viewer: dict, pkg: str, names: list[str]) -> list[dict]:
        """Every move of the package ``pkg`` as its own journey tells the viewer, and every signature over it that names one of
        ``names`` (the refs a record it held has had). The package is called what its own page calls it to them."""
        ptype, pid = pkg.split("/", 1)
        rt = self.type_at(self._type(ptype), pkg)
        said = {"ref": pkg, "name": self.labelled(self.face_of(viewer, self.records.read(ptype, pid)), short=True), "label": rt.label}
        journey = _Journey(self, viewer, rt, pkg)
        covering = self._signatures_naming(viewer, pkg, names)
        out = []
        for m, frm in journey.moves_made():
            seq = m["_seq"] or m["_landed"]
            sig = covering.pop(seq, None) or covering.pop(m.get("_signed"), None)
            signed = m["signed"] or (sig and {"meaning": sig["data"]["signed"].get("meaning"), "by": journey.who(sig["actor"])})
            note = m["note"] or ({"by": m["by"], "text": m["comment"]} if m.get("comment") else None)
            out.append({"seq": seq, "at": m["at"], "by": m["by"], "run": m.get("_of"), "package": said, "label": m["label"],
                        "from_label": frm, "to": m["to"], "to_label": m["to_label"], "signed": signed or None,
                        "note": note and {"by": note["by"], "text": note["text"]}, "covers": sig is not None})
        for seq, sig in covering.items():
            by = journey.who(sig["actor"])
            out.append({"seq": seq, "at": sig["at"], "by": by, "run": None, "package": said, "label": None, "from_label": "",
                        "to": None, "to_label": "", "note": None, "covers": True,
                        "signed": {"meaning": sig["data"]["signed"].get("meaning"), "by": by}})
        return out

    def _signatures_naming(self, viewer: dict, pkg: str, names: list[str]) -> dict[int, dict]:
        """The signatures people gave over the package ``pkg`` whose manifest names one of ``names``, by their event: by hand, and
        by a decision (``_released_at`` reads the same). One that does not hold (``Track.verify_signature``) covers nothing."""
        refs, cut = self.refs_of(pkg), self._told_through(viewer, pkg)
        out = {}
        for ev in self.db.events.find({"$or": [{"action": "record.signed", "subject": {"$in": refs}},
                                               {"action": {"$in": ["gate.decided", "hold.decided"]}, "data.signed.record": {"$in": refs}}]},
                                      sort=[("seq", ASC)]):
            named = ((ev.get("data") or {}).get("signed") or {}).get("manifest") or {}
            if ev.get("signature") and any(n in named for n in names) and not (cut and cut[1] is not None and ev["seq"] >= cut[1]) \
                    and self.track.verify_signature(ev):
                out[ev["seq"]] = ev
        return out
