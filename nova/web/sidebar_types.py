"""Which record types one person has a list of, for Start (``App._start_types``): it offers a new record of these, and of nothing else."""

from __future__ import annotations

from functools import cached_property

from .. import defaults, drawings, pictures, schema, specifications, views_access
from ..view_records import is_view_type


class SidebarTypes:
    def __init__(self, app, me: dict):
        self.app, self.hub, self.me = app, app.hub, me

    @cached_property
    def entries(self) -> list[str]:
        """The types with an entry of their own: a subject's, or a shortcut of the organization, a module or a connector."""
        return [sd["type"] for sd in (self.app.subjects if self.hub.pack else [])] + self.app.shortcuts(self.me)

    @cached_property
    def shown(self) -> set[str]:
        """The types a written view the person sees shows, in any widget."""
        return {w["type"] for v in self.hub.views_for(self.me) if not v.generated for w in v.widgets if isinstance(w.get("type"), str)}

    @cached_property
    def for_others(self) -> set[str]:
        """The types a written view lists that the person may not open: the organization says who lists them."""
        nav = [v for vid in self.hub._def_ids("view") if (v := self.hub.view(vid)) and v.nav and not v.of]
        mine = {v.id for v in self.hub.views_open_to(self.me, nav)}
        return {w["type"] for v in nav if v.id not in mine for w in v.widgets if isinstance(w.get("type"), str)}

    def hangs(self, t: str) -> bool:
        """A tree (pages, say) or a picture under a type with its entry: browsed from that record's page."""
        rt = self.hub.record_type(t)
        if rt is None or not (rt.parent or schema.tree_base(rt) is not None or rt.is_a(pictures.PICTURE)):
            return False
        return any(not self.hub.is_a(t, o) and any(self.hub.is_a(o, h) for h in self.entries)
                   for o, _ in defaults.owners(self.hub, rt))

    def given(self, t: str) -> bool:
        """Something else gives its records already: its entry, the entry it hangs under, or a written view."""
        return any(self.hub.is_a(t, h) for h in self.entries) or self.hangs(t) or any(self.hub.is_a(s, t) for s in self.shown)

    def elsewhere(self, t: str) -> bool:
        """It is made elsewhere: a drawing for the picture it draws, a specification and a view in Setup."""
        return t == drawings.DRAWING_TYPE or t in specifications.KINDS or is_view_type(self.hub.record_type(t))

    def reads(self, t: str) -> bool:
        return views_access.reads(self.hub, self.me, t)

    def listed(self, t: str) -> bool:
        """The person has a list of its records: something gives them, or no reason keeps its own list out."""
        return self.given(t) or not (self.elsewhere(t) or t in self.for_others or not self.reads(t))
