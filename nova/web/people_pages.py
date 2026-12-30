"""A person's page: the page of their record (``nova/people.py``), with what their account says and does on it. Mixed into the
web App.

One page for a person, an agent or a service: the card (their record's fields), their groups, what they have, then what every
record's page has (tabs, history, comments). What is done to the account (groups, switching off, an owner, credentials, a
passphrase, what an agent may do) is offered here to whoever may do it and goes where it always went, ``/team/<id>/<verb>``: the
record's own doors reach none of it. ``/team/<id>`` is the same page, so an old address, a bookmark and what an action shows once
all lead here."""
from __future__ import annotations

import html
import urllib.parse

from .. import query, schema, visibility
from ..people import MEMBER_TYPE

e = html.escape
WORK_SHOWN = 50


class PeoplePages:
    """Mixed into the web App."""

    def member_href(self, who: str | dict) -> str:
        """The address of a member's page (their id, or their account when the caller has it): their record's, or the Team's where the
        organization keeps no such records."""
        if not self.hub.member_kind_types():
            return "/team/" + urllib.parse.quote(str(who["id"] if isinstance(who, dict) else who))
        return "/records/" + urllib.parse.quote(self.hub.member_ref_of(who))

    def _what_they_have(self, me, m: dict) -> str:
        """The way from a person's page to the records they have, and to those the people who report to them have, each a search."""
        if m["kind"] != "person" or not self._shows_member_record(me):
            return ""
        who = query.word(m["id"])
        asked = [("Every record they have", f"assignee = {who} ORDER BY updated DESC", ())]
        try:
            leads = bool(query.run(self.hub, me, f"type = {MEMBER_TYPE} AND manager = {who}", limit=1).rows)
        except (query.QueryError, query.TooCostly):   # not theirs to ask who reports to whom, or it took too long: the page stands
            leads = False
        if leads:
            asked.append(("What their team has", f"assignee.manager = {who} ORDER BY assignee.name, updated DESC", ("assignee", "updated")))
        return '<p class="muted">' + " · ".join(f'<a href="{e(self._query_href(q, cols))}">{e(t)}</a>' for t, q, cols in asked) + "</p>"

    def _shows_member_record(self, me: dict) -> bool:
        rt = self.hub.member_record_type()
        return rt is not None and self._may_read(me, MEMBER_TYPE)

    def member_card(self, fields: str, more: dict) -> str:
        """The first thing on the page: the record's fields (``fields``, its rows), then what only the account says."""
        rows = "".join(f"<tr><th>{e(k)}</th><td>{e(str(v))}</td></tr>" for k, v in more.items() if v)
        return f'<section class="member-card" aria-label="Card"><table class="kv">{fields}{rows}</table></section>'

    def member_work(self, me: dict, m: dict) -> str:
        """What they have now: each piece of open work that is theirs and that the reader may see, by what is to be done and the
        record it is about."""
        hub, reach, rows, more = self.hub, self.reach_of(me), [], False
        for item in hub.engine.work_of(m["id"]):
            run = hub.engine.run(item["run_id"])
            if not visibility.may_see_item(hub, me, item, run, reach):
                continue
            if len(rows) == WORK_SHOWN:
                more = True
                break
            about = hub.run_title(me, run, reach)
            rows.append(f'<li><a href="/items/{e(item["id"])}">{e(hub.engine.what(hub.engine.item_told(me, item, reach)))}</a>'
                        f'{f" <span class=muted>{e(about)}</span>" if about else ""}</li>')
        body = f'<ul class="plain">{"".join(rows)}</ul>' if rows else '<p class="muted">No open work that you may see.</p>'
        note = f'<p class="muted">The {WORK_SHOWN} oldest are shown.</p>' if more else ""
        return f'<section class="member-work" id="has"><h2>What {"it" if m["kind"] != "person" else "they"} ha{"s" if m["kind"] != "person" else "ve"}</h2>{body}{note}</section>'

    def member_section(self, parts: dict, me: dict, m: dict) -> str:
        """What a member's page has between the card and the rest of the record's page: for an agent its whole work queue, what
        waits for it and what it passed on included (``nova/web/queue_pages.py``)."""
        account = parts["account"]
        has = self.queue_html(me, m) if m["kind"] == "agent" else self.member_work(me, m)
        return (parts["groups"] + has + parts["owns"]
                + (f'<section class="member-account" id="account">{account}</section>' if account else "") + parts["track"])

    # ------------------------------------------------------------------------------------------ the Team page
    def member_table(self, me: dict, kind: str, title: str, tell: bool) -> str:
        """The members of one kind, each from their record: the fields a list of them has, their groups, and whether their account
        is switched on. An agent and a service have an owner in place of a job title, a phone and a manager. ``tell``: with who they
        sign in as. An agent has how much work it has beside it, as its queue counts it."""
        hub, rt = self.hub, self.hub.record_type(self.hub.member_kind_types().get(kind, ""))
        members, names = hub.members(kind), {r["id"]: r["name"] for r in hub.roles()}
        recs, fields, work = {}, [], hub.agent_queue_counts(me) if kind == "agent" else {}
        if kind == "person" and self._shows_member_record(me):
            fields = visibility.shown(hub, me, rt, schema.list_columns(rt))
            recs = {r["id"]: r for r in hub.search_records(me, rt.id, limit=None)}
        rows = []
        for m in members:
            prof = m["profile"]
            extra = [e(prof.get("model", "")), f'max risk {e(prof.get("max_risk", "low"))}',
                     e(", ".join(prof.get("skills", [])))] if kind == "agent" else [] if fields else [e(m["title"])]
            if tell and m.get("external_id"):
                extra.append(f'signs in as {e(m["external_id"])}')
            mark = (' <span class="badge owner">organization owner</span>'
                    if kind == "person" and hub.is_organization_owner(m) else "")
            rec = recs.get(m["id"]) or {}
            rows.append(f'<tr><td>{self.who_html(m)}{mark}</td>'
                        + "".join(f"<td>{self._value_html(f, rec) if self._has_value(f, rec) else ''}</td>" for f in fields)
                        + f'<td>{self._group_links(m["roles"], names)}</td>'
                        + ("" if fields else f'<td>{self.who(m["sponsor"]) if m["sponsor"] else ""}</td>')
                        + f'<td class="{"" if m["status"] == "active" else "off"}">'
                          f'{"Switched on" if m["status"] == "active" else "Switched off"}</td>'
                        + (f'<td>{self.queue_counts_html(m["id"], work.get(m["id"]))}</td>' if kind == "agent" else "") +
                          f'<td class="muted">{" · ".join(x for x in extra if x)}</td></tr>')
        heads = "".join(f"<th>{e(f['label'])}</th>" for f in fields)
        return (f'<h2>{title}</h2><div class="tablewrap"><table><tr><th>Member</th>{heads}<th>Groups</th>'
                f'{"" if fields else "<th>Owner</th>"}<th>Account</th>{"<th>Work</th>" if kind == "agent" else ""}<th></th></tr>{"".join(rows)}</table></div>')
