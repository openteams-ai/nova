"""The History tab of a record: a table of what changed (Date, Actor, Change, Initial value, End value), newest first,
told from ``Hub.history_rows``; the record nested by stage (``JourneyPages``) is its second view.

The table is one ``<tbody>`` for each write (a group of rows: a move with its signature and the fields it wrote), so the
rows of a save are together, and every row says its date and actor in full (a narrow screen stacks each row into
labelled lines, which needs no merged cells). Filters and paging are server-side, so the page works without script.

On top of the table is a row for each piece of work going on now (``record_journey``'s ``going``, as By stage marks it): not
history yet, so it is there whatever the order, the filters and the page, is not in the count, and is not in the CSV. While
there is one, the table is fetched again by itself (``data-live``, ``page_record_changes``), so the row goes and the change
it made comes without a reload.
"""

from __future__ import annotations

import html
import urllib.parse
from datetime import datetime, timezone

from .. import clock
from ..history import ACTORS, FILTERS, NONE, arrange, row_diff, was_cut
from ..schema import human as schema_human
from . import history_band
from .holder import GOING, agent_work_mark
from .journey_pages import span_words

e = html.escape

PAGE = 50  # groups (writes) to a page
KINDS = [("created", "★", "Created"), ("field", "✎", "Field"), ("move", "→", "Move"), ("signature", "✍", "Signature"),
         ("file", "📎", "File"), ("comment", "💬", "Comment"), ("package", "📦", "Package")]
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
                 f'<a class="btn {"primary" if not stages else "secondary"}" href="{url}?tab=history"'
                 f'{" aria-current=page" if not stages else ""}>List</a>'
                 f'<a class="btn {"secondary" if not stages else "primary"}" href="{url}?tab=history&amp;hv=stages"'
                 f'{" aria-current=page" if stages else ""}>By stage</a></nav>')
        if stages:
            self.hub.note_view(me, ref, how="history")
            out = self._journey_html(me, rt, ref, url)
        else:
            out = self._history_table(me, rt, ref, url, q) + self.older_versions(rt, ref)
        if self.hub.is_policy_owner(me):  # the privacy officer answers "who looked at my chart?"
            seen = self.hub.views_of(me, ref)
            vrows = "".join(f'<tr><td>{self.who(v["actor"])}</td><td>{self._how((v.get("data") or {}).get("how"), me, report=True)}</td>'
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
        j = self.hub.record_journey(me, ref)
        return (self._history_band(rt, j["stages"], rows) + self._history_filters(me, rows, self._history_asked(q), url)
                + self._history_changes(ref, url, rows, j, q))

    @staticmethod
    def _history_asked(q: dict) -> dict:
        return {k: (q.get(k) or "").strip() for k in FILTERS}

    def page_record_changes(self, req, rtype, rid):
        """The table of changes alone, as asked for (the page's own filters, order and page), for the page's script to fetch
        while work is going on: read as the page is, with an ETag that changes only when what it tells could have."""
        me, hub = req["me"], self.hub
        ref = f"{rtype}/{rid}"
        rt, tag = self._alone(req, ref, lambda: hub.record_journey_token(me, ref, thinking=False))
        url = e(self.record_href(ref)) if rt.part_of else f"/records/{e(ref)}"
        body = self._history_changes(ref, url, hub.history_rows(me, ref), hub.record_journey(me, ref), req["query"])
        return ({"Content-Type": "text/html; charset=utf-8", "ETag": tag}, body.encode())

    def _history_changes(self, ref, url: str, rows: list[dict], j: dict, q: dict) -> str:
        """The table with its count, its export and its pages, under a row for each piece of work going on now (``j``: the
        record's journey as the reader is told it). It is live only while there is such a row: a reader who may not see the
        work is told nothing of it, not even that the page keeps looking."""
        asked = self._history_asked(q)
        newest = asked["order"] != "oldest"
        groups = arrange(rows, asked, self.hub.engine.zone())
        try:
            page = max(1, int(q.get("hp") or 1))
        except ValueError:
            page = 1
        last = max(1, -(-len(groups) // PAGE))
        page = min(page, last)
        mine = groups[(page - 1) * PAGE:page * PAGE]
        head = ("<tr><th scope='col'>Date</th><th scope='col'>Actor</th><th scope='col'>Change</th>"
                "<th scope='col'>Initial value</th><th scope='col'>End value</th></tr>")
        going = j["going"]
        body = "".join(self._history_going(g) for g in going) + "".join(self._history_group(g) for g in mine)
        table = ((f"<div class='tablewrap'><table class='history-table'><thead>{head}</thead>{body}</table></div>" if body else "")
                 + ("" if mine else "<p class='muted'>Nothing in the history matches those filters.</p>"))
        kept = {k: v for k, v in asked.items() if v}

        def link(n: int, words: str) -> str:
            query = urllib.parse.urlencode({"tab": "history", **kept, "hp": n}).replace("&", "&amp;")
            return f'<a href="{url}?{query}">{words}</a>'
        attrs = live = ""
        if going:
            again = urllib.parse.urlencode({**kept, **({"hp": page} if page > 1 else {})})
            attrs = f' data-live="/records/{e(ref)}/changes{"?" + e(again) if again else ""}"' + (" data-busy" if j["busy"] else "")
            live = f'<p class="jr-live"><span class="muted small">Some of this is still going on.</span> {link(page, "Refresh")}</p>'
        version = max((r["version"] or 0 for r in rows), default=0)   # as the reader is told it: when it changes, the page around has gone stale
        nav = []
        if page > 1:
            nav.append(link(page - 1, "Newer" if newest else "Older"))
        if page < last:
            nav.append(link(page + 1, "Older" if newest else "Newer"))
        count = (f"<p class='muted small'>{len(groups)} {'entry' if len(groups) == 1 else 'entries'}"
                 f"{f', page {page} of {last}' if last > 1 else ''}.</p>")
        sheet = urllib.parse.urlencode(kept).replace("&", "&amp;")
        export = (f'<p class="hist-export"><a href="/records/{e(ref)}/history.csv{"?" + sheet if sheet else ""}">'
                  f'Export this history (CSV)</a></p>')
        return (f'<section id="changes" aria-label="What changed" data-version="{version}"{attrs}>{count}{export}{table}'
                + (f"<p class='hist-pages'>{' · '.join(nav)}</p>" if nav else "") + f"{live}</section>")

    def _history_going(self, g: dict) -> str:
        """The row of a piece of work going on now: since when, who has it (the agents, or the automation), the mark and what
        the work is. It has changed nothing yet, so it has no values."""
        who = " ".join(self.who(w["id"]) for w in g["by"]) or (
            '<span class="who"><span class="av automation" title="automation">⚙</span><span class="badge automation">automation</span></span>')
        since = f'<span class="muted">Since</span> {self._at(g["since"])}' if g["since"] else "Now"
        return (f'<tbody class="hist-group hist-now"><tr><td class="hist-date">{since}</td><td class="hist-actor">{who}</td>'
                f'<td class="hist-change"><span class="hist-kind">{agent_work_mark(g["state"], why=g.get("why", ""), words=GOING.get(g["state"], ""))}</span> <b>{e(g["title"])}</b></td>'
                f'<td class="hist-before"></td><td class="hist-after"></td></tr></tbody>')

    # ------------------------------------------------------------------------------------------ the stage band
    def _history_band(self, rt, stages: list[dict], rows: list[dict]) -> str:
        """The stages the record has been in as one band, each as wide as the time it was there, a tick on it for each change (shaped
        by its kind), the stages again in words, and for a narrow screen the same stages as a strip. A record of a type with no
        lifecycle has none. It tells the whole record, whatever the table is filtered to."""
        named = [st for st in stages if st["kind"] != "none" and st["at"]]
        if not named:
            return ""

        def when(v) -> datetime:
            t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
            return t if t.tzinfo else t.replace(tzinfo=timezone.utc)
        now = clock.real()
        stages = [{"label": st["label"], "tone": self.TONE_CLASS.get(st["tone"] or "", None) or self._state_tone(st["state"], rt),
                   "start": when(st["at"]), "end": now if st["now"] or not st["until"] else when(st["until"]), "now": bool(st["now"])}
                  for st in named]
        say = lambda t: clock.shown(t.isoformat(), self.hub.engine.zone())  # noqa: E731
        words = {k: w for k, _, w in KINDS}
        seen = set()
        ticks = []
        for r in rows:
            if (r["group"], r["kind"]) in seen:
                continue
            seen.add((r["group"], r["kind"]))
            ticks.append({"at": when(r["at"]), "kind": r["kind"],
                          "words": f"{say(when(r['at']))} · {words.get(r['kind'], r['kind'])}: {r['change']} (by {r['actor']['name']})"})
        lay = history_band.layout(stages, ticks)
        title = (f"Stages of the record: {len(stages)}, from {say(stages[0]['start'])} to "
                 f"{'now' if stages[-1]['now'] else say(stages[-1]['end'])}; {len(rows)} changes marked")
        svg = history_band.draw(lay, say=say, kinds=KINDS, title=title)
        items = "".join(
            f"<li><b>{e(g['label'])}</b>: {e(say(g['start']))} to {'now' if g['now'] else e(say(g['end']))}, "
            f"{'where it is now' if g['now'] else 'for ' + e(span_words(g['seconds']))}</li>" for g in lay["segments"])
        strip = ('<ol class="jr-strip hist-strip" aria-label="The stages it has been in, in order">' + "".join(
            f'<li{" class=now" if st["now"] else ""}>{self._stage_loz(rt, st)} <span class="muted small">{e(say(g["start"]))}</span></li>'
            for st, g in zip(named, lay["segments"])) + "</ol>")
        return (f'<section class="hist-band" aria-label="The stages of the record">{svg}{strip}'
                f'<details class="hist-stages"><summary>The stages in words</summary><ol class="plain">{items}</ol></details></section>')

    def _history_filters(self, me, rows: list[dict], asked: dict, url: str) -> str:
        people = {}
        for r in rows:   # everyone a row names: who did it, who wrote it with them, whose move set it going
            people |= {i: w for i, w in r["actor"]["members"].items() if i not in people}
        sel = lambda cur, val: " selected" if cur == val else ""  # noqa: E731
        known = {n for n, _, _ in ACTORS} | set(people)
        extra = (f'<option value="{e(asked["actor"])}" selected>{e(asked["actor"])}</option>'
                 if asked["actor"] and asked["actor"] not in known else "")   # one that came by a link: Apply keeps it
        actors = ('<option value="">Anyone</option>' + "".join(
            f'<option value="{n}"{sel(asked["actor"], n)}>{w}</option>' for n, w, _ in ACTORS) + "".join(
            f'<option value="{e(i)}"{sel(asked["actor"], i)}>{e(w)}</option>' for i, w in people.items()) + extra)
        words = {k: w for k, _, w in KINDS}
        several = (f'<option value="{e(asked["kind"])}" selected>'
                   f'{e(" or ".join(words.get(k, k) for k in asked["kind"].split(",") if k))}</option>'
                   if asked["kind"] and asked["kind"] not in words else "")
        through = any(r["kind"] == "package" for r in rows) or asked["kind"] == "package"   # (offered where there is something to find)
        kinds = '<option value="">Any kind</option>' + "".join(
            f'<option value="{k}"{sel(asked["kind"], k)}>{w}</option>' for k, _, w in KINDS if k != "package" or through) + several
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
        """One write: its rows together. A note is said once, on the first row that has it (a move and its fields share it; a
        signature's own comment is its own)."""
        out, said = [], set()
        for n, r in enumerate(group):
            note = r.get("note") or ""
            out.append(self._history_row(r, repeat=bool(n), note="" if note in said else note))
            said.add(note)
        return f'<tbody class="hist-group">{"".join(out)}</tbody>'

    def _history_row(self, r: dict, *, repeat: bool, note: str | None = None) -> str:
        mark = " hist-repeat muted" if repeat else ""
        note = r.get("note") if note is None else note
        icon, word = next(((i, w) for k, i, w in KINDS if k == r["kind"]), ("•", e(schema_human(r["kind"]))))
        # the keys the writer of the note named in it are links for a reader who may open the record (never any other key in it)
        said = f'<p class="muted hist-note">“{self.linked_words(note, r.get("note_links"))}”</p>' if note else ""
        ran = "".join(f"<li>{e(x['said'] or x['title'] or '')}</li>" for x in r.get("ran") or [] if x.get("said") or x.get("title"))
        ran = f'<ul class="plain muted hist-ran">{ran}</ul>' if ran else ""
        # (a change named as its kind is, "Created", "File", is said once)
        label = (f'<span class="muted">{e(r["change"])}</span>' if r["hidden"] else
                 self._through(r["through"]) if r.get("through") else
                 f"<b>{e(r['change'])}</b>" if r["change"] != html.unescape(word) else "")
        more = ""
        for link in r.get("links") or []:
            if link.get("anchor"):
                more += f' <a href="#{e(link["anchor"])}">Open the comment</a>'
        if r.get("compare"):
            more += f' <a href="{e(r["compare"])}">Compare versions</a>'
        change = f'<span class="hist-kind"><span aria-hidden="true">{icon}</span> {word}</span> {label}{more}{said}{ran}'
        nothing = r["kind"] == "created" and r["before"] == r["after"] == NONE   # (a type with no lifecycle: no stage arrow to show)
        return (f'<tr><td class="hist-date{mark}">{self._at(r["at"])}</td><td class="hist-actor{mark}">{self._history_actor(r["actor"])}</td>'
                f'<td class="hist-change">{change}</td><td class="hist-before">{"" if nothing else self._history_value(r, "before")}{self._history_diff(r, "before")}</td>'
                f'<td class="hist-after">{"" if nothing else self._history_value(r, "after")}{self._history_diff(r, "after")}</td></tr>')

    def _through(self, t: dict, to: str = "") -> str:
        """What a package did, in words around a link to it (``package_history.words``): the rows and the stages say it the same.
        ``to``: where it went, as HTML, for a line that has no column for it."""
        what, between, after = t["words"]
        return f'<b>{e(what)}</b>{to}{e(between)}<a href="{e(self.record_href(t["ref"]))}">{e(t["name"])}</a>{e(after)}'

    def _history_diff(self, r: dict, side: str) -> str:
        """What opens under a value that was cut (``side``: before or after): the whole of it as plain text, its lines kept, to read and
        copy. Under the end value of one that was there before comes what changed: struck through what was taken out and underlined
        what was put in (with the key, so colour is never the only sign); a table or a list a line to a line."""
        whole = was_cut(r, side)
        runs = row_diff(r) if side == "after" and r.get("full_before") and r.get("full_after") else []
        if not whole and not runs:
            return ""
        words = "Show the difference" if not whole else "Show the whole comment" if r["kind"] == "comment" else "Show the whole value"
        key = f'{"diff" if side == "after" else "before"}-{r["seq"]}-{e(str(r["field"] or r["kind"]))}'
        return (f'<details class="diff hist-diff" data-key="{key}"><summary>{words}</summary>'
                + (f'<div class="diff-text hist-whole">{e(r[f"full_{side}"])}</div>' if whole else "")
                + (f'<p class="muted diff-key">Taken out: <del>like this</del>. Put in: <ins>like this</ins>.</p>'
                   f'<div class="diff-text">{self._diff_html(runs, r.get("by_line"))}</div>' if runs else "") + "</details>")

    @staticmethod
    def _diff_html(runs: list[tuple[str, str]], by_line) -> str:
        """A difference (``history.row_diff``) as HTML: in the text, or (``by_line``) each line on its own."""
        if not by_line:
            return "".join(f"<del>{e(t)}</del>" if k == "del" else f"<ins>{e(t)}</ins>" if k == "ins" else e(t) for k, t in runs)
        return "".join(f'<div class="diff-line">{"<del>" if k == "del" else "<ins>" if k == "ins" else ""}{e(t) or "&nbsp;"}'
                       f'{"</del>" if k == "del" else "</ins>" if k == "ins" else ""}</div>' for k, t in runs)

    def _history_files(self, files: list[dict]) -> str:
        """The files of one side of a file row: each by name and size, a link to open it where the viewer may (none where they
        may not), else just the words."""
        out = []
        for f in files:
            size = f' <span class="muted">{max(1, round(f["size"] / 1024))} KB</span>' if isinstance(f.get("size"), int) else ""
            name = e(f["name"])
            out.append((f'<a href="{e(f["href"])}" download>{name}</a>' if f.get("href") else name) + size)
        return "<br>".join(out)

    def _history_value(self, r: dict, side: str) -> str:
        text = r[side]
        if r["hidden"]:
            return f'<span class="muted">{e(text)}</span>'
        if r.get(f"{side}_files"):
            saved = f'<br><span class="muted">{e(r["saved"][:1].upper() + r["saved"][1:])}</span>' if side == "after" and r.get("saved") else ""
            return self._history_files(r[f"{side}_files"]) + saved
        lines = text.split("\n")
        cut = [x if len(x) <= CUT_LINE else x[:CUT_LINE - 1] + "…" for x in lines[:CUT_LINES]] + (
            ["…"] if len(lines) > CUT_LINES else [])
        return "<br>".join(e(x) for x in cut)

    def _history_actor(self, a: dict) -> str:
        """Who did it, marked by what they are: a member by avatar and name (an agent or a service says so); a workflow or
        scheduled work by the gear and the automation badge, in words; the member whose move set it going, and everyone who
        wrote it together (a live session), after."""
        if a["kind"] == "automation":
            who = (f'<span class="who"><span class="av automation" title="automation">⚙</span><span>{e(a["name"])} '
                   f'<span class="badge automation">automation</span></span></span>')
        else:
            who = self.who(a["id"])
        if a.get("via"):
            who += f' <span class="muted">after {e(a["via"]["name"])}’s move</span>'
        if a.get("authors"):
            who += f' <span class="muted">with {e(", ".join(a["authors"]))}</span>'
        if a.get("with_key"):
            who += ' <span class="muted">with the organization’s key</span>'
        return who
