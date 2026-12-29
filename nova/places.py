"""Places: where a record may be kept. A record that is owned (a document, a folder, a template, a package) is kept in a place, a
space or a folder, and not every place takes it: not the record itself or what is inside it, not a folder a package locks or
keeps as it was, not a closed one, and a package never below another. One function, ``Places.problem``, says why a place
refuses a record of a type, in words, and every page that offers a place (the Location field, a start form's place), every
start guard that checks one before anything is made, and the server's own check that a record stays in its space ask it, so what is
offered is what the server accepts.

A ``Places`` index reads what it needs once and works from memory: ``load`` reads the organization's places (one search
for each type, and one more as the member for what they reach) and the owner, the chain up, the package a place is in and its
path follow from those, with no read for each place or each ancestor. A place not loaded is read once when it is asked for."""
from __future__ import annotations

from . import schema, specifications
from .owners import MAX_OWNER_DEPTH, Package, deep_words


class Places:
    """An index of the places a record may be kept in. ``me``: the member the paths, the offer and the words of a refusal are for (what
    they may read); None: everything (the server's own checks), and no package is named (``Hub.package_told``)."""

    def __init__(self, hub, me: dict | None = None):
        self.hub, self.me = hub, me
        self.recs: dict[str, dict | None] = {}     # every place read: ref -> record (None: not there)
        self.seen: set[str] | None = None            # the refs ``me`` reaches among those loaded (None: no member: all)
        self._loaded: set[str] = set()               # the types ``load`` searched for what ``me`` reaches
        self._scopes = None                          # ``me``'s reach under scopes, built when first asked
        self._reach: dict[str, bool] = {}            # a place of another type, asked one by one: ref -> reached
        self._chain: dict[str, list[str]] = {}
        self._holds_package: dict[str, bool] = {}
        self._not_offered: dict[tuple, str] = {}
        self._held_words: dict[str, str] = {}   # why a package takes nothing, said once for all it holds: its ref -> the words
        self._levels: dict[str, int] = {}            # how many levels of records are under one that would be moved

    # ------------------------------------------------------------------ reading
    def load(self, kinds) -> "Places":
        """Read every record of the types ``kinds`` (and the types of packages, which hold places) once."""
        hub = self.hub
        types = list(dict.fromkeys([*hub.concrete(list(kinds)), *hub.package_types()]))
        if self.me is not None and self.seen is None:
            self.seen = set()
        for t in types:
            if hub.record_type(t) is None:
                continue
            self._loaded.add(t)
            for r in hub.records.search(t, limit=None):
                self.recs[f"{t}/{r['id']}"] = r
            if self.me is not None and hub.may_read(self.me, t):
                for r in hub.records.search(t, limit=None, **hub._reach_arg(self.me, [t], aside=True)):
                    self.seen.add(f"{t}/{r['id']}")
        return self

    def get(self, ref: str | None) -> dict | None:
        """The record ``ref`` names, read once (in the type it is stored as: a reference may name a type above it)."""
        if not isinstance(ref, str) or "/" not in ref:
            return None
        if ref not in self.recs:
            self.recs[ref] = self.hub.records.read(*ref.split("/", 1))
        return self.recs[ref]

    def reaches(self, ref: str) -> bool:
        """Whether ``me`` may read this place (no member: yes)."""
        if self.me is None:
            return True
        t = ref.split("/", 1)[0]
        if t in self._loaded:   # its type was searched for what ``me`` reaches
            return ref in (self.seen or ()) and self.hub.may_read(self.me, t)
        if ref not in self._reach:   # an owner of another type (the space above a folder), read lazily: asked as one record is
            hub = self.hub
            if self._scopes is None:
                self._scopes = hub.reach(self.me)   # built once for this index
            self._reach[ref] = (bool(hub.record_type(t)) and self.get(ref) is not None and hub.may_read(self.me, t)
                                and not hub.kept_from(self.me, ref, reach=self._scopes))
        return self._reach[ref]

    def type_of(self, ref: str):
        rec = self.get(ref)
        return self.hub.record_type_for_reading((rec or {}).get("resourceType") or ref.split("/", 1)[0]) if rec else None

    def owner(self, ref: str) -> str | None:
        """The place that owns this one, as it is stored, or None."""
        rec, rt = self.get(ref), self.type_of(ref)
        if rec is None or rt is None or not rt.owner:
            return None
        up = schema.ref_of(schema.first(rec, rt.owner["path"]))
        return up if isinstance(up, str) and "/" in up else None

    def chain(self, ref: str) -> list[str]:
        """The places above ``ref``, its owner first and the root last."""
        if ref not in self._chain:
            out, seen, cur = [], {ref}, self.owner(ref)
            while cur and cur not in seen and len(out) < MAX_OWNER_DEPTH and self.get(cur) is not None:
                out.append(cur)
                seen.add(cur)
                cur = self.owner(cur)
            self._chain[ref] = out
        return self._chain[ref]

    def root(self, ref: str) -> str | None:
        """The space a place is in: the top of its chain (the place itself when it has no owner)."""
        up = self.chain(ref)
        return up[-1] if up else ref

    def label(self, ref: str) -> str:
        """A place named by where it is: its owners' titles from the root down, then its own title and key (Space › Folder ›
        Folder (DFOLD-3)), every part beginning with its title. An owner ``me`` may not read is not named: one between two named places is left as "…", and
        the ones above the first place ``me`` may read are left out, so the label starts at what they read (never a
        lone "…" in front, which reads as a label that was cut off)."""
        hub = self.hub
        rec = self.get(ref)
        if rec is None:
            return ref
        names = []
        for up in reversed(self.chain(ref)):
            names.append(hub.title(self.get(up)) if self.reaches(up) else "…")
        while names and names[0] == "…":
            names.pop(0)
        flat = [n for i, n in enumerate(names) if not (n == "…" and i and names[i - 1] == "…")]
        return " › ".join([*flat, hub.labelled(rec, key_last=True)])

    # ------------------------------------------------------------------ packages
    def package_at(self, ref: str, *, itself: bool = True) -> Package | None:
        """The package that governs what is kept at ``ref``: ``ref`` itself when it is one (``itself``), else the nearest package
        above it when that one governs a place of its type (``Hub.package_lock`` asks the same)."""
        hub = self.hub
        packages = hub.package_types()
        if not packages:
            return None
        rt = self.type_of(ref)
        for i, r in enumerate([ref, *self.chain(ref)]):
            rec = self.get(r)
            prt = packages.get((rec or {}).get("resourceType") or "")
            if prt is None:
                continue
            if i == 0 and not itself:
                continue
            if i > 0 and not (rt is not None and any(rt.is_a(c) for c in prt.package["contents"])):
                return None
            state = schema.first(rec, prt.lifecycle["path"]) if prt.lifecycle else None
            return Package(hub, r, prt, state, hub.package_hold(prt, state))
        return None

    def any_package_at(self, ref: str) -> Package | None:
        """The nearest package at or above ``ref``, whatever it governs (a package is never kept below one)."""
        hub = self.hub
        packages = hub.package_types()
        for r in [ref, *self.chain(ref)] if packages else []:
            rec = self.get(r)
            prt = packages.get((rec or {}).get("resourceType") or "")
            if prt is not None:
                state = schema.first(rec, prt.lifecycle["path"]) if prt.lifecycle else None
                return Package(hub, r, prt, state, hub.package_hold(prt, state))
        return None

    def closed(self, ref: str) -> bool:
        """Whether the place takes nothing new: put aside (a folder removed), sealed in its lifecycle, or closed by its type's
        ``adds_when``."""
        hub = self.hub
        rec = self.get(ref)
        rt = hub.type_for(self.type_of(ref), rec) if rec else None
        if rt is None:
            return False
        if hub.is_gone(rec, rt):
            return True
        lc = rt.lifecycle
        if schema.sealed(rt, schema.first(rec, lc["path"]) if lc else None):
            return True
        when = rt.doc.get("adds_when")
        return bool(when) and not schema.expr.holds(
            when, schema.check_context(rt, rec, hub.engine.now().date().isoformat()))

    # ------------------------------------------------------------------ the one question
    def problem(self, rt, ref: str, *, source: str | None = None, rec: dict | None = None) -> str:
        """Why a record of the type ``rt`` may not be kept at ``ref``, in words, or "" when it may. ``source``: a record that
        stays where it is (what a start is about): the place may not be it or inside it. ``rec``: a record already made that
        would be moved (a record is not kept in itself or what is inside it). The same words go to the picker (which leaves the
        place out), the start guard (which refuses before anything runs) and the server."""
        hub = self.hub
        place = self.get(ref)
        pt = self.type_of(ref)
        if place is None or pt is None or hub.deleted_mark(place):
            return "There is no such place."

        def name() -> str:   # read only when it is said
            return (hub.key_of(ref) or hub.title(place) or ref) if self.reaches(ref) else "That place"

        if rt is not None and rt.owner and not may_hold(pt, rt):
            return not_a_place(rt, name())
        mine = f"{rec['resourceType']}/{rec['id']}" if rec and rec.get("id") and rec.get("resourceType") else None
        why = self.not_offered(rt, ref, mine)
        if why:
            return why
        for src in (s for s in (source, mine) if s):
            if ref == src or src in self.chain(ref):
                return f"{name()} is {hub.key_of(src) or src} itself, or inside it."
        if rt is not None and rt.owner and self._too_deep(ref, mine):
            return deep_words(rt)
        pkg = self.package_at(ref, itself=True)
        if pkg is not None and pkg.hold in ("locked", "frozen", "let_go"):   # let go (released): it governs nothing now, and takes nothing new
            if pkg.ref not in self._held_words:
                self._held_words[pkg.ref] = (hub.package_closed_words if pkg.hold == "let_go" else hub.package_lock_words)(pkg, self.me)
            return self._held_words[pkg.ref]
        if self.closed(ref):
            return f"{name()} takes nothing new: it is closed."
        if rt is not None and rt.package:
            inside = self.any_package_at(ref)
            if inside is not None:
                called = hub._package_name(inside, self.me, instead="a package")
                return (f"{name()} is in {called}: a package holds documents and folders, never another "
                        f"template or document package.")
        elif rt is not None and mine and self.any_package_at(ref) is not None and self._holds_a_package(mine):
            return (f"{hub.key_of(mine) or mine} holds a template or document package, so it is not kept "
                    f"{self._into(self.any_package_at(ref))}: a package never holds another.")
        return ""

    def _too_deep(self, ref: str, mine: str | None) -> bool:
        """Whether a record kept at ``ref`` would be further from its space than a chain of owners is read (``OwnersMixin.too_deep``):
        a new one, or ``mine`` with all that is under it."""
        up = 1 + len(self.chain(ref))
        if not mine or up > MAX_OWNER_DEPTH:
            return up > MAX_OWNER_DEPTH
        if mine not in self._levels:
            self._levels[mine] = self.hub.levels_below(mine)
        return up + self._levels[mine] > MAX_OWNER_DEPTH

    def space(self, ref: str) -> str | None:
        """The space a place is in: the nearest at or above it, or None."""
        spaces = self.hub.space_types()
        return next((r for r in [ref, *self.chain(ref)] if r.partition("/")[0] in spaces), None)

    def not_offered(self, rt, ref: str, mine: str | None = None) -> str:
        """Why the space ``ref`` is in does not offer the type ``rt`` (``specifications.refusal``), in words, or "". ``mine``: a record
        already made, which may stay in the space it is in, and brings what it holds to another."""
        space = self.space(ref) if rt is not None else None
        if space is None or mine and self.space(mine) == space:
            return ""
        if (key := (rt.id, space, mine)) not in self._not_offered:
            self._not_offered[key] = specifications.refusal(self.hub, rt, self.get(space), self.hub.owned_below(mine) if mine else (), self.me)
        return self._not_offered[key]

    def _into(self, pkg) -> str:
        return f"in {self.hub._package_name(pkg, self.me)}" if self.hub.package_told(pkg, self.me) else "there"

    def _holds_a_package(self, ref: str) -> bool:
        if ref not in self._holds_package:
            self._holds_package[ref] = any(
                (t := self.hub.record_type_for_reading(r.split("/", 1)[0])) is not None and t.package
                for r in self.hub.owned_below(ref))
        return self._holds_package[ref]

    def kept_in_words(self, rt, before: dict, after: dict) -> str:
        """Why a record already made (``before``) may not be kept where ``after`` puts it, in words, or "": a record stays in the
        space it is kept in (a private space's record is never put where another space's readers read it); it moves
        within it."""
        if not (rt.owner and rt.parent):
            return ""
        old = schema.ref_of(schema.first(before, rt.owner["path"]))
        new = schema.ref_of(schema.first(after, rt.owner["path"]))
        if not old or not new or old == new:
            return ""
        was, now = self.root(old), self.root(new)
        if was == now:
            return ""
        hub = self.hub
        who = hub.short_title(before) or "It"
        return f"{who} is kept in {hub.title(self.get(was)) or was}: it moves only within it."


def may_hold(place_type, rt) -> bool:
    """Whether a record of ``place_type`` may be the place a record of ``rt`` is kept in: one of the types that may own it, or a type
    under one. The part of ``Places.problem`` that is the same for every record of the two types."""
    return bool(rt.owner) and any(place_type.is_a(x) for x in rt.owner["target"])


def home_field(rt, place_type) -> dict | None:
    """The field that says a new record of ``rt`` is kept in a record of ``place_type``: its owner, where that type may own one, else
    its parent. None: it is kept in no such record."""
    if may_hold(place_type, rt):
        return rt.field(rt.owner["field"])
    up = rt.field(rt.parent) if rt.parent else None
    return up if up and any(place_type.is_a(x) for x in up.get("target") or ()) else None


def not_a_place(rt, name: str) -> str:
    """The words for a place whose type never holds a record of ``rt`` (``may_hold``). ``name``: what the place is called."""
    return f"{name} is not a place {schema.a_an(schema.mid_sentence(rt.label))} may be kept in."


def moves_by_place(hub, rt) -> bool:
    """Whether a record of ``rt`` is moved to another place by ``Hub.place``: its owner and its parent are one place. It has both and is no
    part of its owner, and its parent is its owner field itself, or names only types that may own it and kinds of folder, one of
    them at least a type that may own it (every tree of folders, ``is_folder_tree``, and a type that sits under its own kind).
    Read from the type; a type whose parent is not its owner is not one."""
    if rt is None or not (rt.owner and rt.parent) or rt.part_of:
        return False
    if rt.parent == rt.owner["field"]:
        return True
    kinds = [hub.record_type(t) for t in hub.concrete((rt.field(rt.parent) or {}).get("target") or [])]
    return all(k is not None and (may_hold(k, rt) or k.is_a("Folder")) for k in kinds) and any(may_hold(k, rt) for k in kinds)


def kept_at(rt, rec: dict) -> str | None:
    """Where a record is kept now, as its tree shows it: the record its parent names, else its owner. The two are one record or its
    parent is empty (``Hub.owner_follows_parent``), unless a write gave it both and they differ."""
    up = schema.ref_of(schema.first(rec, rt.parent)) if rt.parent else None
    return up or (schema.ref_of(schema.first(rec, rt.owner["path"])) if rt.owner else None)


def kept_where(rt, rec: dict, there: dict, listed: bool = False) -> dict:
    """``rec`` as if it were kept where ``there`` (another version of it) is: its owner and its parent are that one's, the rest its own.
    ``listed``: and where it is listed there (``schema.place_paths``)."""
    paths = schema.place_paths(rt) if listed else \
        {p for p in ((rt.owner or {}).get("path"), rt.parent and rt.field(rt.parent)["path"]) if p}
    for path in paths:
        rec = schema.put(rec, path, schema.first(there, path))
    return {k: v for k, v in rec.items() if v is not None or k not in paths}


def is_folder_tree(hub, rt) -> bool:
    """Whether ``rt`` sits in a tree of folders (the core ``Folder`` base) that is one with its owners: owned, its parent
    field naming only kinds of folder, and the owner following the parent (``Hub.owner_follows_parent``)."""
    if rt is None or not (rt.owner and rt.parent and not rt.part_of) or rt.parent == rt.owner["field"]:
        return False
    kinds = hub.concrete((rt.field(rt.parent) or {}).get("target") or [])
    return bool(kinds) and all((k := hub.record_type(t)) is not None and k.is_a("Folder") for t in kinds) \
        and bool(set(kinds) & set(hub.concrete(rt.owner["target"])))
