"""Who has a record, on the web: its line in the record's details, and the dialog that gives it to someone else. Mixed into the
web App. What may be done, and what follows, is ``Hub.assign``'s (``nova/assignees.py``)."""
from __future__ import annotations

import html

from ..hub import Denied, Invalid

e = html.escape


class AssigneePages:
    """Mixed into the web App."""

    def assignee_routes(self, R):
        one = r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/assign"
        R("GET", one, self.page_assign)
        R("POST", one, self.post_assign)

    def assignee_row(self, me, rt, rec: dict, ref: str) -> str:
        """Who has the record, as a row of its details, with Change for whoever may say so. None where a field of the record says it
        already (a document's owner): that row is the one."""
        hub, mid = self.hub, self.hub.assignee_of(rec)
        if not mid or rt.assignee and hub.named_assignee(rec, rt) == mid:
            return ""
        m = hub.db.members.get(mid) or {"name": mid}
        change = "" if hub.assign_refusal(me, rt, rec) else (f' <a class="btn secondary small" href="/records/{e(ref)}/assign" data-modal '
                                                             f'aria-label="Change the assignee">Change</a>')
        return f'<tr><th>Assignee</th><td><a href="{e(self.member_href(mid))}">{e(m["name"])}</a>{change}</td></tr>'

    def page_assign(self, req, rtype, rid, problem: Exception | None = None, chosen: str = ""):
        """The dialog: the people who can open the record, whoever has it chosen."""
        me, hub = req["me"], self.hub
        ref = hub.resolve_ref(f"{rtype}/{rid}") or f"{rtype}/{rid}"
        rec = hub.read_record(me, ref, stored=True)
        rt = hub.type_for(hub.record_type_for_reading(ref.split("/", 1)[0]), rec)
        href, name, has = self.record_href(ref), hub.short_title(rec), hub.assignee_of(rec)
        crumbs = [*self.location_crumbs(me, rt, ref), (href, name), (None, "Assignee")]
        why = hub.assign_refusal(me, rt, rec)
        if why:
            body = (f'<div data-modal-body><div class="flash error" role="alert"><p>You cannot say who has this: {e(why)}.</p></div>'
                    f'<div class="filters"><a class="btn secondary" href="{e(href)}" data-modal-close>Back</a></div></div>')
            return self.layout(req, "Assignee", body, crumbs=crumbs)
        err = f'<div class="flash error" role="alert">{self.refusal_html(problem)}</div>' if problem else ""
        field = next((f["label"] for f in rt.fields if rt.assignee and f["path"] == rt.assignee), "")
        kept = f"It is saved as the record’s {field}: a new version." if field else "Nothing it says changes, and it stays signed as it is."
        people = "".join(f'<option value="{e(m["id"])}"{" selected" if m["id"] == (chosen or has) else ""}>{e(m["name"])}</option>'
                         for m in hub.assignable_people(ref))
        body = (f'<div data-modal-body>{err}<form method="post" action="/records/{e(ref)}/assign" class="card stack">'
                f'<label>Who has {e(name)}<select name="to" required>{people}</select>'
                f'<small>The people who can open it. {e(kept)}</small></label>'
                f'<div class="filters"><button class="primary">Assign</button>'
                f'<a class="btn secondary" href="{e(href)}" data-modal-close>Cancel</a></div></form></div>')
        return self.layout(req, "Assignee", body, crumbs=crumbs)

    def post_assign(self, req, rtype, rid):
        from .server import Rendered
        ref, to = f"{rtype}/{rid}", str(self.form(req).get("to") or "")
        try:
            self.hub.assign(req["me"], ref, to)
        except (Denied, Invalid) as exc:
            code = 403 if isinstance(exc, Denied) else 422
            raise Rendered(code, self.page_assign(req, rtype, rid, problem=exc, chosen=to)) from None
        raise self._redirect(self.record_href(self.hub.resolve_ref(ref) or ref))
