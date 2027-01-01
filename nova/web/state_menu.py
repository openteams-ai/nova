"""A record moved where a list shows its state: the state is a link (``state_link``) that opens the moves its page would offer.

A view's table, list or tree that says ``edit`` draws it (``InPlace.cell_changer``), and any page that lists records may. The menu
is asked for when it is opened, so it is what this member may do then: a move that asks for nothing is made at once, one that asks
for something opens its own screen, and one they may not make is listed with why. A move is posted as a board's card posts it
(``RecordPages._post_move``), with the version the menu was drawn from. The script (``state_menu_assets.py``) shows the menu by the
state and draws the lists again after; without it the menu is a page of its own that comes back to the list."""

from __future__ import annotations

import html
import urllib.parse

from .. import schema
from ..hub import NotFound

e = html.escape


class StateMenu:
    def state_menu_routes(self, R):
        R("GET", r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/moves", self.page_moves)

    def state_link(self, me, rt, ref: str, rec: dict, shown: str, back: str) -> str:
        """``shown`` (a record's state, as a list draws it) as the link that opens its moves; as it is for a member who may not
        change it, when nothing leads on from there, or for a reader the record is withheld from, who is told nothing of
        where it is. ``rec``: the record as it is kept. ``back``: the page the list is on."""
        now = self.hub.type_for(rt, rec)
        lc, cur = now.lifecycle, now.state_of(rec) if now.lifecycle else None
        if (not lc or not self.hub.may(me, "edit", rec, reach=self.reach_of(me)) or self.hub.deleted_mark(rec)
                or not any(schema.leaves(lc, t, cur) and t["to"] != cur and not t.get("entry") for t in lc["transition"])
                or self.hub.untold(me, rec, self.reach_of(me))):
            return shown
        href = f"/records/{ref}/moves?" + urllib.parse.urlencode({"_back": back})
        return (f'<a class="sm-link" href="{e(href)}" data-moves-of="{e(ref)}" title="Move it on">{shown or e(now.status_label(cur))}'
                f'<span class="vh">, move {e(self.hub.title(rec))}</span></a>')

    def page_moves(self, req, rtype, rid):
        """The menu of one record: what it may be moved to now, and what it may not, with why."""
        me, hub, ref = req["me"], self.hub, f"{rtype}/{rid}"
        rt = hub.record_type(rtype)
        rt = hub.type_for(rt, hub.records.read(rtype, rid)) if rt is not None else None
        if rt is None or rtype in hub.member_types() or not rt.lifecycle:
            raise NotFound("This record is not there.")
        rec = hub.read_record(me, ref, stored=True)
        back = self.safe_back(req["query"].get("_back")) or self.record_href(ref)
        whole = hub.records.read(rtype, rid) or rec
        untold = hub.untold(me, whole, self.reach_of(me))
        ways = {} if untold else self._record_moves(rt, rec, me, back)
        now = hub.type_for(rt, whole)
        shut: dict = {}
        for o in () if untold else hub.move_options(me, now, ref, whole):
            if o["why"] and o["t"]["to"] not in ways:
                shut.setdefault(o["t"]["label"] or now.state_label(o["t"]["to"]), o["why"])
        send = {"_ask": "1", "_version": str((rec.get("meta") or {}).get("versionId", "")), "_back": back}
        rows = []
        for to, m in ways.items():
            if m["how"] == "screen":
                rows.append(f'<a role="menuitem" href="{e(m["href"])}" data-modal>{e(m["label"])}</a>')
            else:
                rows.append(f'<form method="post" action="/records/{e(ref)}/move">'
                            + "".join(f'<input type="hidden" name="{e(k)}" value="{e(v)}">' for k, v in {"to": to, **send}.items())
                            + f'<button role="menuitem" class="subtle">{e(m["label"])}</button></form>')
        rows += [f'<span role="menuitem" aria-disabled="true"><span>{e(label)}</span> <small>{e(schema.sentence(why))}</small></span>'
                 for label, why in shut.items()]
        title = hub.title(rec)
        menu = (f'<ul role="menu" class="sm-menu" aria-label="{e(f"Move {title}")}">' + "".join(f'<li role="none">{x}</li>' for x in rows) + "</ul>"
                if rows else f'<p class="muted sm-menu" tabindex="-1">{e(untold or "Nothing leads on from here now")}.</p>')
        if (req.get("headers") or {}).get("x-modal") == "1":  # the script's: shown by the state, no page is drawn around it
            return menu
        return self.layout(req, f"Move {title}", f'{menu}<p><a class="btn secondary" href="{e(back)}">Back</a></p>',
                           crumbs=[(f"/records/{rtype}", rt.plural), (self.record_href(ref), title), (None, "Move")])
