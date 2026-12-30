"""What a space's page says of the specifications it is set up by, which spaces a specification's own page lists, and what the approver of
one is shown before they sign (``nova/specifications.py``). It names no kind: what one says is read from its type's fields. Mixed into the
site."""
from __future__ import annotations

import html

from .. import schema, specifications

e = html.escape
SPACES = 12   # as many are named at once


class SpecificationPages:
    def specification_section(self, me: dict, rt, ref: str, rec: dict, draft: bool = False) -> str:
        """The section that a space's page and a specification's page have for it. Empty for any other record. ``draft``: ``rec`` is a change
        of one in force."""
        if rt.id in specifications.KINDS:
            says = self.permission_section(me, ref, rec) if rt.id == specifications.PERMISSIONS else self.specification_says(me, rt, rec, draft)
            return self._spaces_set_up(me, ref) + says + self.default_section(me, rt.id, rec["id"])
        rows = "".join(f'<li data-kind="{e(kind)}"><b>{e(f["label"])}:</b> {self._specification(me, specifications.followed(self.hub, kind, rec))}'
                       f'{self._other_permissions(me, ref) if kind == specifications.PERMISSIONS else ""}</li>'
                       for kind, f in specifications.fields_of(rt).items())
        return (f'<section class="children specifications" aria-labelledby="specs-h"><h2 id="specs-h">How it works</h2>'
                f'<ul class="plain">{rows}</ul>{self._shown_to_nobody(me, ref) if specifications.PERMISSIONS in specifications.fields_of(rt) else ""}'
                f'{self._permissions_waiting(me, lambda r: r["key"] == ref)}</section>') if rows else ""

    def _specification(self, me: dict, ref: str) -> str:
        """One of them on the space's page: its name, and what it says in the version the space follows, for who may open it."""
        if self._record_closed(me, ref):   # only what kind it is; one that says who may do what is told by its name (``specifications.offered``)
            return e(specifications.choice(self.hub, me, ref)) if specifications.offered(self.hub, ref) else self.record_link(ref)
        said = specifications.says(self.hub, ref)
        words = "not in force: nothing new is taken" if said is None else ". ".join(specifications.in_words(self.hub, ref.partition("/")[0], said))
        return f'{self.record_link(ref)} <span class="muted">{e(words)}</span>'

    def _spaces_set_up(self, me: dict, ref: str) -> str:
        seen, words = self._spaces_of(me, ref)
        return (f'<section class="children spaces-using" aria-labelledby="using-h"><h2 id="using-h">Spaces that use it</h2><p>{e(words)}</p>'
                + self._spaces_list(seen) + self.in_no_space(me, ref) + "</section>")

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
        """What the approver signs for: the spaces it changes, and what it says that the version in force does not."""
        seen, words = self._spaces_of(me, ref)
        links = "".join(f"<li>{self.record_link(s)}</li>" for s in seen)
        now = specifications.says(self.hub, ref)
        lines = lambda what, rows: "".join(f"<li>{what}{e(r)}</li>" for r in rows)   # noqa: E731
        if rt.id == specifications.PERMISSIONS:
            return (f'<div class="signs-over"><h3>Spaces it changes</h3><p>{e(words)}</p>' + (f'<ul class="plain">{links}</ul>' if links else "")
                    + self.gains_and_losses(ref, rec, level=3) + self._closed_types(rec.get("lines") or []) + "</div>")
        if now is None:
            head, said = "What it says", lines("", specifications.in_words(self.hub, rt.id, rec))
        else:
            gone, new = specifications.changes(self.hub, rt.id, now, rec)
            head, said = "What it changes", lines("No longer: ", gone) + lines("New: ", new)
        held = self.hub.reach_of([(rt.id, rec["id"])]).records
        words += f" {schema.counted(held, 'record')} {'follows' if held == 1 else 'follow'} it."
        return (f'<div class="signs-over"><h3>Spaces it changes</h3><p>{e(words)}</p>' + (f'<ul class="plain">{links}</ul>' if links else "")
                + f"<h3>{head}</h3>" + (f'<ul class="plain">{said}</ul>' if said else "<p>Nothing a space follows: its name, or what it is for.</p>")
                + "</div>")
