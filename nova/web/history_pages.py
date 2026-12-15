"""The History tab of a record: a table of what changed (Date, Actor, Change, Initial value, End value), newest first,
told from ``Hub.history_rows``; the record nested by stage (``JourneyPages``) is its second view.

The table is one ``<tbody>`` for each write (a group of rows: a move with its signature and the fields it wrote), so the
rows of a save are together, and every row says its date and actor in full (a narrow screen stacks each row into
labelled lines, which needs no merged cells). Filters and paging are server-side, so the page works without script.
"""

from __future__ import annotations

import html
import urllib.parse

from .. import clock

e = html.escape

PAGE = 50  # groups (writes) to a page
KINDS = [("created", "★", "Created"), ("field", "✎", "Field"), ("move", "→", "Move"), ("signature", "✍", "Signature"),
         ("file", "📎", "File"), ("comment", "💬", "Comment")]
ACTORS = [("people", "People", "person"), ("agents", "Agents", "agent"), ("services", "Services", "service"),
          ("automations", "Automations", "automation")]
FILTERS = ("actor", "kind", "from", "to", "order")
CUT_LINE, CUT_LINES = 160, 12


class HistoryPages:
    # ------------------------------------------------------------------------------------------ the panel
    def _history_panel(self, me, rt, ref, query: dict | None = None) -> str:
        """The History tab: the table of changes (the "List"), or the record nested by stage ("By stage",
        ``hv=stages``). "Who viewed it" is below either, for a policy owner."""
        q = query or {}
        url = e(self.record_href(ref)) if rt.part_of else f"/records/{e(ref)}"
        stages = q.get("hv") == "stages"
        views = (f'<nav class="filters hist-views" aria-label="How to read the history">'
                 f'<a class="btn {"secondary" if not stages else "primary"}" href="{url}?tab=history&amp;hv=stages"'
                 f'{" aria-current=page" if stages else ""}>By stage</a>'
                 f'<a class="btn {"primary" if not stages else "secondary"}" href="{url}?tab=history"'
                 f'{" aria-current=page" if not stages else ""}>List</a></nav>')
        if stages:
            self.hub.note_view(me, ref, how="history")
            out = self._journey_html(me, rt, ref, url)
        else:
            out = self._history_table(me, rt, ref, url, q)
        if self.hub.is_policy_owner(me):  # the privacy officer answers "who looked at my chart?"
            seen = self.hub.views_of(me, ref)
            vrows = "".join(f'<tr><td>{self.who(v["actor"])}</td><td>{self._how((v.get("data") or {}).get("how"), me)}</td>'
                            f'<td class="muted">{self._at(v["at"])}</td></tr>' for v in seen)
            out += ("<h3>Who viewed it</h3>" + (f"<div class='tablewrap'><table><tr><th scope='col'>Who</th>"
                    f"<th scope='col'>How</th><th scope='col'>When</th></tr>{vrows}</table></div>" if vrows
                    else "<p class='muted'>No one has viewed it.</p>"))
        return views + out

    # ------------------------------------------------------------------------------------------ the table
    def _history_table(self, me, rt, ref, url: str, q: dict) -> str:
        rows = self.hub.history_rows(me, ref)
        if not rows:
            return "<p class='muted'>No history.</p>"
        asked = {k: (q.get(k) or "").strip() for k in FILTERS}
        newest = asked["order"] != "oldest"
        shown = self._history_filtered(rows, asked)
        groups: list[list[dict]] = []
        for r in shown:
            if groups and groups[-1][0]["group"] == r["group"]:
                groups[-1].append(r)
            else:
                groups.append([r])
        if newest:
            groups.reverse()
        try:
            page = max(1, int(q.get("hp") or 1))
        except ValueError:
            page = 1
        last = max(1, -(-len(groups) // PAGE))
        page = min(page, last)
        mine = groups[(page - 1) * PAGE:page * PAGE]
        head = ("<tr><th scope='col'>Date</th><th scope='col'>Actor</th><th scope='col'>Change</th>"
                "<th scope='col'>Initial value</th><th scope='col'>End value</th></tr>")
        body = "".join(self._history_group(g) for g in mine)
        table = (f"<div class='tablewrap'><table class='history-table'><thead>{head}</thead>{body}</table></div>"
                 if mine else "<p class='muted'>Nothing in the history matches those filters.</p>")
        kept = {k: v for k, v in asked.items() if v}

        def link(n: int, words: str) -> str:
            return f'<a href="{url}?{urllib.parse.urlencode({"tab": "history", **kept, "hp": n})}">{words}</a>'
        nav = []
        if page > 1:
            nav.append(link(page - 1, "Newer" if newest else "Older"))
        if page < last:
            nav.append(link(page + 1, "Older" if newest else "Newer"))
        count = (f"<p class='muted small'>{len(groups)} change{'' if len(groups) == 1 else 's'}"
                 f"{f', page {page} of {last}' if last > 1 else ''}.</p>")
        return self._history_filters(me, rows, asked, url) + count + table + (
            f"<p class='hist-pages'>{' · '.join(nav)}</p>" if nav else "")

    def _history_filtered(self, rows: list[dict], asked: dict) -> list[dict]:
        """The rows that match the filters (each a GET parameter, so a link carries it)."""
        kinds = {k for k in asked["kind"].split(",") if k}
        actor = asked["actor"]
        zone = self.hub.engine.zone()

        def day(r) -> str:
            return clock.shown(r["at"], zone)[:10]
        out = []
        for r in rows:
            if kinds and r["kind"] not in kinds:
                continue
            if actor:
                kind = next((k for name, _, k in ACTORS if name == actor), None)
                if (r["actor"]["kind"] != kind) if kind else (r["actor"]["id"] != actor):
                    continue
            if asked["from"] and day(r) < asked["from"]:
                continue
            if asked["to"] and day(r) > asked["to"]:
                continue
            out.append(r)
        return out

    def _history_filters(self, me, rows: list[dict], asked: dict, url: str) -> str:
        people = {}
        for r in rows:
            if r["actor"]["id"] and r["actor"]["kind"] in ("person", "agent", "service"):
                people.setdefault(r["actor"]["id"], r["actor"]["name"])
        sel = lambda cur, val: " selected" if cur == val else ""  # noqa: E731
        actors = ('<option value="">Anyone</option>' + "".join(
            f'<option value="{n}"{sel(asked["actor"], n)}>{w}</option>' for n, w, _ in ACTORS) + "".join(
            f'<option value="{e(i)}"{sel(asked["actor"], i)}>{e(w)}</option>' for i, w in people.items()))
        kinds = '<option value="">Any kind</option>' + "".join(
            f'<option value="{k}"{sel(asked["kind"], k)}>{w}</option>' for k, _, w in KINDS)
        active = any(asked[k] for k in ("actor", "kind", "from", "to"))
        return (f'<form method="get" action="{url}" class="filters hist-filters" aria-label="Filter the history">'
                f'<input type="hidden" name="tab" value="history">'
                f'<label>Who <select name="actor">{actors}</select></label>'
                f'<label>What <select name="kind">{kinds}</select></label>'
                f'<label>From <input type="date" name="from" value="{e(asked["from"])}"></label>'
                f'<label>To <input type="date" name="to" value="{e(asked["to"])}"></label>'
                f'<label>Order <select name="order"><option value="">Newest first</option>'
                f'<option value="oldest"{sel(asked["order"], "oldest")}>Oldest first</option></select></label>'
                f'<button class="secondary">Apply</button>'
                + (f' <a class="muted" href="{url}?tab=history">Clear</a>' if active else "")
                + "</form>")

    def _history_group(self, group: list[dict]) -> str:
        out = []
        for n, r in enumerate(group):
            out.append(self._history_row(r, repeat=bool(n)))
        return f'<tbody class="hist-group">{"".join(out)}</tbody>'

    def _history_row(self, r: dict, *, repeat: bool) -> str:
        mark = " hist-repeat muted" if repeat else ""
        icon, word = next((i, w) for k, i, w in KINDS if k == r["kind"])
        note = f'<p class="muted hist-note">“{e(r["note"])}”</p>' if r.get("note") and r["kind"] == "move" else ""
        label = "" if r["hidden"] else f"<b>{e(r['change'])}</b>"
        if r["hidden"]:
            label = f'<span class="muted">{e(r["change"])}</span>'
        more = ""
        for link in r.get("links") or []:
            if link.get("anchor"):
                more += f' <a href="#{e(link["anchor"])}">Open the comment</a>'
        change = (f'<span class="hist-kind"><span aria-hidden="true">{icon}</span> {word}</span> {label}{more}{note}')
        return (f'<tr><td class="hist-date{mark}">{self._at(r["at"])}</td><td class="hist-actor{mark}">{self._history_actor(r["actor"])}</td>'
                f'<td class="hist-change">{change}</td><td class="hist-before">{self._history_value(r, "before")}</td>'
                f'<td class="hist-after">{self._history_value(r, "after")}</td></tr>')

    def _history_value(self, r: dict, side: str) -> str:
        text = r[side]
        if r["hidden"]:
            return f'<span class="muted">{e(text)}</span>'
        lines = text.split("\n")
        cut = [x if len(x) <= CUT_LINE else x[:CUT_LINE - 1] + "…" for x in lines[:CUT_LINES]] + (
            ["…"] if len(lines) > CUT_LINES else [])
        return "<br>".join(e(x) for x in cut)

    def _history_actor(self, a: dict) -> str:
        """Who did it, marked by what they are: a member by avatar and name (an agent or a service says so); a workflow or
        scheduled work by the gear and the automation badge, in words; the member whose move set it going, and everyone who
        wrote it together (a live session), after."""
        if a["kind"] == "automation":
            who = (f'<span class="who"><span class="av automation" title="automation">⚙</span>{e(a["name"])} '
                   f'<span class="badge automation">automation</span></span>')
        else:
            who = self.who(a["id"])
        if a.get("via"):
            who += f' <span class="muted">after {e(a["via"]["name"])}’s move</span>'
        if a.get("authors"):
            who += f' <span class="muted">with {e(", ".join(a["authors"]))}</span>'
        return who
