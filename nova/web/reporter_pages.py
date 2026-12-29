"""Who asked for a record, on the web: its line in the record's details, and the dialog that corrects it. Mixed into the web App.
What may be done is ``Hub.set_reporter``'s (``nova/reporters.py``)."""
from __future__ import annotations

import html

from ..hub import Denied, Invalid

e = html.escape


class ReporterPages:
    """Mixed into the web App."""

    def reporter_routes(self, R):
        one = r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/reporter"
        R("GET", one, self.page_reporter)
        R("POST", one, self.post_reporter)

    def reporter_row(self, me, rec: dict, ref: str) -> str:
        """Who asked for the record, as a row of its details, with Change for whoever may correct it."""
        hub, mid = self.hub, self.hub.reporter_of(rec)
        if not mid:
            return ""
        m = hub.db.members.get(mid) or {"id": mid, "name": mid}
        change = "" if hub.reporter_refusal(me, rec) else (f' <a class="btn secondary small" href="/records/{e(ref)}/reporter" data-modal '
                                                           f'aria-label="Change the reporter">Change</a>')
        return f'<tr><th>Reporter</th><td><a href="{e(self.member_href(m))}">{e(m["name"])}</a>{change}</td></tr>'

    def page_reporter(self, req, rtype, rid, problem: Exception | None = None, chosen: str = ""):
        me, hub = req["me"], self.hub
        ref = hub.resolve_ref(f"{rtype}/{rid}") or f"{rtype}/{rid}"
        rec = hub.read_record(me, ref, stored=True)
        rt = hub.type_for(hub.record_type_for_reading(ref.split("/", 1)[0]), rec)
        href, name, now = self.record_href(ref), hub.short_title(rec), hub.reporter_of(rec)
        crumbs = [*self.location_crumbs(me, rt, ref), (href, name), (None, "Reporter")]
        why = hub.reporter_refusal(me, rec)
        if why:
            body = (f'<div data-modal-body><div class="flash error" role="alert"><p>You cannot say who asked for this: {e(why)}.</p></div>'
                    f'<div class="filters"><a class="btn secondary" href="{e(href)}" data-modal-close>Back</a></div></div>')
            return self.layout(req, "Reporter", body, crumbs=crumbs)
        err = f'<div class="flash error" role="alert">{self.refusal_html(problem)}</div>' if problem else ""
        folk = [m for m in hub.members("person") if m["status"] == "active"]
        gone = "" if any(m["id"] == now for m in folk) else '<option value="">Choose a person</option>'
        people = gone + "".join(f'<option value="{e(m["id"])}"{" selected" if m["id"] == (chosen or now) else ""}>{e(m["name"])}</option>'
                                for m in folk)
        body = (f'<div data-modal-body>{err}<form method="post" action="/records/{e(ref)}/reporter" class="card stack">'
                f'<label>Who asked for {e(name)}<select name="to" required>{people}</select>'
                f'<small>What the record says does not change, and it stays signed as it is.</small></label>'
                f'<div class="filters"><button class="primary">Save</button>'
                f'<a class="btn secondary" href="{e(href)}" data-modal-close>Cancel</a></div></form></div>')
        return self.layout(req, "Reporter", body, crumbs=crumbs)

    def post_reporter(self, req, rtype, rid):
        from .server import Rendered
        ref, to = f"{rtype}/{rid}", str(self.form(req).get("to") or "")
        try:
            self.hub.set_reporter(req["me"], ref, to)
        except (Denied, Invalid) as exc:
            code = 403 if isinstance(exc, Denied) else 422
            raise Rendered(code, self.page_reporter(req, rtype, rid, problem=exc, chosen=to)) from None
        raise self._redirect(self.record_href(self.hub.resolve_ref(ref) or ref))
