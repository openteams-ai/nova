"""Settings pages for what is decided beyond record types: the law the organization works under, the settings its overlay declares, the models off the premises an agent may use (and read files
on) and the addresses agents with internet access may read.

Every change here is a proposal. One policy owner proposes it; another reads what it does, in words, and approves it, signed
(``nova/policy.py``). Anyone signed in may read the pages; only a policy owner proposes."""

from __future__ import annotations

import html

from ..hub import Invalid, NotFound

e = html.escape

NOTE = '<label>What changes, and why<input name="note" maxlength="300" placeholder="a line for the one who approves it"></label>'


class PolicyPages:
    """Mixed into the web App."""

    def policy_routes(self, R):
        R("GET", r"/settings/data-location", self.page_data_location)
        R("POST", r"/settings/data-location/(?P<what>law|models|internet|internet-agent)", self.post_data_location)
        R("GET", r"/settings/declared/(?P<key>[a-z][a-z0-9_]*)", self.page_declared)
        R("POST", r"/settings/declared/(?P<key>[a-z][a-z0-9_]*)", self.post_declared)
        R("POST", r"/settings/policy/(?P<verb>approve|withdraw)", self.post_policy_verb)

    # ------------------------------------------------------------------------------------------ shared
    def _owner(self, me) -> bool:
        return bool(me and me.get("kind") == "person" and self.hub.is_policy_owner(me))

    # what an approval, a decline or a withdrawal says on the page it goes back to (``?done=`` on the address)
    DONE_WORDS = {"approved": "Approved and signed. It is in force now.", "declined": "Declined. Nothing changed.",
                  "withdrawn": "Withdrawn. Nothing changed."}

    def _flash(self, error: str = "", done: str = "", req=None) -> str:
        done = done or (self.DONE_WORDS.get(req["query"].get("done", "")) if req else "") or ""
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
            refused = "" if mine else hub.approval_refusal(me, r)   # the same check as the approval itself
            buttons = ""
            if self._owner(me):
                hidden = (f'<input type="hidden" name="kind" value="{e(r["kind"])}"><input type="hidden" name="key" '
                          f'value="{e(r["key"])}"><input type="hidden" name="version" value="{r["version"]}">')
                if not refused and not mine:
                    buttons += (f'<form method="post" action="/settings/policy/approve" class="inline">{hidden}'
                                f'<button class="primary">Approve and sign</button></form> ')
                elif hub.may_approve_alone(me, refused or ("you proposed it" if mine else "")):
                    buttons += self._alone_form(me, "/settings/policy/approve", hidden)
                buttons += (f'<form method="post" action="/settings/policy/withdraw" class="inline">{hidden}'
                            f'<button>{"Withdraw it" if mine else "Decline it"}</button></form>')
            note = f'<p class="muted">{e(r["note"])}</p>' if r.get("note") else ""
            who = ("You proposed it: another policy owner approves it." if mine else
                   f"{refused[:1].upper()}{refused[1:]}." if refused and self._owner(me) else
                   f"Proposed by {e(self.member_name(r['author']))}.")
            out.append(f'<div class="card"><h3>{e(words["title"])}</h3><ul>{lines}</ul>{note}'
                       f'<p class="muted">{who} {e(self._at(r["created_at"]))}</p>{buttons}</div>')
        out.append("</section>")
        return "".join(out)

    def _view_only(self, me) -> str:
        return ("" if self._owner(me) else '<p class="muted">A policy owner proposes changes here; another approves them. '
                                            'You may read what is in force.</p>')

    def post_policy_verb(self, req, verb):
        f, me, hub = self.form(req), req["me"], self.hub
        kind, key, version = str(f.get("kind", "")), str(f.get("key", "")), int(f.get("version") or 0)
        back = hub.policy_href({"kind": kind, "key": key})
        row = hub.db.policy_changes.get(f"{kind}|{key}@{version}") or {}
        if verb == "approve":
            hub.approve_policy(me, kind, key, version, alone=self._alone_reason(req, f))
            said = "approved"
        else:
            hub.withdraw_policy(me, kind, key, version, str(f.get("reason", "")))
            said = "withdrawn" if row.get("author") == me["id"] else "declined"
        from .server import Redirect
        raise Redirect(f"{back}{'&' if '?' in back else '?'}done={said}")

    def _render(self, req, page, status: int = 422, **kw):
        from .server import Rendered
        raise Rendered(status, page(req, **kw))

    def _setting_control(self, f: dict, value) -> str:
        n, kind = f["name"], f["kind"]
        hid = f' aria-describedby="h-{n}"' if f.get("help") else ""
        req = " required" if f.get("required") else ""
        if kind == "yes_no":
            return f'<label class="radio multi"><input type="checkbox" class="opt-input" name="{n}" value="1"{" checked" if value else ""}> {e(f["label"])}</label>'
        if kind == "number":
            lim = "".join(f' {k}="{f[k]}"' for k in ("min", "max") if f.get(k) is not None)
            ctl = f'<input name="{n}" type="number" step="any" value="{e("" if value is None else str(value))}"{lim}{hid}{req}>'
        elif kind == "words":
            ctl = f'<textarea name="{n}" rows="3"{hid}>{e(chr(10).join(str(x) for x in (value or [])))}</textarea>'
        elif kind == "url":
            ctl = f'<input name="{n}" type="url" value="{e("" if value is None else str(value))}" maxlength="300" placeholder="https://"{hid}{req}>'
        elif kind == "person":
            opts = '<option value=""></option>' + self._person_options(value if isinstance(value, str) else None)
            ctl = f'<select name="{n}"{hid}{req}>{opts}</select>'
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
        controls = "".join(self._setting_control(f, (kept or {}).get(f["name"], current.get(f["name"])))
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
        now = hub.organization.get(key)
        now = now if isinstance(now, dict) else {}
        rows = "".join(f'<tr><th scope="row">{e(f["label"])}</th><td>{e(hub._setting_text(now.get(f["name"])) or "nothing")}</td></tr>'
                       for f in g["fields"])
        body = (f'{self._flash(error, done, req)}<p class="muted">{e(g["description"])}</p>{self._view_only(req["me"])}'
                f'{self._waiting(req, "setting", key)}<table class="kv">{rows}</table>'
                + self._declared_form(key, f"/settings/declared/{key}", now, req["me"], kept))
        return self.layout(req, g["label"], body, crumbs=[("/settings", "Settings"), (None, g["label"])])

    def post_declared(self, req, key: str):
        f, hub = self.form(req), self.hub
        g = hub.declared_groups().get(key)
        if g is None:
            raise NotFound("this organization has no such settings")
        given = {x["name"]: ("1" if f.get(x["name"]) else "") if x["kind"] == "yes_no" else f.get(x["name"], "")
                 for x in g["fields"]}
        try:
            hub.propose_setting(req["me"], key, given, str(f.get("note", "")))
        except Invalid as exc:
            self._render(req, self.page_declared, key=key, error=str(exc), kept=given)
        return self.page_declared(req, key, done="Proposed. A second policy owner approves it.")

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
        law = "".join(f'<div class="field"><label>{e(label)}<input name="{k}" maxlength="200" value="{e(kept.get(k, org.get(k) or ""))}">'
                      f'</label></div>' for k, label in (("jurisdiction", "Jurisdiction"), ("privacy_law", "Privacy law"),
                                                         ("data_residency", "Where the data stays")))
        law_form = (f'<form method="post" action="/settings/data-location/law" class="card settings stack" '
                    f'style="max-width:760px"><h2>The law the organization works under</h2><p class="muted">Shown on its pages '
                    f'and to anyone who asks where its data goes.</p>{law}{NOTE}<div class="filters"><button '
                    f'class="primary">Propose the change</button></div></form>' if owner else "")
        law_now = "".join(f'<tr><th scope="row">{e(label)}</th><td>{e(str(org.get(k) or "") or "nothing")}</td></tr>'
                          for k, label in (("jurisdiction", "Jurisdiction"), ("privacy_law", "Privacy law"),
                                           ("data_residency", "Where the data stays")))
        # models off the premises
        agents = [m for m in hub.members("agent") if m["status"] == "active"]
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
                              f'<label>Model<input name="spec" required placeholder="anthropic/claude-opus-5-5"></label>'
                              f'<label class="radio multi"><input type="checkbox" class="opt-input" name="files" value="1"> '
                              f'It may also be given files</label>{NOTE}'
                              f'<div class="filters"><button class="primary">Propose the replacement</button></div></form></details>')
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
        add_model = (f'<form method="post" action="/settings/data-location/models" class="card settings stack" '
                     f'style="max-width:760px"><h3>Let an agent use a model off the premises</h3>'
                     f'<p class="muted">What the agent is given goes to the company that runs the model. {e(self._server_words())}</p>'
                     f'<label>Agent<select name="agent" required>{agent_opts}</select></label>'
                     f'<label>Model<input name="spec" required placeholder="anthropic/claude-opus-5-5" '
                     f'value="{e(kept.get("spec", ""))}"></label>'
                     f'<label class="radio multi"><input type="checkbox" class="opt-input" name="files" value="1"> It may also be '
                     f'given files: their words, pictures and bytes go there too</label>{NOTE}'
                     f'<div class="filters"><button class="primary">Propose it</button></div></form>' if owner and agents else "")
        # internet
        net = getattr(hub.pack, "internet", None) or {}
        allowed = hub.internet_allowed()
        net_form = ""
        if owner and net.get("agents"):
            drops = "".join(f'<label class="radio multi"><input type="checkbox" class="opt-input" name="drop" value="{e(a)}"> '
                            f'{e(a)}</label>' for a in allowed["now"])
            net_form = ('<form method="post" action="/settings/data-location/internet" class="card settings stack" '
                        'style="max-width:760px"><h3>Change the addresses agents may read</h3>'
                        '<label>Add addresses<input name="add" placeholder="python.org, pypi.org"></label>'
                        + (f'<fieldset class="choices options"><legend>Take away</legend>{drops}</fieldset>' if drops else "")
                        + f'{NOTE}<div class="filters"><button class="primary">Propose the change</button></div></form>')
        rows = []
        for m in agents:
            st = hub.internet_agent(m["id"])
            change = ""
            if owner:
                boxes = "".join(f'<label class="radio multi"><input type="checkbox" class="opt-input" name="tool" '
                                f'value="{e(t["name"])}"{" checked" if t["name"] in st["tools"] else ""}> {e(t["label"])}</label>'
                                for t in st["available"])
                change = (f'<details><summary>Change it</summary><form method="post" '
                          f'action="/settings/data-location/internet-agent" class="stack">'
                          f'<input type="hidden" name="agent" value="{e(m["id"])}">'
                          f'<fieldset class="choices options"><legend>May read the internet with</legend>{boxes}</fieldset>'
                          f'<label class="radio multi"><input type="checkbox" class="opt-input" name="comments" value="1"'
                          f'{" checked" if st["comments"] else ""}> May answer a mention of it with a comment</label>'
                          f'{NOTE}<div class="filters"><button class="primary">Propose the change</button></div>'
                          f'</form></details>')
            rows.append(f'<tr><th scope="row">{e(m["name"])}</th>'
                        f'<td>{e(", ".join(t["label"] for t in st["available"] if t["name"] in st["tools"]) or "none")}</td>'
                        f'<td>{"yes" if st["comments"] else ("no" if st["web"] else "any agent answers a mention")}</td>'
                        f'<td>{"changed under Settings" if st["here"] else "the overlay\'s"}</td><td>{change}</td></tr>')
        net_rows = ((f'<p>An agent with internet access writes nothing in Nova but the draft of a step a person then decides. '
                     f'It reads only through the tools below.</p><div class="tablewrap"><table><thead><tr>'
                     f'<th scope="col">Agent</th><th scope="col">May read the internet with</th>'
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
                f'<section class="admin-group"><h2>Models off the premises</h2>{"".join(unlisted)}'
                f'<p class="muted">{e(self._server_words())}</p>'
                + (f'<div class="tablewrap"><table><thead><tr><th scope="col">Agent</th><th scope="col">Model</th>'
                   f'<th scope="col">Run by</th><th scope="col">Files</th><th scope="col">Listed</th><th scope="col"></th>'
                   f'</tr></thead><tbody>{"".join(listed)}</tbody></table></div>' if listed else
                   '<p>No agent uses a model off the premises.</p>') + f'{add_model}</section>'
                f'<section class="admin-group"><h2>Internet access</h2>{net_rows}{net_form}</section>')
        return self.layout(req, "Where data goes", body, crumbs=[("/settings", "Settings"), (None, "Where data goes")])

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
                hub.propose_hosted(me, str(f.get("agent", "")), str(f.get("spec", "")), files=bool(f.get("files")),
                                   remove=bool(f.get("remove")), stop=bool(f.get("stop")),
                                   replaces=str(f.get("replaces", "")), note=note)
            elif what == "internet-agent":
                tools = f.get("tool") or []
                hub.propose_internet_agent(me, str(f.get("agent", "")), tools=[tools] if isinstance(tools, str) else list(tools),
                                           comments=bool(f.get("comments")), note=note)
            else:
                many = lambda k: [x for x in re_split(f.get(k))]
                hub.propose_internet(me, add=many("add"), drop=many("drop"), note=note)
        except Invalid as exc:
            self._render(req, self.page_data_location, error=str(exc), kept=kept)
        return self.page_data_location(req, done="Proposed. A second policy owner approves it.")


def re_split(v) -> list[str]:
    import re
    items = v if isinstance(v, list) else [v or ""]
    return [x.strip() for item in items for x in re.split(r"[,\s]+", str(item)) if x.strip()]
