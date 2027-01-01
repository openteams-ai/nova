"""The list an action gives (``nova/list_actions.py``), on a page: a widget on a record's screen or in a view (#770).

The page is drawn first, with the widget's title and a sentence, and the rows are asked for after (:data:`LIST_JS`), so an action that is slow
or fails leaves the page standing. They are asked for at the address of the screen or the view that shows them, so that only a list a definition
places somewhere is worked out, for whoever may see that place. Nova draws the rows: no HTML, script or address comes from the action.

``/listed/screen/<screen>/<action>?of=<Type/id>`` is every row, on a page of its own; with ``part=first`` or ``part=all`` it is the rows alone.
``/listed/view/<view>/<action>`` is the same for a view."""

from __future__ import annotations

import html
import urllib.parse

from .. import list_actions, schema, screen_widgets, visibility
from ..hub import NotFound

FIRST = 20   # the rows a card shows
HIDE = "hide"     # a widget's ``empty``: with no row the card is not there
NOT_ALL = "Some records may not be shown."   # (a record's page and a view's say it under their lists themselves)


def e(s) -> str:
    return html.escape("" if s is None else str(s), quote=True)


class ListPages:
    def list_routes(self, R) -> None:
        key = r"(?P<key>[\w.-]+)"
        R("GET", rf"/listed/screen/(?P<sid>[a-z][a-z0-9-]*)/{key}", self.page_listed_screen)
        R("GET", rf"/listed/view/(?P<vid>[a-z][a-z0-9-]*)/{key}", self.page_listed_view)

    def listed_later(self, title: str, key: str, address: str) -> str:
        """The widget as the page is first drawn: its title, a sentence, and where its rows are (``address``, without ``part``)."""
        got = list_actions.in_force(self.hub, key)
        title = title or (got[0].title if got else "List")
        if not address:
            return f"<div class='section'><h2>{e(title)}</h2><p class='muted'>It is worked out where the page is read.</p></div>"
        part = address + ("&" if "?" in address else "?") + "part=first"
        return (f"<div class='section' data-listed><h2>{e(title)}</h2><div data-listed-rows><p class='muted' role='status'>Working it out.</p>"
                f"<p><a href=\"{e(part)}\">Show it</a></p></div></div>")

    def listed_screen_address(self, sid: str, key: str, ref: str) -> str:
        return f"/listed/screen/{sid}/{key}?{urllib.parse.urlencode({'of': ref})}"

    def _listed_rows(self, me, key: str, ref: str, *, all_at: str = "", empty: str = "", see: str = "") -> str:
        """The rows, for ``me``. ``all_at``: where every row is, and then only the first :data:`FIRST` are here. ``empty``: what the widget says
        with no row, or ``"hide"``: the card goes. One that failed, or left rows out, is never hidden."""
        try:
            got = list_actions.worked_out(self.hub, me, key, ref)
        except list_actions.Failed as exc:
            return f"<p class='muted' role='status'>{e(str(exc))}</p>"
        rows = got["rows"][:FIRST] if all_at else got["rows"]
        items = "".join(f"<li>{self._listed_row(got['columns'], r)}</li>" for r in rows)
        if items:
            out = f"<ul class='dash-list'>{items}</ul>"
        elif got["left_out"]:
            out = f"<p class='muted small'>{NOT_ALL}</p>"
        elif got["notes"]:
            out = ""
        elif empty == HIDE:
            return "<span data-hide hidden></span>"
        else:
            out = f"<p class='muted dash-empty'>{e(empty or 'Nothing yet.')}</p>"
        if len(got["rows"]) > len(rows):
            out += f"<p class='col-rest'><a href=\"{e(all_at)}\">All of it</a></p>"
        out += "".join(f"<p class='muted small'>{e(n)}</p>" for n in got["notes"])
        if see and (v := self.hub.view(see)) is not None and self.hub.views_open_to(me, [v]):
            out += f"<p class='small'><a href=\"/views/{e(see)}\">{e(v.title)}</a></p>"
        if got["outside"]:
            out += f"<p class='muted small'>Holds words from outside the organization: {e(got['outside'])}.</p>"
        return out

    def _listed_row(self, columns: list[dict], row: dict) -> str:
        """The first column names the row: the first with something in it, where that one is empty. A row that says a ``tone`` has the next
        beside the name, marked with it, or the name itself marked where nothing follows; the rest are under them."""
        def shown(cell) -> str:
            if isinstance(cell, dict):
                return f"<a href=\"{e(self.record_href(cell['ref']))}\">{e(cell['text'])}</a>"
            return e(cell)

        first = next((i for i, v in enumerate(row["cells"]) if v is not None), None)
        if first is None:
            return ""
        columns, cells, rest = columns[first:], row["cells"][first:], 1
        head = shown(cells[0])
        if row["tone"] and len(cells) == 1 and not isinstance(cells[0], dict):
            head = self._tags([{"text": cells[0], "tone": row["tone"]}])
        elif row["tone"] is not None and len(cells) > 1 and cells[1] is not None:
            head += " " + self._tags([{"text": cells[1]["text"] if isinstance(cells[1], dict) else cells[1], "tone": row["tone"]}])
            rest = 2
        under = [shown(v) if c["type"] in ("text", "reference") else f"{e(c['label'])}: {shown(v)}"
                 for c, v in zip(columns[rest:], cells[rest:]) if v is not None]
        return head + "".join(f"<br><span class='muted small'>{x}</span>" for x in under)

    def _listed_page(self, req, key: str, ref: str, title: str, address: str, crumbs=(), empty: str = "", see: str = ""):
        """What both addresses answer: the rows alone (``part``), or the page that asks for all of them."""
        part = req["query"].get("part")
        if part in ("first", "all"):
            return self._listed_rows(req["me"], key, ref, all_at=address if part == "first" else "", empty=empty, see=see)
        return self.layout(req, title, f"<div class='section' data-listed><div data-listed-rows><p class='muted' role='status'>Working it out.</p>"
                                       f"<p><a href=\"{e(address + ('&' if '?' in address else '?') + 'part=all')}\">Show it</a></p></div></div>"
                                       f"<p class='muted small'>{NOT_ALL}</p>",
                           crumbs=crumbs)

    def page_listed_screen(self, req, sid, key):
        me, hub = req["me"], self.hub
        ref = str(req["query"].get("of") or "")
        rtype, _, rid = ref.partition("/")
        rt = hub.record_type(rtype)
        if rt is None or not rid:
            raise NotFound("there is no such record")
        rec = hub.read_record(me, ref)   # as its page asks it: one they may not open is not there for them
        if (visibility.withheld(rec) or {}).get("whole"):
            raise NotFound("there is no such record")
        widget = next((w for sc in (hub.screen_for(rt, "view", hub.records.read(rtype, rid)), hub.screen(sid))
                       if sc is not None and sc.id == sid and (not sc.of_type or rt.is_a(sc.of_type))
                       for t in sc.tabs for w in t.get("widgets", {}).values() if w.get("said", {}).get("action") == key), None)
        if widget is None or not screen_widgets.stands(hub, me, widget, rt, rec):
            raise NotFound("there is no such list")
        got = list_actions.in_force(hub, key)
        title = widget["title"] or (got[0].title if got else "List")
        beside = hub.screen_for(rt, schema.BESIDE, hub.records.read(rtype, rid))
        return self._listed_page(req, key, ref, title, self.listed_screen_address(sid, key, ref),
                                 crumbs=((hub.labelled(rec, short=True, seen=True), self.record_href(ref)),),
                                 empty=widget.get("said", {}).get("empty") or (HIDE if beside is not None and beside.id == sid else ""),
                                 see=widget.get("said", {}).get("see") or "")

    def page_listed_view(self, req, vid, key):
        v = self._view_here(req["me"], vid)
        widget = next((w for w in v.widgets if w.get("action") == key and not v.of), None)
        if widget is None:
            raise NotFound("there is no such list")
        got = list_actions.in_force(self.hub, key)
        return self._listed_page(req, key, "", widget["title"] or (got[0].title if got else v.title), f"/listed/view/{vid}/{key}",
                                 empty=widget.get("empty") or "")


LIST_JS = r"""
// A list an action works out ([data-listed], list_pages.py) is asked for once the page is drawn, and again for one a redrawn part brought.
function fillLists() {
  const WITHIN = 20000, FAILED = "This list couldn't be worked out.", SLOW = "This list took too long to work out.";
  const fill = () => document.querySelectorAll("[data-listed]:not([data-asked]) [data-listed-rows]").forEach(async (rows) => {
    const link = rows.querySelector("a[href]");
    rows.parentElement.dataset.asked = "1";
    if (!link) return;
    const address = link.href, stop = new AbortController(), timer = setTimeout(() => stop.abort(), WITHIN);
    link.closest("p").remove();
    try {
      const got = await fetch(address, { credentials: "same-origin", signal: stop.signal });
      if (!got.ok || got.redirected) throw new Error("not answered");
      rows.innerHTML = await got.text();
      if (rows.querySelector(":scope > [data-hide]")) {   // no row, and the widget says to hide it then
        let card = rows.closest(".scr-listed") || rows.parentElement;
        const cell = card.parentElement.closest(".dash-cell, .vw, .scr-cell, .side-block");
        if (cell && cell.textContent.trim() === card.textContent.trim()) card = cell;
        card.remove();
      }
      rows.closest("[data-later]")?.removeAttribute("hidden");   // a card beside a page is not there until it has something to say
    } catch (err) {
      rows.querySelector("[role=status]").textContent = stop.signal.aborted ? SLOW : FAILED;
      rows.closest("[data-later]")?.removeAttribute("hidden");
    } finally { clearTimeout(timer); }
  });
  fill();
  new MutationObserver(fill).observe(document.body, { childList: true, subtree: true });
}
if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", fillLists); else fillLists();
"""
