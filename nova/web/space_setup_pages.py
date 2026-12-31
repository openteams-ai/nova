"""What a space's page says of how the space works, and the one pick of the form that makes a space (#785). Mixed into the site beside
``SpecificationPages``, which shows what a specification's own page says."""
from __future__ import annotations

import html

from .. import permission_lines, schema, specifications, visibility
from .. import specification_effects as effects
from .specification_screens import SLOTS

e = html.escape
TYPES = 8   # as many types are named under a pick


class SpaceSetupPages:
    def space_section(self, me: dict, rt, ref: str, rec: dict) -> str:
        """The section of a space's page. Empty for a record that is set up by no specification."""
        fields = specifications.fields_of(rt)
        chain = specifications.through_permissions(fields)
        said = [(kind, f["label"]) for kind, f in fields.items() if kind not in specifications.replaced(self.hub)]
        if chain and self.hub.record_type(specifications.RECORDS) is not None:   # which the permission specification names
            said.append((specifications.RECORDS, self.hub.record_type(specifications.RECORDS).label))
        rows = "".join(f'<li data-kind="{e(kind)}"><b>{e(label)}:</b> {self._specification(me, specifications.followed(self.hub, kind, rec))}'
                       f'{self._other_permissions(me, ref) if kind == specifications.PERMISSIONS else ""}</li>'
                       for kind, label in said)
        return (f'<section class="children specifications" aria-labelledby="specs-h"><h2 id="specs-h">How it works</h2>'
                f'<ul class="plain">{rows}</ul>{self._chain(me, rec) if chain else ""}'
                f'{self._shown_to_nobody(me, ref) if specifications.PERMISSIONS in fields else ""}'
                f'{self._permissions_waiting(me, lambda r: r["key"] == ref)}</section>') if rows else ""

    def _chain(self, me: dict, rec: dict) -> str:
        """What comes of the two in a space: each type it offers that the reader may open, the workflow of a new one there, and its
        screens. A workflow or a screen they may not open is not named, and nothing is shown to who may not open the record specification
        that says it."""
        hub = self.hub
        ref = specifications.followed(hub, specifications.RECORDS, rec)
        records = None if self._record_closed(me, ref) else specifications.says(hub, ref)
        rows = ""
        for t in effects.offered(hub, records) if records else []:
            rt = hub.record_type(t)
            if rt is None or not hub.may_read(me, t):
                continue
            flow = specifications.workflow_of(hub, rt, rec) or effects.usual_workflow(rt)
            screens = "; ".join(f"{e(SLOTS.get(n, n))}: {e(self._screen_called(me, sid))}" for n in effects.names(rt)
                                if (sid := specifications.screen_of(hub, rt, n, rec)))
            rows += (f'<tr><th scope="row">{e(rt.plural)}</th><td>{self._flow_named(me, flow)}</td>'
                     f'<td>{screens or "The usual ones"}</td></tr>')
        return (f'<table class="list space-chain"><thead><tr><th scope="col">Type</th><th scope="col">Workflow</th>'
                f'<th scope="col">Screens</th></tr></thead><tbody>{rows}</tbody></table>') if rows else ""

    def space_pick(self, me: dict, rt, f: dict, rec: dict | None) -> str:
        """The one pick of the form that makes a space: the permission specifications in force, Standard first, each with the types that
        come with it. "" for any other field, for a space that is there, and where a space also names a record specification."""
        hub, fields = self.hub, specifications.fields_of(rt)
        if (rec or {}).get("id") or f.get("_preview") or not specifications.through_permissions(fields) \
                or f["path"] != fields[specifications.PERMISSIONS]["path"] or not visibility.may_field(hub, me, rt, f, write=True):
            return ""
        offered = sorted(specifications.in_force_of(hub, specifications.PERMISSIONS), key=lambda r: r != permission_lines.STANDARD)
        chosen = schema.ref_of(schema.first(rec or {}, f["path"]))
        chosen = chosen if chosen in offered else offered[0] if offered else ""
        names = {r: str(specifications.says(hub, r).get("name")) for r in offered}
        for r, name in list(names.items()):   # two of one name are told apart by the end of their address
            if list(names.values()).count(name) > 1:
                names[r] = f"{name} · {r[-6:]}"
        rows = "".join(
            f'<div class="space-pick-one"><label class="radio multi"><input type="radio" class="opt-input" name="{e(f["path"])}" value="{e(r)}" '
            f'required{" checked" if r == chosen else ""}> {e(names[r])}</label>'
            f'{self._comes_with(me, r)}</div>' for r in offered)
        return (f'<fieldset class="choices options space-pick"><legend>{e(f["label"])}</legend>{rows}'
                '<p class="muted">It says who may do what, and brings the types, their workflows and screens.</p></fieldset>')

    def _comes_with(self, me: dict, ref: str) -> str:
        """The types that come with a permission specification, those the reader may open; none for who may not open the record
        specification that lists them."""
        hub = self.hub
        named = permission_lines.linked(specifications.says(hub, ref)) or specifications.default(hub, specifications.RECORDS)
        if self._record_closed(me, named):
            return ""
        records = specifications.says(hub, named)
        if records is None:
            return '<p class="muted">Nothing new can be made with it: its record specification is not in force.</p>'
        types = [hub.record_type(t).plural for t in permission_lines.types_of(hub, records) if hub.may_read(me, t)]
        more = f" and {len(types) - TYPES} more" if len(types) > TYPES else ""
        return f'<p class="muted">{e(", ".join(types[:TYPES]))}{more}</p>' if types else ""
