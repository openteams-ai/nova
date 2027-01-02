"""Settings pages for what is decided beyond record types: the law the organization works under, the settings its overlay declares, the models off the premises an agent may use (and read files
on), the addresses agents with internet access may read, and the Frames every agent is given.

Every change here is a proposal. One policy owner proposes it; another reads what it does, in words, and approves it, signed
(``nova/policy.py``). Anyone signed in may read the pages; only a policy owner proposes."""

from __future__ import annotations

import html
import re

from . import settings_fields
from .. import permission_lines, frames as framesmod
from .. import web_access
from ..hub import Invalid, NotFound
from ..schema import sentence
from ..setup_flow import AGENTS, OUTSIDE, RULES, another, second
from .model_picks import check_hosted, hosted_choices, hosted_field

e = html.escape

NOTE = '<label>What changes, and why<input name="note" maxlength="300" placeholder="a line for the one who approves it"></label>'


class PolicyPages:
    """Mixed into the web App."""

    def policy_routes(self, R):
        R("GET", r"/settings/data-location", self.page_data_location)
        R("POST", r"/settings/data-location/(?P<what>law|models|internet|internet-agent|internet-asked|add-search|add-server)", self.post_data_location)
        R("GET", r"/settings/declared/(?P<key>[a-z][a-z0-9_]*)", self.page_declared)
        R("POST", r"/settings/declared/(?P<key>[a-z][a-z0-9_]*)", self.post_declared)
        R("GET", r"/settings/frames", self.page_frames)
        R("POST", r"/settings/frames/(?P<verb>propose|look)", self.post_frames)
        R("GET", r"/settings/sign-in-groups", self.page_sign_in_groups)   # everywhere: a list that waits is decided on it
        if self.signed_in_by:  # changed only where a gateway signs people in
            R("POST", r"/settings/sign-in-groups", self.post_sign_in_groups)
        R("POST", r"/settings/policy/(?P<verb>approve|withdraw)", self.post_policy_verb)

    # ------------------------------------------------------------------------------------------ shared
    def _owner(self, me) -> bool:
        return bool(me and me.get("kind") == "person" and self.hub.is_policy_owner(me))

    # what an approval, a decline or a withdrawal says on the page it goes back to (``?done=`` on the address)
    DONE_WORDS = {"approved": "Approved and signed. It is in force now.", "declined": "Declined. Nothing changed.",
                  "withdrawn": "Withdrawn. Nothing changed."}

    def _flash(self, error: str = "", done: str = "", req=None) -> str:
        asked = req["query"].get("done", "") if req else ""
        done = done or (f"Proposed. {self.hub.approver_of(RULES, True)} approves it." if asked == "proposed" else self.DONE_WORDS.get(asked)) or ""
        return ((f'<div class="error" role="alert" tabindex="-1">{e(error)}</div>' if error else "")
                + (f'<div class="ok" role="status">{e(done)}</div>' if done else ""))

    def _waiting(self, req, kind: str, key: str | None = None) -> str:
        """What waits for approval of this kind (and key), in words, with who proposed it and the buttons that are theirs."""
        me, hub = req["me"], self.hub
        rows = [r for r in hub.policy_waiting(kind) if key is None or r["key"] == key]
        if not rows:
            return ""
        out = ['<section class="card stack" aria-label="Waiting for approval"><h2>Waiting for approval</h2>']
        for r in rows:
            words = hub.policy_words(r)
            lines = "".join(f"<li>{e(x)}</li>" for x in words["lines"])
            mine = r["author"] == me["id"]
            two, may = hub.second_person_asked(r)
            barred = two and mine   # theirs, and a second person is asked
            groups = hub.policy_ask_refusal(me, r["kind"])
            refused = "" if barred else hub.approval_refusal(me, r) or groups   # the same check as the approval itself
            old = kind == "access" and hub.records_too(r)   # proposed before Standard had lists of its own
            buttons, texts = "", ""
            if kind == "frames":
                texts, read = self._frames_to_read(me, hub.frame_changes(r["payload"].get("was") or [], r["payload"]["frames"]))
            if self._owner(me) or mine:
                at = req["path"] if req.get("method") in ("GET", "HEAD") else ""   # what a form was sent to is no page to come back to, nor is a section drawn for no request
                hidden = (f'<input type="hidden" name="_back" value="{e(at)}">'   # lists several types share are read on each
                          f'<input type="hidden" name="kind" value="{e(r["kind"])}"><input type="hidden" name="key" '
                          f'value="{e(r["key"])}"><input type="hidden" name="version" value="{r["version"]}">')
                if kind == "frames":
                    hidden += read
                if old:
                    pass
                elif not refused and not barred:
                    buttons += (f'<form method="post" action="/settings/policy/approve" class="inline">{hidden}'
                                f'<button class="primary">Approve and sign</button></form> ')
                elif may and not groups and hub.may_approve_alone(me, refused or ("you proposed it" if barred else "")):
                    buttons += self._alone_form(me, "/settings/policy/approve", hidden)
                buttons += (f'<form method="post" action="/settings/policy/withdraw" class="inline">{hidden}'
                            f'<button>{"Withdraw it" if mine else "Decline it"}</button></form>')
            if kind == "space_permissions":
                texts = self._space_changed(me, r)
            elif kind == "access" and r["payload"]["target"] in ("scheme", "workflow"):
                texts = self._work_of_the_list(r["payload"])
            note = f'<p class="muted">{e(r["note"])}</p>' if r.get("note") else ""
            who = (f'It is not approved: who may do what with records is changed in <a href="/records/{permission_lines.STANDARD}">Standard</a> now.'
                   if old else "You proposed it: another policy owner approves it"
                   + (", or you alone, as the organization's owner, with a reason." if may and hub.may_approve_alone(me, "you proposed it")
                      else ".") if barred else
                   f"{refused[:1].upper()}{refused[1:]}." if refused and self._owner(me) else
                   f"Proposed by {e(self.member_name(r['author']))}.")
            out.append(f'<div class="card"><h3>{e(words["title"])}</h3><ul>{lines}</ul>{note}{texts}'
                       f'<p class="muted">{who} {e(self._at(r["created_at"]))}</p>{buttons}</div>')
        out.append("</section>")
        return "".join(out)

    def _view_only(self, me) -> str:
        return ("" if self._owner(me) else f'<p class="muted">A policy owner proposes changes here; {another(self.hub.ask_rule(RULES)[0])} approves them. '
                                            'You may read what is in force.</p>')

    def post_policy_verb(self, req, verb):
        f, me, hub = self.form(req), req["me"], self.hub
        kind, key, version = str(f.get("kind", "")), str(f.get("key", "")), int(f.get("version") or 0)
        back = self.safe_back(f.get("_back")) or hub.policy_href({"kind": kind, "key": key})
        row = hub.db.policy_changes.get(f"{kind}|{key}@{version}") or {}
        if verb == "approve":
            hub.approve_policy(me, kind, key, version, alone=self._alone_reason(req, f), frames_read=f.get("frames_read") or ())
            said = "approved"
        else:
            hub.withdraw_policy(me, kind, key, version, str(f.get("reason", "")))
            said = "withdrawn" if row.get("author") == me["id"] else "declined"
        from .server import Redirect
        raise Redirect(f"{back}{'&' if '?' in back else '?'}done={said}")

    def _render(self, req, page, status: int = 422, **kw):
        from .server import Rendered
        raise Rendered(status, page(req, **kw))

    def _setting_control(self, f: dict, value, at: str = "") -> str:
        """``at``: the id of its input (``settings_fields.Setting.id``)."""
        n, kind = f["name"], f["kind"]
        hid = (f' id="{at}"' if at else "") + (f' aria-describedby="h-{n}"' if f.get("help") else "")
        req = " required" if f.get("required") else ""
        if kind == "yes_no":
            hint = f'<small class="help" id="h-{n}">{e(f["help"])}</small>' if f.get("help") else ""
            return (f'<div class="field"><label class="radio multi"><input type="checkbox" class="opt-input" name="{n}" value="1"{hid}'
                    f'{" checked" if value else ""}> {e(f["label"])}</label>{hint}</div>')
        if kind == "number":
            lim = "".join(f' {k}="{f[k]}"' for k in ("min", "max") if f.get(k) is not None)
            ctl = f'<input name="{n}" type="number" step="any" value="{e("" if value is None else str(value))}"{lim}{hid}{req}>'
        elif kind == "words" and f.get("choices"):
            boxes = "".join(f'<label class="radio multi"><input type="checkbox" class="opt-input" name="{n}" value="{e(c)}"'
                            f'{" checked" if c in (value or []) else ""}> {e(c)}</label>' for c in f["choices"])
            hint = f'<small class="help" id="h-{n}">{e(f["help"])}</small>' if f.get("help") else ""
            return f'<fieldset class="choices options"{hid}><legend>{e(f["label"])}</legend>{boxes}{hint}</fieldset>'
        elif kind == "words":
            ctl = f'<textarea name="{n}" rows="3"{hid}>{e(chr(10).join(str(x) for x in (value or [])))}</textarea>'
        elif kind == "url":
            ctl = f'<input name="{n}" type="url" value="{e("" if value is None else str(value))}" maxlength="300" placeholder="https://"{hid}{req}>'
        elif kind == "person":
            on = [m for m in self.hub.members("person") if m["status"] == "active"]
            ctl = self.person_picker(n, on, value if isinstance(value, str) else None, attrs=hid, required=bool(req))
        elif kind == "long":
            ctl = f'<textarea name="{n}" rows="5" maxlength="4000"{hid}{req}>{e(str(value or ""))}</textarea>'
        elif kind in ("amount", "date"):
            typed = 'type="number" step="0.01"' if kind == "amount" else 'type="date"'
            ctl = f'<input name="{n}" {typed} value="{e(str(value or ""))}"{hid}{req}>'
        elif kind == "group":
            blank = "" if f.get("required") and value else '<option value=""></option>'
            opts = "".join(f'<option value="{e(r["id"])}"{" selected" if r["id"] == value else ""}>{e(r.get("name") or r["id"])}</option>'
                           for r in self.hub.roles())
            ctl = f'<select name="{n}"{hid}{req}>{blank}{opts}</select>'
        elif kind == "choice":
            opts = "".join(f'<option value="{e(c)}"{" selected" if c == value else ""}>{e(c)}</option>' for c in f["choices"])
            blank = "" if f.get("required") else '<option value=""></option>'
            ctl = f'<select name="{n}"{hid}{req}>{blank}{opts}</select>'
        else:
            ctl = f'<input name="{n}" value="{e("" if value is None else str(value))}" maxlength="300"{hid}{req}>'
        hint = f'<small class="help" id="h-{n}">{e(f["help"])}</small>' if f.get("help") else ""
        words = " <small>(one on each line)</small>" if kind == "words" else ""
        return f'<div class="field"><label>{e(f["label"])}{words}{ctl}</label>{hint}</div>'

    def _declared_form(self, key: str, action: str, current: dict, me, kept: dict | None = None) -> str:
        hub = self.hub
        group = hub.declared_groups()[key]
        controls = "".join(
            f'<p class="muted">{e(f["label"])} is written in the organization\'s file and is changed there.</p>'
            if hub.held_in_file(f, current.get(f["name"])) else
            self._setting_control(f, (kept or {}).get(f["name"], current.get(f["name"])), settings_fields.declared(group, f).id)
            for f in hub.setting_fields(key))
        if not self._owner(me):
            return ""
        return (f'<form method="post" action="{action}" class="card settings stack" style="max-width:760px">{controls}{NOTE}'
                f'<div class="filters"><button class="primary">Propose the change</button></div></form>')

    def page_declared(self, req, key: str, error: str = "", done: str = "", kept: dict | None = None):
        hub = self.hub
        g = hub.declared_groups().get(key)
        if g is None:
            raise NotFound("this organization has no such settings")
        now = hub.group_values(key)
        # (the search opens at a field's input, or at its row for whoever has no form)
        at = lambda f: "" if self._owner(req["me"]) else f' id="{settings_fields.declared(g, f).id}"'
        by, text = hub.setting_said_by(key), hub._setting_text
        begins = {f["name"] for f in g["fields"] if "default" in f}
        said = lambda s, n: ({"here": "said here", "overlay": "the overlay's file"}.get(s["by"], "to begin with" if n in begins else "")
                          + (f"; the overlay's file says {text(s['overlay'])}" if "overlay" in s else ""))
        rows = "".join(f'<tr{at(f)}><th scope="row">{e(f["label"])}</th><td>{e(hub.setting_value_text(f, now.get(f["name"])) or "nothing")}</td>'
                       f'<td class="muted">{e(said(by[f["name"]], f["name"]))}</td></tr>' for f in g["fields"])
        body = (f'{self._flash(error, done, req)}<p class="muted">{e(g["description"])}</p>{self._view_only(req["me"])}'
                f'{self._waiting(req, "setting", key)}<table class="kv" style="margin-bottom:16px">{rows}</table>'
                + self._declared_form(key, f"/settings/declared/{key}", now, req["me"], kept))
        return self.layout(req, g["label"], body, crumbs=[("/settings", "Settings"), (None, g["label"])])

    def post_declared(self, req, key: str):
        f, hub = self.form(req), self.hub
        g = hub.declared_groups().get(key)
        if g is None:
            raise NotFound("this organization has no such settings")
        now = hub.group_values(key)
        given = {x["name"]: ("1" if f.get(x["name"]) else "") if x["kind"] == "yes_no" else f.get(x["name"], "")
                 for x in g["fields"] if not hub.held_in_file(x, now.get(x["name"]))}
        try:
            hub.propose_setting(req["me"], key, given, str(f.get("note", "")))
        except Invalid as exc:
            self._render(req, self.page_declared, key=key, error=str(exc), kept=given)
        return self.page_declared(req, key, done=f"Proposed. {self.hub.approver_of(RULES, True)} approves it.")

    # ------------------------------------------------------------------------------------------ groups from signing in
    def _sign_in_rows(self, rows: list[tuple[str, list[str]]]) -> str:
        """The list as a form: a card for each group of the sign-in, with the groups here to tick, and "Add a group". The last card
        is the new one: what the button adds, and without the script the one to fill in (``grids`` in ``assets.py``)."""
        offered = [r for r in self.hub.roles() if not r.get("agents_only")]
        priv, out = self.hub.privileged_roles(), []
        there, gives_ = settings_fields.SIGN_IN_GROUPS
        for i, (name, gives) in enumerate([*rows, ("", [])]):
            boxes = "".join(
                f'<label class="radio multi"><input type="checkbox" class="opt-input" name="gives-{i}" value="{e(r["id"])}"'
                f'{" checked" if r["id"] in gives else ""}> {e(r["name"])}'
                f'{" <small>approves changes or manages members</small>" if r["id"] in priv else ""}</label>' for r in offered)
            at = (lambda s: f' id="{s.id}"' if rows and not i else "")   # the first row's: where the search opens
            new = f' data-grid-new="{i}"' if i == len(rows) else ""
            out.append(f'<div class="card stack"{new}><div class="field"><label>{e(there.label)}<input name="group-{i}"{at(there)} '
                       f'value="{e(name)}" maxlength="150" list="groups-seen" autocomplete="off"></label></div>'
                       f'<fieldset class="choices options"{at(gives_)}><legend>{e("What " + name + " gives here" if name else gives_.label)}'
                       f'</legend>{boxes}</fieldset></div>')
        lone = "" if rows else f' id="{there.id}"'   # with no row, the search opens at the list itself
        return (f'<div{"" if rows else ' class="none"'} data-grid="groups"{lone}><div data-grid-rows>{"".join(out)}</div>'
                f'<p class="grid-none"{"" if rows else f' id="{gives_.id}"'}>The list is empty: add a group people are in where they sign in, '
                f'and say what it gives them here.</p>'
                f'<button type="button" class="btn secondary" data-grid-add hidden>Add a group</button></div>')

    def page_sign_in_groups(self, req, error: str = "", done: str = "", kept: list | None = None):
        me, hub = req["me"], self.hub
        now, owner = hub.sign_in_map(), self._owner(me)
        table = "".join(f'<tr><th scope="row">{e(g)}</th><td>{e(self._role_words(gives))}</td></tr>' for g, gives in now.items())
        form = "" if self.signed_in_by else ('<p class="muted">This Nova signs people in itself, so the list gives nobody anything '
                                             'here. It is used where a gateway signs people in.</p>')
        if owner and self.signed_in_by:
            seen = "".join(f'<option value="{e(g)}"></option>' for g in hub.sign_in_groups_seen())
            waits = hub.policy_pending("sign_in", hub.SIGN_IN_GROUPS)   # a new proposal replaces it: it starts from it
            start = waits["payload"]["map"] if waits else now
            rows = kept if kept is not None else [*start.items()]
            waiting = '<p class="muted">This starts from what waits for approval, and replaces it.</p>' if waits else ""
            form = (f'<form method="post" action="/settings/sign-in-groups" class="settings stack" style="max-width:760px">'
                    f'<h2>Change the list</h2>{waiting}<p class="muted no-script">Empty a name to take its row away. A new one is added below, '
                    f'one each time.</p>{self._sign_in_rows(rows)}'
                    f'<datalist id="groups-seen">{seen}</datalist>{NOTE}<div class="filters"><button class="primary">Propose the '
                    f'change</button></div></form>')
        body = (f'{self._flash(error, done, req)}<p class="muted">People are in groups where they sign in. This list says what '
                f'each of those gives them here, from their next visit; one that is not on it gives nothing. Who leaves a group '
                f'there loses here what only it gave. Groups given to someone on their own page stay.</p>{self._view_only(me)}'
                f'{self._waiting(req, "sign_in")}'
                + (f'<table class="kv"><tr>{"".join(f"<th>{e(s.label)}</th>" for s in settings_fields.SIGN_IN_GROUPS)}</tr>{table}</table>' if now
                   else '<p>No group gives anything yet.</p>') + form)
        return self.layout(req, "Groups from signing in", body, crumbs=[("/settings", "Settings"), (None, "Groups from signing in")])

    def post_sign_in_groups(self, req):
        f, hub = self.form(req), self.hub
        rows = []
        for i in sorted(int(k[6:]) for k in f if re.fullmatch(r"group-\d{1,4}", k)):   # (a row taken out leaves its number unused)
            name = str(f.get(f"group-{i}", "")).strip()
            if name:
                rows.append((name, self._many(f, f"gives-{i}")))
        try:
            wanted = {}
            for name, gives in rows:
                if name in wanted:
                    raise Invalid(f"{name} is listed twice")
                wanted[name] = gives
            hub.propose_sign_in_groups(req["me"], wanted, str(f.get("note", "")))
        except Invalid as exc:
            self._render(req, self.page_sign_in_groups, error=str(exc), kept=rows)
        return self.page_sign_in_groups(req, done=f"Proposed. {self.hub.approver_of(RULES, True)} approves it.")

    # ------------------------------------------------------------------------------------------ where the data goes
    def _server_words(self) -> str:
        why = getattr(self.hub.models, "not_hosted", lambda n: None)("anthropic")
        if why and "not allowed on this server" in why:
            return ("This server does not allow models hosted outside: whoever looks after the server switches them on "
                    "before any listed here can be used.")
        return "This server allows models hosted outside, for the agents listed here."

    def page_data_location(self, req, error: str = "", done: str = "", kept: dict | None = None):
        me, hub = req["me"], self.hub
        kept = kept or {}
        owner = self._owner(me)
        org = hub.organization
        # the law
        has = settings_fields.by_key(settings_fields.DATA_LOCATION)
        laws = [has[k] for k in hub.ORGANIZATION_PROPOSED]
        law = "".join(f'<div class="field"><label>{e(s.label)}<input name="{s.key}" id="{s.id}" maxlength="200" '
                      f'value="{e(kept.get(s.key, org.get(s.key) or ""))}"></label></div>' for s in laws)
        law_form = (f'<form method="post" action="/settings/data-location/law" class="card settings stack" '
                    f'style="max-width:760px"><h2>The law the organization works under</h2><p class="muted">Shown on its pages '
                    f'and to anyone who asks where its data goes.</p>{law}{NOTE}<div class="filters"><button '
                    f'class="primary">Propose the change</button></div></form>' if owner else "")
        at = lambda s: "" if owner else f' id="{s.id}"'  # noqa: E731 - (an owner's is in the form)
        law_now = "".join(f'<tr{at(s)}><th scope="row">{e(s.label)}</th>'
                          f'<td>{e(str(org.get(s.key) or "") or "nothing")}</td></tr>' for s in laws)
        # models off the premises
        agents = [m for m in hub.members("agent") if m["status"] == "active"]
        choices = hosted_choices(hub) if owner and agents else []
        listed, unlisted = [], []
        stopped = sorted(hub.hosted_stopped())
        for m in agents:
            gone = hub.model_unlisted(m)
            if gone:
                unlisted.append(f'<div class="error" role="status">{e(gone)}</div>')
            for spec, what in sorted(hub.hosted_models(m["id"]).items()):
                mine = hub.db.hosted_listings.get(f"{m['id']}|{spec}")
                overlay = hub.pack_listed(m["id"], spec)
                src = ("changed under Settings" if mine and overlay else "approved under Settings" if mine
                       else "listed by the organization's overlay")
                files = "may be given files" if what.get("files") else "is given no files"
                hidden = f'<input type="hidden" name="agent" value="{e(m["id"])}"><input type="hidden" name="spec" value="{e(spec)}">'
                acts = ""
                if owner:
                    models, some = hosted_field(choices, f"spec-{len(listed)}", exclude=spec, label=has["model_spec"].label)
                    acts = (f'<form method="post" action="/settings/data-location/models" class="inline">{hidden}'
                            f'<input type="hidden" name="files" value="{"" if what.get("files") else "1"}">'
                            f'<button>{"Stop giving it files" if what.get("files") else "Let it be given files"}</button></form> '
                            f'<form method="post" action="/settings/data-location/models" class="inline">{hidden}'
                            f'<input type="hidden" name="stop" value="1"><button class="danger">Stop using it</button></form> '
                            + (f'<form method="post" action="/settings/data-location/models" class="inline">{hidden}'
                               f'<input type="hidden" name="remove" value="1"><button>Use the overlay\'s setting</button></form> '
                               if mine and overlay else "")
                            + f'<details><summary>Replace it with another model</summary>'
                              f'<form method="post" action="/settings/data-location/models" class="stack">'
                              f'<input type="hidden" name="agent" value="{e(m["id"])}">'
                              f'<input type="hidden" name="replaces" value="{e(spec)}">'
                              f'{models}'
                              f'<label class="radio multi"><input type="checkbox" class="opt-input" name="files" value="1"> '
                              f'{e(has["model_files"].label)}</label>{NOTE}'
                              f'<div class="filters"><button class="primary"{"" if some else " disabled"}>Propose the replacement'
                              f'</button></div></form></details>')
                listed.append(f'<tr><th scope="row">{e(m["name"])}</th><td>{e(spec)}</td><td>{e(what.get("provider", ""))}, '
                              f'{e(what.get("region", ""))}</td><td>{e(files)}</td><td>{e(src)}</td><td>{acts}</td></tr>')
        names = {m["id"]: m["name"] for m in agents}
        for lid in stopped:
            agent, _, spec = lid.partition("|")
            was = hub.pack_listed(agent, spec)
            if agent not in names or not was:
                continue
            back = ""
            if owner:
                back = (f'<form method="post" action="/settings/data-location/models" class="inline">'
                        f'<input type="hidden" name="agent" value="{e(agent)}"><input type="hidden" name="spec" value="{e(spec)}">'
                        f'<input type="hidden" name="files" value="{"1" if was.get("files") else ""}">'
                        f'<button>Use it again</button></form>')
            listed.append(f'<tr><th scope="row">{e(names[agent])}</th><td>{e(spec)}</td><td>{e(was.get("provider", ""))}, '
                          f'{e(was.get("region", ""))}</td><td>not used</td><td>stopped here; the overlay lists it</td>'
                          f'<td>{back}</td></tr>')
        agent_opts = "".join(f'<option value="{e(m["id"])}">{e(m["name"])}</option>' for m in agents)
        models, some = hosted_field(choices, "spec-new", current=kept.get("spec", ""), label=has["model_spec"].label, at=has["model_spec"].id)
        add_model = (f'<form method="post" action="/settings/data-location/models" class="card settings stack" '
                     f'style="max-width:760px"><h3>Let an agent use a model off the premises</h3>'
                     f'<p class="muted">What the agent is given goes to the company that runs the model. {e(self._server_words())}</p>'
                     f'<label>{e(has["model_agent"].label)}<select name="agent" id="{has["model_agent"].id}" required>{agent_opts}</select></label>'
                     f'{models}'
                     f'<label class="radio multi"><input type="checkbox" class="opt-input" name="files" id="{has["model_files"].id}" '
                     f'value="1"> {e(has["model_files"].label)}: {e(has["model_files"].help)}</label>{NOTE}'
                     f'<div class="filters"><button class="primary"{"" if some else " disabled"}>Propose it</button></div></form>'
                     if owner and agents else "")
        # internet
        net = getattr(hub.pack, "internet", None) or {}
        allowed = hub.internet_allowed()
        net_form = ""
        if owner and net.get("agents"):
            drops = "".join(f'<label class="radio multi"><input type="checkbox" class="opt-input" name="drop" value="{e(a)}"> '
                            f'{e(a)}</label>' for a in allowed["now"])
            net_form = ('<form method="post" action="/settings/data-location/internet" class="card settings stack" '
                        'style="max-width:760px"><h3>Change the addresses agents may read</h3>'
                        f'<label>{e(has["internet_add"].label)}<input name="add" id="{has["internet_add"].id}" '
                        f'placeholder="python.org, pypi.org"></label>'
                        + (f'<fieldset class="choices options" id="{has["internet_drop"].id}"><legend>{e(has["internet_drop"].label)}'
                           f'</legend>{drops}</fieldset>' if drops else "")
                        + f'{NOTE}<div class="filters"><button class="primary">Propose the change</button></div></form>')
        rows, waits = [], hub.internet_tools_asked() if owner else []
        for i, m in enumerate(agents):
            st = hub.internet_agent(m["id"])
            at = (lambda k: "" if i else f' id="{has[k].id}"')   # the first agent's: where the search opens
            change = ""
            if owner:
                boxes = "".join(f'<label class="radio multi"><input type="checkbox" class="opt-input" name="tool" '
                                f'value="{e(t["name"])}"{" checked" if t["name"] in st["tools"] else ""}> {e(t["label"])}</label>'
                                for t in st["available"])
                boxes += "".join(f'<label class="radio multi"><input type="checkbox" class="opt-input" name="tool" value="{e(t["name"])}"> '
                                 f'{e(t["label"])}: not approved yet, and approved with this change</label>' for t in waits)
                change = (f'<details><summary>Change it</summary><form method="post" '
                          f'action="/settings/data-location/internet-agent" class="stack">'
                          f'<input type="hidden" name="agent" value="{e(m["id"])}">'
                          f'<fieldset class="choices options"{at("internet_tools")}><legend>{e(has["internet_tools"].label)}</legend>'
                          f'{boxes}</fieldset>'
                          f'<label class="radio multi"><input type="checkbox" class="opt-input" name="comments" value="1"'
                          f'{at("internet_comments")}{" checked" if st["comments"] else ""}> {e(has["internet_comments"].label)}</label>'
                          f'{NOTE}<div class="filters"><button class="primary">Propose the change</button></div>'
                          f'</form></details>')
            rows.append(f'<tr><th scope="row">{e(m["name"])}</th>'
                        f'<td>{e(", ".join(t["label"] for t in st["available"] if t["name"] in st["tools"]) or "none")}</td>'
                        f'<td>{"yes" if st["comments"] else ("no" if st["web"] else "any agent answers a mention")}</td>'
                        f'<td>{"changed under Settings" if st["here"] else "the overlay\'s" if st["web"] else ""}</td><td>{change}</td></tr>')
        asked = self._asked_rows(owner)
        net_rows = self._place_rows(owner) + asked + (self._add_forms() if owner else "") + ("<h3>What each agent reads with</h3>" if asked else "") + ((f'<p>An agent with internet access writes nothing in Nova but the draft of a step a person then decides. '
                     f'It reads only through the tools below.</p><div class="tablewrap"><table><thead><tr>'
                     f'<th scope="col">Agent</th><th scope="col">{e(has["internet_tools"].label)}</th>'
                     f'<th scope="col">May answer a mention</th><th scope="col">Set by</th><th scope="col"></th></tr></thead>'
                     f'<tbody>{"".join(rows)}</tbody></table></div>' if agents else "")
                    + (f'<p>They may read: {e(", ".join(allowed["now"])) or "any address their tools reach"}.</p>'
                       if net.get("agents") else '<p class="muted">No agent has internet access.</p>'))
        body = (f'{self._flash(error, done, req)}<p class="muted">Where what the organization keeps may go: the law it works '
                f'under, the models off the premises its agents use, and what agents with internet access may read. A change '
                f'is proposed by one policy owner and approved by another.</p>{self._view_only(me)}'
                f'{self._waiting(req, "setting", "jurisdiction")}{self._waiting(req, "setting", "privacy_law")}'
                f'{self._waiting(req, "setting", "data_residency")}{self._waiting(req, "hosted")}'
                f'{self._waiting(req, "internet")}{self._waiting(req, "overlay")}'
                f'<section class="admin-group"><h2>The law</h2><table class="kv">{law_now}</table></section>{law_form}'
                f'<section class="admin-group"><h2 id="{has["models"].id}">{e(has["models"].label)}</h2>{"".join(unlisted)}'
                f'<p class="muted">{e(self._server_words())}</p>'
                + (f'<div class="tablewrap"><table><thead><tr><th scope="col">Agent</th><th scope="col">Model</th>'
                   f'<th scope="col">Run by</th><th scope="col">Files</th><th scope="col">Listed</th><th scope="col"></th>'
                   f'</tr></thead><tbody>{"".join(listed)}</tbody></table></div>' if listed else
                   '<p>No agent uses a model off the premises.</p>') + f'{add_model}</section>'
                f'<section class="admin-group"><h2 id="{has["internet"].id}">{e(has["internet"].label)}</h2>{net_rows}{net_form}</section>')
        return self.layout(req, "Where data goes", body, crumbs=[("/settings", "Settings"), (None, "Where data goes")])

    def _add_forms(self) -> str:
        """The two things a policy owner adds without a module: a web search and a tool server (``Hub.propose_web_search``,
        ``Hub.propose_tool_server``)."""
        has = settings_fields.by_key(settings_fields.DATA_LOCATION)
        label = lambda key: e(has[key].label)  # noqa: E731
        at = lambda key: f' id="{has[key].id}"'  # noqa: E731
        server = web_access.search_url({"search": {"provider": "searxng"}})
        empty = f"Leave it empty to use the one this server names: {server}" if server else "This server names none, so an address is needed."
        return ('<details class="card settings" style="max-width:760px"><summary>Add a web search</summary>'
                '<form method="post" action="/settings/data-location/add-search" class="stack">'
                f'<label>{label("search_about")}<input name="about"{at("search_about")} maxlength="300" required></label>'
                f'<label>{label("search_url")}<input name="url"{at("search_url")} type="url" placeholder="https://search.example.org">'
                f'<small class="help">{e(empty)}</small></label>{NOTE}'
                '<div class="filters"><button class="primary">Propose the web search</button></div></form></details>'
                '<details class="card settings" style="max-width:760px"><summary>Add a tool server</summary>'
                '<form method="post" action="/settings/data-location/add-server" class="stack">'
                '<p class="muted">An outside server that offers tools (MCP). Only the tools you name here are ever given to an agent. '
                'To change one, add it again under the same name: the old one stays until the new one is approved.</p>'
                f'<label>{label("server_title")}<input name="title"{at("server_title")} maxlength="60" required></label>'
                f'<label>{label("server_url")}<input name="url"{at("server_url")} type="url" placeholder="https://tools.example.org/mcp" required></label>'
                f'<label>{label("server_about")}<input name="about"{at("server_about")} maxlength="300" required></label>'
                f'<label>{label("server_reads")}<textarea name="reads"{at("server_reads")} rows="3"></textarea></label>'
                f'<label>{label("server_writes")}<textarea name="writes"{at("server_writes")} rows="3"></textarea></label>'
                '<p class="muted">No key is typed here. If the server needs one, whoever runs Nova sets it for that host before you '
                f'propose.</p>{NOTE}<div class="filters"><button class="primary">Propose the tool server</button></div></form></details>')

    def _asked_rows(self, owner: bool) -> str:
        """What the modules ask to reach and what was added here, with who asks, where it is and whether the organization approved it (``Hub.internet_asked``)."""
        out, rows = [], self.hub.internet_asked()
        searches = any(x["name"] == web_access.ADDED_SEARCH for x in rows)
        for x in rows:
            other = searches and x["name"] == "search" and x["state"] == "asked"   # a module's search while one added here is in use
            act = "" if not owner or x["state"] == "overlay" or other else (
                f'<details><summary>{"End it" if x["state"] == "approved" else "Approve it"}</summary><form method="post" '
                f'action="/settings/data-location/internet-asked" class="stack"><input type="hidden" name="name" value="{e(x["name"])}">'
                f'<input type="hidden" name="drop" value="{"1" if x["state"] == "approved" else ""}">{NOTE}'
                f'<div class="filters"><button class="primary">Propose {"that no agent uses it" if x["state"] == "approved" else "to approve it"}'
                f'</button></div></form></details>')
            tools = f'<br><span class="muted">Only {e(", ".join(x["spec"]["tools"]))}</span>' if x["spec"] else ""
            at = web_access.reached_at(x["spec"], x.get("url", ""))
            if x["name"] == web_access.ADDED_SEARCH and not x.get("url"):   # its address is the server's, said as it is now
                at += f" ({web_access.search_url({'search': {'provider': 'searxng'}}) or 'it names none now'})"
            added = (x["spec"] or {}).get("added")
            if added is not None:
                reads = [t for t in x["spec"]["tools"] if t not in added["writes"]]
                tools = (f'<br><span class="muted">Only reads: {e(", ".join(reads) or "none")}<br>Changes something there: '
                         f'{e(", ".join(added["writes"]) or "none")}</span>')
                if held := self.hub.tools_held(x["spec"]["id"]):
                    tools += (f'<br><strong>Not used: {e(", ".join(held))}.</strong> <span class="muted">Approved as only reading, but the '
                              'server says it can change something. To use it, add the server again with it in the other list.</span>')
            state = {"asked": "not approved: no agent reaches it", "approved": "approved: agents may be given it, below",
                     "overlay": "the overlay says it itself"}[x["state"]]
            if other:
                state = "not approved: the search added here is the one in use"
            out.append(f'<tr><th scope="row">{e(x["title"])}</th><td>{e(" and ".join(x["by"]))}</td><td>{e(x["about"])}</td>'
                       f'<td>{e(at)}{tools}</td><td>{e(state)}</td><td>{act}</td></tr>')
        return ('<h3 id="modules-ask">Web search and tool servers</h3><div class="tablewrap"><table><thead><tr><th scope="col">What</th>'
                '<th scope="col">Asked for by</th><th scope="col">What is there</th><th scope="col">Reached at</th><th scope="col">Now</th>'
                f'<th scope="col"></th></tr></thead><tbody>{"".join(out)}</tbody></table></div>') if out else ""

    def _place_rows(self, owner: bool) -> str:
        """What the actions ask to fetch, and whether the organization approved it (``Hub.places_asked``)."""
        out = []
        for x in self.hub.places_asked():
            on = x["state"] == "approved"
            act = "" if not owner else (
                f'<details><summary>{"End it" if on else "Approve it"}</summary><form method="post" action="/settings/data-location/internet-asked" '
                f'class="stack"><input type="hidden" name="name" value="{e(x["name"])}"><input type="hidden" name="drop" value="{"1" if on else ""}">{NOTE}'
                f'<div class="filters"><button class="primary">Propose {"that it is not fetched" if on else "to approve it"}</button></div></form></details>')
            out.append(f'<tr><th scope="row">{e(x["title"])}</th><td>{e(x["said"].partition(": ")[2])}</td>'
                       f'<td>{"approved: the action may fetch it" if on else "not approved: the action cannot fetch it"}</td><td>{act}</td></tr>')
        off = "" if web_access.server_allows() else ('<p class="muted">This server does not reach the internet: no action fetches anything, whatever is '
                                                     'approved here, until whoever looks after the server switches it on.</p>')
        return (f'<h3 id="actions-fetch">What actions ask to fetch</h3>{off if out else ""}<div class="tablewrap"><table><thead><tr><th scope="col">Action and place</th>'
                '<th scope="col">Address, and why</th><th scope="col">Now</th><th scope="col"></th></tr></thead>'
                f'<tbody>{"".join(out)}</tbody></table></div>') if out else ""

    def post_data_location(self, req, what: str):
        f, hub, me = self.form(req), self.hub, req["me"]
        kept = {k: str(f.get(k, "")) for k in ("jurisdiction", "privacy_law", "data_residency", "spec")}
        note = str(f.get("note", ""))
        try:
            if what == "law":
                sent = 0
                for k in ("jurisdiction", "privacy_law", "data_residency"):
                    if kept[k].strip() != str(hub.organization.get(k) or "").strip():
                        hub.propose_setting(me, k, {"value": kept[k]}, note)
                        sent += 1
                if not sent:
                    raise Invalid("those are the settings as they are: there is nothing to propose")
            elif what == "models":
                agent, spec, replaces = str(f.get("agent", "")), kept["spec"].strip(), str(f.get("replaces", ""))
                stop, remove = bool(f.get("stop")), bool(f.get("remove"))
                # a row's buttons name the model of that row, listed or stopped here; any other is one the drop-down offers
                of_row = stop or remove or spec in hub.hosted_models(agent) or f"{agent}|{spec}" in hub.hosted_stopped()
                if replaces or not of_row:
                    check_hosted(hub, spec)
                hub.propose_hosted(me, agent, spec, files=bool(f.get("files")), remove=remove, stop=stop, replaces=replaces, note=note)
            elif what == "internet-agent":
                tools = f.get("tool") or []
                hub.propose_internet_agent(me, str(f.get("agent", "")), tools=[tools] if isinstance(tools, str) else list(tools),
                                           comments=bool(f.get("comments")), note=note)
            elif what == "add-search":
                hub.propose_web_search(me, str(f.get("about", "")), url=str(f.get("url", "")), note=note)
            elif what == "add-server":
                lines = lambda k: str(f.get(k, "")).splitlines()
                hub.propose_tool_server(me, str(f.get("title", "")), str(f.get("url", "")), str(f.get("about", "")),
                                        reads=lines("reads"), writes=lines("writes"), note=note)
            elif what == "internet-asked":
                hub.propose_internet_asked(me, str(f.get("name", "")), drop=bool(f.get("drop")), note=note)
            else:
                many = lambda k: [x for x in re_split(f.get(k))]
                hub.propose_internet(me, add=many("add"), drop=many("drop"), note=note)
        except Invalid as exc:
            self._render(req, self.page_data_location, error=str(exc), kept=kept)
        return self.page_data_location(req, done=f"Proposed. {sentence(second(hub.ask_rule(OUTSIDE)[0]))} approves it.")

    # ------------------------------------------------------------------------------------------ Frames
    FRAMES_ARE = ("A Frame is context the organization writes in its Frames registry: its words, what it holds to, who its people "
                  "are. It gives an agent no tool, no access and no record, and Nova's own rules and the step an agent works come "
                  "before it. An agent is given the copy Nova kept when it was approved, whatever becomes of it in the registry.")

    def _frames_to_read(self, me, changes: list[dict]) -> tuple[str, str]:
        """The words a change to a list of Frames brings, whole, for whoever approves it, and the inputs that say (in the form
        that approves) which were on the page. What changed is marked where the Frame was given at another version."""
        if not self.hub.may_read_frames(me):
            return "", ""
        out, read = [], ""
        for c in changes:
            if not c["new"]:
                continue
            if c.get("broken"):
                out.append(f'<div class="error" role="status">{e(c["broken"])}</div>')
                continue
            read += f'<input type="hidden" name="frames_read" value="{e(c["new"]["sha256"])}">'
            diff = (f'<details open><summary>What changed since version {e(c["old"]["version"])}</summary>'
                    f'<pre class="diff">{self._diff(c["diff"])}</pre></details>' if c.get("diff") else "")
            out.append(f'<div class="section"><h3>{e(framesmod.ref_words(c["new"]))}</h3>{self._unseen_words(c)}{diff}'
                       f'<details open><summary>Its whole text, as an agent is given it</summary>'
                       f'<pre class="code">{e(c["text"])}</pre></details></div>')
        return "".join(out), read

    @staticmethod
    def _unseen_words(c: dict) -> str:
        n = c.get("unseen") or 0
        return ("" if not n else f'<p class="error" role="status">Nova took {n:,} character{"" if n == 1 else "s"} out of it that '
                                 f'nobody reading it would have seen.</p>')

    def _frames_state(self) -> str:
        """What Nova knows of the registry, in a line: when it looked last, what it found, and whether it answered."""
        if not framesmod.is_set():
            return '<p class="muted">This Nova has no Frames registry now. The Frames in force are given as they were approved.</p>'
        seen = self.hub.frames_seen()
        if not seen:
            return '<p class="muted">Nova has not looked at the registry yet.</p>'
        when = self._at(seen["at"])
        if seen.get("error"):
            return (f'<p class="error" role="status">Nova looked at the registry on {when}: {e(seen["error"])}. The Frames in force '
                    f'are given as they were approved.</p>')
        n = len(seen.get("frames") or [])
        return f'<p class="muted">Nova looked at the registry on {when}: it may read {n} Frame{"" if n == 1 else "s"} there.</p>'

    def _frames_news(self, me, refs: list[dict], form: bool = False) -> str:
        """Where the registry is ahead of a list, or lists a Frame no more: said, with what changed, and that nothing changes by
        itself. ``form``: with one button that proposes every such version together, since a proposal takes the place of the one
        before it (the organization's list, while no change to it waits; an agent's own is chosen in its form)."""
        out, may, take = [], self.hub.may_read_frames(me), {}
        for n in self.hub.frames_news(refs):
            old = framesmod.ref_words(n["old"])
            if n.get("gone"):
                out.append(f'<div class="section"><h3>{e(n["name"])}</h3><p>The registry no longer lists it to Nova. Agents are '
                           f'still given {e(old)}, as it was approved, until it is taken off the list.</p></div>')
                continue
            words = f'<p>Agents are given {e(old)}, and still are until another version is proposed and approved.</p>'
            c = n.get("change") or {}
            if n.get("error") or c.get("broken"):
                more = f'<p class="error" role="status">It cannot be proposed: {e(n.get("error") or c["broken"])}.</p>'
            else:
                more = (f'{self._unseen_words(c)}<details><summary>What changed since version {e(n["old"]["version"])}</summary>'
                        f'<pre class="diff">{self._diff(c.get("diff") or "")}</pre></details>' if may else "")
                take[n["name"]] = n["version"]
            out.append(f'<div class="section"><h3>The registry has {e(n["name"])} at version {e(n["version"])}</h3>{words}{more}</div>')
        if form and take and not self.hub.policy_waiting("frames"):
            picks = "".join(f'<input type="hidden" name="frame" value="{e(r["name"])}@{e(take.get(r["name"], r["version"]))}">' for r in refs)
            out.append(f'<form method="post" action="/settings/frames/propose" class="filters">{picks}<button>Propose '
                       f'{"version " + e(*take.values()) if len(take) == 1 else "these versions"}</button></form>')
        return "".join(out)

    def _frame_picks(self, now: list[dict], kept: list[str] | None = None) -> str:
        """A list of Frames to choose from, one choice for each Frame: the version given now, the registry's, or none.
        ``kept``: what was chosen in a form that was refused."""
        seen = {f["name"]: f for f in self.hub.frames_seen().get("frames") or []} if framesmod.is_set() else {}
        given = {r["name"]: r["version"] for r in now}
        chosen = given if kept is None else dict(x.partition("@")[::2] for x in kept)
        out = []
        for name in [*given, *(n for n in seen if n not in given)]:
            there, versions = seen.get(name), []
            if name in given:
                versions.append((given[name], "given now"))
            if there and there["version"] != given.get(name):
                versions.append((there["version"], "the registry's version now" if name in given else ""))
            opts = f'<option value=""{"" if chosen.get(name) else " selected"}>Not given</option>' + "".join(
                f'<option value="{e(name)}@{e(v)}"{" selected" if chosen.get(name) == v else ""}>Version {e(v)}'
                f'{" (" + words + ")" if words else ""}</option>' for v, words in versions)
            said = there["description"] if there and there["description"] else ""
            about, mark = (f'<small class="help">{e(said)}</small>', f' data-pick-about="{e(said)}"') if said else ("", "")
            out.append(f'<div class="field" data-pick-row="{e(name)}"{mark}><label>{e(name)}<select name="frame" id="{settings_fields.frame(name).id}">{opts}</select>'
                       f'</label>{about}</div>')
        if not out:
            return '<p class="muted">The registry lists no Frame Nova may read.</p>'
        return f'<div class="pick-from" data-pick-list="Frames given" data-pick-hint="Search Frames">{"".join(out)}</div>'

    def frame_choices(self, f: dict, now: list[dict]) -> list[str]:
        """The Frames chosen in a form, as ``name@version``: those given now in the order they are given, then the others."""
        got = f.get("frame") or []
        got = [x for x in ([got] if isinstance(got, str) else got) if x]
        order = {r["name"]: i for i, r in enumerate(now)}
        return sorted(got, key=lambda x: order.get(x.partition("@")[0], len(order)))

    def frames_words(self, refs: list[dict]) -> str:
        return ", ".join(framesmod.ref_words(r) for r in refs) or "none"

    def _frames_table(self, me, refs: list[dict]) -> str:
        rows, may = [], self.hub.may_read_frames(me)
        for r in refs:
            at = "" if self._owner(me) else f' id="{settings_fields.frame(r["name"]).id}"'   # (an owner's is in the form)
            try:
                copy = framesmod.kept(self.hub.db, r)
            except framesmod.Broken as exc:
                rows.append(f'<tr{at}><th scope="row">{e(r["name"])}</th><td>{e(r["version"])}</td><td colspan="2"><span '
                            f'class="error">{e(str(exc))}. No agent it is given to is given work until it is approved again or '
                            f'taken off the list.</span></td></tr>')
                continue
            text = (f'<details><summary>Its text</summary><pre class="code">{e(copy["text"])}</pre></details>' if may else "")
            rows.append(f'<tr{at}><th scope="row">{e(r["name"])}</th><td>{e(r["version"])}</td><td>{copy["chars"]:,}</td>'
                        f'<td>{e(copy["description"])}{text}</td></tr>')
        return ('<div class="tablewrap"><table><thead><tr><th scope="col">Frame</th><th scope="col">Version</th>'
                '<th scope="col">Characters</th><th scope="col">What it is</th></tr></thead><tbody>'
                + "".join(rows) + '</tbody></table></div>')

    def page_frames(self, req, error: str = "", done: str = "", kept: list | None = None):
        me, hub = req["me"], self.hub
        if not hub.frames_offered():
            raise NotFound("this Nova has no Frames registry")
        now, owner = hub.frames_for_all(), self._owner(me)
        look = ('<form method="post" action="/settings/frames/look" class="filters"><button>Look at the registry now</button></form>'
                if framesmod.is_set() and hub.may_read_frames(me) else "")
        own = [m for m in hub.members("agent") if (m["profile"] or {}).get("frames")]
        def behind(m) -> str:
            said = [f'the registry {"no longer lists " + n["name"] if n.get("gone") else "has " + n["name"] + " at version " + n["version"]}'
                    for n in hub.frames_news(m["profile"]["frames"])]
            return f'<div class="muted small">{e("; ".join(said))}: see its page</div>' if said else ""
        rows = "".join(f'<tr><th scope="row"><a href="{e(self.member_href(m))}">{e(m["name"])}</a></th>'
                       f'<td>{e(self.frames_words(m["profile"]["frames"]))}{behind(m)}</td></tr>' for m in own)
        form = (f'<form method="post" action="/settings/frames/propose" class="card settings stack" style="max-width:760px">'
                f'<h3>Change what every agent is given</h3>{self._frame_picks(now, kept)}{NOTE}'
                f'<div class="filters"><button class="primary">Propose the change</button></div></form>' if owner else "")
        body = (f'{self._flash(error, done, req)}<p class="muted">{e(self.FRAMES_ARE)}</p>{self._view_only(me)}'
                f'{self._frames_state()}{look}{self._waiting(req, "frames")}'
                f'<section class="admin-group"><h2>Every agent is given</h2>'
                + self._frames_news(me, now, form=owner)
                + (self._frames_table(me, now) if now else '<p>No Frame is given to every agent.</p>')
                + f'<p class="muted">In all, an agent is given at most {framesmod.MAX_ALL:,} characters of Frames, and one Frame '
                  f'is at most {framesmod.MAX_FRAME:,}. Taking one away is approved too: it may hold a limit.</p>{form}</section>'
                f'<section class="admin-group"><h2>And some agents are given more</h2>'
                + (f'<div class="tablewrap"><table><thead><tr><th scope="col">Agent</th><th scope="col">Its own Frames</th></tr>'
                   f'</thead><tbody>{rows}</tbody></table></div>' if rows else '<p>No agent has Frames of its own.</p>')
                + '<p class="muted">An agent\'s own Frames are chosen on its page. A Frame on both lists is given once: where the two '
                  'name different versions, the agent is given the one on its own list.</p></section>')
        return self.layout(req, "Frames", body, crumbs=[("/settings", "Settings"), (None, "Frames")])

    def post_frames(self, req, verb: str):
        f, hub, me = self.form(req), self.hub, req["me"]
        if not hub.frames_offered():
            raise NotFound("this Nova has no Frames registry")
        if verb == "look":
            hub.look_at_frames(me)
            return self.page_frames(req)
        wanted = self.frame_choices(f, hub.frames_for_all())
        try:
            hub.propose_frames(me, wanted, str(f.get("note", "")))
        except Invalid as exc:
            self._render(req, self.page_frames, error=str(exc), kept=wanted)
        return self.page_frames(req, done=f"Proposed. {sentence(second(hub.ask_rule(AGENTS)[0]))} reads the text and approves it.")


def re_split(v) -> list[str]:
    import re
    items = v if isinstance(v, list) else [v or ""]
    return [x.strip() for item in items for x in re.split(r"[,\s]+", str(item)) if x.strip()]
