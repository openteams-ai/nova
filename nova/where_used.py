"""Where a definition is used: the definitions that name it, the spaces it counts in and the records it holds for. Mixed into Hub.

Of a record of some type, on some workflow, kept in a space or in none, each kind of definition says whether it holds for it
(:meth:`WhereUsedMixin._holds_for`), and everything here is counted with that one answer: a definition reaches a space where it holds for a
record that is there, or would for a new one the space offers. A change to several reaches what any of them does, each record once.

Records and spaces are counted whoever may read them. Who is told a space's name is the page's to ask (``nova/web/used_pages.py``)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import cache

from . import gates, schema, specifications
from .actions import key_of

Holds = Callable[[str, "str | None", "str | None"], bool]   # of a record's type, workflow and space


@dataclass(frozen=True)
class Reach:
    """``spaces``: by reference; ``records``: how many, in those spaces and in none."""
    spaces: tuple[str, ...]
    records: int


class WhereUsedMixin:
    # ------------------------------------------------------------------ what names it
    def workflows_using(self, kind: str, did: str) -> list:
        """The workflows in force with a step that uses a block, an action or a skill, with a way out behind a gate, or about a record
        type."""
        uses = {"block": lambda wf: any(s.block == did for s in wf.steps), "action": lambda wf: any(s.action == key_of(did) for s in wf.steps),
                "skill": lambda wf: any(s.skill == did for s in wf.steps), "gate": lambda wf: did in gates.named_in(wf),
                "type": lambda wf: wf.record == did}.get(kind)
        return [w["workflow"] for w in self.workflows() if uses(w["workflow"])] if uses else []

    def used_by(self, kind: str, did: str) -> list[tuple[str, str]]:
        """The definitions in force that name this one, each as ``(kind, id)``; a specification's kind is its type."""
        out = [("workflow", wf.id) for wf in self.workflows_using(kind, did)]
        types = self.record_types().values()
        if kind == "workflow":
            out += [("type", rt.id) for rt in types if did in self._own_workflows(rt)]
        elif kind == "type":
            out += [("type", rt.id) for rt in types if rt.id != did and did in rt.ancestors]
            out += [("gate", gid) for gid in self._def_ids("gate") if (g := self._def_get("gate", gid)) and did in g.types]
        elif kind == "screen":
            out += [("type", rt.id) for rt, _ in self.shown_as(did)]
        given = specifications.named_in(self, kind, did)
        return list(dict.fromkeys([*out, *(tuple(ref.split("/", 1)) for ref in given)]))

    def _own_workflows(self, rt) -> set[str]:
        """The workflows a type names for its records: its own, or those the record that holds one chooses between."""
        if not rt.workflow:
            return set()
        return {rt.workflow["id"], *(self._scope_choices(rt, {})[0] if rt.workflow.get("from") else ())}

    # ------------------------------------------------------------------ what it holds for
    def _holds_for(self, kind: str, did: str, spaces: dict[str, dict]) -> tuple[set[str], Holds]:
        """The types whose records the definition may hold for, and whether it does for one. ``spaces``: every space, by reference."""
        if kind in specifications.KINDS:
            ref = f"{kind}/{did}"
            return set(self.kept_in_spaces()), lambda t, w, s: specifications.followed(self, kind, spaces.get(s)) == ref
        if kind == "type":
            return set(self.family(did)), lambda t, w, s: True
        if kind == "screen":
            names: dict[str, set[str]] = {rt.id: set(n) for rt, n in self.shown_as(did)}
            for g in specifications.screens_given(self):
                if g["screen"] == did:
                    names.setdefault(g["type"], set()).add(g["action"])

            def shown(t, w, s):   # as the page asks it, of a record in that space, or in none
                rt, at = self.record_type(t), spaces.get(s) or {"resourceType": t}
                return any(self.shared_screen_of(rt, n, at)[0] == did for n in names[t])
            return set(names), shown
        flows = {did} if kind == "workflow" else {wf.id for wf in self.workflows_using(kind, did)}
        about = {wf.record for wid in flows if (wf := self._active_workflow(wid)) is not None and wf.record}
        return {t for b in about for t in self.family(b)}, lambda t, w, s: w in flows

    def reach_of(self, parts: list[tuple[str, str]]) -> Reach:
        """What the definitions ``parts`` (``(kind, id)`` each) reach together, as they are now."""
        spaces = self._every_space()
        like = self._one_set_up_like(spaces)   # what holds in a space holds in each that is set up like it: asked of one of them
        holds = [self._holds_for(kind, did, spaces) for kind, did in parts]
        types = {t for ts, _ in holds for t in ts if self.record_type(t) is not None}

        @cache
        def any_does(t, w, s) -> bool:
            return any(t in ts and test(t, w, s) for ts, test in holds)
        named = {f"{kind}/{did}" for kind, did in parts if kind in specifications.KINDS}
        by_name = {s for s in set(like.values()) if named & set(self._set_up_by(spaces[s]).values())}   # a space follows these, whatever it holds
        reached = {s for s in spaces if like[s] in by_name}
        records = 0
        for t, w, s, n in self._kept_where(sorted(types), set(spaces)):
            if any_does(t, w, like.get(s)):
                records += n
                reached |= {s} - {None}
        offered = {st: types & set(self.kept_in_spaces()) & set(self.outline_kinds(st)) for st in self.space_types()}

        @cache
        def would(s) -> bool:
            """Whether any holds for a new record the space offers."""
            return any(any_does(t, self._workflow_of_new(t, spaces[s]), s) for t in offered[spaces[s]["resourceType"]]
                       if not specifications.refusal(self, self.record_type(t), spaces[s]))
        return Reach(tuple(sorted(s for s in spaces if s in reached or would(like[s]))), records)

    def _set_up_by(self, space: dict) -> dict[str, str]:
        """The specification of each kind that holds in a space, as ``specifications.followed`` says it: ``{kind: specification}``."""
        return {k: specifications.followed(self, k, space) for k in specifications.KINDS}

    def _one_set_up_like(self, spaces: dict[str, dict]) -> dict[str, str]:
        """For each space the first one of its type that follows the same specifications."""
        first: dict[tuple, str] = {}
        return {s: first.setdefault((rec["resourceType"], *self._set_up_by(rec).values()), s) for s, rec in spaces.items()}

    def _workflow_of_new(self, t: str, space: dict) -> str | None:
        """The workflow a new record of the type is given in the space."""
        rt = self.record_type(t)
        return specifications.workflow_of(self, rt, space) or (rt.workflow or {}).get("id")

    def _every_space(self) -> dict[str, dict]:
        """Every space there is, by reference."""
        found = {t: self.records.search(t, limit=None) for t in self.space_types()}
        return {f"{t}/{r['id']}": r for t, rows in found.items() for r in self.without_gone(rows)}

    def _kept_where(self, types: list[str], spaces: set[str]) -> list[tuple[str, str | None, str | None, int]]:
        """How many records of each of these types follow which workflow in which space (None: in none): ``(type, workflow, space, how
        many)``, not those put aside. A space is in itself."""
        at_path: dict[str | None, list[str]] = {}
        for t in types:
            rt = self.record_type(t)
            at_path.setdefault("_id" if rt.space else f"data.{rt.owner['path']}" if rt.owner else None, []).append(t)
        rows = []
        for path, some in at_path.items():
            aside = self._aside_asks(some)
            there = {"type": {"$in": some}, "data.meta.deleted": None, **({"$nor": aside} if aside else {})}
            by = {"t": "$type", "w": "$workflow", **({"o": f"${path}"} if path else {})}
            rows += [(r["_id"]["t"], r["_id"].get("w"), schema.ref_of(r["_id"].get("o")), r["n"])
                     for r in self.db.records.aggregate([{"$match": there}, {"$group": {"_id": by, "n": {"$sum": 1}}}])]
        home = self._space_of_each({o for _, _, o, _ in rows if o}, spaces)
        return [(t, w, home.get(o), n) for t, w, o, n in rows]

    def _space_of_each(self, refs: set[str], spaces: set[str]) -> dict[str, str | None]:
        """The space each of these records is in, or is, a level of owners read at a time."""
        up: dict[str, str | None] = {}
        level = refs - spaces
        while level:
            got = self.records.read_many(sorted(level))
            for ref in level:
                rec = got.get(ref) or self.resolve_record(ref)[1]   # (by the name its type had before)
                rt = self.record_type_for_reading((rec or {}).get("resourceType") or "")
                up[ref] = schema.ref_of(schema.first(rec, rt.owner["path"])) if rt is not None and rt.owner else None
            level = {o for o in up.values() if o and o not in up and o not in spaces}

        def home(ref):
            seen = set()
            while ref and ref not in spaces and ref not in seen:
                seen.add(ref)
                ref = up.get(ref)
            return ref if ref in spaces else None
        return {r: home(r) for r in refs}

    def spaces_set_up(self) -> dict[str, dict[str, str]]:
        """Every space with the specification of each kind it follows: ``{space: {kind: specification}}``, by reference."""
        kinds = {st: set(specifications.fields_of(self.record_type(st))) for st in self.space_types()}
        kinds = {st: k | set(specifications.NAMES) if specifications.SPACE in k else k | {specifications.RECORDS} if specifications.PERMISSIONS in k else k
                 for st, k in kinds.items()}
        return {s: {k: ref for k, ref in self._set_up_by(rec).items() if k in kinds[rec["resourceType"]]} for s, rec in self._every_space().items()}
