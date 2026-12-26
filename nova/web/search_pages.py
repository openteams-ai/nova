"""The top bar's search: people, records and work, found by what was typed, and the suggestions shown as one types.
A key (ENG-12) still opens its record. Mixed into ``App``. The suggestions are a fragment of HTML the server draws
(``/search/suggest``); the page's small script only puts it under the box."""

from __future__ import annotations

import html

from ..hub import HubError

e = html.escape

SUGGESTED = 4   # of each kind, as one types
FOUND = 25      # of each kind, on the results page


class SearchPages:
    """The search of ``App``: ``/search`` (the results) and ``/search/suggest`` (the suggestions under the box)."""

    def search_routes(self, R):
        R("GET", r"/search", self.page_search)
        R("GET", r"/search/suggest", self.page_search_suggest)

    def _search_people(self, me, q: str, limit: int) -> list[dict]:
        """The team members (people, agents) whose name or id has the words, people first."""
        low = q.lower()
        got = [m for m in self.hub.members() if m["status"] == "active" and m["kind"] in ("person", "agent")
               and (low in str(m.get("name") or "").lower() or low in str(m["id"]).lower())]
        got.sort(key=lambda m: (m["kind"] != "person", not str(m.get("name") or "").lower().startswith(low),
                                str(m.get("name") or "")))
        return got[:limit]

    def _search_work(self, me, q: str, limit: int, *, scan: int = 300) -> list[dict]:
        """The work (a run of a workflow, as the member may see it) whose title has the words, running first."""
        low = q.lower()
        runs = self.hub.engine.runs(status=None, limit=scan, member=me)
        hit = [r for r in runs if low in self.hub.run_title(me, r).lower()]
        hit.sort(key=lambda r: r["status"] != "running")
        return hit[:limit]

    def _search_records(self, me, q: str, limit: int) -> list[dict]:
        return self.hub.without_patterns(self.hub.search_records(me, None, text=q, limit=limit))[:limit]

    def _record_row(self, r: dict) -> tuple[str, str, str]:
        """``(link, title, kind)`` of a record found."""
        ref = f'{r["resourceType"]}/{r["id"]}'
        rt = self.hub.record_type(r["resourceType"])
        return self.record_href(ref), self.hub.short_title(r), (getattr(rt, "label", "") or "")

    def page_search_suggest(self, req):
        """A few people, records and work for the words so far, as a list the page's script puts under the box: each a
        link. Under two letters, none."""
        q = (req["query"].get("q") or "").strip()
        me = req["me"]
        rows: list[str] = []
        first = ""   # the record a typed key names, when one: not listed twice
        if len(q) >= 2:
            def row(href, title, kind):
                rows.append(f'<a role="option" href="{e(href)}"><b>{e(title)}</b> <small class="muted">{e(kind)}</small></a>')
            found = self.hub.find_listed(me, q)  # a key names its record: it comes first, as Enter opens it
            if found and "ref" in found:
                try:  # as the member may read it: a record they may not is no suggestion
                    rec = self.hub.read_record(me, found["ref"])
                except HubError:
                    rec = None
                if rec:
                    rtype, rid = found["ref"].split("/", 1)
                    row(*self._record_row({**rec, "resourceType": rtype, "id": rid}))
                    first = found["ref"]
            for m in self._search_people(me, q, SUGGESTED):
                row(f'/team/{m["id"]}', m.get("name") or m["id"], "Person" if m["kind"] == "person" else "Agent")
            for r in self._search_records(me, q, SUGGESTED):
                if f'{r["resourceType"]}/{r["id"]}' != first:
                    row(*self._record_row(r))
            for r in self._search_work(me, q, SUGGESTED, scan=100):
                row(self.run_href(r), self.hub.run_title(me, r), "Work")
        body = "".join(rows) + (f'<a class="all" href="/search?q={html.escape(q, quote=True)}">'
                                f'All results for &ldquo;{e(q)}&rdquo;</a>' if rows else "")
        return body

    def page_search(self, req):
        me, hub = req["me"], self.hub
        q = (req["query"].get("q") or "").strip()
        if not q:
            return self.layout(req, "Search", '<p class="muted">Type a name, a title or a key (like ENG-12) in the box above to '
                                                'find people, records and work.</p>')
        found = hub.find_listed(me, q)  # a key opens its record: ENG-12
        if found:
            raise self._redirect(self._key_href(found))
        people = self._search_people(me, q, FOUND)
        recs = self._search_records(me, q, FOUND + 1)
        work = self._search_work(me, q, FOUND)
        hub.note_list(me, recs[:FOUND], how="search", what="records", text=q)

        def block(title, items):
            return f"<h2>{e(title)}</h2><ul>{''.join(items)}</ul>" if items else ""
        body = (block("People", [f'<li><a href="/team/{e(m["id"])}">{e(m.get("name") or m["id"])}</a> '
                                 f'<span class="muted">{e(self._role_words(m["roles"]) if m.get("roles") else "")}'
                                 f'{"" if m["kind"] == "person" else " (agent)"}</span></li>' for m in people])
                + block("Records", [f'<li><a href="{e(h)}">{e(t)}</a> <span class="muted">{e(k)}</span></li>'
                                    for h, t, k in (self._record_row(r) for r in recs[:FOUND])])
                + block("Work", [f'<li><a href="{e(self.run_href(r))}">{e(hub.run_title(me, r))}</a> '
                                 f'<span class="muted">{e(r["status"] if r["status"] != "running" else "in progress")}</span></li>'
                                 for r in work])
                + (f"<p class='muted'>The {FOUND} most recently changed records are shown.</p>" if len(recs) > FOUND else ""))
        if not body:
            body = ("<div class='empty-state'><p>Nothing matches &ldquo;" + e(q) + "&rdquo;. Check the spelling, or "
                    "search by a key, a name or another word of the title.</p></div>")
        return self.layout(req, f"Search: {q}", body)
