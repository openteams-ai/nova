"""Who has a record, on the web: its line in the record's details, its name in a row that lists it, and the dialog that gives it to
someone else, with the agent asked to write a draft beside them. Mixed into the web App. What may be done, and what follows, is
``Hub.assign``'s (``nova/assignees.py``) and ``Hub.ask_agent``'s (``nova/agent_drafts.py``)."""
from __future__ import annotations

import html
import urllib.parse

from ..agent_drafts import ASK
from ..hub import Denied, Invalid

e = html.escape


class AssigneePages:
    """Mixed into the web App."""

    def assignee_routes(self, R):
        one = r"/records/(?P<rtype>[A-Za-z][\w]*)/(?P<rid>[\w.-]+)/assign"
        R("GET", one, self.page_assign)
        R("POST", one, self.post_assign)
        R("POST", one + "/agent", self.post_draft_agent)

    def assignee_row(self, me, rt, rec: dict, ref: str) -> str:
        """Who has the record, as a row of its details, with Change for whoever may say so. None where a field of the record says it
        already (a document's owner): that row is the one."""
        hub, mid = self.hub, self.hub.assignee_of(rec)
        if not mid or rt.assignee and hub.named_assignee(rec, rt) == mid:
            return ""
        m = hub.db.members.get(mid) or {"id": mid, "name": mid}
        change = "" if hub.assign_refusal(me, rt, rec) else (f' <a class="btn secondary small" href="/records/{e(ref)}/assign" data-modal '
                                                             f'aria-label="Change the assignee">Change</a>')
        agent = hub.draft_agent(rec) if hub.takes_drafts(rt) else None
        writes = f' <span class="muted">· <a href="{e(self.member_href(agent))}">{e(agent["name"])}</a> writes a draft</span>' if agent else ""
        return f'<tr><th>Assignee</th><td><a href="{e(self.member_href(m))}">{e(m["name"])}</a>{writes}{change}</td></tr>'

    def assignee_link(self, me, rec: dict, mid: str, back: str) -> str:
        """Who has the record, in a list: the link that gives it to someone else, which comes back to the list (``back``); for a reader
        who may not say who has it, the link to that person."""
        hub = self.hub
        if hub.assign_refusal(me, hub.type_for(hub.record_type(rec["resourceType"]), rec), rec):
            return self.who(mid)
        m = hub.db.members.get(mid) or {"id": mid, "name": mid}
        to = f"/records/{rec['resourceType']}/{rec['id']}/assign?" + urllib.parse.urlencode({"_back": back})
        return (f'<a class="ip" href="{e(to)}" data-modal><span class="who">{self._av(m)}{e(m["name"])}</span>'
                '<span class="visually-hidden">, change the assignee</span></a>')

    def _draft_form(self, me, rt, rec: dict, ref: str, sent: dict | None, back: str = "") -> str:
        """Under who has it: the agent that writes a draft for them, and what it is asked for. None where its type has no such thing, or
        this member may not say so, or no agent can open the record."""
        hub = self.hub
        agents = [] if hub.draft_refusal(me, rt, rec) else hub.draft_agents(ref)
        if not agents:   # one already asked is still taken off, in a state where none is asked
            now = hub.draft_agent(rec)
            if now is None or hub.draft_refusal(me, rt, rec, stopping=True):
                return ""
            return (f'<form method="post" action="/records/{e(ref)}/assign/agent" class="card stack"><h3>An agent writes a draft</h3>'
                    + (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "") +
                    f'<div class="filters"><button class="btn secondary" name="do" value="drop">Take {e(now["name"])} off</button></div></form>')
        written = None if sent else hub.prepared_ask(me, ref)
        now, sent = hub.draft_agent(rec), sent or written or {}
        note = '<p class="muted">Your chat filled this in: check it before you send it.</p>' if written else ""
        pick = sent.get("agent") or (now or {}).get("id")
        # nobody's choice is made for them
        which = self.person_picker("agent", agents, pick, blank="" if len(agents) > 1 and not pick else None, required=True)
        off = (f'<button class="btn secondary" name="do" value="drop" formnovalidate>Take {e(now["name"])} off</button>' if now else "")
        return (f'<form method="post" action="/records/{e(ref)}/assign/agent" class="card stack"><h3>An agent writes a draft</h3>{note}'
                + (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "") +
                f'<label>Agent{which}'
                f'<small>It answers in the comments. Whoever has the record keeps it and finishes it.</small></label>'
                f'<label>What it should write<textarea name="ask" rows="2">{e(str(sent.get("ask") or ASK))}</textarea></label>'
                f'<div class="filters"><button class="btn secondary" name="do" value="ask">Ask for a draft</button>{off}</div></form>')

    def page_assign(self, req, rtype, rid, problem: Exception | None = None, chosen: str = "", back: str = "", drafts: dict | None = None):
        """The dialog: the people who can open the record, whoever has it chosen, and the agent that writes a draft for them (``drafts``:
        what was asked of one and refused). ``back``: the list it was opened from."""
        me, hub = req["me"], self.hub
        ref = hub.resolve_ref(f"{rtype}/{rid}") or f"{rtype}/{rid}"
        rec = hub.read_record(me, ref, stored=True)
        rt = hub.type_for(hub.record_type_for_reading(ref.split("/", 1)[0]), rec)
        href, name, has = self.record_href(ref), hub.short_title(rec), hub.assignee_of(rec)
        crumbs = [*self.location_crumbs(me, rt, ref), (href, name), (None, "Assignee")]
        back = self.safe_back(back or req["query"].get("_back"))
        why = hub.assign_refusal(me, rt, rec)
        if why:
            body = (f'<div data-modal-body><div class="flash error" role="alert"><p>You cannot say who has this: {e(why)}.</p></div>'
                    f'<div class="filters"><a class="btn secondary" href="{e(back or href)}" data-modal-close>Back</a></div></div>')
            return self.layout(req, "Assignee", body, crumbs=crumbs)
        err = f'<div class="flash error" role="alert">{self.refusal_html(problem)}</div>' if problem else ""
        field = next((f["label"] for f in rt.fields if rt.assignee and f["path"] == rt.assignee), "")
        kept = f"It is saved as the record’s {field}: a new version." if field else "Nothing it says changes, and it stays signed as it is."
        people = self.person_picker("to", hub.assignable_people(ref), chosen or has, blank=None, required=True)
        body = (f'<div data-modal-body>{err}<form method="post" action="/records/{e(ref)}/assign" class="card stack">'
                + (f'<input type="hidden" name="_back" value="{e(back)}">' if back else "") +
                f'<label>Who has {e(name)}{people}'
                f'<small>The people who can open it. {e(kept)}</small></label>'
                f'<div class="filters"><button class="primary">Assign</button>'
                f'<a class="btn secondary" href="{e(back or href)}" data-modal-close>Cancel</a></div></form>'
                f'{self._draft_form(me, rt, rec, ref, drafts, back)}</div>')
        return self.layout(req, "Assignee", body, crumbs=crumbs)

    def post_assign(self, req, rtype, rid):
        from .server import Rendered
        form, ref = self.form(req), f"{rtype}/{rid}"
        to, back = str(form.get("to") or ""), self.safe_back(form.get("_back"))
        try:
            self.hub.assign(req["me"], ref, to)
        except (Denied, Invalid) as exc:
            code = 403 if isinstance(exc, Denied) else 422
            raise Rendered(code, self.page_assign(req, rtype, rid, problem=exc, chosen=to, back=back)) from None
        raise self._redirect(back or self.record_href(self.hub.resolve_ref(ref) or ref))

    def post_draft_agent(self, req, rtype, rid):
        from .server import Rendered
        ref, f = f"{rtype}/{rid}", self.form(req)
        back = self.safe_back(f.get("_back"))
        try:
            if f.get("do") == "drop":
                self.hub.drop_agent(req["me"], ref)
            else:
                self.hub.ask_agent(req["me"], ref, str(f.get("agent") or ""), str(f.get("ask") or ""))
        except (Denied, Invalid) as exc:
            code = 403 if isinstance(exc, Denied) else 422
            raise Rendered(code, self.page_assign(req, rtype, rid, problem=exc, back=back, drafts=f)) from None
        raise self._redirect(back or self.record_href(self.hub.resolve_ref(ref) or ref))
