"""Groups and access on the web: the page of a group (who is in it), the Access tab of a record type and of a workflow
(who may do what, and a change to it proposed for a second policy owner to approve), and the read-only page of who may
do what, by person and by group, where a new group is proposed too. Mixed into the web App.

The lists are groups (``nova/authz.py``): a record type's scheme lists who may view, create, edit, delete, move and limit its
records; a workflow lists who may start it and each exit; the organization lists who holds each of its powers. A change
to any list is proposed on its tab and put in force when another policy owner approves it (``nova/access_edit.py``,
the way a change under Settings is)."""

from __future__ import annotations

import html
import re
import urllib.parse

from .. import acting, permission_lines
from ..access_edit import ACTION_LABELS, ACTIONS, EVERYONE, HELP, LISTS, POWER_LABELS, POWER_WORDS, POWERS
from ..groups import GROUP_TYPE
from ..hub import KEY_TEXT, Denied, Invalid, NotFound
from ..setup_flow import RULES, another
from ..visibility import withheld

e = html.escape
ADDRESS = re.compile(r"([A-Za-z]\w*)/\S+")   # a record's address: Type/id
NOTE = '<label>What changes, and why<input name="note" maxlength="300" placeholder="a line for the one who approves it"></label>'


def _many(v) -> list[str]:
    return [str(x) for x in v] if isinstance(v, list) else ([str(v)] if v not in (None, "") else [])


class AccessPages:
    """Mixed into the web App."""

    REVIEW_DENIED = "who may do what is read by the policy owners and the people who manage members"

    def access_routes(self, R):
        R("GET", r"/define/types/(?P<did>[\w-]+)/access", self.page_old_type_access)
        R("POST", r"/define/types/(?P<did>[\w-]+)/access", self.post_type_access)
        R("POST", r"/define/types/(?P<did>[\w-]+)/access/own", self.post_own_access)
        R("GET", r"/workflows/(?P<wid>[\w-]+)/access", self.page_workflow_access)
        R("POST", r"/workflows/(?P<wid>[\w-]+)/access", self.post_workflow_access)
        R("GET", r"/settings/access", self.page_access_review)
        R("GET", r"/settings/groups/new", self.page_group_new)
        R("POST", r"/settings/groups/new", self.post_group_new)

    # ------------------------------------------------------------------------------------------ whose access report
    REPORTED_HELP = "Its key, its title, or its address (Type/id)"
    REPORTED_MOST = 500   # records looked through for a title: past it, more of the title is asked for

    def _reported(self, me, typed: str) -> tuple[str, list[dict]]:
        """The record whose access report was asked for by what was typed: its address, its key, its title, or its title and key
        as the suggestions write them. ``(ref, [])`` for one; ``("", records)`` when several have the title, for the reader to
        pick from; ``("", [])`` for none. A key or a title finds only what the reader may open: a record they may not is answered
        in the words for one that is not there. An address is taken as it is, and the page does not name what they may not open."""
        hub = self.hub
        for said in dict.fromkeys((typed, typed.rpartition(" · ")[2].strip())):
            at = ADDRESS.fullmatch(said)
            if at and (hub.record_type_for_reading(at[1]) is not None or at[1] in hub.member_types()):
                return said, []
            ref = (hub.find_key(me, said) or {}).get("ref")
            if ref and not self._reported_closed(me, ref):
                return ref, []
        name = lambda t: re.split(r" \(| · ", t, maxsplit=1)[0].strip()   # "Name (born ...) · card ...": the name alone
        found = hub.search_records(me, None, text=name(typed), limit=self.REPORTED_MOST, aside=True) if name(typed) else []
        rows = self._openable(found)
        said = typed.casefold()
        titles = [(r, {t.strip().casefold() for t in (hub.title(r), hub.short_title(r))}) for r in rows]
        hits = ([r for r, ts in titles if said in ts] or [r for r, ts in titles if said in {name(t) for t in ts}]
                or [r for r, ts in titles if any(said in t for t in ts)])
        if len(hits) == 1 and len(found) < self.REPORTED_MOST:   # (cut short, another may be called the same)
            return f"{hits[0]['resourceType']}/{hits[0]['id']}", []
        if not rows and ADDRESS.fullmatch(typed):   # of a type that is gone: its events are still there
            return typed, []
        # words that only stand in a record are no name of it: offered, never taken. A key is no words: nothing has it
        return "", hits or ([] if KEY_TEXT.fullmatch(typed) else rows)

    def _openable(self, recs) -> list[dict]:
        """Records found for a reader, without those that are there only as a note that they are withheld."""
        return [r for r in self.hub.reachable(recs) if not (withheld(r) or {}).get("whole")]

    def _reported_closed(self, me, ref: str) -> bool:
        """Whether the report's reader may not open the record: its kind, its scope, or a directive that withholds it whole. The
        report never names such a one, and finds it by nothing but its address."""
        rec = None if self._record_closed(me, ref) else self.hub.face_of(me, self.hub.records.read(*ref.split("/", 1)))
        return rec is None or bool((withheld(rec) or {}).get("whole"))

    def _reported_recent(self, me, types: list[str], limit: int) -> list[dict]:
        """The files the box suggests, of those the reader may open."""
        out = []
        for t in types:
            try:
                out += self._openable(self.hub.search_records(me, t, limit=limit))
            except Denied:   # a type they may not view: any of its files is still reported on by its address
                continue
        return out

    def _reported_name(self, rec: dict) -> str:
        """A record as the report's box writes it, and reads it again: its title, and its key (its address when it has none)."""
        ref = f"{rec['resourceType']}/{rec['id']}"
        return f"{self.hub.title(rec)} · {self.hub.key_of(ref) or ref}"

    def _reported_none(self, me, typed: str, found: list[dict]) -> str:
        """What the report says when the words name no record, or more than one: each a link to its own report."""
        if not found:
            return (f'<p class="flash error" role="alert">No record is called {e(repr(typed))}. Type its key, its title, or its '
                    f'address (Type/id).</p>')
        shown = found[:50]
        self.hub.note_list(me, shown, how="search", what="access report", text=typed)
        rows = ""
        for r in shown:
            ref, rt = f"{r['resourceType']}/{r['id']}", self.hub.record_type_for_reading(r["resourceType"])
            rows += (f'<li><a href="/access?subject={e(urllib.parse.quote(ref))}">{e(self._reported_name(r))}</a> '
                     f'<span class="muted">{e(rt.label if rt else r["resourceType"])}</span></li>')
        more = "<p class='muted'>There are more. Type more of the title, or the key.</p>" if len(found) > len(shown) else ""
        return f'<h2>Which record do you mean?</h2><ul class="plain">{rows}</ul>{more}'

    def reported_link(self, me, ref: str) -> str:
        """A record's way to its own access report, for whoever may read it (``Hub.access_report``), else nothing."""
        if not self._owner(me):
            return ""
        return f'<a href="/access?subject={e(urllib.parse.quote(ref))}">Who opened this</a>'

    # ------------------------------------------------------------------------------------------ a group's page
    def group_section(self, me, rec: dict) -> str:
        """What a group's own page adds to the record: who is in it, each linked to their page, and where to read what
        the group may do."""
        hub = self.hub
        gid = str(rec.get("id") or "")
        rows = "".join(
            f'<li>{self.who(m["id"])}{"" if m["status"] == "active" else " <span class=\"muted\">(switched off)</span>"}</li>'
            for m in hub.group_members(gid))
        who = f"<ul class='plain'>{rows}</ul>" if rows else "<p class='muted'>Nobody is in this group yet.</p>"
        note = ("Change who is in a group on each person's page, under Groups." if hub.can(me, "member_admin", "organization:main")
                else "Who is in a group is changed by the people who manage members, on each person's page.")
        out = [f'<section class="group-members" id="members"><h2>Who is in it</h2>{who}<p class="muted">{e(note)}</p>']
        if self._may_review_access(me):
            out.append(f'<p><a href="/settings/access?by=group&amp;id={e(urllib.parse.quote(gid))}">What this group may do</a></p>')
        out.append("</section>")
        return "".join(out)

    # ------------------------------------------------------------------------------------------ a new group
    def new_group_button(self, me) -> str:
        """The way to propose a group, for whoever may (``Hub.propose_group``), else nothing."""
        return '<a class="btn secondary" href="/settings/groups/new" data-modal>New group</a>' if self._owner(me) else ""

    def page_group_new(self, req, error: str = "", kept: dict | None = None):
        hub, me, kept = self.hub, req["me"], kept or {}
        if not self._owner(me):
            raise Denied(f"a new group is proposed by {hub.policy_owners_words()}")
        have = set(_many(kept.get("people")))
        people = "".join(
            f'<label class="radio multi"><input type="checkbox" class="opt-input" name="people" value="{e(m["id"])}"'
            f'{" checked" if m["id"] in have else ""}> {e(m["name"])}</label>'
            for m in hub.members("person") if m["status"] == "active" and not hub.is_policy_owner(m))
        chosen = "people" if kept.get("people_only") else "agents" if kept.get("agents_only") else ""
        kinds = "".join(
            f'<label class="radio multi"><input type="radio" class="opt-input" name="who" value="{value}"'
            f'{" checked" if value == chosen else ""}> {words}</label>'
            for value, words in (("", "People, and agents too"), ("people", "Only people can be in it, never an agent or a service"),
                                 ("agents", "Only agents can be in it (and services), never a person")))
        body = (f'<div data-modal-body>{self._flash(error)}<form method="post" action="/settings/groups/new" class="card stack access-form">'
                f'<label>Name<input name="name" required maxlength="80" value="{e(str(kept.get("name", "")))}"></label>'
                f'<label>What it is for<input name="description" maxlength="300" value="{e(str(kept.get("description", "")))}"></label>'
                f'<fieldset class="choices options"><legend>Who is in it</legend><p class="muted">Someone who approves changes here is '
                f'put in a group on their own page, once it is made.</p>{people}</fieldset>'
                f'<fieldset class="choices options"><legend>Who can be in it</legend>{kinds}</fieldset>'
                f'{NOTE}<div class="filters"><button class="primary">Propose this group</button></div>'
                f'<p class="muted">Another policy owner approves it. A new group may do nothing until a list names it, in a permission '
                f'specification or on a workflow\'s Access tab.</p></form></div>')
        up = (f"/records/{GROUP_TYPE}", "Groups") if self.of_setup(me, req["path"]) else (hub.GROUPS_HREF, "Who may do what")
        return self.layout(req, "New group", body, crumbs=[("/settings", "Settings"), up, (None, "New group")])

    def post_group_new(self, req):
        f, hub = self.form(req), self.hub
        kept = {k: f.get(k, "") for k in ("name", "description")} | {"people": _many(f.get("people"))}
        kept |= {"people_only": f.get("who") == "people", "agents_only": f.get("who") == "agents"}
        try:
            hub.propose_group(req["me"], kept["name"], kept["description"], kept["people"],
                              people_only=kept["people_only"], agents_only=kept["agents_only"], note=str(f.get("note", "")))
        except Invalid as exc:
            self._render(req, self.page_group_new, error=str(exc), kept=kept)
        from .server import Redirect
        raise Redirect(f"{hub.GROUPS_HREF}&done=proposed")

    # ------------------------------------------------------------------------------------------ lists, in words and as a form
    def _group_link(self, gid: str) -> str:
        names = self.hub.group_names()
        if gid == EVERYONE:
            return "Everyone <span class=\"muted\">(every person)</span>"
        return f'<a href="/records/UserGroup/{e(gid)}">{e(names.get(gid, gid))}</a>'

    def _groups_words(self, groups: list[str]) -> str:
        return ", ".join(self._group_link(g) for g in groups) if groups else '<span class="muted">nobody</span>'

    def _group_boxes(self, name: str, have, *, everyone: bool = True) -> str:
        """Checkboxes of every group (Everyone first, where it may be named)."""
        hub, have = self.hub, set(have)
        opts = ([(EVERYONE, "Everyone (every person)")] if everyone else []) + sorted(
            ((r["id"], r["name"]) for r in hub.roles() if r["id"] != EVERYONE), key=lambda x: x[1].casefold())
        return "".join(f'<label class="radio multi"><input type="checkbox" class="opt-input" name="{e(name)}" '
                       f'value="{e(gid)}"{" checked" if gid in have else ""}> {e(label)}</label>' for gid, label in opts)

    def _list_block(self, field: str, legend: str, help_: str, groups: list[str], editing: bool, *, everyone: bool = True,
                    warn: str | None = None, via: list[str] | None = None, via_empty: bool = False) -> str:
        """One list. ``via_empty``: it names no group of its own, so the type's Move list takes its place: ``via`` are
        those groups, said by name in a read-only list (and in the form's hint, ``help_``)."""
        warning = f'<div class="flash warning" role="status"><p>{e(warn)}</p></div>' if warn else ""
        if editing:
            return (f'<fieldset class="choices options"><legend>{e(legend)}</legend>'
                    f'<p class="muted">{e(help_)}</p>{self._group_boxes(field, groups, everyone=everyone)}{warning}</fieldset>')
        shown = (f'{self._groups_words(via)} <span class="muted">(the type\'s Move list)</span>' if via_empty and via
                 else self._groups_words(groups))
        return (f'<div class="access-list"><h3>{e(legend)}</h3><p class="muted">{e(help_)}</p>'
                f'<p>{shown}</p>{warning}</div>')

    def _limit_block(self, types: list[str], groups: list[str], editing: bool) -> str:
        """The Limit list of an access scheme, on the page about ``types`` of it; for those it says nothing of, who may limit them in words."""
        said = permission_lines.limit_said(self.hub, types)
        if said:
            return (f'<div class="access-list"><h3>{e(ACTION_LABELS["limit"])}</h3><p class="muted">{e(HELP["limit"])}</p><p>{e(said)}</p></div>')
        return self._list_block("limit", ACTION_LABELS["limit"], HELP["limit"], groups, editing)

    def _lists_given(self, f: dict, types: list[str]) -> dict[str, list[str]]:
        """The lists of a scheme as a form about ``types`` of it gives them: the Limit list only where the form has one (no box ticked reads as nobody)."""
        return {a: _many(f.get(a)) for a in LISTS if a != "limit" or not permission_lines.limit_said(self.hub, types)}

    def access_tabs(self, req, href: str, current: str, first: str) -> str:
        """The tabs of a workflow's page: the page itself and its Access tab, which only those who may read
        who may do what (``_may_review_access``) are offered."""
        if not self._may_review_access(req["me"]):
            return ""
        return ('<nav class="tabs" aria-label="Parts of this page">'
                f'<a href="{e(href)}"{" aria-current=page" if current == "first" else ""}>{e(first)}</a>'
                f'<a href="{e(href)}/access"{" aria-current=page" if current == "access" else ""}>Access</a></nav>')

    def _last_change(self, key: str) -> str:
        done = next((r for r in self.hub.policy_history("access", key) if r["status"] in ("active", "retired")), None)
        if not done:
            return ""
        return (f'<p class="muted">Last changed here: proposed by {self.who(done["author"])}, approved by '
                f'{self.who(done["approved_by"])}. {e(self._at(done["approved_at"]))}</p>')

    def _access_done(self, req, done: str, error: str) -> str:
        return self._flash(error, done, req)

    # ------------------------------------------------------------------------------------------ a record type's Access tab
    def _require_review(self, me) -> None:
        """The Access tabs are read by whoever may read /settings/access, and refused to the rest in the same words."""
        if not self._may_review_access(me):
            raise Denied(self.REVIEW_DENIED)

    def page_old_type_access(self, req, did):
        """Where a type's Access tab was: the type has none (#782), so this leads to its page."""
        from .server import Redirect
        raise Redirect(f"/define/types/{did}")

    def type_access_waiting(self, req, did: str) -> str:
        """On a record type's page, what waits for approval about its lists (as proposed by the chat, or before it had no Access tab)."""
        rt = self.hub.record_types().get(did)
        if rt is None or not rt.data_class or not self._may_review_access(req["me"]):
            return ""
        return self._waiting(req, "own_access", did) + self._waiting(req, "access", f"scheme:{rt.data_class}")

    def page_type_access(self, req, did, error: str = "", done: str = "", kept: dict | None = None):
        hub, me = self.hub, req["me"]
        self._require_review(me)
        rt = hub.record_types().get(did)
        written = permission_lines.written(hub)
        if rt is None or not (rt.data_class or written):
            raise NotFound(f"there is no record type {did!r}")
        sid = rt.data_class
        crumbs = [("/define/types", "Record types"), (f"/define/types/{did}", rt.label), (None, "Access")]
        tabs = self.access_tabs(req, f"/define/types/{did}", "access", "Definition")
        if sid == permission_lines.SCHEME:
            return self.layout(req, f"{rt.label}: access", tabs + f"<p>{e(permission_lines.WHO_WRITES)}. That is not changed here.</p>", crumbs=crumbs)
        waiting = self._waiting(req, "own_access", did) + self._waiting(req, "access", f"scheme:{sid}") if sid else ""
        fields = hub.fields_of_scheme(sid) if written and sid else []
        if written:
            said = (f'<p>Who may do what with <b>{e(rt.label)}</b> records is said in permission specifications, one for each space. '
                    f'It is changed there.</p>') + self._by_specification(rt)
            about = (f'<h2>Fields with fewer readers</h2><p>These lists are about these fields only: {e(", ".join(fields))}. '
                     f'They change nothing about who may do what with records.</p>') if fields else ""
        else:
            sharing = [hub.record_types()[t].label for t in hub.types_of_scheme(sid) if t != did]
            said = (f'<p>Who may do what with <b>{e(rt.label)}</b> records. The lists are groups of people, and they belong to '
                    f'the scheme <b>{e(hub._class_label(sid))}</b>.'
                    + (f" The same lists decide the records of {e(', '.join(sharing))}, so a change here changes them too." if sharing else "")
                    + f' They are what the permission specification <a href="/records/{permission_lines.STANDARD}">Standard</a> says: '
                      f'a change made here is made there too. They hold {self._where_standard_holds()}.</p>'
                    + (self._own_access_card(did) if sharing and self._owner(me) else ""))
            about = ""
        form = ""
        if not written or fields:
            lists = {**hub.scheme_lists(sid), **{a: _many(kept.get(a)) for a in LISTS if a in (kept or {})}}
            owner = self._owner(me)
            blocks = [self._list_block(a, ACTION_LABELS[a], HELP[a], lists[a], owner,
                                       warn=hub.list_warning(rt.label, a, lists[a])) for a in ACTIONS] + [self._limit_block([did], lists["limit"], owner)]
            if owner:
                form = (f'<form method="post" action="/define/types/{e(did)}/access" class="card stack access-form">'
                        f'{"".join(blocks)}{NOTE}<div class="filters"><button class="primary">Propose this change</button></div>'
                        f'<p class="muted">A change is proposed by one policy owner and put in force when {another(self.hub.ask_rule(RULES)[0])} approves it.</p>'
                        f'</form>')
            else:
                form = (f'<div class="card stack">{"".join(blocks)}</div>'
                        f'<p class="muted">A policy owner proposes changes here; {another(self.hub.ask_rule(RULES)[0])} approves them. You may read what is in force.</p>')
        page = (self._flash(error, done, req) + tabs + said + waiting + about + form + (self._last_change(f"scheme:{sid}") if form else ""))
        return self.layout(req, f"{rt.label}: access", page, crumbs=crumbs)

    def post_type_access(self, req, did):
        f, hub = self.form(req), self.hub
        rt = hub.record_types().get(did)
        if rt is None or not rt.data_class:
            raise NotFound(f"there is no record type {did!r}")
        lists = self._lists_given(f, [did])
        try:
            hub.propose_access(req["me"], ("scheme", rt.data_class), lists, str(f.get("note", "")))
        except (Invalid, Denied) as exc:
            self._render(req, self.page_type_access, did=did, error=str(exc), kept=lists)
        return self.page_type_access(req, did, done=f"Proposed. {self.hub.approver_of(RULES, True)} approves it.")

    def _own_access_card(self, did: str) -> str:
        """For a type that shares its lists: the way to a copy of its own, or why it can't have one."""
        if self.hub.policy_pending("own_access", did):
            return ""
        why = self.hub.own_access_refusal(did)
        if why:
            return f'<p class="muted">It is not given lists of its own: {e(why)}.</p>'
        return (f'<form method="post" action="/define/types/{e(did)}/access/own" class="card stack"><p>It can have lists of its own, '
                f'starting from a copy of these. A change to them then changes no other type.</p>{NOTE}<div class="filters">'
                f'<button>Give this type its own access</button></div></form>')

    def post_own_access(self, req, did):
        try:
            self.hub.propose_own_access(req["me"], did, str(self.form(req).get("note", "")))
        except Invalid as exc:
            why = [] if exc.problems == [str(exc)] else exc.problems
            self._render(req, self.page_type_access, did=did, error=": ".join(x for x in (str(exc), "; ".join(why)) if x))
        from .server import Redirect
        raise Redirect(f"/define/types/{did}?done=proposed")

    # ------------------------------------------------------------------------------------------ a workflow's Access tab
    def page_workflow_access(self, req, wid, error: str = "", done: str = "", kept: dict | None = None):
        hub, me = self.hub, req["me"]
        self._require_review(me)
        try:
            wf, _ = hub.workflow(wid)
        except NotFound:
            raise NotFound(f"there is no workflow {wid!r}") from None
        lists = hub.workflow_lists(wid)
        owner = self._owner(me)
        start = _many(kept.get("start")) if kept else lists["start"]
        warn = hub.start_warning(wf, start)
        blocks = [self._list_block("start", "Start", "Begin a new run of the workflow by hand.", start, owner, warn=warn)]
        automatic = []
        for x in lists["exits"]:
            if x["automatic"]:
                automatic.append(x)
                continue
            groups = _many(kept.get(f"exit:{x['id']}")) if kept else x["groups"]
            where = f"From {x['from_label']} to {x['to_label']}."
            move = [] if groups else hub.move_groups(wf.record)
            if groups:
                help_ = where
            else:
                names = ", ".join(hub.group_name(g) for g in move)
                help_ = (f"{where} With no group chosen, whoever may move the records (the type's Move list) takes this exit"
                         + (f": {names}." if owner and move else "." if move else ", and that list names no group."))
            blocks.append(self._list_block(f"exit:{x['id']}", f"Exit {x['said']}", help_, groups, owner,
                                           via=move, via_empty=not groups))
        if automatic:
            items = "".join(f"<li>{e(x['said'][:1].upper() + x['said'][1:])}</li>" for x in automatic)
            blocks.append('<div class="access-list"><h3>Automatic exits</h3><p class="muted">Nova takes these itself when the '
                          f'work of their state is done: no group takes them.</p><ul class="plain">{items}</ul></div>')
        if not lists["exits"]:
            blocks.append('<p class="muted">This workflow is written as steps, not as states and exits: only who may start it '
                          'is listed here.</p>')
        if owner:
            body = (f'<form method="post" action="/workflows/{e(wid)}/access" class="card stack access-form">'
                    f'{"".join(blocks)}{NOTE}<div class="filters"><button class="primary">Propose this change</button></div>'
                    f'<p class="muted">A change is proposed by one policy owner and put in force when {another(self.hub.ask_rule(RULES)[0])} approves it.</p>'
                    f'</form>')
        else:
            body = (f'<div class="card stack">{"".join(blocks)}</div>'
                    f'<p class="muted">A policy owner proposes changes here; {another(self.hub.ask_rule(RULES)[0])} approves them. You may read what is in force.</p>')
        page = (self._flash(error, done, req) + self.access_tabs(req, f"/workflows/{wid}", "access", "Workflow")
                + f"<p>Who may start <b>{e(wf.title)}</b> and take each of its exits. The lists are groups of people.</p>"
                + self._waiting(req, "access", f"workflow:{wid}") + body + self._last_change(f"workflow:{wid}"))
        return self.layout(req, f"{wf.title}: access", page, crumbs=[("/workflows", "Workflows"), (f"/workflows/{wid}", wf.title),
                                                                   (None, "Access")])

    def post_workflow_access(self, req, wid):
        f, hub = self.form(req), self.hub
        try:
            lists = hub.workflow_lists(wid)
        except NotFound:
            raise NotFound(f"there is no workflow {wid!r}") from None
        asked = {"start": _many(f.get("start")),
                 "exits": {x["id"]: _many(f.get(f"exit:{x['id']}")) for x in lists["exits"] if not x["automatic"]}}
        kept = {"start": asked["start"], **{f"exit:{k}": v for k, v in asked["exits"].items()}}
        try:
            hub.propose_access(req["me"], ("workflow", wid), asked, str(f.get("note", "")))
        except (Invalid, Denied) as exc:
            self._render(req, self.page_workflow_access, wid=wid, error=str(exc), kept=kept)
        return self.page_workflow_access(req, wid, done=f"Proposed. {self.hub.approver_of(RULES, True)} approves it.")

    # ------------------------------------------------------------------------------------------ the access page
    def _may_review_access(self, me) -> bool:
        hub = self.hub
        return bool(me and me.get("kind") == "person" and (hub.is_policy_owner(me) or hub.can(me, "member_admin", "organization:main")))

    @staticmethod
    def _yes(ok: bool, what: str = "") -> str:
        return (f'<span aria-label="may{e(" " + what) if what else ""}">Yes</span>' if ok
                else f'<span class="muted" aria-label="may not{e(" " + what) if what else ""}">&mdash;</span>')

    def _access_tables(self, got: dict, *, group: bool) -> str:
        """The three tables of what one person or group may do: record types, workflows, the organization's powers."""
        head = "".join(f'<th scope="col">{e(ACTION_LABELS[a])}</th>' for a in LISTS)
        rows = "".join(
            f'<tr><th scope="row"><a href="/define/types/{e(t["id"])}">{e(t["label"])}</a>'
            f'<div class="muted">{e(t["scheme_name"])}</div></th>'
            + "".join(f'<td>{self._yes(t["can"][a], a + " " + t["label"])}</td>' for a in LISTS) + "</tr>"
            for t in got["types"])
        types = (f'<h2>Records</h2><div class="tablewrap"><table><thead><tr><th scope="col">Record type</th>{head}</tr></thead>'
                 f'<tbody>{rows}</tbody></table></div>')
        wrows = []
        for w in got["workflows"]:
            exits = ", ".join(x["said"] + (" (by the Move list)" if x.get("via_work") else "") for x in w["exits"] if x["can"])
            wrows.append(f'<tr><th scope="row"><a href="/workflows/{e(w["id"])}/access">{e(w["title"])}</a></th>'
                         f'<td>{self._yes(w["start"], "start " + w["title"])}</td>'
                         f'<td>{e(exits) if exits else "<span class=muted>none</span>"}</td></tr>')
        flows = ('<h2>Workflows</h2><div class="tablewrap"><table><thead><tr><th scope="col">Workflow</th>'
                 '<th scope="col">Start</th><th scope="col">Exits they may take</th></tr></thead>'
                 f'<tbody>{"".join(wrows)}</tbody></table></div>') if wrows else ""
        orows = "".join(f'<tr><th scope="row">{e(POWER_LABELS[p])}</th><td>{self._yes(got["organization"][p], POWER_LABELS[p])}</td>'
                        f'<td class="muted">May {e(POWER_WORDS[p])}.</td></tr>' for p in POWERS)
        org = (f'<h2>The organization</h2><div class="tablewrap"><table><thead><tr><th scope="col">Power</th>'
               f'<th scope="col">{"This group" if group else "May"}</th><th scope="col"></th></tr></thead><tbody>{orows}</tbody></table></div>')
        return types + flows + org

    def page_access_review(self, req):
        hub, me = self.hub, req["me"]
        if not self._may_review_access(me):
            raise Denied(self.REVIEW_DENIED)
        q = req["query"]
        by = "group" if q.get("by") == "group" else "person"
        who = str(q.get("id") or "")
        tabs = ('<nav class="tabs" aria-label="Review by">'
                f'<a href="/settings/access?by=person"{" aria-current=page" if by == "person" else ""}>By person</a>'
                f'<a href="/settings/access?by=group"{" aria-current=page" if by == "group" else ""}>By group</a></nav>')
        intro = ('<p class="muted">What each person and each group may do, as the lists say. Read-only: change who may do '
                 'what in a permission specification or on a workflow\'s Access tab, and who is in a group on a person\'s page.</p>')
        if by == "person" and who:
            body = self._access_of_person(req, who)
        elif by == "group" and who:
            body = self._access_of_group(req, who)
        else:
            body = (self._waiting(req, "group") if by == "group" else self._key_said(me)) + self._access_index(by)
        return self.layout(req, "Who may do what", self._flash(req=req) + intro + tabs + body, actions=self.new_group_button(me),
                           crumbs=[("/settings", "Settings"), (None, "Who may do what")])

    def _key_said(self, me: dict, of: dict | None = None) -> str:
        """That somebody holds the organization's key, which the lists do not say; of one person: that they do."""
        who = self.hub.key_holder()
        if who is None or of and of["id"] != who["id"]:
            return ""
        return (f'<p class="org-key">{self.holds_the_key(me, who)}: signed in, {"you" if who["id"] == me["id"] else "they"} may see, make and change everything '
                f'here, whatever the lists say. <a href="/settings/organization#key">The key</a>.</p>')

    def _access_index(self, by: str) -> str:
        hub = self.hub
        if by == "person":
            rows = "".join(
                f'<tr><th scope="row"><a href="/settings/access?by=person&amp;id={e(urllib.parse.quote(m["id"]))}">{e(m["name"])}</a>'
                f'<div class="muted">{e(m["kind"])}{"" if m["status"] == "active" else ", switched off"}</div></th>'
                f'<td>{", ".join(self._group_link(r) for r in m["roles"]) or "<span class=muted>none</span>"}</td></tr>'
                for m in hub.members())
            return (f'<div class="tablewrap"><table><thead><tr><th scope="col">Member</th><th scope="col">Groups</th></tr></thead>'
                    f'<tbody>{rows}</tbody></table></div>')
        rows = "".join(
            f'<tr><th scope="row"><a href="/settings/access?by=group&amp;id={e(urllib.parse.quote(r["id"]))}">{e(r["name"])}</a>'
            f'<div class="muted">{e(r.get("description") or "")}</div></th><td>{len(hub.group_members(r["id"]))}</td></tr>'
            for r in sorted(hub.roles(), key=lambda r: r["name"].casefold()) if r["id"] != EVERYONE)
        return (f'<div class="tablewrap"><table><thead><tr><th scope="col">Group</th><th scope="col">Members</th></tr></thead>'
                f'<tbody><tr><th scope="row"><a href="/settings/access?by=group&amp;id=everyone">Everyone</a>'
                f'<div class="muted">every person</div></th><td>all people</td></tr>{rows}</tbody></table></div>')

    def _access_of_person(self, req, mid: str) -> str:
        hub = self.hub
        try:
            m = hub.member(mid)
        except NotFound:
            raise NotFound(f"there is no member {mid!r}") from None
        groups = ", ".join(self._group_link(r) for r in m["roles"]) or "none"
        status = "" if m["status"] == "active" else " They are switched off, so they may do none of it now."
        head = (f'<h2>{e(m["name"])}</h2><p>Groups: {groups}. <a href="{e(self.member_href(m))}">Their page</a>.{e(status)}</p>')
        with acting.at_a_page(None):   # (what the lists say by themselves, also of whoever holds the key)
            may = hub.access_of_member(m)
        return head + self._key_said(req["me"], m) + self._access_tables(may, group=False)

    def _access_of_group(self, req, gid: str) -> str:
        hub = self.hub
        if gid not in hub.group_names():
            raise NotFound(f"there is no group {gid!r}")
        members = ", ".join(self.who(m["id"]) for m in hub.group_members(gid)) if gid != EVERYONE else "every person"
        head = (f'<h2>{e(hub.group_name(gid))}</h2><p>In it: {members or "nobody"}. '
                + ('<a href="/records/UserGroup/%s">Its page</a>.</p>' % e(gid) if gid != EVERYONE else "</p>")
                + ('<p class="muted">Everyone may do what the lists name Everyone for; the lists below show what is given to '
                   'this group by name, and through Everyone.</p>' if gid != EVERYONE else ""))
        return head + self._access_tables(hub.access_of_group(gid), group=True)
