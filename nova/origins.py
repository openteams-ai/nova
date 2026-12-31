"""Which module or connector a choice came with (#787), in the words a list shows beside it: ``Hub.origin(kind, id)``, the one
place every list asks. The module's own name, with ", changed here" where the organization says something else than the module
does now; nothing for what the organization made itself and for what is Nova's own, so the words always mean that a module brought it.

Worked out for a kind as a whole, not for a choice: a list of two hundred reads what a list of two does."""

from __future__ import annotations

from . import definitions, remarks
from . import actions as actionsmod
from . import pack as packmod
from .store import ASC

CHANGED = ", changed here"


class OriginsMixin:
    """Mixed into the hub."""

    def _bringers(self) -> list:
        return [*self.pack.modules, *self.pack.connectors] if isinstance(self.pack, packmod.Pack) else []

    def module_said(self, mid: str | None) -> str:
        """A module or a connector by its own name; nothing for ``''``, the organization."""
        if not mid:
            return ""
        return next((m.organization.get("name") or m.id for m in self._bringers() if m.id == mid), mid)

    def origin(self, kind: str, did: str) -> str:
        """Where the choice ``did`` of this ``kind`` came from. ``kind``: a kind of definition (``KINDS``, or ``view``), a
        ``group``, or a ``provider`` of what a step may read."""
        mid, changed = self.brought(kind, did)
        return self.module_said(mid) + CHANGED * changed

    def brought(self, kind: str, did: str) -> tuple[str, bool]:
        """The module or connector that brought one (``''``: none did), and whether the organization says something else now."""
        if kind == "provider":
            found = self._worked_out(("origins", kind), lambda: {name: (m.id, False) for m in self._bringers() for name in m.providers})
        elif kind in ("view", "group"):   # records: read once for a page
            found = self._row_once(("origins", kind), self._view_origins if kind == "view" else self._group_origins)
        else:
            found = self._worked_out(("origins", kind), lambda: self._definition_origins(kind))
        return found.get(did, ("", False))

    def _definition_origins(self, kind: str) -> dict[str, tuple[str, bool]]:
        table, col = self.KINDS[kind]
        first: dict[str, str] = {}
        for r in self.db[table].find({}, sort=[("version", ASC)], fields=[col, "module"]):
            first.setdefault(r[col], r.get("module") or "")
        shipped: dict[str, tuple] = {}   # who ships it now (a definition handed from one module to another is the other's)
        for m in self._bringers():
            if kind == "skill":
                shipped.update({did: (m.id, sk.source) for did, sk in m.skills.items()})
            else:
                ids = {"type": m.type_sources, "block": m.block_sources, "action": m.action_sources, "workflow": m.workflow_sources,
                       "gate": m.gate_sources, "screen": m.screen_sources, "settings": m.settings_sources}.get(kind, {})
                shipped.update({did: (m.id, src) for did, src in ids.items()})
        out = {did: (mid, False) for did, mid in first.items() if mid}
        out.update({did: (mid, False) for did, (mid, _) in shipped.items()})
        if out:
            for row in self.db[table].find({col: {"$in": sorted(out)}, "status": "active"}, fields=[col, "source", "module"]):
                mid, text = shipped.get(row[col], ("", None))
                if text is not None and row.get("module") != mid and not remarks.same_meaning(
                        row["source"], definitions.keep_others(text, row["source"], mid)):
                    out[row[col]] = (mid, True)
        return out

    def _view_origins(self) -> dict[str, tuple[str, bool]]:
        rtype = self.view_type()
        rows = {r["_id"].partition("/")[2]: r for r in self.db.shipped_records.find({})
                if r["_id"].partition("/")[0] == rtype and r.get("module") and r.get("text") is not None}
        out = {vid: (r["module"], False) for vid, r in rows.items()}
        if out:
            rt = self.record_type(rtype)
            for rec in self.records.read_many(f"{rtype}/{vid}" for vid in out).values():
                ref = f"{rtype}/{rec['id']}"
                if rows[rec["id"]].get("content") is not None and self._changed_here(rt, ref, rec, rows[rec["id"]]):
                    out[rec["id"]] = (rows[rec["id"]]["module"], True)
        return out

    def _group_origins(self) -> dict[str, tuple[str, bool]]:
        """A group a module brought: one made as the module was installed, for it names the group (``needs_groups``)."""
        out = {r["id"]: (r["module"], False) for r in self._group_rows() if r.get("module")}
        for ev in self.db.events.find({"action": "group.made"}, fields=["subject", "data"]):
            if mid := (ev["data"] or {}).get("with_module"):
                out[ev["subject"].partition("/")[2]] = (mid, False)
        return out

    def _additions(self) -> dict[str, dict[tuple[str, str], str]]:
        """What modules added to types of others, by type: ``("field" | "screen", name)`` to the module. The mark is in the text in
        force only (a type as it is read has no ``added_by``)."""
        out = {}
        for row in self.db.type_versions.find({"status": "active"}, fields=["type_id", "source"]):
            if remarks.ADDED_BY not in row["source"]:
                continue
            doc = remarks.raw(row["source"])
            out[row["type_id"]] = {(part, x["name"]): x[remarks.ADDED_BY] for part in ("field", "screen")
                                   for x in doc.get(part) or () if isinstance(x, dict) and remarks.ADDED_BY in x and x.get("name")}
        return out

    def _added_by(self, tid: str, part: str, name: str) -> str:
        return self.module_said(self._worked_out(("origins", "added"), self._additions).get(tid, {}).get((part, name)))

    def field_origin(self, tid: str, name: str) -> str:
        """Of a field of a type: the module that added it to a type of another's."""
        return self._added_by(tid, "field", name)

    def type_screen_origin(self, rt, name: str) -> str:
        """Of the screen a type has under ``name``: a shared screen's own, else whoever added it, else who brought the type."""
        if sid := rt.shared_screens.get(name):
            return self.origin("screen", sid)
        own = name if name in rt.screens else next((k for k, s in rt.screens.items() if name in s.get("on", ())), name)
        return self._added_by(rt.id, "screen", own) or self.origin("type", rt.id)

    def action_origin(self, key: str) -> str:
        """Of an action as a step names it: its definition's, else the module whose code it is."""
        from .engine import CORE_ACTION_WORDS
        if key in CORE_ACTION_WORDS:
            return ""
        mid = key.partition(".")[0]
        return self.origin("action", actionsmod.id_of(key)) or (self.module_said(mid) if any(m.id == mid for m in self._bringers()) else "")
