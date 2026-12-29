"""The other spaces that list a record, on the web: their line in the record's details, the dialog that adds it to one, and the one that
says where in that space's list it is or takes it out; and on a space's page, what it lists beside what is kept in it. Mixed into the web App. What may be done is ``Hub.add_to_space``'s and
``Hub.take_out_of_space``'s (``nova/space_lists.py``)."""
from __future__ import annotations

import html
import urllib.parse

from .. import specifications
from ..hub import Denied, Invalid

e = html.escape


class SpaceListPages:
    """Mixed into the web App."""

    def space_list_routes(self, R):
        record = r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/spaces"
        one = record + r"/(?P<stype>[A-Za-z][\w]*)/(?P<sid>[\w.-]+)"
        R("GET", record, self.page_add_to_space)
        R("POST", record, self.post_add_to_space)
        R("GET", one, self.page_space_listing)
        R("POST", one, self.post_space_listing)

    def also_in_row(self, me, rt, ref: str) -> str:
        """Which other spaces list the record, as a row of its details, each with Change for whoever may say what it lists, and Add to
        space for whoever may edit one. None for a type that no space lists."""
        hub = self.hub
        if not hub.listable(rt):
            return ""
        found, hidden = hub.spaces_listing(me, ref)
        lines = []
        for x in found:
            s = x["space"]
            at, name = f"{s['resourceType']}/{s['id']}", hub.title(s)
            more = "".join(f" · {e(said)}" for said in (x["section"], f"needed by {x['needed_by']}" if x["needed_by"] else "") if said)
            change = "" if hub.list_refusal(me, s) else (f' <a class="btn secondary small" href="/records/{e(ref)}/spaces/{e(at)}" data-modal '
                                                         f'aria-label="Change how {e(name)} lists it">Change</a>')
            lines.append(f'<li><a href="{e(self.record_href(at))}">{e(name)}</a>{more}{change}</li>')
        if hidden:
            lines.append(f'<li class="muted">{"And" if lines else "In"} a space you may not open</li>')
        add = f'<a class="btn secondary small" href="/records/{e(ref)}/spaces" data-modal>Add to space</a>' \
            if any(hub.may_write(me, t) for t in hub.space_types()) else ""
        if not lines and not add:
            return ""
        return (f'<tr><th>Also in</th><td>{"<ul class=plain>" + "".join(lines) + "</ul>" if lines else ""}'
                f'{add}</td></tr>')

    def listed_section(self, req, me, ref: str) -> str:
        """On a space's page, under its contents: the records it lists that are kept in others, in its order, each with the space it is kept
        in, and Change for whoever may say what this one lists. Those the reader may not open are not there, and it says that there are
        some. Nothing for a space that lists none, and for a record that is no space. It is no part of how far the space's own work is."""
        hub = self.hub
        if ref.partition("/")[0] not in hub.space_types():
            return ""
        found, hidden = hub.listed_by_space(me, ref)
        if not found and not hidden:
            return ""
        at = lambda r: f"{r['resourceType']}/{r['id']}"   # noqa: E731
        recs, back = [x["record"] for x in found], f"{self.here(req)}#listed"
        hub.note_list(me, recs, how="listed", what=ref)
        stops, kept = self.stop_lozenges(me, recs), hub.records.read_many([at(r) for r in recs])
        may = hub.list_refusal(me, hub.records.read(*ref.split("/", 1))) is None
        rows = []
        for x in found:
            r, k, title = x["record"], at(x["record"]), hub.title(x["record"])
            home = specifications.space_of(hub, kept.get(k))
            home = f'<a href="{e(self.record_href(at(home)))}">{e(hub.title(hub.face_of(me, home)))}</a>' if home and hub._opens(me, at(home)) else ""
            change = f"/records/{k}/spaces/{ref}?{urllib.parse.urlencode({'_back': back})}"
            rows.append({"name": f'{self.key_tag_of(r, title)}<a href="{e(self.record_href(k))}">{e(title)}</a>', "in": home,
                         "section": e(hub._section_said(me, x["section"])), **self._under_cells(me, r, kept.get(k), stops.get(k), back),
                         "by": e(self._day(x["needed_by"])) if x["needed_by"] else "",
                         "change": f'<a class="btn secondary small" href="{e(change)}" data-modal aria-label="Change how {e(title)} is listed">Change</a>' if may else ""})
        parts = {hub.record_type(x["section"].partition("/")[0]).label for x in found if x["section"]}
        names = {"in": "Kept in", "section": e(" or ".join(sorted(parts))), "status": "Status", "who": "Assignee", "due": "Due", "by": "Needed by",
                 "change": '<span class="visually-hidden">Change</span>'}
        shown = [c for c in names if any(row[c] for row in rows)]
        head = "".join(f'<th scope="col" role="columnheader">{x}</th>' for x in ("Name", *(names[c] for c in shown)))
        lines = "".join(f'<tr role="row"><td role="cell" class="t">{row["name"]}</td>'
                        + "".join(f'<td role="cell" class="c-{c}">{row[c]}</td>' for c in shown) + "</tr>" for row in rows)
        table = (f'<div class="tablewrap"><table class="under nostack" role="table"><thead role="rowgroup"><tr role="row">{head}</tr></thead>'
                 f'<tbody role="rowgroup">{lines}</tbody></table></div>') if rows else ""
        more = f'<p class="muted">It lists {"others" if rows else "records"} that you may not open.</p>' if hidden else ""
        return (f"<div data-ip-area><div class='section'><section class='children' id='listed' aria-labelledby='listed-h'><h2 id='listed-h'>Also listed here</h2>"
                f"<p class='muted'>Kept in another space, and shown in this one too.</p>{table}{more}</section></div></div>")

    def _listed_record(self, me, rtype: str, rid: str):
        """The record a dialog is about, as its page has it: its reference, itself, its page and the way to it."""
        hub = self.hub
        ref = hub.resolve_ref(f"{rtype}/{rid}") or f"{rtype}/{rid}"
        rec = hub.read_record(me, ref, stored=True)
        rt = hub.type_for(hub.record_type_for_reading(ref.split("/", 1)[0]), rec)
        href, name = self.record_href(ref), hub.short_title(rec)
        return ref, href, name, [*self.location_crumbs(me, rt, ref), (href, name)]

    def _space_dialog(self, req, title: str, crumbs, inner: str, href: str, problem: Exception | None = None):
        err = f'<div class="flash error" role="alert">{self.refusal_html(problem)}</div>' if problem else ""
        return self.layout(req, title, f"<div data-modal-body>{err}{inner}</div>", crumbs=[*crumbs, (None, title)])

    def page_add_to_space(self, req, rtype, rid, problem: Exception | None = None, sent: dict | None = None):
        """The dialog: the spaces it may be added to, and the day the space needs it by."""
        me, hub, sent = req["me"], self.hub, sent or {}
        ref, href, name, crumbs = self._listed_record(me, rtype, rid)
        spaces = hub.spaces_to_list(me, ref)
        if not spaces:
            inner = (f'<p>There is no other space you may add {e(name)} to: you may edit none, or each has it, or takes no record of its '
                     f'type.</p><div class="filters"><a class="btn secondary" href="{e(href)}" data-modal-close>Back</a></div>')
            return self._space_dialog(req, "Add to space", crumbs, inner, href, problem)
        options = "".join(f'<option value="{e(at)}"{" selected" if at == sent.get("space") else ""}>{e(hub.title(s))}</option>'
                          for s in spaces for at in [f"{s['resourceType']}/{s['id']}"])
        if len(spaces) > 1:   # nobody's choice is made for them
            options = f'<option value=""></option>{options}'
        inner = (f'<form method="post" action="/records/{e(ref)}/spaces" class="card stack">'
                 f'<label>Which space<select name="space" required>{options}</select>'
                 f'<small>{e(name)} stays where it is, with its key, its history and the people who may open it. The space lists it '
                 f'too.</small></label>'
                 f'{self._needed_by(sent.get("needed_by"))}'
                 f'<div class="filters"><button class="primary">Add</button>'
                 f'<a class="btn secondary" href="{e(href)}" data-modal-close>Cancel</a></div></form>')
        return self._space_dialog(req, "Add to space", crumbs, inner, href, problem)

    @staticmethod
    def _needed_by(value) -> str:
        return (f'<label>Needed by<input type="date" name="needed_by" value="{e(str(value or ""))}">'
                f'<small>When the space needs it, if that is a day of its own. It changes no date of the record.</small></label>')

    def post_add_to_space(self, req, rtype, rid):
        from .server import Rendered
        ref, f = f"{rtype}/{rid}", self.form(req)
        try:
            self.hub.add_to_space(req["me"], ref, str(f.get("space") or ""), needed_by=f.get("needed_by"))
        except (Denied, Invalid) as exc:
            raise Rendered(403 if isinstance(exc, Denied) else 422, self.page_add_to_space(req, rtype, rid, problem=exc, sent=f)) from None
        raise self._redirect(self.record_href(self.hub.resolve_ref(ref) or ref))

    def page_space_listing(self, req, rtype, rid, stype, sid, problem: Exception | None = None, sent: dict | None = None):
        """The dialog of one space that lists the record: the section it is under, the day it is needed by, and Take out. ``_back``: the
        space's page, when it was opened from there."""
        me, hub, at = req["me"], self.hub, f"{stype}/{sid}"
        ref, href, name, crumbs = self._listed_record(me, rtype, rid)
        there = hub.read_record(me, at, stored=True)
        back = self.safe_back((sent or req["query"]).get("_back"))
        href = back or href
        now = next((x for x in hub.spaces_listing(me, ref)[0] if (x["space"]["resourceType"], x["space"]["id"]) == (stype, sid)), None)
        title = f"In {hub.title(there)}"
        why = f"{hub.title(there)} does not list it." if now is None else hub.list_refusal(me, there)
        if why:
            inner = (f'<div class="flash error" role="alert"><p>{e(why)}</p></div>'
                     f'<div class="filters"><a class="btn secondary" href="{e(href)}" data-modal-close>Back</a></div>')
            return self._space_dialog(req, title, crumbs, inner, href, problem)
        row = hub.db.space_lists.get(f"{at}|{ref}")
        hidden = f'<input type="hidden" name="_back" value="{e(back)}">' if back else ""
        sent = sent or {"section": row["section"], "needed_by": row["needed_by"]}
        sections = [(f"{s['resourceType']}/{s['id']}", hub.title(s)) for s in hub.sections_of(at) if hub._opens(me, f"{s['resourceType']}/{s['id']}")]
        choose = "".join(f'<option value="{e(r)}"{" selected" if r == sent.get("section") else ""}>{e(said)}</option>' for r, said in sections)
        section = f'<label>Which section<select name="section"><option value="">None</option>{choose}</select></label>' if sections else ""
        inner = (f'<form method="post" action="/records/{e(ref)}/spaces/{e(at)}" class="card stack">{hidden}{section}{self._needed_by(sent.get("needed_by"))}'
                 f'<div class="filters"><button class="primary" name="do" value="save">Save</button>'
                 f'<button class="btn secondary" name="do" value="out">Take out of {e(hub.title(there))}</button>'
                 f'<a class="btn secondary" href="{e(href)}" data-modal-close>Cancel</a></div>'
                 f'<small>Taking it out leaves {e(name)} where it is kept, as it is.</small></form>')
        return self._space_dialog(req, title, crumbs, inner, href, problem)

    def post_space_listing(self, req, rtype, rid, stype, sid):
        from .server import Rendered
        me, ref, at, f = req["me"], f"{rtype}/{rid}", f"{stype}/{sid}", self.form(req)
        try:
            if f.get("do") == "out":
                self.hub.take_out_of_space(me, ref, at)
            else:
                self.hub.add_to_space(me, ref, at, section=f.get("section"), needed_by=f.get("needed_by"))
        except (Denied, Invalid) as exc:
            raise Rendered(403 if isinstance(exc, Denied) else 422,
                           self.page_space_listing(req, rtype, rid, stype, sid, problem=exc, sent=f)) from None
        raise self._redirect(self.safe_back(f.get("_back")) or self.record_href(self.hub.resolve_ref(ref) or ref))
