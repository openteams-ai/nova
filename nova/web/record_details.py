"""The Details tab of a record's page (#610): its values in two columns where there is room, each said once.

What the page's header says already is not a row here: the title, whom the record is about and what it is part of. Everything is
under "All values", with the type and when it last changed, which are one small line. A table and a long text take
the whole width; the rest stand in two columns, never more, and in one on a phone.
"""
from __future__ import annotations

import html
import re

from .. import schema

e = html.escape
LONG = 120  # a value of more characters than this is read across the page, not down half of it


class RecordDetails:
    def said_above(self, me, rt, rec: dict) -> set[str]:
        """The fields (their paths) whose value the record's header says already: the one that holds its title, word for word, and the
        ones that name whom it is about and what it is part of, which the line under the title links. Another field that names the same
        record says something else (who reported it) and stays."""
        subject, up = self.about_whom(me, rt, rec)
        linked = {f"{up['resourceType']}/{up['id']}"} if up else set()
        linked |= {subject} if subject and self._seen(me, subject) else set()
        title, out = " ".join(self.hub.short_title(rec, seen=True).split()), set()
        for f in sorted(rt.fields, key=lambda f: (f["path"] != (rt.part_of or {}).get("path"), f.get("rel") != "subject")):
            got = schema.get(rec, f["path"])
            if len(got) != 1:
                continue
            if f["type"] == "reference" and (ref := schema.ref_of(got[0])) in linked:
                linked.discard(ref)
                out.add(f["path"])
            elif isinstance(got[0], str) and f["type"] == "string" and " ".join(got[0].split()) == title:
                out.add(f["path"])
        return out

    @staticmethod
    def wide_row(row: str) -> str:
        """A row whose value is long is read across the page."""
        long = row.startswith("<tr><th>") and len(html.unescape(re.sub(r"<[^>]+>", "", row.partition("</th>")[2]))) > LONG
        return row.replace("<tr>", "<tr class='kv-long'>", 1) if long else row

    def people_rows(self, me, rt, rec: dict, ref: str) -> str:
        """What the tab says of the record itself: who has it, who asked for it, which other spaces list it, who follows it where anyone does
        (Follow, and who opened it, are in the header's "…" menu)."""
        folk = self.hub.following.followers(ref, rec)
        names = ", ".join(f'<a href="{e(self.member_href(x["id"]))}">{e(x["name"])}</a>' for x in folk)
        return (self.assignee_row(me, rt, rec, ref) + self.reporter_row(me, rec, ref) + self.also_in_row(me, rt, ref)
                + (f"<tr><th>Followers</th><td>{names}</td></tr>" if names else ""))

    def details_html(self, rt, rec: dict, rows: str, people: str, every: str, setup: str = "") -> str:
        """The tab: ``rows`` and ``people``, then in one small line what the record is and when it last changed, with ``every`` value
        under "All values" (none: a record that is withheld whole), and there too what it is set up by, for who sets it up (``setup``)."""
        rows += people
        at = self._at((rec.get("meta") or {}).get("lastUpdated", ""))
        facts = f"<tr><th>Type</th><td>{e(rt.label)}</td></tr>{setup}<tr><th>Last changed</th><td>{at}</td></tr>"
        return ((f"<table class='kv rec-details'>{rows}</table>" if rows else "")
                + f'<div class="kv-foot"><span>{e(rt.label)}{f", changed {at}" if at else ""}.</span>'
                + (f"<details class='advanced'><summary>All values</summary><table class='kv'>{every}{facts}</table></details>" if every else "")
                + "</div>")
