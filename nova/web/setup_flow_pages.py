"""Setup's workflow on the pages (``nova/setup_flow.py``): what a reader may do with a version that waits, in one place for every kind of
definition; the workflow itself, in words; its editor, a button for each thing that can be changed and none for what can't; and, for the
organization's owner, putting it back at once.

The editor keeps a draft (``nova/definition_drafts.py``) with every button, so nothing of it is lost and nothing of it holds until it is
sent and approved, through the workflow as it stands. It works without the script."""

from __future__ import annotations

import re
from html import escape as e

from .. import gates, learn, remarks, schema, setup_flow
from ..setup_flow import ALWAYS, ASKS, DRAFT, FLOW, IN_FORCE, KIND, RETIRED
from ..workflows import DefinitionError

PAGE = f"/define/setup/{FLOW}"
HELP = ('<li><code>"state"</code>: a list, each with its <code>id</code> and its <code>label</code>, in the order they are shown. '
        '<code>draft</code>, <code>in-force</code> and <code>retired</code> are always there.</li>'
        '<li><code>"move"</code>: a list, each with <code>from</code>, <code>to</code> and <code>label</code>, and, where you like, '
        '<code>groups</code> (who makes it), <code>"comment": true</code>, <code>"sign": true</code> and <code>gates</code>.</li>'
        '<li>There is always a way into force, signed by a second policy owner, or by the organization\'s owner alone with a reason. '
        'There are no automations, actions, code, agents or schedules in it.</li>')


class SetupFlowPages:
    """Mixed into the web App."""

    def setup_flow_routes(self, R):
        R("POST", r"/define/setup/change", self.post_setup_flow_change)
        R("POST", r"/define/setup/restore", self.post_setup_flow_restore)
        R("POST", r"/define/move/(?P<kind>[a-z]+)/(?P<did>[\w-]+)/(?P<ver>\d{1,9})", self.post_version_move)

    # ------------------------------------------------------------------------------------------ deciding on a version that waits
    def decision(self, me: dict, kind: str, v: dict, at: str, stopped: str | None = None, more: str = "") -> str:
        """What this reader may do with a version that waits: approve it, move it on, send it back or take it back; or, for whoever approves,
        why not. ``at``: the address its approval is posted under; ``stopped``: why nobody may approve it now, where that is known;
        ``more``: what else the approval's form sends."""
        hub, flow, did = self.hub, self.hub.setup_flow(), v[self.hub.KINDS[kind][1]]
        owner, by_flow = me["kind"] == "person" and hub.is_policy_owner(me), hub._by_setup_flow(kind)
        here = hub.setup_stage_of(v)
        asks = lambda to: by_flow and (flow.move(here, to) or {}).get("comment")   # noqa: E731
        out = [f'<p class="muted">It waits in {e(flow.label(here))}.</p>'] if by_flow and len(flow.between) > 1 else []
        no, kept = hub.approval_refusal(me, v), hub.approve_refusal(me, kind, v)
        if not kept and v.get("takers"):   # (the lists proposed with it are approved with it, by the rule of the lists too)
            kept = hub.policy_ask_refusal(me, "access")
        if stopped is None and (newer := hub.stale_by(v)) is not None:
            stopped = self._stale_note(newer)
        said, hidden = self.records_asked(kind, v)
        stopped = stopped if stopped is not None else said or None
        hidden += more
        if stopped is not None:
            out.append(stopped)
        elif owner and kept:
            out.append(f'<p class="muted">You may not approve this: {e(kept)}.</p>')
        elif owner and not no:
            out.append(f'<form method="post" action="{at}/approve" class="inline">{hidden}{self._why_field("comment", "Why you approve it", True) if asks(IN_FORCE) else ""}'
                       f'<button class="primary">Approve and sign</button></form>')
        elif owner and hub.may_approve_alone(me, no):
            out.append(self._alone_form(me, f"{at}/approve", hidden))
        may_approve = any(f'action="{at}/approve"' in x for x in out)
        for m in hub.onward(me, kind, v):
            out.append(f'<form method="post" action="/define/move/{e(kind)}/{e(did)}/{v["version"]}" class="inline"><input type="hidden" name="to" value="{e(m["to"])}">'
                       f'{self._why_field("comment", "Why", True) if m["comment"] else ""}<button class="secondary">{e(m["label"])}</button></form>')
        if v["author"] == me["id"] or me["kind"] == "person" and not hub.decline_refusal(me, kind, v):
            mine = v["author"] == me["id"]
            out.append(f'<form method="post" action="{at}/withdraw" class="inline">{self._why_field("reason", "Why", bool(asks(DRAFT)) and not mine)}'
                       f'<button class="secondary">{"Withdraw" if mine else "Decline"}</button></form>')
        if may_approve:   # the last of them: "Learn this" comes after what is pressed
            out.append(self.learn_link(me, learn.APPROVAL, re.sub(r"/\d+$", "", at)))
        return "".join(out)

    @staticmethod
    def _why_field(name: str, words: str, required: bool) -> str:
        return f'<label>{e(words)}{" *" if required else ""} <input name="{name}"{" required" if required else ""}></label> '

    def post_version_move(self, req, kind, did, ver):
        """A version that waits is moved on, to another state in which somebody looks at it."""
        from ..hub import NotFound
        hub, f = self.hub, self.form(req)
        if kind not in hub.KINDS:
            raise NotFound(f"there is no kind of definition {kind!r}")
        hub.move_version(req["me"], kind, did, int(ver), str(f.get("to") or ""), str(f.get("comment") or ""))
        row = hub.db[hub.KINDS[kind][0]].get(f"{did}@{int(ver)}")
        raise self._redirect(f"/define/together/{row['together']}" if row.get("together") else f"{self._page_of(kind, did)}#v{int(ver)}")

    # ------------------------------------------------------------------------------------------ what it says
    def flow_said(self, flow: setup_flow.Flow, under: str = "h3") -> str:
        """The workflow in words: each state, and the moves out of it with who makes them and what they ask."""
        rows = ""
        for s in flow.states:
            moves = "".join(f'<li><b>{e(m["label"])}</b> to {e(flow.label(m["to"]))}: {e(setup_flow.move_words(self.hub, flow, m))}</li>' for m in flow.out_of(s["id"]))
            rows += f'<tr><th scope="row">{e(s["label"])}</th><td>{f"<ul>{moves}</ul>" if moves else "<span class=muted>no move</span>"}</td></tr>'
        return (f'<div class="tablewrap"><table class="setup-flow"><thead><tr><th scope="col">State</th><th scope="col">Moves out of it</th></tr></thead>'
                f'<tbody>{rows}</tbody></table></div>')

    def flow_text_said(self, source: str) -> str:
        """The same of a text that may not read: then its problems are said where it is checked."""
        try:
            return self.flow_said(setup_flow.parse(source))
        except DefinitionError:
            return ""

    # ------------------------------------------------------------------------------------------ changing it
    def _flow_now(self, fid: str) -> setup_flow.Flow:
        return self.hub.setup_flow() if fid == FLOW else self.hub.ask_flow(fid)

    def page_setup_flow_edit(self, req, fid: str = FLOW):
        """The editor: the reader's own draft, else what is in force, with a button for each thing that can be changed."""
        me, hub = req["me"], self.hub
        name, page = setup_flow.name_of(fid), f"/define/setup/{fid}"
        mine = next(iter(hub.drafts(KIND, fid, me["id"])), None)
        if begun := self._begun(req, KIND, fid):   # somebody else's draft: this reader's begins as it stands, and then they change it
            theirs = hub.db[hub.KINDS[KIND][0]].get(f"{fid}@{begun}")
            body = (f'{self._draft_said(me, KIND, fid, begun)}{self.flow_text_said(theirs["source"])}<form method="post" action="/define/setup/change">'
                    f'<input type="hidden" name="op" value="begin"><input type="hidden" name="flow" value="{e(fid)}">{self._begun_field(begun)}<button class="primary">Begin your own from it</button></form>')
            return self.layout(req, f"Propose a change: {name}", body, crumbs=[(page, name)])
        doc = remarks.raw(mine["source"] if mine else self._flow_now(fid).source or setup_flow.shipped(fid))
        states, moves = (doc.get(k) if isinstance(doc.get(k), list) else [] for k in ("state", "move"))
        words = {s.get("id"): str(s.get("label") or s.get("id")) for s in states if isinstance(s, dict)}
        if fid != FLOW:   # one move between two states: what is changed is that move
            title, about = ASKS[fid]
            body = (f'<p class="muted">{e(title)}: who approves {e(about)}. It has one move. What you change here is kept as your draft, and '
                    'holds once it is sent and approved, by Setup\'s workflow.</p>'
                    f'{self._flow_draft(me, mine, fid)}<section class="section"><h2>Moves</h2>'
                    f'{"".join(self._move_card(m, words, fid) for m in moves if m.get("from") in words and m.get("to") in words)}</section>'
                    f'<p><a href="{page}/edit?as=json">Edit it as text</a></p>')
            return self.layout(req, f"Propose a change: {name}", body, crumbs=[(page, name)])
        body = ('<p class="muted">Everything in Setup goes from a draft into force by this workflow, changes of it too: what you change here is kept as '
                'your draft, and holds once it is sent and approved. One approval, signed, is always asked. Whether it takes a second person '
                'is said by the moves that approve and retire.</p>'
                f'{self._flow_draft(me, mine, fid)}<section class="section"><h2>States</h2>{"".join(self._state_card(s, i, states, words) for i, s in enumerate(states))}'
                f'{self._add_state(states, words)}</section><section class="section"><h2>Moves</h2>'
                f'{"".join(self._move_card(m, words) for m in moves if m.get("from") in words and m.get("to") in words)}{self._add_move(words)}</section>'
                f'<p><a href="{PAGE}/edit?as=json">Edit it as text</a></p>')
        return self.layout(req, "Propose a change: Setup's workflow", body, crumbs=[(PAGE, "Setup's workflow")])

    def _flow_draft(self, me: dict, mine: dict | None, fid: str) -> str:
        """The draft being written: what is still wrong with it, and sending or dropping it."""
        if mine is None:
            return ""
        try:
            flow = self.hub.check_definition(KIND, mine["source"])
            wrong, now = [], setup_flow.changes(self.hub, self._flow_now(fid), flow)
        except DefinitionError as exc:
            wrong, now = exc.problems, []
        said = ('<div class="flash error" role="alert"><p>It can\'t be sent yet:</p><ul>' + "".join(f"<li>{e(p)}</li>" for p in wrong) + "</ul></div>") if wrong else \
            ("<ul>" + "".join(f"<li>{e(n)}</li>" for n in now) + "</ul>" if now else '<p class="muted">It says what is in force.</p>')
        send = "" if wrong or not now else (f'<form method="post" action="/define/setup/{fid}/{mine["version"]}/send"><label>What changes, and why * '
                                            f'<input name="note" value="{e(mine["note"])}" required></label> <button class="primary">Send it</button></form>')
        return (f'<section class="card" id="draft" aria-label="Your draft"><h2>Your draft</h2>{self._draft_said(me, KIND, fid)}{said}{send}'
                f'<form method="post" action="/define/setup/{fid}/{mine["version"]}/drop" class="inline"><button class="secondary">Drop it</button></form></section>')

    @staticmethod
    def _op(op: str, inner: str, button: str, cls: str = "secondary", **says: str) -> str:
        """One operation as a form of its own."""
        hidden = "".join(f'<input type="hidden" name="{k.rstrip("_")}" value="{e(v)}">' for k, v in says.items())
        return f'<form method="post" action="/define/setup/change" class="inline"><input type="hidden" name="op" value="{op}">{hidden}{inner}<button class="{cls}">{e(button)}</button></form>'

    def _state_card(self, s: dict, i: int, states: list, words: dict) -> str:
        sid, name = str(s.get("id")), words[s.get("id")]
        up = self._op("move_state", "", f"Move {name} up", state=sid, after=str(states[i - 2]["id"]) if i > 1 else "") if i else ""
        down = self._op("move_state", "", f"Move {name} down", state=sid, after=str(states[i + 1]["id"])) if i + 1 < len(states) else ""
        gone = self._op("remove_state", "", f"Remove {name}", state=sid) if sid not in ALWAYS else '<span class="muted">always there</span>'
        return (f'<div class="card" id="state-{e(sid)}"><h3>{e(name)}</h3><div class="filters">'
                + self._op("rename_state", f'<label>Name <input name="label" value="{e(name)}" required maxlength="60"></label> ', "Rename", state=sid)
                + f"{up}{down}{gone}</div></div>")

    def _add_state(self, states: list, words: dict) -> str:
        after = "".join(f'<option value="{e(k)}"{" selected" if k == DRAFT else ""}>{e(v)}</option>' for k, v in words.items())
        return '<div class="card"><h3>Add a state</h3>' + self._op(
            "add_state", f'<label>Name * <input name="label" required maxlength="60"></label> <label>After <select name="after">{after}</select></label> ', "Add") + "</div>"

    def _add_move(self, words: dict) -> str:
        pick = lambda name, but: (f'<label>{"From" if name == "from" else "To"} <select name="{name}">'   # noqa: E731
                                  + "".join(f'<option value="{e(k)}">{e(v)}</option>' for k, v in words.items() if k not in but) + "</select></label> ")
        return ('<div class="card"><h3>Add a move</h3>'
                + self._op("add_move", f'{pick("from", ())}{pick("to", ())}<label>What it is called * <input name="label" required maxlength="60"></label> ', "Add") + "</div>")

    def _move_card(self, m: dict, words: dict, fid: str = FLOW) -> str:
        """A move: its name, who makes it, what it asks; and taking it out."""
        frm, to = str(m["from"]), str(m["to"])
        named, has = set(m.get("groups") or []), [x for x in m.get("gates") or [] if isinstance(x, dict)]
        groups = "".join(f'<label class="check"><input type="checkbox" name="group.{e(g)}"{" checked" if g in named else ""}> {e(n)}</label>'
                         for g, n in self.hub.group_names().items())
        two, alone = setup_flow.rule(m)
        signed = f'<p class="muted">It is always signed{", by a second person" if two else ""}.</p><input type="hidden" name="sign" value="1">' if to in (IN_FORCE, RETIRED) else \
            f'<label class="check"><input type="checkbox" name="sign" value="1"{" checked" if m.get("sign") else ""}> Whoever makes it signs</label>'
        offered = self._gates_offered(frm, to, fid)
        rest = setup_flow.asked_of(has)
        if to in (IN_FORCE, RETIRED):   # the two that say who approves are a box each
            rest = [x for x in rest if x != setup_flow.SECOND]
        if all(x.get("gate") in offered and len(x) == 1 + (x.get("gate") == "not-earlier") for x in rest):
            on = {x["gate"] for x in rest} | ({"not-earlier"} if two and to in (IN_FORCE, RETIRED) else set()) | ({"owner-alone"} if alone else set())
            asks = "".join(f'<label class="check"><input type="checkbox" name="gate.{e(g)}"{" checked" if g in on else ""}> {e(w)}</label>' for g, w in offered.items())
            asks = f'<input type="hidden" name="gates" value="1"><fieldset><legend>It is made only if</legend>{asks}</fieldset>' if asks else ""
        else:
            asks = f'<p class="muted">It is made only if {e(" and ".join(setup_flow.gate_words(self.hub, has)))}. This is changed in the text.</p>'
        inner = (f'<label>Name <input name="label" value="{e(str(m.get("label") or words[m["to"]]))}" required maxlength="60"></label>'
                 f'<fieldset><legend>Who makes it</legend>{groups}<p class="muted">None: whoever may do it today.</p></fieldset>'
                 + (f'<label class="check"><input type="checkbox" name="comment" value="1"{" checked" if m.get("comment") else ""}> It asks for a comment</label>'
                    if fid == FLOW else "") + f'{signed}{asks}')
        name = f'{m.get("label") or words[m["to"]]}: {words[m["from"]]} to {words[m["to"]]}'
        return (f'<details class="card" id="move-{e(frm)}-{e(to)}"><summary>{e(name)}</summary>'
                f'<form method="post" action="/define/setup/change"><input type="hidden" name="flow" value="{e(fid)}"><input type="hidden" name="op" value="set_move"><input type="hidden" name="from" value="{e(frm)}">'
                f'<input type="hidden" name="to" value="{e(to)}">{inner}<button>Keep it so</button></form>'
                + (self._op("remove_move", "", f"Remove this move: {name}", from_=frm, to=to) if fid == FLOW else "") + "</details>")

    def _gates_offered(self, frm: str, to: str, fid: str = FLOW) -> dict[str, str]:
        """The gates of the library that a move may name here, each in words; where a move approves or retires, the two that say who."""
        if to in (IN_FORCE, RETIRED):
            out = {"not-earlier": setup_flow.SECOND_WORDS, "owner-alone": setup_flow.ALONE_WORDS}
        else:
            out = {"not-earlier": "whoever makes it did not write it"} if frm not in ALWAYS else {}
        return {**out, **{g.id: g.title for g in self.hub.gates_now().values()
                          if g.id not in gates.stock() and not self.hub._setup_gate_problems({"gates": [{"gate": g.id}]}, fid)}}

    def post_setup_flow_change(self, req):
        """One of the editor's buttons: made on the reader's own draft, or on what is in force, and kept as their draft."""
        from ..hub import Invalid
        hub, me, f = self.hub, req["me"], self.form(req)
        said = {k: str(v[0] if isinstance(v, list) else v) for k, v in f.items()}
        fid = said.pop("flow", FLOW)
        if fid != FLOW and fid not in ASKS:
            raise Invalid(f"there is no workflow of Setup called {fid!r}")
        page = f"/define/setup/{fid}"
        op, says = said.pop("op", ""), {k: v for k, v in said.items() if k in ("state", "label", "after", "from", "to")}
        if op == "set_move":
            says.update(groups=[k[6:] for k in said if k.startswith("group.")], comment="comment" in said, sign="sign" in said)
            if "gates" in said:
                on = [k[5:] for k in said if k.startswith("gate.")]
                says["gates"] = [{"gate": g, **({"wrote": True} if g == "not-earlier" else {})} for g in on if g != "owner-alone"]
                if "owner-alone" in on and "not-earlier" in on:   # the owner stands in only where a second person is asked
                    says["gates"] = [setup_flow.EXCUSED, *(x for x in says["gates"] if x != setup_flow.SECOND)]
        mine, begun = next(iter(hub.drafts(KIND, fid, me["id"])), None), self._begun(req, KIND, fid)
        if op == "begin" and begun and not mine:
            theirs = next((v for v in hub.drafts(KIND, fid) if v["version"] == begun), None)
            if theirs is None:
                raise Invalid("that draft is no longer being written")
            hub.keep_draft(me, KIND, theirs["source"], "", begun_from=begun)
            raise self._redirect(f"{page}/edit")
        try:
            source = setup_flow.changed(mine["source"] if mine else self._flow_now(fid).source or setup_flow.shipped(fid), op, says)
        except setup_flow.NotDone as exc:
            raise Invalid(str(exc)) from None
        hub.keep_draft(me, KIND, source, mine["note"] if mine else "", version=mine and mine["version"])
        raise self._redirect(f"{page}/edit")

    # ------------------------------------------------------------------------------------------ putting it back at once
    def restore_section(self, me: dict) -> str:
        """For the organization's owner: the workflow as Nova came with it, or as it was before, in force at once. It is what helps when nobody
        can go the workflow in force any more."""
        hub = self.hub
        if not hub.may_approve_alone(me, "x"):
            return ""
        force = hub._active_row(KIND, FLOW)
        rows = [r for r in hub.definition_versions(KIND, FLOW) if r.get("approved_at") and r["status"] != "active"
                and not (force and remarks.same_meaning(r["source"], force["source"]))]
        shipped = [] if force and remarks.same_meaning(force["source"], setup_flow.SHIPPED) else [("", "the one Nova came with")]
        picks = [*shipped, *((str(r["version"]), f"version {r['version']}" + (f": {r['note']}" if r.get("note") else "")) for r in rows)]
        if not picks:
            return ""
        options = "".join(f'<option value="{e(k)}">{e(schema.sentence(w))}</option>' for k, w in picks)
        return ('<div class="section" id="restore"><h2>Put it back</h2><p class="muted">Another one is in force at once for everything in Setup, by your word alone, '
                'whatever the one in force asks. It is for when that one doesn\'t work: any other change is proposed. It is on the track, with your reason.</p>'
                + self._alone_form(me, "/define/setup/restore", f'<label>Which <select name="version">{options}</select></label>', label="Put it in force now") + "</div>")

    def post_setup_flow_restore(self, req):
        from ..hub import Denied
        f = self.form(req)
        reason = self._alone_reason(req, f)
        if not reason:
            raise Denied("say why you put it back")
        version = str(f.get("version") or "")
        self.hub.restore_setup_flow(req["me"], reason, int(version) if version.isdecimal() else None)
        raise self._redirect(PAGE)
