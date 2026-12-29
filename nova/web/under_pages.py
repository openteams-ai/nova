"""What is under a record, on its page: how far the work below it is, and the records right under it, each opening in place to what is
under that. Mixed into the web App. What is there for the reader is ``Hub.under``'s (``nova/under.py``).

One section says it, called Contents on a space, a folder or a package and "Under this binder" on any other record, so the page says it
once: those records are not again among what is linked to this one. A row says what the plan of the work needs: the record's key and
title, its type (unless they are all of this record's own), its status, who has it and when it is due; a column nobody would find
anything in isn't drawn. What is open is in the address (``?open=``), so a page is the same when it is loaded again or sent to
someone, and a row opens without the script too."""
from __future__ import annotations

import html
import urllib.parse

from .. import decimals, schema, visibility

e = html.escape
SHOWN = 200   # how many rows are drawn under one record


class UnderPages:
    """Mixed into the web App."""

    def under_section(self, me, rt, rec: dict, ref: str, under, *, contents: bool, drawn: tuple, query: dict, read,
                      here: str) -> tuple[str, set[str]]:
        """The section, and what it lists or holds folded, for the rest of the page to leave out. ``contents``: the record is a place
        (its section is always there); ``drawn``: the types the side tree beside it draws, with a "+" to add on each row; ``here``:
        the page's address, which a change made from a row comes back to. There is no section for a record of a type with no tree, or
        one in the side tree, while nothing is under it."""
        kids, open_ = under.kids.get(ref, []), {r for r in str(query.get("open") or "").split(",") if r in under.kids}
        add = "" if contents else self._add_under(me, rt, rec, ref, kids, drawn)
        if not (kids or contents or rt.parent and not drawn):
            return "", set()
        lists, todo = {}, [ref]   # what is drawn: the rows under it, and under each that is open, in their order
        while todo:
            at = todo.pop()
            recs = self._under_records(me, under.kids.get(at, []), read)
            lists[at] = (recs[:SHOWN], len(recs))
            todo += [r for r in map(_ref, lists[at][0]) if r in open_ and r not in lists]
        rows = [r for recs, _ in lists.values() for r in recs]
        self.hub.note_list(me, rows, how="under", what=ref)
        total, more = under.total, len(kids) - len(lists[ref][0])
        count = "" if not kids or total == len(kids) else f"<span class='count'>{len(kids)}</span>"   # not when the line below says the number
        head = (f"<section class='children contents' id='under' aria-labelledby='contents-h'><h2 id='contents-h'>Contents {count}</h2>" if contents else
                f"<section class='children' id='under' aria-labelledby='under-h'><h2 id='under-h'>Under this {e(self._lower(rt.label))} {count}</h2>")
        if kids:
            body = self._how_far_html(under) + add + self._under_table(me, ref, under, lists, open_, query, f"{here}#under") + (
                f"<p class='muted'>The first {SHOWN} of {len(kids)}. The rest are in the Linked tab.</p>" if more else "")
        elif under.hidden:
            body = add + f"<p class='muted'>Nothing {'in it' if contents else 'under this'} that you can open.</p>"
        elif contents:
            gone = self.hub.is_gone(self.hub.records.read(*ref.split("/", 1)))   # put aside itself: nothing is added to it
            body = f"<p class='muted'>{'Nothing in it.' if gone else 'Nothing in it yet. Add a document or a folder to start it.'}</p>"
        else:
            body = add + f"<p class='muted'>Nothing under this yet.{' Add one with the buttons above.' if add else ''}</p>"
        said = set(under.refs) - set(under.kids.get(ref, [])) | {_ref(r) for r in lists[ref][0]}
        return head + body + "</section>", said

    def _under_records(self, me, refs, read) -> list[dict]:
        """The records as the reader may see them, in the order somebody put them in, else folders first and by title (``Hub.in_order``)."""
        recs = self.hub.reachable(self.hub.redact_all(me, [r for r in map(read, refs) if r]))
        return self.hub.in_order(recs, lambda r: (*self.hub.folders_first(r), r.get("id") or ""))

    def _add_under(self, me, rt, rec: dict, ref: str, kids, drawn: tuple) -> str:
        """A button for each kind the reader may put under this record: those of its tree, the ones its type puts first in its order,
        then those only kept in it of which it has some already. Not those the side tree adds (``drawn``)."""
        hub = self.hub
        if not self.open_to_add(rt, rec):
            return ""
        first = list(rt.doc.get("adds") or [])
        types = {t: "parent" for t in (hub.tree_types(rt.id) if rt.parent and not drawn else []) if self._sits_under(hub.record_type(t), rec)}
        for t in sorted({r.partition("/")[0] for r in kids}):
            krt = hub.record_type(t)
            if t not in types and t not in drawn and self._owned_in(krt, rec) and schema.written_by(krt, krt.field(krt.owner["field"])) == "anyone":
                types[t] = krt.owner["field"]
        kinds = sorted((t for t in types if not hub.record_type(t).abstract and self._may_create(me, t)),
                       key=lambda t: (first.index(t) if t in first else len(first), hub.record_type(t).label))
        return ('<div class="filters child-add">' + "".join(
            f'<a class="btn secondary" href="/records/{e(t)}/new?{e(types[t])}={e(urllib.parse.quote(ref))}" data-modal>'
            f'Add {e(schema.a_an(self._lower(hub.record_type(t).label)))} under this one</a>' for t in kinds) + "</div>") if kinds else ""

    def _how_far_html(self, under) -> str:
        """How far the work under the record is: a bar, and in words what it shows; then what its type has added up. Nothing where
        nothing under it is work, or has the value."""
        if under.progress is None:
            return "<p class='muted'>There is too much under this to say how far it is.</p>"
        n, total, sums = under.progress, under.total, self._totals_html(under)
        if not total:
            return sums
        bar = "".join(f'<i class="{k}" style="flex-grow:{n[k]}"></i>' for k in ("done", "doing", "todo") if n[k])
        words = [f"<b>{n['done']} of {total} done</b>", *(f"{n[k]} {schema.PROGRESS[k].lower()}" for k in ("doing", "todo") if n[k]),
                 *(["at every level"] if under.deep else [])]
        return (f'<p class="under-far"><span class="under-bar" aria-hidden="true">{bar}</span><span>{", ".join(words)}</span></p>') + sums

    @staticmethod
    def _totals_html(under) -> str:
        """What the record's type has added up over all of it: "Estimate 12.5 h", and that a part is left out for this reader."""
        def words(unit, v) -> str:
            return str(v) if unit is None else f"{decimals.words(v, unit)} {unit}".strip()
        said = [f"<span>{e(x['label'])} <b>{e(', '.join(words(u, v) for u, v in sorted(x['values'].items(), key=lambda kv: kv[0] or '')) or 'not shown')}"
                f"</b>{' without what is kept from you' if x['partial'] and x['values'] else ''}</span>"
                for x in under.totals if x["values"] or x["partial"]]
        return f'<p class="under-far under-totals">{"".join(said)}</p>' if said else ""

    def _under_table(self, me, ref: str, under, lists: dict, open_: set, query: dict, back: str) -> str:
        """The rows, those of an open one right after it."""
        hub, rows = self.hub, []

        def lay(at: str, level: int) -> None:
            for r in lists[at][0]:
                k = _ref(r)
                rows.append((k, r, level, at))
                if k in lists:
                    lay(k, level + 1)
                    if lists[k][1] > SHOWN:
                        rows.append((k, None, level + 1, at))
        lay(ref, 0)
        recs = {k: r for k, r, _, _ in rows if r}
        plain = [r for r in recs.values() if not (visibility.withheld(r) or {}).get("whole")]   # of the others: what it is, never where it is
        stops, cells = self.stop_lozenges(me, plain), {}
        for r in plain:
            cells[_ref(r)] = self._under_cells(me, r, stops.get(_ref(r)), back)
        others = any(r["resourceType"] != ref.partition("/")[0] for r in recs.values())
        names = {"type": "Type", "status": "Status", "who": "Assignee", "due": "Due"}
        shown = [c for c in names if (others if c == "type" else any(x[c] for x in cells.values()) or c == "status" and len(plain) < len(recs))]
        out = []
        for k, r, level, at in rows:
            if r is None:
                out.append(f'<tr role="row" style="--lvl:{level}"><td role="cell" class="t" colspan="{1 + len(shown)}"><a href="{e(self.record_href(k))}">'
                           f'The first {SHOWN} of {lists[k][1]}: open it to see the rest</a></td></tr>')
                continue
            title, is_open = hub.title(r), k in lists
            fold = ""
            if under.kids.get(k):
                to = urllib.parse.urlencode({**({"tab": query["tab"]} if query.get("tab") else {}),
                                             **({"open": ",".join(sorted(open_ ^ {k}))} if open_ ^ {k} else {})}, safe="/,")
                fold = (f'<a class="under-fold" href="{e(self.record_href(ref))}?{e(to)}#under" data-under="{e(k)}" '
                        f'aria-expanded="{"true" if is_open else "false"}" aria-label="What is under {e(title)}"></a>')
            inside = f'<span class="visually-hidden">Under {e(hub.title(recs[at]))}: </span>' if level and at in recs else ""
            cell = {"type": e(hub.record_type(r["resourceType"]).label), **(cells.get(k) or {"status": '<span class="loz moved">Withheld</span>'})}
            out.append(f'<tr role="row"{"" if k in cells else ' class="withheld"'} style="--lvl:{level}"><td role="cell" class="t">{inside}{fold}{self.key_tag_of(r, title)}'
                       f'<a href="{e(self.record_href(k))}">{e(title)}</a></td>'
                       + "".join(f'<td role="cell" class="c-{c}">{cell.get(c, "")}</td>' for c in shown) + "</tr>")
        folds = " folds" if any(under.kids.get(k) for k in recs) else ""   # (its roles are said, as a phone draws a row as a line or two)
        return (f'<div class="tablewrap"><table class="under nostack{folds}" role="table"><thead role="rowgroup"><tr role="row">'
                + "".join(f'<th scope="col" role="columnheader">{x}</th>' for x in ("Name", *(names[c] for c in shown)))
                + f'</tr></thead><tbody role="rowgroup">{"".join(out)}</tbody></table></div>')

    def _under_cells(self, me, r: dict, stop: str | None, back: str) -> dict[str, str]:
        """A record's status as its page says it, who has it and when it is due: the last two for a record there is work in, and
        whether it is late while that isn't done. Who has it is changed here, by whoever may say so (``assignee_pages.py``)."""
        hub = self.hub
        rt = hub.record_type(r["resourceType"])
        who, due = hub.assignee_of(r) if rt.stages else None, ""
        when = schema.first(r, rt.due) if rt.due else None
        if when:
            late = rt.stages and rt.progress(schema.first(r, rt.lifecycle["path"])) != "done" and self._overdue(
                {"status": "open", "due_at": hub.given.due_at(rt, r)})
            due = e(self._day(when)) + (' <span class="badge overdue">Overdue</span>' if late else "")
        return {"status": stop or self._status_of(rt, r), "who": self.assignee_link(me, r, who, back) if who else "", "due": due}


def _ref(r: dict) -> str:
    return f"{r['resourceType']}/{r['id']}"
