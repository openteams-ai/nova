"""The top bar's search: people, records and work, found by what was typed, and the suggestions shown as one types.
A key (ENG-12) still opens its record. Mixed into ``App``. The suggestions are a fragment of HTML the server draws
(``/search/suggest``); the page's small script only puts it under the box.

``/search/advanced`` is the search by a query (``nova/query.py``): the query is the address (``q``, with ``cols`` for the
columns and ``page``), so a search is kept, sent and gone back to as any address is, and each person who opens it finds
what they may read."""

from __future__ import annotations

import html
import re
import urllib.parse

from .. import export as exportmod
from .. import keep, query, query_help, schema
from ..hub import HubError
from .picker import Choice, option

e = html.escape

SUGGESTED = 4   # of each kind, as one types
FOUND = 25      # of each kind, on the results page
PAGE = 50       # records on a page of an advanced search
LAST_PAGE = 100000


class SearchPages:
    """The search of ``App``: ``/search`` (the results), ``/search/suggest`` (the suggestions under the box) and
    ``/search/advanced`` (a query)."""

    def search_routes(self, R):
        R("GET", r"/search", self.page_search)
        R("GET", r"/search/suggest", self.page_search_suggest)
        R("GET", r"/search/advanced", self.page_query)
        R("GET", r"/search/advanced/export", self.page_query_export)
        R("GET", r"/search/advanced/suggest", self.page_query_suggest)
        R("GET", r"/search/advanced/build", self.page_query_build)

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
            def row(href, title, kind, lock=""):
                rows.append(f'<a role="option" href="{e(href)}"><b>{e(title)}</b>{lock} <small class="muted">{e(kind)}</small></a>')
            found = self.hub.find_listed(me, q)  # a key names its record: it comes first, as Enter opens it
            if found and "ref" in found:
                try:  # as the member may read it: a record they may not is no suggestion
                    rec = self.hub.read_record(me, found["ref"])
                except HubError:
                    rec = None
                if rec:
                    rtype, rid = found["ref"].split("/", 1)
                    first, rec = found["ref"], {**rec, "resourceType": rtype, "id": rid}
                    row(*self._record_row(rec), self.lock_beside(self.limits_on(me, [rec]), first))
            for m in self._search_people(me, q, SUGGESTED):
                row(self.member_href(m), m.get("name") or m["id"], "Person" if m["kind"] == "person" else "Agent")
            recs = self._search_records(me, q, SUGGESTED)
            on = self.limits_on(me, recs)
            for r in recs:
                if (ref := f'{r["resourceType"]}/{r["id"]}') != first:
                    row(*self._record_row(r), self.lock_beside(on, ref))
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
                                                'find people, records and work.</p>' + self._to_query(""))
        found = hub.find_listed(me, q)  # a key opens its record: ENG-12
        if found:
            raise self._redirect(self._key_href(found))
        people = self._search_people(me, q, FOUND)
        recs = self._search_records(me, q, FOUND + 1)
        work = self._search_work(me, q, FOUND)
        hub.note_list(me, recs[:FOUND], how="search", what="records", text=q)
        on = self.limits_on(me, recs[:FOUND])

        def block(title, items):
            return f"<h2>{e(title)}</h2><ul>{''.join(items)}</ul>" if items else ""
        body = (block("People", [f'<li><a href="{e(self.member_href(m))}">{e(m.get("name") or m["id"])}</a> '
                                 f'<span class="muted">{e(self._role_words(m["roles"]) if m.get("roles") else "")}'
                                 f'{"" if m["kind"] == "person" else " (agent)"}</span></li>' for m in people])
                + block("Records", [f'<li><a href="{e(h)}">{e(t)}</a>{self.lock_beside(on, ref)} <span class="muted">{e(k)}</span></li>'
                                    for ref, (h, t, k) in ((f'{r["resourceType"]}/{r["id"]}', self._record_row(r)) for r in recs[:FOUND])])
                + block("Work", [f'<li><a href="{e(self.run_href(r))}">{e(hub.run_title(me, r))}</a> '
                                 f'<span class="muted">{e(r["status"] if r["status"] != "running" else "in progress")}</span></li>'
                                 for r in work])
                + (f"<p class='muted'>The {FOUND} most recently changed records are shown.</p>" if len(recs) > FOUND else ""))
        if not body:
            body = ("<div class='empty-state'><p>Nothing matches &ldquo;" + e(q) + "&rdquo;. Check the spelling, or "
                    "search by a key, a name or another word of the title.</p></div>")
        return self.layout(req, f"Search: {q}", body + self._to_query(q))

    # ------------------------------------------------------------------------------------------ a query
    @staticmethod
    def _query_href(src: str, cols=(), page: int = 1, to: str = "", **more) -> str:
        """The address of the query ``src``: the whole of the search is in it."""
        asked = {**({"q": src} if src else {}), **({"cols": ",".join(cols)} if cols else {}),
                 **({"page": page} if page > 1 else {}), **more}
        return f"/search/advanced{to}" + (f"?{urllib.parse.urlencode(asked, safe=',')}" if asked else "")

    def _to_query(self, words: str) -> str:
        """The quiet way from the plain search to a query, with the words already in it."""
        said = words.replace('"', " ").strip()
        return (f'<p class="muted small"><a href="{e(self._query_href(f"text ~ {chr(34)}{said}{chr(34)}" if said else ""))}">'
                f'Advanced search</a>: ask by type, field, state and date</p>')

    @staticmethod
    def _query_asked(req) -> tuple[str, list[str], int]:
        """``(the query, the columns asked for, the page)`` of the address."""
        q = req["query"]
        page = str(q.get("page") or "")
        return ((q.get("q") or "").replace("\r\n", "\n").strip(), [c for c in (q.get("cols") or "").split(",") if c.strip()],
                min(max(int(page), 1), LAST_PAGE) if re.fullmatch(r"[0-9]{1,9}", page) else 1)

    @staticmethod
    def _query_words(message: str) -> str:
        """A message of the language as HTML: a sentence, with a field's name in ```` ` ```` marks as code."""
        said = message[:1].upper() + message[1:]
        return re.sub(r"`([^`]*)`", r"<code>\1</code>", e(said.rstrip(".") + "."))

    def _query_error(self, src: str, exc) -> str:
        """What is wrong with a query, under its box: the words, and the query with the place marked."""
        at = min(max(exc.pos, 0), len(src))
        end = next((t[2] + len(t[3]) for t in query.tokens(src) if t[2] == at), min(at + 1, len(src)))
        there = e(src[at:end]) or '<span class="q-gap">here</span>'
        return (f'<div class="error q-error" id="q-error" role="alert"><p>{self._query_words(exc.message)}</p>'
                f'<p class="q-place"><span class="visually-hidden">At character {at + 1} of the query: </span>'
                f'<code>{e(src[:at])}<mark>{there}</mark>{e(src[end:])}</code></p></div>')

    def _query_form(self, src: str, cols: list[str], error: str = "", at: int | None = None) -> str:
        """The box a query is typed in. Without the script it is a plain form; with it, what may come next is offered."""
        return (f'<form class="q-form" action="/search/advanced" method="get" role="search" aria-label="Advanced search">'
                f'<label for="q-text">Query</label><div class="q-box"><textarea id="q-text" name="q" rows="2" spellcheck="false" '
                f'autocomplete="off" autocapitalize="off" data-q-suggest aria-describedby="{"q-error " if error else ""}q-hint"'
                + (f' aria-invalid="true" data-at="{at}"' if error else "")
                + f' placeholder="type = ...">{e(src)}</textarea></div>'
                + (f'<input type="hidden" name="cols" value="{e(",".join(cols))}">' if cols else "")
                + f'{error}<p class="muted small" id="q-hint">Enter searches. Shift and Enter starts a new line, Ctrl and Space shows what may '
                  f'come next.</p>'
                  f'<button class="primary">Search</button></form>')

    def page_query(self, req):
        """``/search/advanced?q=<query>&cols=a,b&page=N``: the box, what is wrong with the query or what it finds."""
        me, hub = req["me"], self.hub
        src, names, page = self._query_asked(req)
        crumbs = [("/search", "Search"), (None, "Advanced search")]

        def drawn(body: str, *, error: str = "", at: int | None = None, actions: str = "") -> str:
            build = (f'<details class="q-build"{" open" if "build" in req["query"] else ""}><summary>Build it with a form</summary>'
                     f'{self._query_builder(me, src, names)}</details>')
            return self.layout(req, "Advanced search", self._query_form(src, names, error, at) + build + self._query_help(me) + body,
                               crumbs=crumbs, actions=actions)
        picked = [k[4:] for k in req["query"] if k.startswith("col.")]
        if "pick" in req["query"]:  # the columns form: the address then says them plainly, those that were there first
            raise self._redirect(self._query_href(src, [n for n in names if n in picked] + [n for n in picked if n not in names]))
        if not src:
            return drawn("")
        try:
            found = query.run(hub, me, src, limit=PAGE, offset=(page - 1) * PAGE)
        except query.QueryError as exc:
            return drawn("", error=self._query_error(src, exc), at=exc.pos)
        except query.TooCostly as exc:
            return drawn(f'<div class="flash warning" role="status"><p>This search took longer than '
                         f'{e(query.seconds(exc.max_ms or hub.search_ms()))}, so it was stopped and nothing is listed. Narrow it: name a '
                         f'type, or add a condition on a date or a state.</p></div>')
        recs = keep.framed_all(hub, me, found.rows)
        hub.note_list(me, recs, how="search", what="records", text=src)
        rt = found.types[0] if len(found.types) == 1 else None
        cols, problems = query.choose(hub, me, found.types, names)
        said = [*found.notes, *(self._query_words(p) for p in problems)]
        notes = (f'<div class="flash warning" role="status"><ul>{"".join(f"<li>{x}</li>" for x in said)}</ul></div>' if said else "")
        table = self.list_table(me, rt, recs, cols) if recs else ""
        export = (f'<a class="btn secondary" href="{e(self._query_href(src, names, to="/export"))}" data-modal>Export</a>'
                  if recs else "")
        bar = (f'<div class="q-bar">{self._query_count(src, names, page, found)}'
               f'{self._query_columns(me, src, names, found.types, cols) if recs else ""}</div>')
        return drawn(notes + bar + table + self._query_pages(src, names, page, found) + self.save_search_form(me, src, names or [c.name for c in cols]), actions=export)

    def _query_columns(self, me, src: str, names: list[str], types: list, cols: list) -> str:
        """The columns a reader may add to the results or take from them: fields of the types the query names, that they may
        read."""
        on = [c.name for c in cols]   # in the order they are shown, which one more column does not change
        ticks = "".join(f'<label class="check"><input type="checkbox" name="col.{e(c.name)}" value="1"{" checked" if c.name in on else ""}> '
                        f'{e(c.label)}</label>' for c in query.offered_columns(self.hub, me, types))
        return (f'<details class="q-cols"><summary>Columns</summary><form action="/search/advanced" method="get">'
                f'<input type="hidden" name="q" value="{e(src)}"><input type="hidden" name="cols" value="{e(",".join(names or on))}">'
                f'<input type="hidden" name="pick" value="1"><fieldset><legend class="visually-hidden">Columns to show</legend>{ticks}'
                f'</fieldset><button class="secondary">Show these</button></form></details>')

    def _query_count(self, src: str, names: list[str], page: int, found) -> str:
        """How many a query finds, and which of them this page is."""
        n, shown = found.total, len(found.rows)
        first = (page - 1) * PAGE + 1
        if shown:
            span = f"{first} to {first + shown - 1}" if shown > 1 else str(first)
            words = (f"Records {span}, of more that were not counted" if n is None else
                     f"{n} record{'' if n == 1 else 's'}" + (f", {span} on this page" if n > shown else ""))
        elif page > 1:  # an address kept from when there were more, or one typed
            words = f'Nothing is on page {page}. <a href="{e(self._query_href(src, names))}">Go to the first page</a>'
        else:
            words = "No record matches this query, of those you may read"
        return f'<p class="q-count" role="status">{words}.</p>'

    def _query_pages(self, src: str, names: list[str], page: int, found) -> str:
        """The way to the pages before and after."""
        more = found.total > page * PAGE if found.total is not None else len(found.rows) == PAGE
        links = [(page - 1, "Previous", "prev")] if page > 1 and found.rows else []
        links += [(page + 1, "Next", "next")] if more and found.rows else []
        if not links:
            return ""
        last = f" of {-(-found.total // PAGE)}" if found.total is not None else ""
        by = {rel: f'<a class="btn secondary" rel="{rel}" href="{e(self._query_href(src, names, n))}">{words}</a>'
              for n, words, rel in links}
        return (f'<nav class="q-pages" aria-label="Pages of results">{by.get("prev", "")}<span class="muted">Page {page}{last}'
                f'</span>{by.get("next", "")}</nav>')

    def _query_help(self, me) -> str:
        """How a query is written, in examples a reader can run: of a type they may read, never of one they may not."""
        types = [rt for t, rt in self.hub.record_types().items() if not rt.abstract and self.hub.may_read(me, t)
                 and t not in self.hub.member_types() and t not in self.hub.fixed_types()]
        rt = next((x for x in types if x.stages), types[0] if types else None)
        of = query_help.type_word(self.hub, me, rt) if rt is not None else ""
        rows = [("Words anywhere in a record", 'text ~ "annual report"'), ("What changed this week", "updated >= startOfWeek()"),
                ("What you have that is late", "assignee = me AND due < today AND NOT finished")]
        if rt is not None:
            rows.append((f"Every {schema.mid_sentence(rt.label)}, last changed first", f"type = {of} ORDER BY updated DESC"))
            if rt.stages:
                one = query.word(rt.state_label(rt.states()[0])) or rt.states()[0]
                rows.append(("In one state", f"type = {of} AND state = {one}"))
        listed = "".join(f'<tr><th scope="row">{e(what)}</th><td><a href="{e(self._query_href(src))}"><code>{e(src)}</code></a></td></tr>'
                         for what, src in rows)
        return (f'<details class="q-help"><summary>How to write a query</summary><div class="tablewrap"><table class="kv">{listed}</table></div>'
                '<p>A query is conditions on fields, joined by <code>AND</code>, <code>OR</code> and <code>NOT</code>, with brackets where '
                'they are needed. Every type has <code>type</code>, <code>key</code>, <code>state</code>, <code>assignee</code>, <code>reporter</code>, <code>due</code>, '
                '<code>finished</code>, <code>updated</code> and <code>text</code>; for any other field, name the type first.</p>'
                '<table class="kv">'
                '<tr><th scope="row">Compare</th><td><code>=</code> <code>!=</code> <code>&lt;</code> <code>&lt;=</code> <code>&gt;</code> '
                '<code>&gt;=</code></td></tr>'
                '<tr><th scope="row">One of several</th><td><code>in (a, b)</code> <code>not in (a, b)</code></td></tr>'
                '<tr><th scope="row">Filled in or not</th><td><code>is empty</code> <code>is not empty</code></td></tr>'
                '<tr><th scope="row">Yourself, your groups</th><td><code>me</code> <code>myGroups()</code></td></tr>'
                '<tr><th scope="row">Dates</th><td><code>today</code> <code>today - 7d</code> <code>startOfWeek()</code> '
                '<code>startOfMonth()</code> <code>endOfMonth()</code> <code>2026-01-31</code></td></tr>'
                '<tr><th scope="row">Kept in a folder</th><td><code>in folder "its name or key"</code>, or <code>under "its name or key"'
                '</code> for every level below it</td></tr>'
                '<tr><th scope="row">In order</th><td><code>ORDER BY updated DESC, key</code></td></tr>'
                '<tr><th scope="row">A name of several words</th><td>in quotes: <code>"In review"</code></td></tr>'
                '</table></details>')

    def page_query_export(self, req):
        """What a query finds, as a file: a small dialog of the formats, as a list's export is."""
        me, hub = req["me"], self.hub
        src, names, _ = self._query_asked(req)
        fmt = self._format(req)
        crumbs = [("/search", "Search"), (self._query_href(src, names), "Advanced search"), (None, "Export")]
        try:
            if fmt:
                return self._download(exportmod.query_list(hub, me, src, fmt, names))
            n = query.run(hub, me, src, limit=1).total
        except query.QueryError as exc:
            return self.layout(req, "Export", self._query_error(src, exc), crumbs=crumbs)
        except query.TooCostly as exc:
            return self.layout(req, "Export", f'<p>This search took longer than {e(query.seconds(exc.max_ms or hub.search_ms()))}, so '
                                              f'nothing was exported. Narrow it and try again.</p>', crumbs=crumbs)
        most = query.MAX_LIMIT
        what = (f"the first {most} records" if n is None or n > most else "the 1 record" if n == 1 else f"the {n} records")
        note = "" if n is not None and n <= most else f"A search exports at most {most} records: narrow it, or change its order, for others."
        picks = self._export_pick([(self._query_href(src, names, to="/export", format=f), f, "") for f in exportmod.query_formats(hub)])
        return self._export_page(req, "Export", f"Export {what} this search finds, with the columns shown, id, status and dates:",
                                 picks, crumbs, f"{note} {exportmod.limits_line(hub, me)}".strip())

    # ------------------------------------------------------------------------------------------ help with writing it
    def page_query_suggest(self, req):
        """What may come next at ``pos`` of the query ``q``, as a list the page's script puts under the box. ``pos`` and the
        places it answers with count as a browser counts characters (UTF-16)."""
        src = req["query"].get("q") or ""
        pos = str(req["query"].get("pos") or "")
        units = src.encode("utf-16-le", "surrogatepass")
        at = len(units[:2 * int(pos)].decode("utf-16-le", "ignore")) if re.fullmatch(r"[0-9]{1,6}", pos) else len(src)
        if len(src) > query.MAX_QUERY:
            return ""
        got = query_help.suggest(self.hub, req["me"], src, at)

        def there(n: int) -> int:
            return len(src[:n].encode("utf-16-le", "surrogatepass")) // 2
        return "".join(f'<div role="option" id="q-s{i}" aria-selected="false" data-from="{there(got.start)}" data-to="{there(got.end)}" '
                       f'data-put="{e(x.put)}"><b>{e(x.words)}</b>{f" <small>{e(x.note)}</small>" if x.note else ""}</div>'
                       for i, x in enumerate(got.items))

    @staticmethod
    def _query_rows(q: dict) -> query_help.Rows:
        """The form's rows, from its address."""
        def pairs(a, b):
            return [(q.get(f"{a}{i}") or "", q.get(f"{b}{i}") or "", q.get(f"v{i}") or "") for i in range(query_help.MAX_ROWS) if q.get(f"{a}{i}")]
        return query_help.Rows(types=[t.strip().strip('"') for t in query_help.VALUES.findall(q.get("type") or "") if t.strip()],
                               words=q.get("words") or "", any=q.get("join") == "any",
                               rows=[query_help.Row(f, o or "=", v) for f, o, v in pairs("f", "o")],
                               order=[(s, d == "desc") for s, d, _ in pairs("s", "d")])

    def page_query_build(self, req):
        """The form's rows as a query: its page, or (``draw``, for the script) the form drawn again with the controls that fit
        what is chosen, and the query it says. ``q``: the form for that query instead. Nothing is kept: the query is the text."""
        me, q = req["me"], req["query"]
        src, names, _ = self._query_asked(req)
        if "q" in q or "draw" in q and not any(re.fullmatch(r"type|words|[fs][0-9]+", k) for k in q):
            return self._query_builder(me, src, names)
        rows = self._query_rows(q)
        try:
            src = query_help.compose(rows)
        except query.QueryError as exc:
            said = f'<div class="error" role="alert"><p>{self._query_words(exc.message)}</p></div>'
            if "draw" in q:
                return said + self._query_rows_form(me, rows, names)
            return self.layout(req, "Advanced search", said + self._query_rows_form(me, rows, names),
                               crumbs=[("/search", "Search"), ("/search/advanced", "Advanced search"), (None, "Form")])
        if "draw" in q:
            return self._query_rows_form(me, rows, names, src)
        raise self._redirect(self._query_href(src, names, build=1))

    def _query_builder(self, me, src: str, names: list[str]) -> str:
        """The form for ``src``, or the words that it has none."""
        try:
            rows = query_help.rows_of(src)
        except query.QueryError:
            return '<p class="muted">The query cannot be read yet: correct it above, or clear it, to use the form.</p>'
        if rows is None:
            return ('<p class="muted">This query says more than the form can show (brackets inside brackets, NOT, or more than '
                    f'{query_help.MAX_ROWS} conditions). Edit it as text above.</p>')
        return self._query_rows_form(me, rows, names, src)

    def _query_rows_form(self, me, rows, names: list[str], src: str = "") -> str:
        """The rows as a form, each with the operators and the values that fit its field, and one more to fill in."""
        hub = self.hub
        types = [t for t in (query.find_type(hub, me, x) for x in rows.types) if t is not None]
        types = types if len(types) == len(rows.types) else []

        def select(name: str, label: str, options, chosen: str, blank: str | None = None, lines: dict | None = None) -> str:
            options = list(options)
            if chosen and chosen not in [v for v, _ in options]:  # said in the text, and not one of the list: kept as it is
                options.append((chosen, chosen))
            return (f'<label><span>{e(label)}</span><select name="{name}">' + (f'<option value="">{e(blank)}</option>' if blank is not None else "")
                    + "".join(option(Choice(v, w, (lines or {}).get(v, "")), v == chosen) for v, w in options)
                    + "</select></label>")
        fields = [(f["name"], f["label"]) for f in query_help.shared_fields(hub, me, types)]
        fields += [(n, w) for n, w in (("state", "State"), ("due", "Due"), ("finished", "Finished"), ("updated", "Updated"), ("key", "Key")) if n not in dict(fields)]
        sorts = [(n, w) for n, w in fields if n in ("state", "due", "finished", "updated", "key")
                 or (query_help._field(hub, me, types, n) or {}).get("type") in query_help.listing.SORT_TYPES
                 and not query_help._field(hub, me, types, n).get("list")]
        kinds = {rt.label if query.find_type(hub, me, rt.label) is rt else rt.id: rt for rt in query_help.readable(hub, me)}
        said = ", ".join(rt.label if query.find_type(hub, me, rt.label) is rt else rt.id for rt in types) or ", ".join(rows.types)
        out = [f'<form class="q-rows" action="/search/advanced/build" method="get" data-q-build data-q="{e(src)}">',
               f'<input type="hidden" name="cols" value="{e(",".join(names))}">' if names else "",
               '<div class="q-row">', select("type", "Type", [(v, rt.label) for v, rt in kinds.items()], said, "Any type", {v: rt.summary for v, rt in kinds.items()}),
               f'<label><span>Has the words</span><input name="words" maxlength="200" value="{e(rows.words)}"></label>',
               select("join", "Conditions", [("all", "All must hold"), ("any", "Any may hold")], "any" if rows.any else "all"), "</div>"]
        for i, r in enumerate([*rows.rows, query_help.Row()][:query_help.MAX_ROWS]):
            f = ({"name": "folder", "type": "folder"} if r.field == "folder" else
                 query_help._field(hub, me, types, r.field) if r.field else None) or {"name": r.field, "type": "string"}
            ops = query_help.FOLDER if r.field == "folder" else query_help.operators(
                f["type"], bool(f.get("list")), f["name"] if f.get("built_in") else "")
            op = r.op if r.op in dict(ops) or not r.field else ops[0][0] if r.op in ("", "=") else r.op
            out.append(f'<fieldset class="q-row"><legend class="visually-hidden">Condition {i + 1}</legend>'
                       + select(f"f{i}", "Field", [*fields, ("folder", "Folder")], r.field, "(none)")
                       + (select(f"o{i}", "Test", ops, op) + self._query_value(me, types, f, op, r.value, i) if r.field else "")
                       + "</fieldset>")
        for i, (n, desc) in enumerate(rows.order[:query_help.MAX_ROWS] or [("", False)]):
            out.append('<div class="q-row">' + select(f"s{i}", "In order of" if not i else "then of", [*sorts, ("type", "Type")], n, "(last changed first)")
                       + (select(f"d{i}", "Which first", [("asc", "Low to high"), ("desc", "High to low, newest first")], "desc" if desc else "asc")
                          if n else "") + "</div>")
        out.append('<button class="secondary">Search with these</button></form>')
        return "".join(out)

    def _query_value(self, me, types, f: dict, op: str, value: str, i: int) -> str:
        """The control a condition's value is given in: a list to pick from, or a box."""
        hub = self.hub
        if op.startswith("is "):
            return ""
        picks: list[tuple[str, str]] = []
        if op in ("=", "!="):
            if f.get("built_in") and f["name"] == "state":
                picks = [(w, w) for w in dict.fromkeys(rt.state_label(s) for rt in types or query_help.readable(hub, me)
                                                       if rt.lifecycle for s in rt.states())]
            elif f["type"] == "boolean":
                picks = [("true", "Yes"), ("false", "No")]
            elif f["type"] == "choice":
                picks = query_help.choices_of(hub, me, types, f)
            elif f["type"] == "member":
                picks = [("me", "Me")] + [(put.strip('"'), name) for put, name, _ in query_help.people(hub)]
        if picks:
            same = next((v for v, w in picks if value.lower() in (v.lower(), w.lower())), value)
            return (f'<label><span>Value</span><select name="v{i}"><option value="">(choose)</option>'
                    + "".join(f'<option value="{e(v)}"{" selected" if v == same else ""}>{e(w)}</option>' for v, w in picks)
                    + (f'<option value="{e(value)}" selected>{e(value)}</option>' if value and same not in dict(picks) else "")
                    + "</select></label>")
        hint = ("one, another" if op in ("in", "not in") else "2026-01-31 or today - 7d" if f["type"] in ("date", "datetime") else
                "its name or key" if f["type"] in ("reference", "folder") else "a name" if f["type"] == "member" else "")
        return (f'<label><span>Value</span><input name="v{i}" value="{e(value)}" autocomplete="off"'
                f'{f" placeholder={chr(34)}{hint}{chr(34)}" if hint else ""}></label>')
