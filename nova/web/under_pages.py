"""What is under a record, on its page: how far the work below it is, and the records right under it, each opening in place to what is
under that. Mixed into the web App. What is there for the reader is ``Hub.under``'s (``nova/under.py``).

One list says it, called Contents on a space, a folder or a package and "Under this binder" on any other record, so the page says it
once: those records are not again among what is linked to this one. A row says what the plan of the work needs: the record's key and
title, its type (unless they are all of this record's own), its status, who has it and when it is due; a column nobody would find
anything in isn't drawn. What is open is in the address (``?open=``), so a page is the same when it is loaded again or sent to
someone, and a row opens without the script too. It looks as the other lists of the page do (``record_held.py``): no box, a heading
with its count. A record is added at its end by its title; what takes a form is in the page's one "Add". With nothing under the record
there is no list, and "Add" has every kind."""
from __future__ import annotations

import html
import json
import urllib.parse
from typing import NamedTuple

from .. import decimals, schema, visibility
from .record_held import to_add

e = html.escape
SHOWN = 200   # how many rows are drawn under one record


class Beneath(NamedTuple):
    """What ``under_section`` finds: the list, what it lists or holds folded (for the rest of the page to leave out), the records it
    shows with the state each is in, what the page's "Add" offers under the record (``record_held.to_add``), and the types that are
    added under it, by title or by form (``typed``: those by title)."""
    html: str
    said: set
    shown: set
    adds: list
    kinds: set
    typed: list


class UnderPages:
    """Mixed into the web App."""

    def under_section(self, req, me, rt, rec: dict, ref: str, under, *, contents: bool, drawn: tuple, read) -> Beneath:
        """The list, and what the rest of the page needs of it. ``contents``: the record is a place (that nothing is in it is said);
        ``drawn``: the types the side tree beside it draws, with a "+" to add on each row. There is no list while nothing is under the
        record. All of it is a list that is drawn again after a change made in it (``data-ip-area``), and a change that opens a dialog
        comes back to this address."""
        query = req["query"]
        kids, open_ = under.kids.get(ref, []), {r for r in str(query.get("open") or "").split(",") if r in under.kids}
        kinds = {} if contents and drawn else self._add_kinds(me, rt, rec, kids, drawn)
        # what is typed is typed here though the side tree has a "+" for it too, which opens its form (in a place its own views have the box)
        by_title = self._add_kinds(me, rt, rec, kids, ()) if drawn else kinds
        box, typed = self._add_by_title(req, me, by_title, rec, ref) if kids and not contents else ("", [])
        adds = [to_add(self._lower(self.hub.record_type(t).label), f"/records/{t}/new?{f}={urllib.parse.quote(ref)}", "under this one")
                for t, f in kinds.items() if t not in typed]
        if not kids:
            gone = contents and self.hub.is_gone(self.hub.records.read(*ref.split("/", 1)))   # put aside itself: nothing is added to it
            said = "Nothing in it that you can open." if under.hidden else f"Nothing in it{'' if gone else ' yet'}."
            # in the area that is drawn again, so that the first one added on this page is drawn where the words were, and the page stays
            return Beneath(f"<div data-ip-area><p class='muted contents'>{said}</p></div>" if contents else "", set(), set(), adds, set(kinds), typed)
        lists, todo = {}, [ref]   # what is drawn: the rows under it, and under each that is open, in their order
        while todo:
            at = todo.pop()
            recs = self._under_records(me, under.kids.get(at, []), read)
            lists[at] = (recs[:SHOWN], len(recs))
            todo += [r for r in map(_ref, lists[at][0]) if r in open_ and r not in lists]
        rows = [r for recs, _ in lists.values() for r in recs]
        self.hub.note_list(me, rows, how="under", what=ref)
        anchor, words = ("contents-h", "Contents") if contents else ("under-h", f"Under this {e(self._lower(rt.label))}")
        body = self._how_far_html(under) + self._under_table(me, ref, under, lists, open_, query, f"{self.here(req)}#under") + (
            f"<p class='muted'>The first {SHOWN} of {len(kids)}. The rest are in the Linked tab.</p>" if len(kids) > len(lists[ref][0]) else "") + box
        shown = {_ref(r) for r in rows}
        return Beneath(f"<div data-ip-area class='held'><div class='section'><section class='children{' contents' if contents else ''}' id='under' "
                       f"aria-labelledby='{anchor}'><h2 id='{anchor}'>{words} <span class='count'>{len(kids)}</span></h2>{body}</section></div></div>",
                       set(under.refs) - set(kids) | {_ref(r) for r in lists[ref][0]}, shown, adds, set(kinds), typed)

    def _under_records(self, me, refs, read) -> list[dict]:
        """The records as the reader may see them, in the order somebody put them in, else folders first and by title (``Hub.in_order``)."""
        recs = self.hub.reachable(self.hub.redact_all(me, [r for r in map(read, refs) if r]))
        return self.hub.in_order(recs, lambda r: (*self.hub.folders_first(r), r.get("id") or ""))

    def _add_kinds(self, me, rt, rec: dict, kids, drawn: tuple) -> dict[str, str]:
        """The kinds of record the reader may put under this one, each with the field that keeps it there, as a new one's form is asked
        for: those of its tree, the ones its type puts first in its order, then those only kept in it of which it has some already.
        Not those the side tree adds (``drawn``), nor those the space it is in does not offer (``offered_in``)."""
        hub = self.hub
        if not self.open_to_add(rt, rec):
            return {}
        first = list(rt.doc.get("adds") or [])
        types = {t: "parent" for t in (hub.tree_types(rt.id) if rt.parent and not drawn else []) if self._sits_under(hub.record_type(t), rec)}
        for t in sorted({r.partition("/")[0] for r in kids}):
            krt = hub.record_type(t)
            if t not in types and t not in drawn and self._owned_in(krt, rec) and schema.written_by(krt, krt.field(krt.owner["field"])) == "anyone":
                types[t] = krt.owner["field"]
        return {t: types[t] for t in sorted((t for t in types if not hub.record_type(t).abstract and self._may_create(me, t, rec)
                                             and self.offered_in(hub.record_type(t), rec)),
                                            key=lambda t: (first.index(t) if t in first else len(first), hub.record_type(t).label))}

    def _add_by_title(self, req, me, kinds, rec: dict, ref: str) -> tuple[str, list[str]]:
        """The end of the list: a box that takes a title and Enter (``add_here.py``), and which of ``kinds`` it adds."""
        typed = [t for t in kinds if self.add_here(req, me, [t], place=ref)]
        return self.add_here(req, me, typed, place=ref, where=self.hub.title(rec)) if typed else "", typed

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
        stops, cells, kept = self.stop_lozenges(me, plain), {}, hub.records.read_many([_ref(r) for r in plain])
        for r in plain:
            cells[_ref(r)] = self._under_cells(me, r, kept.get(_ref(r)), stops.get(_ref(r)), back)
        others = any(r["resourceType"] != ref.partition("/")[0] for r in recs.values())
        names = {"type": "Type", "status": "Status", "who": "Assignee", "due": "Due"}
        shown = [c for c in names if (others if c == "type" else any(x[c] for x in cells.values()) or c == "status" and len(plain) < len(recs))]
        orders = self._put_in_order(me, lists[ref][0])
        on = self.limits_on(me, [ref, *plain])   # a lock beside each that a limit begins at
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
            drag, keys = ((f' data-place="{e(k)}" draggable="true"', ' aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"') if not level and k in orders else ("", ""))
            out.append(f'<tr role="row"{"" if k in cells else ' class="withheld"'} style="--lvl:{level}"{drag}><td role="cell" class="t">{inside}{fold}'
                       f'{self.key_tag_of(r, title)}<a href="{e(self.record_href(k))}"{keys}>{e(title)}</a>{self.lock_beside(on, k, at)}</td>'
                       + "".join(f'<td role="cell" class="c-{c}">{cell.get(c, "")}</td>' for c in shown) + "</tr>")
        folds = " folds" if any(under.kids.get(k) for k in recs) else ""   # (its roles are said, as a phone draws a row as a line or two)
        ranked, slot = (f' data-ranked="{e(json.dumps({"kind": "list", "in": ref}))}"', " data-slot") if orders else ("", "")
        return ('<p class="visually-hidden">Drag a row to put it in order, or press Alt with the up or down arrow on its name.</p>' if orders else "") + (
                f'<div class="tablewrap"{ranked}><table class="under nostack{folds}" role="table"><thead role="rowgroup"><tr role="row">'
                + "".join(f'<th scope="col" role="columnheader">{x}</th>' for x in ("Name", *(names[c] for c in shown)))
                + f'</tr></thead><tbody role="rowgroup"{slot}>{"".join(out)}</tbody></table></div>')

    def _put_in_order(self, me, recs: list[dict]) -> set[str]:
        """Those of the records right under it that the reader may put in order: those they may edit, and not held as they are by a
        package. None when there is only one. (``Hub.place`` asks the rest, and says why not.)"""
        hub = self.hub
        may = hub.those(me, "edit", recs, reach=self.reach_of(me)) if len(recs) > 1 else set()
        return {_ref(r) for r in recs if _ref(r) in may and hub.package_lock(r) is None}

    def _under_cells(self, me, r: dict, kept: dict | None, stop: str | None, back: str) -> dict[str, str]:
        """A record's status as its page says it, who has it and when it is due: the last two for a record there is work in, and
        whether it is late while that isn't done. Its status opens its moves (``state_menu.py``), and who has it is changed here, by
        whoever may (``assignee_pages.py``). ``kept``: the record as it is kept, which its moves are worked out from."""
        hub = self.hub
        rt = hub.record_type(r["resourceType"])
        who, due = hub.assignee_of(r) if rt.stages else None, ""
        when = schema.first(r, rt.due) if rt.due else None
        if when:
            late = rt.stages and rt.counts(schema.first(r, rt.lifecycle["path"])) and rt.progress(schema.first(r, rt.lifecycle["path"])) != "done" and self._overdue(
                {"status": "open", "due_at": hub.given.due_at(rt, r)})
            due = e(self._day(when)) + (' <span class="badge overdue">Overdue</span>' if late else "")
        status = stop or self._status_of(rt, r)
        return {"status": self.state_link(me, rt, _ref(r), kept, status, back) if kept else status, "who": self.assignee_link(me, r, who, back) if who else "", "due": due}


def _ref(r: dict) -> str:
    return f"{r['resourceType']}/{r['id']}"
