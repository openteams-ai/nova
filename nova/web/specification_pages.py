"""What a space's page says of the specifications it is set up by, which spaces a specification's own page lists, and what the approver of
one is shown before they sign (``nova/specifications.py``). It names no kind: what one says is read from its type's fields. Mixed into the
site."""
from __future__ import annotations

import html

from .. import approved, chat_asks, permission_lines, schema, specification_set, specifications

e = html.escape
SPACES = 12   # as many are named at once


class SpecificationPages:
    def specification_section(self, me: dict, rt, ref: str, rec: dict, draft: bool = False) -> str:
        """The section that a space's page and a specification's page have for it. Empty for any other record. ``draft``: ``rec`` is a change
        of one in force."""
        if rt.id in specifications.KINDS:
            says = self.permission_section(me, ref, rec) if rt.id == specifications.PERMISSIONS else self.specification_says(me, rt, rec, draft)
            return (self.written_in_a_chat(ref, rec) + self.draft_banner(me, ref) + self.set_link(me, ref) + self._spaces_set_up(me, ref) + self.what_a_change_does(me, rt, ref, rec) + says + self.written_for_it(me, rt, ref)
                    + self.default_section(me, rt.id, rec["id"]))
        return self.space_section(me, rt, ref, rec)

    def written_in_a_chat(self, ref: str, rec: dict) -> str:
        """For a specification that waits and was sent from a chat: that a model wrote it, and for whom."""
        sent = rec.get(approved.STATUS) == approved.REVIEW and self.hub.db.events.find_one(
            {"subject": ref, "action": "record.transitioned"}, sort=[("seq", -1)])
        if not sent:
            return ""
        asked = sent["actor"] if (sent.get("data") or {}).get("via") == "model" else None
        if asked is None:   # written by a yes on a chat's ask, and said so while it says what was written then
            ev = self.hub.db.events.find_one({"subject": ref, "action": chat_asks.WRITTEN}, sort=[("seq", -1)])
            if ev and ev["data"]["content"] == specification_set.content(self.hub, ref):
                asked = ev["data"]["by_chat_of"]
        if asked is None:
            return ""
        return (f'<div class="flash warning from-chat" role="note"><p>Proposed from the Tapas chat: a model wrote this for '
                f'{self.who(asked)}. Read it as you would anything a model wrote.</p></div>')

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
                + self._spaces_list(seen) + self.in_no_space(me, ref) + self.unreached_line(me, *ref.split("/", 1)) + "</section>")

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
        """Whether the page of ``ref`` names the records of the type ``t`` that link to it itself: under "Spaces that use it", or, for a
        record specification, under "Written for it"."""
        kind = ref.partition("/")[0]
        if kind == specifications.RECORDS and t in (specifications.PERMISSIONS, *specifications.REPLACED):
            return specifications.split(self.hub)
        return kind in specifications.KINDS and t in self.hub.space_types()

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
                    + self.gains_and_losses(ref, rec, level=3) + self._closed_types(rec.get("lines") or [], ref, rec)
                    + self._unopened_work(rec.get("lines") or [], ref) + "</div>")
        held = self.hub.reach_of([(rt.id, rec["id"])]).records
        words += f" {schema.counted(held, 'record')} {'follows' if held == 1 else 'follow'} it."
        return (f'<div class="signs-over"><h3>Spaces it changes</h3><p>{e(words)}</p>' + (f'<ul class="plain">{links}</ul>' if links else "")
                + self.spaces_coming(me, ref, rec) + f"<h3>What it does</h3>{self.changes_said(me, rt, ref, rec)}"
                + (self.line_records(me, ref, rec) if rt.id in (specifications.RECORDS, specifications.WORKFLOWS, specifications.SPACE) else "") + "</div>")
