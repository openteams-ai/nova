"""A value changed where a list shows it (``"edit": true`` on a view's table, list or tree of records, ``nova/views.py``).

The page draws each value a member may change as a link (``cell_changer``). The link opens a form of that one field, with the
control the record's own Edit form has. The script (``in_place_assets.py``) puts the form in the cell and the list as it is
after the save in its place; without the script the form is a page of its own, and both go back to the list.

It is the same edit as on the record's page. The form is of the version it was opened from, and a save goes through
``Hub.update_record`` with that version: the same checks, the same version and the same event on the track. Which fields a
list may offer is the type's (``schema.in_place_fields``); whether this member may change this one, on this record, as it
stands, is asked of the hub (``Hub.edit_refusal``, ``Hub.field_refusal``), alike when the list is drawn, when the form is
opened and when it is sent. A record's state is not such a value: its cell opens the moves (``state_menu.py``)."""

from __future__ import annotations

import html
import urllib.parse

from .. import schema
from ..hub import Conflict, Denied, Invalid, NotFound

e = html.escape
PEN = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16zM13 7l4 4"/></svg>'


class InPlace:
    def in_place_routes(self, R):
        at = r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/field/(?P<field>[A-Za-z_][\w]*)"
        R("GET", at, self.page_field)
        R("POST", at, self.post_field)

    # ------------------------------------------------------------------------------------------ the list
    def cell_changer(self, req, me, w):
        """How a widget that says ``edit`` draws a cell: ``fn(row, column, html, first, headed)`` gives ``html`` (the value as
        the widget shows it) as the link that changes it, or as it is where this member may not change it. ``first``: the cell
        that opens the record keeps its link, with one to change it beside. ``headed``: a table, whose column says what an
        empty value is of; in a list the field's name does."""
        hub, back = self.hub, self.here(req)
        ref_of = lambda r: f"{r.get('resourceType') or w['type']}/{r['id']}"  # noqa: E731
        stored = hub.records.read_many([ref_of(r) for r in (w["rows"] or [r for _, r in w.get("tree") or ()])])  # the rules read the record whole, not as shown
        whys: dict = {}
        shown = {t: rt and hub.screen_for(rt, "edit") for t in {ref.split("/", 1)[0] for ref in stored} for rt in [hub.record_type(t)]}

        def draw(r, c, html_: str, first: bool, headed: bool) -> str:
            ref = ref_of(r)
            rec, rt = stored.get(ref), hub.record_type(ref.split("/", 1)[0])
            if rec and rt and not first and schema.shows_state(rt, c["path"]):
                return self.state_link(me, rt, ref, rec, html_, back)   # its state: the moves (state_menu.py)
            f = schema.in_place(rt, c["path"], shown[rt.id]) if rec and rt else None
            if f is None:
                return html_
            if ref not in whys:
                whys[ref] = hub.edit_refusal(me, rt, ref, rec)
            if whys[ref] or hub.field_refusal(me, rt, f, rec):
                return html_
            label = e(f["label"])
            href = f"/records/{ref}/field/{f['name']}?" + urllib.parse.urlencode({"_back": back})
            link = f'<a class="ip{" ip-pen" if first else ""}" href="{e(href)}" data-ip="{e(ref)}" data-ip-field="{e(f["name"])}"'
            if first:
                return (f'{html_} {link} title="Change {label}">{PEN}'
                        f'<span class="vh">Change {label} of {e(hub.title(r))}</span></a>')
            if html_:
                return f'{link} title="Change {label}">{html_}<span class="vh">, change {label}</span></a>'
            none = '<span aria-hidden="true">—</span><span class="vh">Not set' if headed else f'+ {label}<span class="vh">'
            return f'{link} title="Change {label}"><span class="ip-none">{none}, change {label}</span></span></a>'
        return draw

    # ------------------------------------------------------------------------------------------ one field
    def _field_asked(self, me, rtype: str, rid: str, name: str):
        """The type, the field and the record (as this member reads it) of an address that changes one field; refused in words
        when it is not one a list may change, or not one this member may change now."""
        hub, ref = self.hub, f"{rtype}/{rid}"
        rt = hub.record_type(rtype)
        if rt is None or hub.accounts_only(rtype):
            raise NotFound("This record is not there.")
        rec = hub.read_record(me, ref, stored=True)
        f = rt.field(name)
        if f is None:
            raise NotFound(f"{schema.a_an(schema.mid_sentence(rt.label)).capitalize()} has no field {name!r}")
        if schema.in_place(rt, name, hub.screen_for(rt, "edit", rec)) is None:
            raise Invalid(f"{f['label']} is changed by a move, not in a list" if rt.lifecycle and f["path"] == rt.lifecycle["path"]
                          else f"{f['label']} is not changed in a list")
        whole = hub.records.read(rtype, rid) or rec
        why = hub.edit_refusal(me, rt, ref, whole) or hub.field_refusal(me, rt, f, whole)
        if why:
            raise Denied(why)
        return rt, f, rec

    def page_field(self, req, rtype, rid, field, form: dict | None = None, error: Exception | None = None):
        """The form of one field. ``form`` and ``error``: one that was refused, again, with what was typed kept and why. One
        refused because someone else changed the record first says who and what the field is now, and is then of the version
        it shows: sent again, it is this person's choice to put theirs in its place."""
        me, ref = req["me"], f"{rtype}/{rid}"
        rt, f, rec = self._field_asked(me, rtype, rid, field)
        back = self.safe_back((req["query"] if form is None else form).get("_back")) or self.record_href(ref)
        version = str((rec.get("meta") or {}).get("versionId", ""))
        shown, said = rec, ""
        if error is not None:
            shown = self._typed(rt, form, before=rec, only=[f["name"]])
            sent = form.get(f["path"])
            if f["type"] == "decimal" and isinstance(sent, str):  # typed as text: words that are no number are shown again too
                shown = schema.set_in(shown, f["path"].split("."), sent, f.get("with"))
            if isinstance(error, Conflict):
                why = (f'<p>{e(error.who or "Someone")} changed this record first, so nothing was saved.</p>'
                       f'<p>{e(f["label"])} is now: {self._value_html(f, rec)}</p>'
                       f'<p>Save puts yours in its place. Cancel keeps it as it is.</p>')
            else:
                why, version = self.refusal_html(error, doing="save"), str(form.get("_version") or "")
            said = f'<div class="flash error" role="alert">{why}</div>'
        ctl = self._form_input(rt, {**f, "_one_line": True}, shown, me)
        if not ctl:
            raise Invalid(f"{f['label']} is not changed in a list")
        out = (f'<form method="post" action="/records/{e(ref)}/field/{e(f["name"])}" class="ip-form">{said}'
               f'<input type="hidden" name="_version" value="{e(version)}"><input type="hidden" name="_back" value="{e(back)}">'
               f'<div class="ip-ctl">{self._mark_refused(rt, ctl, error)}</div><div class="ip-do"><button class="primary">Save</button>'
               f'<a class="btn subtle" href="{e(back)}" data-ip-cancel>Cancel</a></div></form>')
        if (req.get("headers") or {}).get("x-modal") == "1":  # the script's: it is put in the cell, no page is drawn around it
            return out
        title = self.hub.title(rec)
        return self.layout(req, f"{f['label']} of {title}", out, crumbs=[(f"/records/{rtype}", rt.plural),
                                                                         (self.record_href(ref), title), (None, f["label"])])

    def post_field(self, req, rtype, rid, field):
        """One field saved (``Hub.update_record``), of the version its form was opened from: nothing else the form sends is
        read. Refused, the form again; saved, back to the list."""
        from .server import Rendered
        me, ref, form = req["me"], f"{rtype}/{rid}", self.form(req)
        rt, f, rec = self._field_asked(me, rtype, rid, field)
        try:
            if not form.get("_version"):
                raise Invalid("this form does not say which version of the record it was opened from: open it again")
            changes = self._from_form(rt, form, partial=True, before=rec, only=[f["name"]])
            if changes:
                self.hub.update_record(me, ref, changes, expected_version=str(form["_version"]))
        except (Denied, Invalid) as exc:
            raise Rendered(exc.status, self.page_field(req, rtype, rid, field, form=form, error=exc)) from None
        raise self._redirect(self.safe_back(form.get("_back")) or self.record_href(ref))
