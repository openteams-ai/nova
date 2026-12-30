"""What the left panel lists (#754): the spaces a person may open and, inside each that is open, its views and its records in the order its
structure prescribes (``nova/space_panel.py``). It reads; ``nova/web/panel.py`` draws. Mixed into Hub.

* **It costs the same however much there is.** The spaces are the first ``SPACES`` by name, with those the person pinned, has open or is in.
  Only what is open is read, for all of it in one question to the database, which gives the first ``ROWS`` under each place; of the rest,
  only that there is more. What is inside a closed one is fetched as it is opened (:meth:`PanelMixin.panel_part`).
* **It asks what the lists ask** (``_listed_where``, ``may_read``, ``views_of_spaces``): a record, a view or a space the reader may not open is not
  there, whatever is under it is not there either, and nothing says so.
* **What is in the outline and what has a line** is read from the types (:meth:`PanelMixin.panel_kinds`): a record that holds records of
  another type is a place (a folder), and places are shown with what they hold. Records of every other type have one line for their type,
  which opens to them, each over those kept in it (a task over its own).
* **What a person folds and pins** is theirs and kept with their account (:meth:`PanelMixin.panel_kept`), so that a page is drawn as they left it.
  A pin is a space, a view of one, or a view of the whole organization, which stands at the top of the panel. It is one more place to
  find something from and opens nothing: one of what the person may not open (any more) isn't there, and nothing says so."""
from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass, field

from . import listing, schema, setup_flow, space_panel, specifications
from .definition_records import type_of
from .drawings import DRAWING_TYPE
from .natural import natural_key
from .people import is_member_type
from .setup_space import SETUP_REF, SETUP_TYPE

KEPT = f"data.{schema.OWNER_FIELD}"          # what a record is kept in: a reference, or its text alone, as ``schema.ref_of`` reads either
PLACE = {"$ifNull": [f"${KEPT}.reference", f"${KEPT}"]}
SPACES = 25          # the spaces listed by name, beside those a person pinned, has open or is in
ROWS = 50            # the records listed under one place, or under the line of one type
OPEN_SPACES, OPEN, SHUT = 8, 60, 20   # how much of what a person opened is kept: the last ones
PINS = 20            # how much a person may pin
ELSEWHERE = "-"      # the line over the types whose records no space holds
NODE = re.compile(rf"(?:{schema.REF_TEXT.pattern}(?:#[A-Za-z]\w*)?|{ELSEWHERE})")   # a line that opens, by its id
PIN = re.compile(rf"({schema.REF_TEXT.pattern})(?:#view:([a-z][a-z0-9-]*))?")   # what is pinned, by its id: a space, or a view where it is found


def _kept_at(names) -> dict:
    """The condition that a record is kept right in one of these places, each form asked so that its own index answers."""
    return {"$or": [{f"{KEPT}.reference": {"$in": sorted(names)}}, {KEPT: {"$in": sorted(names), "$type": "string"}}]}


def asked(query: str) -> tuple:
    """What an address asks of a list, whatever the order it says it in."""
    return tuple(sorted((k, v) for k, v in urllib.parse.parse_qsl(query) if k in ("in", "sort", "q") or listing.is_filter_key(k)))


@dataclass
class Node:
    """A line of the panel. ``what``: space, record, kind, view, filter, page or elsewhere. ``id``: what it is told apart by, and folded by: a record's
    reference, a type's line as ``<space>#<Type>``. ``holds``: it opens. ``parts``: what is under it, by heading, or None while that is not
    read. ``more``: there is more under it than is listed. ``pin``: it stands at the top because the member pinned it, and is in its own place
    too: a view, ``home`` being the space it is of (None: the whole organization's)."""
    what: str
    id: str
    rec: dict | None = None
    type: str = ""
    view: object = None
    page: str = ""
    saved: dict | None = None
    holds: bool = False
    parts: list[tuple[str, list[Node]]] | None = None
    more: bool = False
    pin: bool = False
    home: dict | None = None


@dataclass(frozen=True)
class Here:
    """The page the panel is beside. ``ref``: its record. ``type``: the type whose list it is, in the space ``space`` where it is of one. ``view``: the view
    it shows, by its id; with no ``ref``, one of the whole organization's. ``page``: one of Nova's own, by its key. ``asked``: what a list's address
    asks, as the address of a saved filter does."""
    ref: str = ""
    type: str = ""
    space: str = ""
    view: str = ""
    page: str = ""
    asked: tuple = ()


@dataclass
class Panel:
    spaces: list[Node] = field(default_factory=list)   # but for those that are pinned
    more: bool = False              # there are more spaces than are listed
    elsewhere: Node | None = None   # the line over the types whose records no space holds, where there are some
    current: str = ""               # the line the page is on, by its id
    pins: list[Node] = field(default_factory=list)   # what the member pinned, in the order they did: a space as any other, a view as a line to it
    at_pin: bool = False            # ``current`` is the pinned line: the view is not listed in its own place


def view_line(vid: str, space: str | None = None) -> str:
    """The id of a view's line: of a view in a space, or, for one of the whole organization, in Setup, where those are found."""
    return f"{space or SETUP_REF}#view:{vid}"


def views_pinned(pins: list[str]) -> tuple[dict[str, set[str]], set[str]]:
    """The views among these pins, by their ids: those of spaces, by the space, and those of the whole organization."""
    out: dict[str, set[str]] = {}
    for home, vid in (PIN.fullmatch(p).groups() for p in pins):
        if vid:
            out.setdefault(home, set()).add(vid)
    everyone = out.pop(SETUP_REF, set())
    return out, everyone


class PanelMixin:
    """What the left panel lists. ``Hub`` is built on it."""

    # ------------------------------------------------------------------ what a person has open
    def panel_kept(self, member: dict) -> dict:
        """What the member has open in the panel, the last opened last, which of the lines they folded themselves, and what they pinned, the
        last pinned last. A pin of what they may not open (any more) is among them, and is told to nobody: ``panel_pinned``."""
        row = self.db.panels.get(member["id"]) or {}
        return {k: list(row.get(k) or []) for k in ("open", "shut", "pins")}

    def panel_fold(self, member: dict, opened=(), shut=()) -> None:
        """Keep that the member opened or folded these lines. Theirs alone, on no track: it says nothing of the organization."""
        opened, shut = (list(dict.fromkeys(n for n in x if isinstance(n, str) and len(n) < 200 and NODE.fullmatch(n)))[-OPEN:] for x in (opened, shut))
        if not opened and not shut:
            return
        now = self.panel_kept(member)
        tops = {*self.space_types(), SETUP_TYPE}
        on = [n for n in now["open"] if n not in opened and n not in shut] + opened
        spaces = [n for n in on if n.partition("/")[0] in tops and "#" not in n]
        dropped = set(spaces[:-OPEN_SPACES])
        on = [n for n in on if n not in dropped][-OPEN:]
        off = ([n for n in now["shut"] if n not in opened and n not in shut] + shut)[-SHUT:]
        self.db.panels.update({"_id": member["id"]}, {"$set": {"open": on, "shut": off}}, upsert=True)   # (never the pins)

    def panel_pin(self, member: dict, node, on: bool = True) -> None:
        """Keep that the member pinned a space or a view (``PIN``) to the top of their panel, or, with ``on`` False, that they took it down. Theirs
        alone, on no track. What they may not open is as what isn't there: pinned it is refused in the same words, taken down it is nothing.

        At most ``PINS``. Where there is one among them that the member doesn't see, it gives way, so that a refusal never says there is one."""
        from .hub import Conflict, Invalid, NotFound
        if not on:
            self.db.panels.update({"_id": member["id"]}, {"$pull": {"pins": str(node)}})
            return
        if not self.panel_pinned(member, [node]):
            raise NotFound("That is not there.")
        self.db.panels.update({"_id": member["id"]}, {"$setOnInsert": {"open": [], "shut": []}}, upsert=True)
        for _ in range(PINS):
            was = (self.db.panels.get(member["id"]) or {}).get("pins")
            pins = list(was or [])
            if node in pins:
                return
            if len(pins) >= PINS:
                seen = self.panel_pinned(member, pins)
                if (spare := next((p for p in pins if p not in seen), None)) is None:
                    raise Invalid(f"You have pinned {PINS} things, and there is no room for more: unpin one first.")
                pins.remove(spare)
            if self.db.panels.update({"_id": member["id"], "pins": was}, {"$set": {"pins": [*pins, node]}}):   # another tab's in between stays
                return
        raise Conflict("Your pins were being changed somewhere else at the same moment. Try again.")

    def panel_pinned(self, member: dict, pins) -> list[str]:
        """Those of these ids (``PIN``) that the member may pin, and is shown when they have."""
        pins = [p for p in pins if isinstance(p, str) and len(p) < 200 and PIN.fullmatch(p)]
        recs = self._panel_spaces(member, [], [p.partition("#")[0] for p in pins])[2]
        if self.setup_type() is not None and self.may_read(member, SETUP_TYPE):
            recs[SETUP_REF] = {}
        return [n.id for n in self._panel_pins(member, pins, {r: Node("space", r) for r in recs}, recs, self.views_of_spaces(member, [], views_pinned(pins)[0]))]

    # ------------------------------------------------------------------ which types are where
    def panel_kinds(self, space_type: str) -> tuple[frozenset[str], dict[str, tuple[str, ...]]]:
        """The types a space of ``space_type`` holds: those in the outline (a type whose records hold others of another type, and those that are kept
        in them), and the rest by the line they have, each topmost type with those under it. Not the types that only divide a list into sections."""
        def work():
            types = self.record_types()
            kinds = self.outline_kinds(space_type)
            divides = {t for k in kinds for f in types[k].fields if f.get("section") for x in f.get("target") or () for t in self.concrete([x])}
            held_by = lambda t, x: types[t].is_a(x)   # noqa: E731
            places = {t for t in kinds if any(held_by(t, x) and not types[u].is_a(x) for u in kinds for x in types[u].owner["target"])}
            tree = {t for t in kinds if t in places or any(held_by(p, x) for x in types[t].owner["target"] for p in places)}
            rest = [t for t in kinds if t not in tree and t not in divides]
            lines: dict[str, list[str]] = {}
            for t in rest:
                top = next((a for a in reversed(types[t].ancestors) if a in rest), t)
                lines.setdefault(top, []).append(t)
            return frozenset(tree), {t: tuple(ts) for t, ts in lines.items()}
        return self._worked_out(("panel kinds", space_type), work)

    def _panel_setup_kinds(self, member: dict) -> list[str]:
        """The types of what Setup holds that the member may read, by name."""
        views = self.view_type()   # (the views of the whole organization are how it works too)
        kept = {t: rt for t, rt in {**self.types_found_in_setup(), **({views: self.record_type(views)} if views else {})}.items()
                if not rt.abstract and t != type_of(setup_flow.KIND) and self.may_read(member, t)}   # (its own workflow is one, linked on its page)
        return sorted((t for t, rt in kept.items() if not any(a in kept for a in rt.ancestors)), key=lambda t: natural_key(kept[t].plural))

    def panel_elsewhere(self, member: dict) -> list[str]:
        """The types whose records no space holds, which the member may read, by name: agencies, watched pages, an organization's own types."""
        kept, spaces = self.kept_in_any_space(), {*self.space_types(), *self.types_found_in_setup(), *self.fixed_types(), self.view_type(), DRAWING_TYPE}
        types = {t: rt for t, rt in self.record_types().items() if t not in kept and t not in spaces and not (rt.abstract or rt.part_of or is_member_type(rt))
                 and self.may_read(member, t)}
        return sorted((t for t, rt in types.items() if not any(a in types for a in rt.ancestors)), key=lambda t: natural_key(types[t].plural))

    def kept_in_any_space(self) -> frozenset[str]:
        return self._worked_out(("kept in any space",), lambda: frozenset(k for s in self.space_types() for k in self.outline_kinds(s)))

    # ------------------------------------------------------------------ reading
    def panel(self, member: dict, here: Here | None = None, pages: frozenset[str] = frozenset()) -> Panel:
        """The panel beside a page, for the member: every line of it that is drawn. ``pages``: the pages of Nova's own that they may open."""
        kept, trail = self.panel_kept(member), self._panel_trail(member, here)
        shut, opened = set(kept["shut"]), [*kept["open"], *trail[1:]]
        if trail and trail[0] not in shut and trail[0].partition("/")[0] in {*self.space_types(), SETUP_TYPE}:
            opened.append(trail[0])   # a space's own page opens it, unless the person folded it there
        setup = self.setup_type() is not None and self.may_read(member, SETUP_TYPE)
        pins, of_spaces = kept["pins"], views_pinned(kept["pins"])[0]
        listed, more, homes = self._panel_spaces(member, [n for n in (*opened, *pins) if "#" not in n], of_spaces)
        if setup and not listed and SETUP_REF not in shut:   # a new organization is Setup: it is open until somebody folds it
            opened.append(SETUP_REF)
        tops = [*([self.face_of(member, self.records.read(*SETUP_REF.split("/")))] if setup else []), *listed]
        nodes = [Node("space", f"{r['resourceType']}/{r['id']}", r, holds=True) for r in tops]
        views = self.views_of_spaces(member, [n.id for n in nodes if n.id in opened and n.id != SETUP_REF], of_spaces)
        self._panel_fill(member, nodes, set(opened), trail, pages, views)
        top = self._panel_pins(member, pins, {n.id: n for n in nodes}, homes, views)
        out = Panel([n for n in nodes if n.id not in {x.id for x in top}], more, pins=top)
        if types := self.panel_elsewhere(member):
            out.elsewhere = Node("elsewhere", ELSEWHERE, holds=True, parts=[("", [Node("kind", f"{ELSEWHERE}#{t}", type=t) for t in types])]
                                 if ELSEWHERE in opened else None)
        drawn = {n.id for n in self._panel_every([*nodes, *([out.elsewhere] if out.elsewhere else [])])}
        up = {n.id for n in top if n.pin}
        out.current = next((n for n in trail if n in drawn or n in up), "")
        out.at_pin = out.current not in drawn and out.current in up
        return out

    def panel_part(self, member: dict, node: str, pages: frozenset[str] = frozenset()) -> Node | None:
        """One line of the panel with what is under it, for whoever opens it: a space, a record, or the line of a type in a space. None: there is
        no such line for them."""
        ref, _, tid = node.partition("#")
        if node == ELSEWHERE:
            types = self.panel_elsewhere(member)
            return Node("elsewhere", ELSEWHERE, holds=True, parts=[("", [Node("kind", f"{ELSEWHERE}#{t}", type=t) for t in types])]) if types else None
        got, rec = self.resolve_record(ref) if NODE.fullmatch(node) else (None, None)
        if rec is None or not self._panel_reads(member, [rec]):
            return None
        rec = self.reachable(self.redact_all(member, [rec]))[0]
        top = got.partition("/")[0] in {*self.space_types(), SETUP_TYPE}
        if tid and not top:   # only a space has lines of types
            return None
        if tid:
            space = Node("space", got, rec, holds=True)
            self._panel_fill(member, [space], {*self.panel_kept(member)["open"], got, f"{got}#{tid}"}, [], pages)
            return next((n for n in self._panel_every([space]) if n.id == f"{got}#{tid}"), None)
        out = Node("space" if top else "record", got, rec, holds=True)
        self._panel_fill(member, [out], {*self.panel_kept(member)["open"], got}, [], pages)
        return out

    @staticmethod
    def _panel_every(nodes: list[Node]):
        for n in nodes:
            yield n
            for _, rows in n.parts or ():
                yield from PanelMixin._panel_every(rows)

    def _panel_reads(self, member: dict, recs: list[dict]) -> bool:
        """Whether the member may open every one of these records, as a list of them would show it."""
        reach = self.reach(member)
        return all(self.may_read(member, r["resourceType"]) and not self.deleted_mark(r) and not reach.keeps_from(f"{r['resourceType']}/{r['id']}") for r in recs)

    def _panel_trail(self, member: dict, here: Here | None) -> list[str]:
        """The lines the page may be on, the closest first: its record, what it is kept in, up to the space. None for a record the member may not
        open: the page that says it is not there has the panel of any other such page, whatever space the record is in."""
        if here is None:
            return []
        if here.page:
            return [f"{SETUP_REF}#page:{here.page}", SETUP_REF]
        if here.view and not here.ref:   # only where it is pinned has it a line of its own
            return [view_line(here.view)]
        if here.type:
            up = SETUP_REF if here.type in (*self.types_found_in_setup(), self.view_type()) else here.space
            if not up and here.type in (*self.kept_in_any_space(), *self.space_types()):
                return []   # all there are, wherever they are kept: that is no one line of the panel
            up = up or ELSEWHERE
            saved = [f"{up}#filter:{s['id']}" for s in listing.links(self, member, here.type) if s["in"] == here.space and asked(s["query"]) == here.asked] if here.space else []
            return [*saved, *(f"{up}#{t}" for t in self._panel_names(here.type)), up]
        ref, rec = self.resolve_record(here.ref)
        if rec is None or not self._panel_reads(member, [rec]):
            return []
        if (home := schema.ref_of(rec.get("space")) if rec["resourceType"] == self.view_type() else None):   # the record of a space's view
            return [view_line(rec["id"], home), home] if self._may_open_space(member, home) else []
        if ref != SETUP_REF and (self.found_in_setup(ref) or rec["resourceType"] == self.view_type()):
            return [*(f"{SETUP_REF}#{t}" for t in self._panel_names(rec["resourceType"])), SETUP_REF]
        path = [(ref, rec), *((r, o) for r, o in self.owners_up(rec) if o is not None)]
        spaces = {*self.space_types(), SETUP_TYPE}
        top = next((i for i, (r, _) in enumerate(path) if r.partition("/")[0] in spaces), None)
        if top is None:
            return [*(f"{ELSEWHERE}#{t}" for t in self._panel_names(rec["resourceType"])), ELSEWHERE]
        out = path[:top + 1]
        space, first = out[-1][0], out[-2][1] if len(out) > 1 else None
        lines = [f"{space}#{t}" for r in dict.fromkeys([out[0][1]["resourceType"], *([first["resourceType"]] if first else [])]) for t in self._panel_names(r)] \
            if len(out) > 1 else []
        view = [view_line(here.view, space)] if here.view and len(out) == 1 else []
        return [*view, *(r for r, _ in out[:-1]), *lines, space]

    def _panel_names(self, tid: str) -> list[str]:
        """A type and those above it: the line of its records may be any of theirs."""
        rt = self.record_type_for_reading(tid)
        return [tid, *(rt.ancestors if rt is not None else ())]

    def _panel_where(self, member: dict, types: list[str], *more: dict) -> dict:
        """The condition of a member's list of these types: what is there for them."""
        return {"$and": [{"type": {"$in": types}, "data.meta.deleted": None}, self._listed_where(member, types, None, False) or {}, *more]}

    def _panel_title(self, types) -> dict:
        """The words a record is put in order by, as the database reads them: the field its title begins with."""
        paths: dict[str, list[str]] = {}
        for t in types:
            rt = self.record_type(t)
            named = re.match(r"\W*\{(\w+)", rt.title or "")
            f = rt.field(named.group(1)) if named else None
            if f is not None and f["type"] == "string" and "*" not in f["path"]:
                paths.setdefault(f["path"], []).append(t)
        return {"$toLower": {"$switch": {"branches": [{"case": {"$in": ["$type", ts]}, "then": {"$ifNull": [f"$data.{p}", ""]}} for p, ts in paths.items()],
                                         "default": ""}}} if paths else {"$literal": ""}

    def _panel_spaces(self, member: dict, keep, named=()) -> tuple[list[dict], bool, dict[str, dict]]:
        """The spaces the panel lists, by name, whether there are more, and those of ``named`` that the member may open, by reference, listed or
        not. ``keep``: those that are listed whatever their name is."""
        types = [t for t in self.space_types() if t != SETUP_TYPE and self.may_read(member, t)]
        if not types or not hasattr(self.records, "reindex"):
            return [], False, {}
        keep, also = set(keep), [r for r in dict.fromkeys([*keep, *named]) if r.partition("/")[0] in types]
        rows = self.db.records.aggregate([   # those that are kept in it come first, so that one question finds them and the first by name
            {"$match": self._panel_where(member, types)}, {"$project": {"n": self._panel_title(types), "k": {"$in": ["$_id", also]}}},
            {"$sort": {"k": -1, "n": 1, "_id": 1}}, {"$limit": SPACES + 1 + len(also)}])
        by_name = [r["_id"] for r in sorted(rows, key=lambda r: (r["n"], r["_id"]))]
        refs = {*by_name[:SPACES], *(r["_id"] for r in rows if r["_id"] in keep)}
        recs = {f"{r['resourceType']}/{r['id']}": r for r in self.reachable(self.redact_all(member, self.records.read_many(
            [*refs, *(r["_id"] for r in rows if r["k"])]).values()))}
        return (sorted((r for ref, r in recs.items() if ref in refs), key=lambda r: natural_key(self.title(r))), len(rows) > len(refs),
                {ref: recs[ref] for ref in named if ref in recs})

    def spaces_first(self, member: dict, rtype: str) -> list[str]:
        """The types of space that come before the first record of ``rtype``: those that hold the tree it is in, while the member has no space of
        any type to put one in. As the left panel lists them, so that spaces private to others read as none."""
        host = self._tree_host(member, rtype, None)
        types = [t for t in self._navigator_spaces(*host) if self.may_read(member, t)] if host and hasattr(self.records, "reindex") else []
        return types if types and not self._panel_spaces(member, ())[0] else []

    def _panel_pins(self, member: dict, pins: list[str], spaces: dict[str, Node], homes: dict[str, dict], views: dict[str, list]) -> list[Node]:
        """The lines of these pins, in their order, without those of what the member may not open: of a space its own, one of ``spaces``; of a view
        one that leads to it, where it is among ``views``, by the space, and the space among ``homes``, or one of the whole organization's."""
        everyone = self.views_of_everyone(member, ids) if (ids := views_pinned(pins)[1]) else {}
        out = []
        for pin in pins:
            home, vid = PIN.fullmatch(pin).groups()
            if not vid:
                out.append(spaces.get(pin))
            elif home == SETUP_REF:
                out.append(Node("view", pin, view=everyone[vid], pin=True) if vid in everyone else None)
            else:
                v = next((v for v in views.get(home, ()) if v.id == vid), None) if home in homes else None
                out.append(v and Node("view", pin, view=v, pin=True, home=homes[home]))
        return [n for n in out if n is not None]

    def _panel_fill(self, member: dict, nodes: list[Node], opened: set[str], trail: list[str], pages: frozenset[str], views: dict | None = None) -> None:
        """Read what is under each of ``nodes`` that is in ``opened``, and under each line of that that is open too, all in one go. ``views``: those of
        the spaces among them, where the caller has read them."""
        todo = [n for n in nodes if n.id in opened]
        if not todo:
            return
        spaces = [n for n in todo if n.what == "space" and n.id != SETUP_REF]
        types = [t for t in self.kept_in_any_space() if self.may_read(member, t)] if hasattr(self.records, "reindex") else []
        places = [n.id for n in todo if n.id != SETUP_REF] + [r for r in sorted(opened) if r.partition("/")[0] in types and "#" not in r]
        held = self._panel_held(member, dict.fromkeys(places), types, trail)
        recs = self._panel_records(member, held)
        views = self.views_of_spaces(member, [n.id for n in spaces]) if views is None else views
        saved = listing.links(self, member) if spaces else []
        shown: list[Node] = []

        def under(ref: str, of) -> tuple[list[Node], bool]:
            """The records kept in ``ref`` of the types ``of``, those that are open with what is under them."""
            found = [x for t in of for x in held.get((ref, t), ())]
            first = sorted(found, key=lambda x: (x["r"], not self.is_a(x["ref"].partition("/")[0], "Folder"), x["n"], x["ref"]))
            listed = {x["ref"] for x in first[:ROWS]} | {x["ref"] for x in found if x["ref"] in trail}
            rows = self.in_order([recs[x["ref"]] for x in first if x["ref"] in listed and x["ref"] in recs], self.folders_first)
            return [record(r) for r in rows], len(found) > len(listed)

        def record(r: dict) -> Node:
            n = Node("record", f"{r['resourceType']}/{r['id']}", r)
            if n.id in opened:
                rows, n.more = under(n.id, types)
                n.parts, n.holds = [("", rows)], bool(rows) or self.is_a(r["resourceType"], "Folder")
            shown.append(n)
            return n

        def kind(space: str, tid: str, of, view=None) -> Node:
            """The line of a type in a space: it opens to the records right in the space, but for a type whose records are in the outline."""
            n = Node("kind", f"{space}#{tid}", type=tid, view=view)
            if not any(t in tree for t in of):
                n.holds = any(held.get((space, t)) for t in of)
                if n.id in opened and n.holds:
                    rows, n.more = under(space, of)
                    n.parts = [("", rows)]
            return n

        for n in todo:
            if n.id == SETUP_REF:
                n.parts = self._panel_setup(member, pages)
                continue
            if n.what == "record":
                rows, n.more = under(n.id, types)
                n.parts = [("", rows)]
                continue
            tree, lines = self.panel_kinds(n.rec["resourceType"])
            structure = space_panel.structure(self, n.rec)
            every, mine = space_panel.every(structure), views.get(n.id, [])
            called = lambda name, vs: next((v for v in vs if v.title.casefold() == name.casefold()), None)   # noqa: E731
            alone = {v.id for s in every if s.shows == space_panel.VIEW and (v := called(s.view, mine))}
            named = {t for s in every if s.shows == space_panel.KIND for t in types if self.is_a(t, s.type)}

            def rows_of(s) -> list[Node]:
                if s.shows == space_panel.VIEWS:
                    return [Node("view", view_line(v.id, n.id), view=v) for v in mine if v.id not in alone]
                if s.shows == space_panel.VIEW:
                    return [Node("view", view_line(v.id, n.id), view=v) for v in [called(s.view, mine)] if v is not None]
                if s.shows == space_panel.KIND:
                    of = [t for t in types if self.is_a(t, s.type) and (t in tree or any(t in ts for ts in lines.values()))]
                    return [kind(n.id, s.type, of, called(s.view, mine) if s.view else None)] if of else []
                if s.shows == space_panel.OUTLINE:
                    rows, n.more = under(n.id, [t for t in types if t in tree and t not in named])
                    return rows
                if s.shows == space_panel.KINDS:
                    of = {t: [x for x in ts if x in types and x not in named] for t, ts in lines.items()}
                    there = [t for t, ts in of.items() if any(held.get((n.id, x)) for x in ts)]
                    return [kind(n.id, t, of[t]) for t in specifications.in_order(self, n.rec, sorted(there, key=lambda t: natural_key(self.record_type(t).plural)))]
                return []
            n.parts = self._panel_parts(structure, rows_of)
            if own := [Node("filter", f"{n.id}#filter:{s['id']}", saved=s) for s in saved if s["in"] == n.id]:   # the person's own, after what everybody has
                n.parts.append(("Your saved filters", own))
        self._panel_holds(member, shown, types)

    @staticmethod
    def _panel_parts(structure, rows_of) -> list[tuple[str, list[Node]]]:
        """The sections of a structure with their lines, each heading once; one with nothing under it is not there."""
        parts = [(s.text, [r for x in s.under for r in rows_of(x)]) if s.shows == space_panel.HEADING else ("", rows_of(s)) for s in structure]
        return [(text, rows) for text, rows in parts if rows]

    def _panel_setup(self, member: dict, pages: frozenset[str]) -> list[tuple[str, list[Node]]]:
        """What Setup holds, as Nova's own structure has it: each type of record kept there, also one there is nothing of yet, and pages."""
        structure, kinds = space_panel.entries(space_panel.SETUP), self._panel_setup_kinds(member)
        named = {t for s in space_panel.every(structure) if s.shows == space_panel.KIND for t in kinds if self.is_a(t, s.type)}

        def rows_of(s) -> list[Node]:
            if s.shows == space_panel.PAGE:
                return [Node("page", f"{SETUP_REF}#page:{s.page}", page=s.page)] if s.page in pages else []
            of = [t for t in kinds if self.is_a(t, s.type)] if s.shows == space_panel.KIND else [t for t in kinds if t not in named] if s.shows == space_panel.KINDS else []
            return [Node("kind", f"{SETUP_REF}#{t}", type=t) for t in of]
        return self._panel_parts(structure, rows_of)

    def _panel_held(self, member: dict, places, types: list[str], trail: list[str]) -> dict[tuple[str, str], list[dict]]:
        """What is kept right in each of ``places``: by the place and the type, the first ``ROWS`` and one more, in order, as
        ``{"ref", "r" (its rank there), "n" (what it is put in order by)}``. One question for all of them; what the page is on is among them wherever it stands."""
        if not places or not types:
            return {}
        names = {n: ref for ref in places for n in self._names_at(ref)}
        hidden = [{"type": t, f"data.{rt.lifecycle['path']}": {"$in": sorted(hide)}} for t in types
                  if (rt := self.record_type(t)).lifecycle and (hide := (rt.navigator or {}).get("hide"))]
        aside = {"$or": [{"$nor": hidden}, {"_id": {"$in": trail}}]} if hidden else {}   # (the open record is never hidden for the state it is in)
        kept = {"$project": {"p": PLACE, "t": "$type", "n": self._panel_title(types),
                             "r": {"$cond": [{"$eq": ["$data.meta.rank.in", PLACE]}, "$data.meta.rank.at", "~"]}}}   # (after every rank: none)
        out: dict[tuple[str, str], list[dict]] = {}
        for row in self.db.records.aggregate([
                {"$match": self._panel_where(member, types, _kept_at(names), aside)}, kept, {"$sort": {"r": 1, "n": 1, "_id": 1}},
                {"$group": {"_id": {"p": "$p", "t": "$t"}, "rows": {"$firstN": {"input": {"ref": "$_id", "r": "$r", "n": "$n"}, "n": ROWS + 1}}}}]):
            out.setdefault((names[row["_id"]["p"]], row["_id"]["t"]), []).extend(row["rows"])
        missing = [r for r in trail if r.partition("/")[0] in types and "#" not in r and not any(x["ref"] == r for rows in out.values() for x in rows)]
        if missing:   # past the first of its place
            for row in self.db.records.aggregate([{"$match": self._panel_where(member, types, {"_id": {"$in": missing}})}, kept]):
                if row.get("p") in names:   # (of a type that spaces hold, and in none itself)
                    out.setdefault((names[row["p"]], row["t"]), []).append({"ref": row["_id"], "r": row["r"], "n": row["n"]})
        return out

    def _panel_records(self, member: dict, held) -> dict[str, dict]:
        """The records that were found, as the member may see them, in one read."""
        refs = [x["ref"] for rows in held.values() for x in rows]
        recs = self.reachable(self.redact_all(member, self.records.read_many(refs).values())) if refs else []
        return {f"{r['resourceType']}/{r['id']}": r for r in recs}

    def _panel_holds(self, member: dict, shown: list[Node], types: list[str]) -> None:
        """Say of each record listed whether something is under it that the member may open: a folder always opens, any other only then."""
        ask = {}
        for n in shown:
            t = n.rec["resourceType"]
            if n.parts is not None:
                continue
            n.holds = self.is_a(t, "Folder")
            if not n.holds and any(self.is_a(t, x) for u in types for x in self.record_type(u).owner["target"]):
                ask.update(dict.fromkeys(self._names_at(n.id), n))
        if ask:
            for row in self.db.records.aggregate([{"$match": self._panel_where(member, types, _kept_at(ask))}, {"$group": {"_id": PLACE}}]):
                ask[row["_id"]].holds = True
