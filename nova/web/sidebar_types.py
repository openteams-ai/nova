"""Which record types the sidebar gives one person. One rule, asked by the sidebar (``App._sidebar_views``) and by Start
(``App._start_types``), so that Start offers a new record of what the person finds in the sidebar, and of nothing else."""

from __future__ import annotations

from functools import cached_property

from .. import defaults, drawings, pictures, schema, specifications, views_access
from ..view_records import is_view_type


class SidebarTypes:
    """``views``: the views the person sees (``Hub.views_for``), when they are read already."""

    def __init__(self, app, me: dict, views: list | None = None):
        self.app, self.hub, self.me, self._views = app, app.hub, me, views

    @cached_property
    def entries(self) -> list[str]:
        """The types with an entry of their own: a subject's, or a shortcut of the organization, a module or a connector."""
        return [sd["type"] for sd in (self.app.subjects if self.hub.pack else [])] + self.app.shortcuts(self.me)

    @cached_property
    def shown(self) -> set[str]:
        """The types a written view the person sees shows, in any widget."""
        views = self.hub.views_for(self.me) if self._views is None else self._views
        return {w["type"] for v in views if not v.generated for w in v.widgets if isinstance(w.get("type"), str)}

    @cached_property
    def for_others(self) -> set[str]:
        """The types a written view lists for roles the person does not hold: the organization says who lists them."""
        mine = set(self.me.get("roles") or [])
        return {w["type"] for vid in self.hub._def_ids("view") for v in [self.hub.view(vid)]
                if v and v.nav and not v.of and v.roles and not mine & set(v.roles)
                for w in v.widgets if isinstance(w.get("type"), str)}

    def hangs(self, t: str) -> bool:
        """A tree (pages, say) or a picture under a type with its entry: browsed from that record's page."""
        rt = self.hub.record_type(t)
        if rt is None or not (rt.parent or schema.tree_base(rt) is not None or rt.is_a(pictures.PICTURE)):
            return False
        return any(not self.hub.is_a(t, o) and any(self.hub.is_a(o, h) for h in self.entries)
                   for o, _ in defaults.owners(self.hub, rt))

    def given(self, t: str) -> bool:
        """Something else in the sidebar gives its records already: its entry, the entry it hangs under, or a written view."""
        return any(self.hub.is_a(t, h) for h in self.entries) or self.hangs(t) or any(self.hub.is_a(s, t) for s in self.shown)

    def elsewhere(self, t: str) -> bool:
        """Its place is not in the sidebar: a drawing is reached from the picture it draws, Settings lists the specifications, and the
        Views page the views."""
        return t == drawings.DRAWING_TYPE or t in specifications.KINDS or is_view_type(self.hub.record_type(t))

    def reads(self, t: str) -> bool:
        return views_access.reads(self.hub, self.me, t)

    def listed(self, t: str) -> bool:
        """The person finds its records in the sidebar: something there gives them, or no reason keeps its own list out."""
        return self.given(t) or not (self.elsewhere(t) or t in self.for_others or not self.reads(t))
