"""The records a record holds, on its page (#610): lists without boxes, one "Add", and what waits for someone now.

Each kind that has any is a heading with its count, then its rows between thin lines. When a record is dated and which state it is
in stand in the same two columns in every list of the page, so they are read straight down. A kind with nothing in it is not drawn:
the header's "Add" says what can be added, and names it where there is only one. "Waiting now", in the grey of the workflow strip,
is the open work on the records listed: what is to be done, who has it and when it is due, one row each.
"""
from __future__ import annotations

import html
import re
import urllib.parse
from collections import Counter
from typing import NamedTuple

from .. import schema
from ..states import made_by_workflow
from ..visibility import Viewer
from .holder import agent_work_mark, holder, live_attrs
from .picker import mark
from .record_head import unsaid
from .work_panel import STEP_WORDS

e = html.escape
LIVE = ("active", "waiting", "failed", "queued", "running")  # the states of a step that is not over
OPEN = ("open", "claimed", "held")
LOUD = re.compile(r"flag-(?:abnormal|critical)|\bloz (?:moved|wait|removed|bad)\b")  # a mark that asks for attention


class Held(NamedTuple):
    """What ``owner_sections`` finds: the lists, the second column's entries, how many records are kept from the member, what they
    may add, the records under "Linked here", and every record a list shows."""
    html: str
    rail: list
    hidden: int
    adds: list
    linked: set
    shown: set


def to_add(name: str, href: str, how: str = "", verb: str = "Add") -> dict:
    """One thing the page's "Add" offers: ``name`` ("visit"), the address of its form, ``how`` it is tied to this record where two
    of them have one name, and the ``verb`` that goes with it (a record already there is linked, not added)."""
    return {"name": name, "href": href, "how": how, "verb": verb}


def _not_named(title: str, said) -> str:
    """``title`` without a name after its colon that the page says already (``said``), as "Parts reorder: Ellen MacLeod" on their own page."""
    head, sep, tail = title.partition(": ")
    return head if sep and tail.casefold() in {str(x).casefold() for x in said} else title


class RecordHeld:
    # ------------------------------------------------------------------------------------------ a list
    @staticmethod
    def held_row(name: str, when: str = "", state: str = "", cls: str = "") -> str:
        """A row of a list, each part as HTML: the record, when it is dated, the state it is in."""
        cells = "".join(f'<td class="c-{c}" role="cell">{x}</td>' for c, x in (("name", name), ("when", when), ("state", state)))
        return f'<tr{f" class={chr(34)}{cls}{chr(34)}" if cls else ""} role="row">{cells}</tr>'

    @staticmethod
    def held_rows(rows: list[str], heads: tuple[str, str, str]) -> str:
        """The rows as a table whose columns are as wide in every list of the page. Its heads are for a screen reader: the eye has
        the heading above. (Its roles are said, as a phone draws each row as a line or two and not as a table's.)"""
        ths = "".join(f'<th scope="col" role="columnheader"><span class="visually-hidden">{e(h)}</span></th>' for h in heads)
        return ('<table class="held-rows nostack" role="table"><colgroup><col><col class="c-when"><col class="c-state"></colgroup>'
                f'<thead role="rowgroup"><tr role="row">{ths}</tr></thead><tbody role="rowgroup">{"".join(rows)}</tbody></table>')

    @staticmethod
    def held_list(words: str, n: int, inside: str, *, anchor: str = "", cls: str = "", beside: str = "", level: int = 2, attrs: str = "") -> str:
        """One list of a record's page: its heading with how many there are, then its rows (``inside``). ``attrs``: what makes it
        keep itself current (``holder.live_attrs``)."""
        hid = f"{anchor or re.sub(r'[^a-z0-9]+', '-', words.lower()).strip('-')}-h"
        return (f'<section class="{f"{cls} " if cls else ""}held"{f" id={chr(34)}{e(anchor)}{chr(34)}" if anchor else ""} aria-labelledby="{e(hid)}"{attrs}>'
                f'<h{level} id="{e(hid)}">{e(words)} <span class="count">{n}</span>{beside}</h{level}>{inside}</section>')

    def held_name(self, rt, rec: dict, name: str, state: str = "") -> str:
        """A record's title in a list, without the parts its row says beside it: its state, and the words of ``state``, as drawn."""
        st = schema.first(rec, rt.lifecycle["path"]) if rt is not None and rt.lifecycle else None
        said = html.unescape(re.sub(r"<[^>]+>", "", state))
        return unsaid(name, [*(self.state_words_of(rt, st) if st else ()), said, *said.split(" · ")])

    def held_flag(self, rt, rec: dict, name: str) -> str:
        """A record's flag, beside its title: one that asks for attention always, any other unless the title says it already."""
        flag = self._flag_of(rt, rec)
        words = re.sub(r"<[^>]+>", "", flag)
        return f" {flag}" if flag and (LOUD.search(flag) or html.unescape(words).casefold() not in name.casefold()) else ""

    # ------------------------------------------------------------------------------------------ the one "Add"
    def type_origin_of(self, href: str) -> str:
        """Where the type that the address makes a record of came from (``Hub.origin``)."""
        of = re.match(r"/records/([^/]+)/new", href)
        return self.hub.origin("type", of[1]) if of else ""

    def definition_mark(self, rtype: str, did: str) -> str:
        """Beside a row of the list of a kind of definition: where it came from."""
        kind = self.kind_listed(rtype)
        return mark(self.hub.origin(kind, did)) if kind else ""

    @staticmethod
    def add_control(adds: list[dict], also=(), said=lambda href: "") -> str:
        """The page's one "Add": a quiet button that names the thing where there is one, a menu where there are several, and
        nothing for who may add nothing. Two things of one name say how each is tied to this record; so does one whose name is
        among ``also``, what is added at the end of the list of what is under the record. ``said``: the module that brought what an
        address of the menu adds (``type_origin_of``)."""
        adds = list({x["href"]: x for x in reversed(adds)}.values())[::-1]  # an address once, where it came first
        if not adds:
            return ""
        many = Counter([*(x["name"] for x in adds), *also])
        named = [(x, x["name"] + (f' ({x["how"]})' if many[x["name"]] > 1 and x["how"] else ""), said(x["href"])) for x in adds]
        if len(named) == 1:
            x, name, _ = named[0]
            return f'<a class="btn subtle rec-add" href="{e(x["href"])}"{"" if x.get("page") else " data-modal"}>{e(x["verb"])} {e(name)}</a>'
        items = "".join(
            f'<li><a href="{e(x["href"])}"' + ("" if x.get("page") else " data-modal") + (f' aria-label="Add {e(name)}{e(", from " + by) if by else ""}">{e(name[:1].upper() + name[1:])}' if x["verb"] == "Add"
                                                         else f'>{e(x["verb"])} {e(name)}') + mark(by) + "</a></li>" for x, name, by in named)
        return ('<details class="menu-pop rec-menu rec-add"><summary class="btn secondary">Add</summary>'
                f'<ul class="plain toc">{items}</ul></details>')

    # ------------------------------------------------------------------------------------------ what waits now
    def waiting_now(self, me, ref: str, shown=frozenset()) -> str:
        """The open work about this record that walks another one (its own is in its workflow strip): a row for each step someone
        has to do, or that stopped. Work that only waits, for a time or for something to happen, is not one where the page lists
        its record (``shown``) with the state it waits in. What the member may not see of a step is said, not shown. It keeps itself
        current while an agent or an automation has some of it (``page_record_waiting_now``), and is asked for with which of
        these records the page it stands on lists."""
        viewer, rows, here, runs = Viewer(self.hub, me), [], self._seen(me, ref), self.open_runs(me, ref)
        shown = sorted({str(run.get("record") or "") for run, _ in runs} & set(shown))
        said = (self.hub.title(here, seen=True), self.hub.short_title(here)) if here else ()  # the page's own title is said above
        for run, wf in runs:
            if run.get("record") != ref:
                rows += self._waiting_rows(me, run, wf, viewer, shown, said)
        if not rows:
            return ""
        lines = list(dict.fromkeys(r[1] for r in sorted(rows, key=lambda r: r[0])))
        table = self.held_rows(lines, ("Work", "Who has it", "Due"))
        listed = f"?listed={urllib.parse.quote(','.join(shown), safe='/,')}" if shown else ""
        return self.held_list("Waiting now", len(lines), table, anchor="waiting-now", cls="waiting-now",
                              attrs=live_attrs(table, f"/records/{ref}/waiting-now{listed}"))

    def _waiting_rows(self, me, run: dict, wf, viewer: Viewer, shown, said=()) -> list[tuple[tuple, str]]:
        """The rows of one run, each with its rank: what stopped or nobody may take, then the member's own, then urgent, then due soonest."""
        hub, eng, out = self.hub, self.hub.engine, []
        at, rec, rt = str(run.get("record") or ""), None, None
        if "/" in at and self._may_read(me, at.split("/", 1)[0]):
            rec, rt = self._seen(me, at), hub.record_type(at.split("/", 1)[0])
        about = (f'{self.key_tag_of(rec, hub.short_title(rec))}{e(self.held_name(rt, rec, hub.short_title(rec)))}' if rec
                 else e(unsaid(_not_named(hub.run_title(me, run), said), said)))
        shaped = bool((getattr(wf, "shape", None) or {}).get("states"))
        kids = list((hub.db.items.get(run["item"]) or {}).get("children") or []) if run.get("item") else []
        left = hub.db.items.count({"_id": {"$in": kids}, "status": {"$in": list(OPEN)}}) if kids else 0
        parts = f' <span class="muted">({left} of {len(kids)} parts open)</span>' if left else ""

        def put(rank, what, who="", due="", *, href=self.run_href(run), more=""):
            out.append((rank, self.held_row(f'<a href="{e(href)}">{what}</a> <span class="muted">of</span> {about}{parts}{more}', who, due)))

        def mark(item):  # what an agent has of it, beside who has it; not of a step the reader may not see
            does = self.work_mark(item, compact=True) if self.may_see_item(me, item, run) else ""
            return does and f" {does}"
        for s in wf.steps:
            sst = run["steps"].get(s.id) or {}
            state = sst.get("state")
            if state not in LIVE or (shaped and made_by_workflow(s.id)):  # what the workflow does for itself is no work to list
                continue
            seen = viewer.step_state(wf, run, s.id) is not None
            title = e(s.title) if seen else "A step you may not see"
            item = hub.db.items.get(sst["item"]) if sst.get("item") else None
            item = item if item and item.get("status") in OPEN and (item.get("step_id") == s.id or not seen) else None
            due = (item or {}).get("due_at") or "~"
            each = [k for k in (hub.db.items.get(i) for i in sst.get("each") or []) if k] if s.for_each and state == "active" else []
            role = self._who_has({"role": s.role}) if s.role else ""
            if state == "failed":
                why = str(viewer.step_error(wf, run, s.id) or "")[:160] if seen else ""
                put((0, due), title, self._fixers(run, s) if seen else role,
                    more=' <span class="loz removed">Stopped</span>' + (f' <span class="muted small">{e(why)}</span>' if why else ""))
            elif each and seen:  # done once per person: each person's piece, with them
                todo = [k for k in each if k.get("status") in OPEN]
                named = [k for k in todo if self.may_see_item(me, k, run)]  # the rest are counted, never named
                who = [self._who_has(k) + mark(k) for k in named]
                if n := len(todo) - len(named):
                    who.append(f'{n} piece{"s" if n > 1 else ""} of work you may not see')
                put((3, due), title, f'<span class="muted">{len(todo)} of {len(each)} still to do:</span> ' + ", ".join(who),
                    self._urgency(min(named, key=lambda k: k.get("due_at") or "~")) if named else "")
            elif item is not None:
                item = {**item, "id": item.get("id") or item.get("_id")}
                mine = seen and (me["id"] in (item.get("claimed_by"), item.get("assignee")) or (
                    item["status"] == "open" and not item.get("claimed_by") and eng.eligibility(me, item)[0]))
                stuck = self._blocked_html(item) if seen else ""  # nobody may take it: who is kept out, and why
                put((0 if stuck else 1 if mine else 2 if item.get("priority") == "urgent" else 3, due), title,
                    "<b>Your turn</b>" if mine else self._who_has(item) + (mark(item) if seen else ""), self._urgency(item), more=stuck,
                    href=self.item_href(item, run) if mine else self.run_href(run))
            elif state != "waiting":  # an agent's or an automation's, under way
                going = STEP_WORDS.get(state, "")
                put((3, due), title, role, agent_work_mark(state, words=going) if going and seen else going)
            elif at not in shown:  # it only waits, on a record the page does not list
                put((4, due), title, "", "Waiting", more=self._wait_records_html(me, run, s) if seen else "")
        if not out and at not in shown:
            put((5, "~"), e(wf.title), "", "Between steps")
        return out

    def _who_has(self, item: dict) -> str:
        """Who has a piece of work, for a column of its own: the person, the agent or the group it waits for."""
        h = holder(item)
        if h["member"]:
            return self.who(h["member"])
        if not h["role"]:
            return "Nobody yet"
        words = self._agent_of_role(h["role"]).removeprefix("the ") or f"Someone in {self._holder_role(h['role'])}"
        return e(words[:1].upper() + words[1:])

    def _fixers(self, run: dict, step) -> str:
        """Who is putting right a step that stopped, else who can."""
        told = self.hub.db.items.find({"run_id": run["id"], "step_id": step.id, "kind": "notice", "status": {"$in": ["open", "claimed"]}})
        who = sorted({self._who_has(n) for n in told})
        return f'<span class="muted">Being fixed by</span> {", ".join(who)}' if who else \
            '<span class="muted">A policy owner can try it again from its page</span>'
