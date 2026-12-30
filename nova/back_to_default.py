"""Back to the default: one definition put back to what it came with. Mixed into Hub.

What it came with is the text that is installed now, not the one its organization changed at the time: the overlay's, which stands in place of
a module's; else the module's or the connector's; else Nova's own, for what Nova keeps itself. What other modules added to it stays on, as in
an upgrade. What the organization wrote itself came with nothing.

Going back is a change like any other: a new version, which a second policy owner approves. Of a specification (``nova/specifications.py``),
which is a record people write, it is Nova's own first one, Standard, that goes back: what it lists, not what it is called.
"""
from __future__ import annotations

from . import approved, pack as packmod, remarks, setup_flow, specifications

NOTE = "Back to the default"


class BackToDefaultMixin:
    def default_text(self, kind: str, did: str) -> tuple[str, str] | None:
        """The text a definition came with, and what brought it, in words; or None: the organization wrote it."""
        if not isinstance(self.pack, packmod.Pack) or kind not in self.KINDS or kind == "action":   # (an own action is the organization's)
            return None
        for part, mid in ((self.pack, ""), *((m, m.id) for m in (*self.pack.modules, *self.pack.connectors))):
            if (src := self._module_text_of(part, kind, did)) is not None:
                return self._with_others_additions(kind, did, src, mid), f"the {mid} {part.kind}" if mid else "the organization's overlay"
        own = self._novas_text(kind, did)
        return None if own is None else (own, "Nova")

    def _novas_text(self, kind: str, did: str) -> str | None:
        """Nova's own text of what it keeps itself, made here by it; None for everything else."""
        from . import drawing_agent, drawings, groups, people, view_records
        table, col = self.KINDS[kind]
        first = self.db[table].find_one({col: did, "version": 1})
        by = self.db.members.get(first["author"]) if first and first["author"] else None
        if first is None or first.get("module") or by and by["kind"] == "person":
            return None
        if kind == setup_flow.KIND:
            return setup_flow.shipped(did)
        if kind == "skill":
            return drawing_agent.skill_source() if did == drawing_agent.SKILL else None
        rt = self.record_type(did) if kind == "type" else None
        if rt is None:
            return None
        if did in specifications.KINDS:
            return specifications.KINDS[did].source(rt.key, self.setup_type() is not None, self.setup_flow())
        if did == self.view_type():
            return view_records.type_source(did, rt.data_class, rt.key)
        if kind := people.kind_of_type(rt):
            return people.member_kind_source(kind, did, self.member_record_type())
        return {groups.GROUP_TYPE: groups.group_type_source, drawings.DRAWING_TYPE: drawings.type_source,
                people.MEMBER_TYPE: lambda: people.member_type_source(rt.key)}.get(did, lambda: None)()

    def default_differs(self, what: str, did: str) -> str | None:
        """What brought the default of a definition (``what``: its kind) or of a specification (its type), in words, when what is in force
        says something else and no change that does is under way. Else None."""
        if what in specifications.KINDS:
            now = self.records.read(what, did) if did == specifications.STANDARD else None
            if now is None or self.is_gone(now) or now.get(approved.STATUS) not in (approved.IN_FORCE, approved.RETIRED):
                return None   # (a change of it is being written, or waits for approval: that is where it goes back)
            return "Nova" if specifications.lists(what, specifications.says(self, f"{what}/{did}")) != self._standard(what) else None
        brought = self.default_text(what, did)
        if brought is None:
            return None
        (text, by), (table, col) = brought, self.KINDS[what]
        now = self.db[table].find({col: did, "status": {"$in": ["active", "proposed"]}})
        return None if any(remarks.same_meaning(r["source"], text) for r in now) else by

    def _standard(self, kind: str) -> dict:
        return specifications.lists(kind, specifications.KINDS[kind].standard(self))

    def propose_default(self, actor: dict, what: str, did: str) -> dict:
        """Propose what a definition came with as its next version; a specification is written and sent for review, as its next version."""
        from .hub import Invalid
        if self.default_differs(what, did) is None:
            raise Invalid("there is nothing to go back to: it says what it came with, or going back waits for approval already, or the "
                          "organization wrote it itself")
        if what not in specifications.KINDS:
            return self._propose_again(actor, what, self.default_text(what, did)[0], NOTE)
        ref = f"{what}/{did}"
        with self.db:   # written and sent, or neither
            self.move_record(actor, ref, approved.DRAFT)
            self.update_record(actor, ref, self._standard(what))
            return self.move_record(actor, ref, self.setup_flow().first, comment=NOTE)
