"""What a space's page says of the specifications it is set up by, which spaces a specification's own page lists, and what the approver of
one is shown before they sign (``nova/specifications.py``). It names no kind: what one says is read from its type's fields. Mixed into the
site."""
from __future__ import annotations

import html

from .. import permission_lines, schema, specifications, visibility
from .. import specification_effects as effects
from .specification_screens import SLOTS

e = html.escape
SPACES = 12   # as many are named at once
TYPES = 8   # as many types are named under a pick


class SpecificationPages:
    def specification_section(self, me: dict, rt, ref: str, rec: dict, draft: bool = False) -> str:
        """The section that a space's page and a specification's page have for it. Empty for any other record. ``draft``: ``rec`` is a change
        of one in force."""
        if rt.id in specifications.KINDS:
            says = self.permission_section(me, ref, rec) if rt.id == specifications.PERMISSIONS else self.specification_says(me, rt, rec, draft)
            return self._spaces_set_up(me, ref) + self.what_a_change_does(me, rt, ref, rec) + says + self.default_section(me, rt.id, rec["id"])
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

    def _specification(self, me: dict, ref: str) -> str:
        """One of them on the space's page: its name, and what it says in the version the space follows, for who may open it. "": it names
        none, so the usual holds."""
        if not ref:
            return "None: every type is on its usual workflow and screens"
        if self._record_closed(me, ref):   # only what kind it is; one that says who may do what is told by its name (``specifications.offered``)
            return e(specifications.choice(self.hub, me, ref)) if specifications.offered(self.hub, ref) else self.record_link(ref)
        said = specifications.says(self.hub, ref)
        words = "not in force: nothing new is taken" if said is None else ". ".join(specifications.in_words(self.hub, ref.partition("/")[0], said))
        return f'{self.record_link(ref)} <span class="muted">{e(words)}</span>'

    def _spaces_set_up(self, me: dict, ref: str) -> str:
        seen, words = self._spaces_of(me, ref)
        return (f'<section class="children spaces-using" aria-labelledby="using-h"><h2 id="using-h">Spaces that use it</h2><p>{e(words)}</p>'
                + self._spaces_list(seen) + self.in_no_space(me, ref) + "</section>")

    def reached_by_editing(self, me: dict, rt, ref: str) -> str:
        """Over the form of a specification: the spaces that would go by what is written in it."""
        if rt.id not in specifications.KINDS:
            return ""
        seen, words = self._spaces_of(me, ref)
        return f'<div class="spaces-using spec-reach"><p>{e(words)} A change counts there once it is approved.</p>{self._spaces_list(seen)}</div>' if seen or "sets up" in words else ""

    def _spaces_list(self, seen: list[str]) -> str:
        """The spaces by name, beside each other; more than a few are folded."""
        links = "".join(f"<li>{self.record_link(s)}</li>" for s in seen)
        said = f'<ul class="plain spec-spaces">{links}</ul>' if links else ""
        return f"<details><summary>Which ones</summary>{said}</details>" if len(seen) > SPACES else said

    def _told_as_using(self, ref: str, t: str) -> bool:
        """Whether the page of ``ref`` names the records of the type ``t`` that link to it under "Spaces that use it"."""
        return ref.partition("/")[0] in specifications.KINDS and t in self.hub.space_types()

    def _spaces_of(self, me: dict, ref: str) -> tuple[list[str], str]:
        """The spaces that use a specification: those the reader may open, and how many there are in words. The others are counted, never
        named."""
        seen, hidden = self.spaces_told(me, specifications.spaces_using(self.hub, ref))
        return seen, specifications.reach_in_words(self.hub, ref, len(seen), hidden)

    def specification_over(self, me: dict, rt, ref: str, rec: dict) -> str:
        """What the approver signs for: the spaces it changes, and what it does there."""
        seen, words = self._spaces_of(me, ref)
        links = "".join(f"<li>{self.record_link(s)}</li>" for s in seen)
        if rt.id == specifications.PERMISSIONS:
            return (f'<div class="signs-over"><h3>Spaces it changes</h3><p>{e(words)}</p>' + (f'<ul class="plain">{links}</ul>' if links else "")
                    + self.gains_and_losses(ref, rec, level=3) + self._closed_types(rec.get("lines") or [], ref, rec) + "</div>")
        held = self.hub.reach_of([(rt.id, rec["id"])]).records
        words += f" {schema.counted(held, 'record')} {'follows' if held == 1 else 'follow'} it."
        return (f'<div class="signs-over"><h3>Spaces it changes</h3><p>{e(words)}</p>' + (f'<ul class="plain">{links}</ul>' if links else "")
                + f"<h3>What it does</h3>{self.changes_said(me, rt, ref, rec)}"
                + (self.line_records(me, ref, rec) if rt.id in (specifications.RECORDS, specifications.WORKFLOWS) else "") + "</div>")
