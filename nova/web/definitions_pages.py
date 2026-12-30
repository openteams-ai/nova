"""Pages for the organization's definitions under change control: record types (fields, lifecycles, signature meanings),
views (boards, lists, dashboards), skills and gates. A manager changes them here, without touching files on the server.

Saving is a proposal; a policy owner who did not write it approves and signs it, after reading what it changes.
Agents may propose (definitions are data, never code); only people approve.
"""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import urllib.parse
from html import escape as e

from .. import actions, approval_rules, blocks, remarks
from .. import schema
from .. import decimals
from .. import gates
from .. import setup_flow
from .. import specifications
from .. import text_files
from .. import type_changes
from .. import view_files
from ..definition_records import type_of
from ..setup_space import SETUP_REF
from ..workflows import DefinitionError
from . import setup_flow_pages
from .draft_pages import DraftPages, Says, as_written
from .picker import Choice, option
from .records_pages import Download, multipart
from .setup_flow_pages import SetupFlowPages

KINDS = {"types": ("type", "Record types", "record type"), "screens": ("screen", "Screens", "screen"),
         "views": ("view", "Views", "view"), "skills": ("skill", "Skills", "skill"), "workflows": ("workflow", "Workflows", "workflow"),
         "gates": ("gate", "Gates", "gate"), "setup": ("setup", "Setup's workflow", "workflow"), "blocks": ("block", "Blocks", "block"), "actions": ("action", "Actions", "action")}
# The pages of a workflow, a block and an action are their own (``/workflows``, ``/blocks``, ``/actions``); here they are
# only retired.
OWN_PAGES = {"workflows": "/workflows", "blocks": "/blocks", "actions": "/actions"}
HELP = {
    "type": ('<li><code>"field"</code>: a list of tables with <code>name</code>, <code>label</code>, <code>type</code> '
             '(text, number, date, datetime, choice, member, reference...), <code>required</code>, <code>choices</code>.</li>'
             '<li><code>"lifecycle"</code>: <code>field</code>, <code>initial</code>, <code>locked</code> (states in which '
             'people change nothing but the state), <code>terminal</code> (states in which the work on a record is '
             'finished), <code>abandoned</code> (where a record goes if the work moving it '
             'is cancelled: a move of its own, with no transition written for it), <code>progress</code> (which column of a '
             'board of several types a state is in: todo, doing or done) and '
             '<code>"transition"</code>, a list with <code>from</code>, <code>to</code>, <code>label</code>, '
             '<code>asks</code> and <code>requires</code> for the moves people make by hand. The moves a type\'s own '
             'workflow makes are that workflow\'s edges, not listed here; <code>"by": "workflow"</code> is for a move no '
             'edge of it makes (another workflow\'s, a signature\'s).</li>'
             '<li><code>"signature"</code>: a list; each has a <code>meaning</code> people sign with, the <code>roles</code> '
             'and <code>states</code> it is allowed in, and <code>moves_to</code> to move the record when signed.</li>'
             '<li><code>"screens"</code>: the screens its records share with other record types, each name and the screen it means: '
             '<code>{"create": "case-intake"}</code>. <code>create</code>, <code>edit</code> and <code>view</code> are its forms and '
             'its page; any other name is yours. <code>"screen"</code>, a list, draws one for this type alone.</li>'),
    "screen": ('<li><code>id</code>, <code>title</code> and <code>summary</code> (what it is for).</li><li><code>"tab"</code>, a list: '
               'each tab has a <code>label</code> and its <code>fields</code>, by name, in the order they are shown. A field is on '
               'one tab.</li><li>It names no record type: a record type that uses it says so in its <code>"screens"</code>, and has '
               'every field the screen shows. A change here shows on all of them.</li>'),
    "view": ('<li><code>id</code>, <code>title</code>, <code>summary</code>, <code>nav</code> (false: “Start work” does not go by what it lists) and '
             '<code>roles</code> (the groups that may see it, and the policy owners: from then on its limit, which is on its page under '
             '“Who may see this…”; leave it out and who may see it stays as it is).</li><li><code>"widget"</code>, a list: <code>kind</code> (count, '
             'table, list, board, chart, line, tree, timeline, calendar, links), <code>source</code> (records, items, runs, signatures), '
             '<code>type</code> (<code>Record</code>: any type), <code>where</code> (a condition over <code>record</code> or '
             '<code>row</code>; <code>under</code> is anywhere under a place), '
             '<code>columns</code>, <code>group_by</code>, <code>sort</code> and <code>descending</code>, '
             '<code>limit</code>, <code>links</code> and <code>grid</code> (<code>{"x": 0, "y": 0, "w": 4, "h": 2}</code> on 12 '
             'columns).</li><li>A number, a bar chart or a line may add up a field: <code>"measure": "sum(amount)"</code> '
             '(or <code>avg</code>, <code>min</code>, <code>max</code>). A line runs along <code>x</code>, a date by '
             '<code>:day</code>, <code>:week</code>, <code>:month</code>, <code>:quarter</code> or <code>:year</code>, with a line per <code>series</code>. '
             'A path may follow one reference (<code>customer.owner</code>).</li>'),
    "skill": ('<li>The first line is <code>---</code>. The settings follow, one to a line as <code>name: value</code>, and another <code>---</code> ends '
              'them. Everything under it is the instructions: what an agent with this skill does, in your own words, as Markdown.</li>'
              '<li>The settings: <code>id</code>; <code>title</code>; <code>organization_rules: false</code> for a skill that the organization\'s own rules '
              'for its agents are not put in front of; and <code>output</code>, the parts of its answer, which is checked like any answer: '
              '<code>output: summary, urgency</code>, then a line for each thing a part says: <code>output.summary.type: text</code>, '
              '<code>output.summary.required: true</code>, <code>output.urgency.type: choice</code>, <code>output.urgency.choices: soon, later</code>, '
              '<code>output.urgency.help: what this is for</code>.</li>'
              '<li>A value has no quotes or brackets. A list has commas, and yes or no is <code>true</code> or <code>false</code>.</li>'
              '<li>To explain something, write <code>remark: ...</code> (again for another line). A remark is for people: it is read by nothing that runs, and '
              'by no agent. A change of remarks or layout alone needs no approval.</li>'
              '<li>A skill in JSON is taken here too. Only one that says how a picture is read (<code>reading</code>) has to be written so.</li>'),
    "gate": ('<li><code>id</code>, <code>title</code> and <code>types</code>: the record types it is for (<code>"Record"</code> for '
             'any).</li><li><code>about</code>: <code>"person"</code> (who makes the move) or <code>"record"</code>.</li>'
             '<li><code>must</code>: the condition that has to hold, over <code>record</code> and, about a person, <code>me</code>: '
             '<code>record.keeper == me</code>, <code>record.reporter.manager == me</code>, <code>\'reviewers\' in me.groups</code>.</li><li><code>message</code>: what a person who '
             'tries the move is told when it does not hold. Name no person and no value in it.</li>'
             '<li>A workflow names it on a way out: <code>"gates": [{"gate": "&lt;id&gt;"}]</code>.</li>'),
    "setup": setup_flow_pages.HELP,
}


# said under the help of every kind but a skill: the text is JSON, and a table is explained in a remark of its own
HELP_REMARK = ('<li>The text is JSON, written in one layout whatever you type. It has no comments: to explain a table, '
               'give it <code>"remark": "..."</code> (any table: a type, a field, a state, a widget; for more than one line, '
               'a list of lines). A remark is for people: it is read by nothing that runs, and by no agent. A change '
               'of remarks or layout alone needs no approval.</li>')


class DefinitionPages(DraftPages, SetupFlowPages):
    """Mixed into the web App."""

    def definition_routes(self, R):
        k = "(?P<kinds>types|screens|views|skills|gates|setup)"
        self.setup_flow_routes(R)
        R("GET", rf"/define/{k}/new", self.page_definition_edit)
        R("POST", rf"/define/{k}/propose", self.post_definition_propose)
        R("POST", r"/define/(?P<kinds>types)/build", self.post_type_build)
        R("POST", rf"/api/define/{k}/check", self.api_definition_check)
        R("POST", r"/define/skills/from-file", self.post_skill_file)
        R("GET", r"/define/skills/(?P<did>[\w-]+)/file", self.page_skill_file)
        R("GET", rf"/define/{k}/(?P<did>[\w-]+)", self.page_definition)
        R("GET", rf"/define/{k}/(?P<did>[\w-]+)/edit", self.page_definition_edit)
        R("POST", rf"/define/{k}/(?P<did>[\w-]+)/(?P<ver>\d{{1,9}})/(?P<verb>approve|withdraw|rollback|send|drop)".replace("|views", ""),
          self.post_definition_verb)
        R("POST", r"/define/together", self.post_join)
        R("GET", r"/define/together/(?P<tid>[\w-]+)", self.page_together)
        R("POST", r"/define/together/(?P<tid>[\w-]+)/(?P<verb>approve|withdraw)", self.post_together)
        R("POST", r"/define/(?P<kinds>types|screens|skills|gates|workflows|blocks|actions)/(?P<did>[\w.-]+)/"
                  r"(?P<verb>retire|approve-retire|withdraw-retire)",
          self.post_definition_retire)
        R("POST", r"/define/default/(?P<what>[A-Za-z]+)/(?P<did>[\w.-]+)", self.post_default)
        R("POST", r"/define/not-used/(?P<kind>workflow|type|view)/(?P<did>[\w-]+)/(?P<verb>propose|approve|withdraw)",
          self.post_not_used)

    def from_chat_note(self, kind: str, did: str, version: int, author: str) -> str:
        """One line above a proposed version's changes when a model wrote it from the chat (its ``<kind>.proposed`` event
        says ``via: "model"``, ``nova/mcp_setup.py``): the approver reads it as they would anything a model wrote."""
        ev = self.hub.db.events.find_one({"action": f"{kind}.proposed", "subject": f"{kind}:{did}",
                                          "data.version": version})
        if not ev or (ev.get("data") or {}).get("via") != "model":
            return ""
        return (f'<div class="flash warning from-chat" role="note"><p>Proposed from the Tapas chat: a model wrote this '
                f'for {self.who(author)}. Read it as you would anything a model wrote.</p></div>')

    # ------------------------------------------------------------------------------------------ a definition and its record
    def page_of_definition(self, req, kind: str, did: str):
        """The page of a definition is its record's (``nova/definition_records.py``), with what it says as the content: one page at both
        addresses. One whose record the reader may not see has what it says alone."""
        ref = self.hub.definition_ref(kind, did)
        if ref and self._may_read(req["me"], ref.partition("/")[0]) and not self.hub.kept_from(req["me"], ref):
            return self.page_record(req, *ref.split("/", 1))
        says = self._what_it_says(req, kind, did)
        return self.layout(req, says.title, says.body, crumbs=[says.among], actions=says.actions, scripts=says.scripts)

    def _what_it_says(self, req, kind: str, did: str) -> Says:
        own = {"workflow": self._workflow_says, "block": self._block_says, "action": self._action_says}
        says = own[kind](req, did) if kind in own else self._definition_says(req, self.hub.PAGES[kind][0], did)
        return says._replace(body=says.body + self.used_section(req["me"], kind, did) + self.default_section(req["me"], kind, did))

    def definition_said(self, req, ref: str) -> Says | None:
        """What the definition a record is of says, for the record's page. None for any other record, and for one that is left of a
        definition that went by this id."""
        kind, did = self.hub.definition_of(ref) or (None, None)
        table, col = self.hub.KINDS.get(kind) or (None, None)
        return self._what_it_says(req, kind, did) if table and self.hub.db[table].exists({col: did}) else None

    def definition_waits(self, me, ref: str) -> tuple[str, bool]:
        """What the strip of a definition's record says of the version that waits for approval, and whether this reader may approve it.
        Nothing of any other record, nor of a proposal that something approved since has overtaken."""
        hub, (kind, did) = self.hub, self.hub.definition_of(ref) or (None, None)
        table, col = hub.KINDS.get(kind) or (None, None)
        row = max(hub.db[table].find({col: did, "status": "proposed"}), key=lambda v: v["version"], default=None) if table else None
        if row is None or hub.stale_by(row) is not None:
            return "", False
        no, flow = hub.approval_refusal(me, row), hub.setup_flow()
        this = f'<a href="#v{row["version"]}">Version {row["version"]}</a>'
        if hub._by_setup_flow(kind, row) and flow.move(at := hub.setup_stage_of(row), setup_flow.IN_FORCE) is None:
            yours = bool(hub.onward(me, kind, row))
            return f'{this} waits in {e(flow.label(at))}{" for you to move it on" if yours else ""}.', yours
        yours = me["kind"] == "person" and hub.is_policy_owner(me) and not hub.approve_refusal(me, kind, row) and (not no or hub.may_approve_alone(me, no))
        return (f'{this} waits for '
                f'{"you" if yours else "a policy owner who did not write it" if hub.second_person_asked(row)[0] else "a policy owner"} to approve it.'), yours

    def setup_contents(self, me) -> str:
        """What Setup holds, as its page's content: who works here, then each kind of definition under its heading, with how many are in each state
        and the way to them; the records no space holds; the modules; and what was done here, for whoever may read it."""
        kinds = {rt.id: (rt, n) for rt, n in self.hub.setup_counts(me)}
        flow = kinds.pop(type_of(setup_flow.KIND), None)   # (there is one, and what it says is how the others come into force)
        states = dict.fromkeys(s for rt, _ in kinds.values() for s in rt.lifecycle["states"])
        words = {s: next(rt.state_label(s) for rt, _ in kinds.values() if s in rt.lifecycle["states"]) for s in states}
        views, sections = self.hub.view_type(), self.setup_sections(me)
        shown = {views: self.hub.how_many(me, views)} if views else {}

        def row(x) -> str:
            link = f'<tr><th scope="row"><a href="{e(x.href)}">{e(x.label)}</a></th>'
            if x.type not in kinds:   # a view has no states: how many there are is said where those in force are
                return link + "".join(f'<td class="num">{shown[x.type] if s == setup_flow.IN_FORCE else ""}</td>' for s in states) + f"<td>{self.setup_new(me, x.type)}</td></tr>"
            rt, n = kinds[x.type]
            of = lambda s: (f'<a href="{e(x.href)}?f.{e(rt.lifecycle["field"])}={e(s)}" aria-label="{n[s]} {e(rt.plural.lower())}: {e(words[s])}">'  # noqa: E731
                            f'{n[s]}</a>' if n.get(s) else '<span class="muted">0</span>')
            return link + "".join(f'<td class="num">{of(s)}</td>' for s in states) + f"<td>{self.setup_new(me, x.type)}</td></tr>"
        groups = [(heading, mine) for heading, lines in sections if (mine := [x for x in lines if x.type in kinds or x.type in shown])]
        body = "".join(f'<tbody><tr class="rows-of"><th scope="rowgroup" colspan="{len(states) + 2}">{e(heading)}</th></tr>{"".join(row(x) for x in mine)}</tbody>'
                       for heading, mine in groups)
        waits = flow is not None and any(k for s, k in flow[1].items() if s != setup_flow.IN_FORCE)
        audit = "".join(f'<li><a href="{e(x.href)}">{e(x.label)}</a>: {e(x.about)}.</li>' for heading, lines in sections for x in lines
                        if not x.type)
        return (self.settings_search_box() + self.org_key_reminder(me) + self.next_steps(me) + self.setup_team(me)
                + '<section class="children contents setup-holds" aria-labelledby="contents-h"><h2 id="contents-h">Definitions '
                f'<span class="count">{sum(sum(n.values()) for _, n in kinds.values())}</span></h2><div class="tablewrap"><table><thead><tr><th scope="col">Kind</th>'
                + "".join(f'<th scope="col" class="num">{e(words[s])}</th>' for s in states)
                + f'<th scope="col"><span class="visually-hidden">Make one</span></th></tr></thead>{body}</table></div>'
                f'<p class="muted">A definition changes by a version that somebody proposes and {"a second" if self.hub.use_again_rule()[0] else "a"} policy owner approves. '
                f'Nothing the organization automates runs on one or changes one. <a href="{setup_flow_pages.PAGE}">How it works</a>'
                f'{" (a change of it waits)" if waits else ""}.</p></section>' + self.approval_rules_section() + self.setup_records(me) + self.modules_section(me)
                + (f'<section class="children contents" id="audit" aria-labelledby="audit-h"><h2 id="audit-h">Audit</h2><ul class="plain">{audit}</ul></section>' if audit else "")
                + self.spaces_overview(me))

    def approval_rules_section(self) -> str:
        """Who approves what, and which workflow says it (``nova/approval_rules.py``)."""
        said = lambda flow: f'<a href="/define/setup/{e(flow.id)}">{e(setup_flow.name_of(flow.id))}</a>' if flow else "Nova"   # noqa: E731
        rows = "".join(f'<tr><th scope="row">{e(what)}</th><td>{e(rule)}</td><td>{said(flow)}</td></tr>' for what, rule, flow in approval_rules.listed(self.hub))
        return ('<section class="children contents" id="approvals" aria-labelledby="approvals-h"><h2 id="approvals-h">Who approves</h2>'
                '<div class="tablewrap"><table class="approval-rules"><thead><tr><th scope="col">What</th><th scope="col">The rule</th>'
                f'<th scope="col">Said by</th></tr></thead><tbody>{rows}</tbody></table></div></section>')

    def page_setup_alone(self, req):
        """What Setup's page says, in an organization that has a type of its own by the name of the space: its records and definitions are there without it."""
        if self.hub.setup_type() is not None:
            raise self._redirect(f"/records/{SETUP_REF}")
        return self.layout(req, "Setup", self.setup_contents(req["me"]), crumbs=[("/settings", "Settings"), (None, "Setup")])

    # ------------------------------------------------------------------------------------------ one definition
    def page_definition(self, req, kinds, did):
        from ..hub import NotFound
        if kinds == "views":
            return self.page_view_versions(req, did)
        kind, _, noun = KINDS[kinds]
        if kind == "gate" and did in gates.stock():   # Nova's own: it has no versions and no record
            return self.page_stock_gate(req, gates.stock()[did])
        if not self.hub.definition_versions(kind, did):
            raise NotFound(f"there is no {noun} {did!r}")
        return self.page_of_definition(req, kind, did)

    def _definition_says(self, req, kinds, did) -> Says:
        kind, title, _ = KINDS[kinds]
        hub, me = self.hub, req["me"]
        versions = hub.definition_versions(kind, did)
        active = next((v for v in versions if v["status"] == "active"), None)
        owner = me["kind"] == "person" and hub.is_policy_owner(me)
        main = []
        if active:
            text = (f'<details class="section"><summary>The text of v{active["version"]} (JSON)</summary>'
                    f'<pre class="code">{e(active["source"])}</pre></details>')
            summary = self._type_summary(did, active["version"]) if kind == "type" else \
                self._screen_summary(did, active["version"]) if kind == "screen" else \
                self.gate_summary(gates.parse(active["source"]), f"In force: v{active['version']}") if kind == "gate" else \
                f'<div class="section"><h2>In force: v{active["version"]}</h2>{self.flow_text_said(active["source"])}</div>' if kind == setup_flow.KIND else ""
            main.append(summary + text if summary else
                        f'<div class="section"><h2>In force: v{active["version"]}</h2>'
                        f'<pre class="code">{e(as_written(kind, active["source"])[0])}</pre></div>')
        rows, proposals = [], []
        alone = hub.versions_approved_alone(f"{kind}.approved", f"{kind}:{did}")
        for v in versions:
            if v["status"] == "draft":
                proposals.append(self._draft_card(me, kind, v, versions))
            elif v["status"] == "proposed" and v.get("together"):   # decided on the page of all of them, not here
                proposals.append(self._part_of_set(kind, v))
            elif v["status"] == "proposed":
                try:
                    impact = self.told(hub.impact(kind, did, v["version"]))
                except Exception as exc:  # noqa: BLE001 - a proposal that no longer checks is shown as such
                    impact = self.told(getattr(exc, "problems", [str(exc)]))
                buttons = self.decision(me, kind, v, f"/define/{kinds}/{e(did)}/{v['version']}")
                chat = self.from_chat_note(kind, did, v["version"], v["author"])
                was = hub.record_type(did) if kind == "type" and active else None
                # below the table, not in it: a form in a table's cell does not fold to a phone's width
                proposals.append(f'<div class="card"><h3>Before you approve v{v["version"]}</h3>{chat}'
                                 f'{self._proposed_text(kind, v, active, was, self._impact_notes(impact))}'
                                 f'{self.views_note(hub.fields_removed_by(did, v["source"])) if kind == "type" else ""}{self.reach_note(me, [(kind, did)])}'
                                 f'<div class="filters">{buttons}</div>{self._join_form(me, kind, v)}</div>')
            back = ""
            if owner and v["status"] == "retired":
                back = (f'<form method="post" action="/define/{kinds}/{e(did)}/{v["version"]}/rollback" class="inline">'
                        f'<button class="secondary">Propose going back to this</button></form>')
            rows.append(f'<tr id="v{v["version"]}"><td>v{v["version"]}</td><td><span class="badge {e(v["status"])}">'
                        f'{e(v["status"])}</span></td><td>{self.who(v["author"])}</td><td>{e(v["note"] or "")}</td>'
                        f'<td>{self._approved_by(v, alone)}</td><td>{back}</td></tr>')
        main.append('<div class="section"><h2>Versions</h2><div class="tablewrap"><table><thead><tr>'
                    '<th scope="col">Version</th><th scope="col">Status</th><th scope="col">Author</th>'
                    '<th scope="col">Note</th><th scope="col">Approved by</th><th scope="col">'
                    '<span class="visually-hidden">Actions</span></th></tr></thead><tbody>' + "".join(rows)
                    + f'</tbody></table></div>{"".join(proposals)}</div>')
        main.append(self.retire_section(req, kinds, did, bool(active)) if kind != setup_flow.KIND else
                    self.restore_section(me) if did == setup_flow.FLOW else "")
        name = self._name_of(kind, did, versions)
        if kind == "type" and (hub.record_types().get(did) or None) is not None:   # Definition and Access, as tabs
            main.insert(0, self.access_tabs(req, f"/define/types/{did}", "first", "Definition"))
        return Says(name, "".join(main), (f"/define/{kinds}", title), f'<a class="btn" href="/define/{kinds}/{e(did)}/edit">Propose a change</a>'
                    + (self.skill_file_link(did) if kind == "skill" and active else ""))

    @staticmethod
    def _impact_notes(impact: list[str]) -> str:
        """What a proposed record type, screen or skill changes, for its approver."""
        return "".join(f'<div class="flash warning"><p>{e(n)}</p></div>' for n in impact) or \
            "<p class='muted'>Nothing changes for records, workflows or agents.</p>"

    def _proposed_text(self, kind: str, v: dict, active: dict | None, was, impact: str) -> str:
        """A proposed version as its approver reads it: a record type's preview, what it changes (``impact``, as HTML), and the
        text's diff, folded under a preview and open without one. ``was``: the record type in force."""
        then, now = as_written(kind, active["source"] if active else "", v["source"])
        diff = "\n".join(difflib.unified_diff(then.splitlines(), now.splitlines(), "in force", f"v{v['version']}", lineterm=""))
        preview = self._proposed_type(v["source"], active, was) if kind == "type" else self.flow_text_said(v["source"]) if kind == setup_flow.KIND else ""
        return (f'{preview}{impact}<details{"" if preview else " open"}><summary>Changes to the text</summary>'
                f'<pre class="diff">{self._diff(diff)}</pre></details>')

    def _proposed_type(self, source: str, active: dict | None, was) -> str:
        """The record type a text would be (a proposed version, or an unsaved change in the editor) as people will meet it
        (``type_preview.py``), with what it changes from the version in force (``was``, None when there is none or it cannot be
        read) marked on its fields. "" for a text that cannot be read: its problems and its text say so."""
        try:
            rt = self.hub.draft_type(source)
        except DefinitionError:
            return ""
        if not active:
            said = "No version is in force: everything in this one is new."
        elif was is None:
            said = f"v{active['version']}, the version in force, cannot be read, so no change is marked."
        elif not type_changes.compare(was, rt, self.hub.screen_for):
            said = f"Its fields are those of v{active['version']}, the version in force."
        else:
            said = (f"Compared with v{active['version']}, the version in force: a field that changes says how, and one it "
                    f"removes is listed after the form.")
        return f'<p class="muted">{said}</p>{self.type_preview(rt, was)}'

    # ------------------------------------------------------------------------------------------ several, as one change
    def _part_of_set(self, kind: str, v: dict) -> str:
        """On a definition's own page, a version proposed together with others: where all of them are read and decided. Nothing
        is worked out here, for on its own it would be checked against what is in force without the others."""
        return (f'<div class="card"><h3>v{v["version"]} is part of a larger change</h3>'
                f'<p>It was proposed together with {e(self.hub._others_together(kind, v))}. They come into force together, or '
                f'not at all.</p><p><a class="btn" href="/define/together/{e(v["together"])}">See the whole change</a></p></div>')

    def _join_form(self, me: dict, kind: str, v: dict) -> str:
        """On a waiting version, for who proposed it: their other waiting changes, to have them approved as one with it. Empty when there
        are none, and for everybody else."""
        others = self.hub.joinable(me, kind, v)
        if not others:
            return ""
        of = lambda k, r: f"{k}:{r[self.hub.KINDS[k][1]]}@{r['version']}"  # noqa: E731
        boxes = "".join(f'<label class="check"><input type="checkbox" name="with.{e(of(k, r))}"> '
                        f'{e(schema.sentence(self.hub._together_name(k, r)))}, v{r["version"]}</label>' for k, r in others)
        return (f'<details class="join"><summary>Approve it together with other changes</summary><form method="post" action="/define/together">'
                f'<input type="hidden" name="this" value="{e(of(kind, v))}"><fieldset><legend>Your other changes that wait</legend>{boxes}</fieldset>'
                f'<p class="muted">They then come into force together, or not at all.</p><button class="secondary">Make them one change</button></form></details>')

    def post_join(self, req):
        f = self.form(req)

        from ..hub import Invalid

        def read(said: str) -> tuple[str, str, int]:
            m = re.fullmatch(r"([a-z]+):([\w-]+)@(\d{1,9})", said)
            if not m:
                raise Invalid("choose what it is approved together with")
            return m.group(1), m.group(2), int(m.group(3))
        out = self.hub.join_together(req["me"], [read(f.get("this", "")), *(read(k[5:]) for k in f if k.startswith("with."))])
        raise self._redirect(f"/define/together/{out['together']}")

    def page_together(self, req, tid):
        """Definitions proposed as one change (``Hub.propose_together``): what each changes, worked out and drawn as if all of
        them were in force, and one decision for the whole."""
        from ..hub import NotFound
        hub, me = self.hub, req["me"]
        rows = hub.rows_together(tid)
        if not rows:
            raise NotFound("there is no such proposed change")
        first = rows[0][1]
        head = (f'<p>Proposed by {self.who(first["author"])} on {self._at(first["created_at"])}. One approval puts all of it '
                f'in force, or none of it.</p>'
                + (f'<p>Note: {e(first["note"])}</p>' if first["note"] and len({r["note"] for _, r in rows}) == 1 else ""))
        waits = first["status"] == "proposed"   # they are approved, declined and replaced all at once
        body = head + (self._undecided(me, tid, rows) if waits else self._decided(rows))
        return self.layout(req, f"A change to {hub.names_together(tid)}", body, crumbs=[("/", "Your work")],
                           scripts=("nodegraph.js",) if "data-wf-view" in body else ())

    def _undecided(self, me: dict, tid: str, rows: list[tuple[str, dict]]) -> str:
        """The change while it waits: the chat's line, each definition, then the decision."""
        hub = self.hub
        parts = [(kind, row[hub.KINDS[kind][1]], row) for kind, row in rows]
        drawn, unfit, gone = self._worked_out(parts)   # (each says its own note there, where they are not all the same)
        chat = next(filter(None, (self.from_chat_note(k, d, r["version"], r["author"]) for k, d, r in parts)), "")
        names = {(kind, did): e(schema.sentence(hub._together_name(kind, row))) for kind, did, row in parts}
        links = "".join(f'<li><a href="#{e(kind)}-{e(did)}">{name}</a></li>' for (kind, did), name in names.items())
        stop = "".join(f"<p>{names[kind, did]} has changed since: version {newer} was approved after this was proposed.</p>"
                       for kind, did, newer in hub.stale_together(tid))
        if stop:
            stop += "<p>None of it can be approved: propose all of it again on what is in force.</p>"
        elif unfit:
            stop = "<p>None of it can be approved: it does not fit what is in force now, as said below.</p>"
        said = f'<div class="flash warning stale" role="status">{stop}</div>' if stop else ""
        return (f'{chat}{said}<nav aria-label="On this page"><ul>{links}<li><a href="#decide">The decision</a></li></ul></nav>'
                f'{drawn}{self.views_note(gone)}{self.reach_note(me, [(kind, did) for kind, did, _ in parts])}{self._decide_together(me, tid, bool(stop))}')

    SETS_KEPT = 4

    def _worked_out(self, parts: list[tuple]) -> tuple[str, bool, dict[str, list[dict]]]:
        """Each definition of a change as the page shows it, the same for every reader, whether something is wrong with one, and the
        fields record types lose by it (``Hub.fields_gone``).
        Working it out holds the store's lock while the texts stand as if in force, so it is done once for each state
        (``_state_of_set``) and the last few are kept, in this process and for this page only: an approval always checks
        afresh (``Hub.approve_together``)."""
        hub, state = self.hub, self._state_of_set(parts)
        with self._sets_lock:
            pack, kept = self._sets.get(state) or (None, None)
        if kept and pack is hub.pack:   # another one is other code: a module installed, an overlay upgraded
            return kept
        # what is in force, read before the others stand in for it
        versions = [{"workflow": hub.versions, "block": hub.block_versions, "action": hub.action_versions}[kind](did)
                    if kind in ("workflow", "block", "action") else hub.definition_versions(kind, did) for kind, did, _ in parts]
        was = {did: hub.record_type(did) for kind, did, _ in parts if kind == "type"}
        before = {t: hub.record_type(t) for did in was for t in hub.family(did)}
        drawn, wrong, gone, notes = [], [], {}, len({row["note"] for _, _, row in parts})

        def draw(checked):
            wrong.extend(x for x in checked if x["problems"] or x["broken"])
            drawn.extend(self._one_of_set(kind, did, row, seen, was.get(did), got, bool(wrong), said=notes > 1)
                         for (kind, did, row), seen, got in zip(parts, versions, checked, strict=True))
            gone.update(hub.fields_gone(before))
        hub.check_together([{"kind": kind, "id": did, "source": row["source"]} for kind, did, row in parts], draw)
        out = "".join(drawn), bool(wrong), gone
        if state:
            with self._sets_lock:
                self._sets[state] = hub.pack, out
                while len(self._sets) > self.SETS_KEPT:
                    del self._sets[next(iter(self._sets))]
        return out

    def _state_of_set(self, parts: list[tuple]) -> str | None:
        """A digest of all that the page of a change is worked out from: its texts; the definitions, settings, groups and lists
        in force, by the store's counters of them (any write to one raises it); the members, whose agents a graph names; and the
        records its types are checked against, by how many there are and the last one written. None when it cannot be told."""
        db = self.hub.db
        if (written := db.written()) is None:
            return None
        texts = [(kind, did, row["version"], hashlib.sha256(row["source"].encode()).hexdigest()) for kind, did, row in parts]
        types = {t for kind, did, _ in parts if kind == "type" for t in self.hub.family(did)}
        # a list of choices may be made from any record, and so may one a type inherits
        far = any(word in row["source"] for _, _, row in parts for word in ('"choices_from"', '"extends"'))
        records = {} if far else {"type": {"$in": sorted(types)}}
        last = db.records.find_one(records, sort=[("updated_at", -1)], fields=["updated_at"]) or {}
        members = db.members.find({}, sort=[("_id", 1)], fields=["id", "kind", "name", "status", "sponsor", "profile"])
        said = json.dumps([texts, written, db.records.count(records), last.get("updated_at"), members], sort_keys=True, default=str)
        return hashlib.sha256(said.encode()).hexdigest()

    def _one_of_set(self, kind: str, did: str, row: dict, versions: list[dict], was, got: dict, unfit: bool, said: bool) -> str:
        """One definition of the change, drawn while all of them stand as if in force. ``got``: what ``Hub.check_together`` said
        of it; ``unfit``: something is wrong with one of them, so what this one changes may not have been worked out;
        ``versions`` and ``was``: its versions, and the record type in force, from before; ``said``: its own note is said here."""
        active = next((x for x in versions if x["status"] == "active"), None)
        wrong = [*got["problems"], *got["broken"]]
        if wrong:
            impact = ('<div class="error" role="alert"><p>It does not fit what is in force now:</p><ul>'
                      + "".join(f"<li>{e(schema.sentence(p))}</li>" for p in wrong) + "</ul></div>")
        elif unfit and not got["impact"]:
            impact = '<p class="muted">What else it changes is not worked out while another of them has problems.</p>'
        else:
            impact = self._impact_list(got["impact"]) if kind == "workflow" else self._impact_notes(got["impact"])
        drawn = (self._proposed_flow(row, versions, impact, f"set-{did}") if kind == "workflow" else
                 self._code_of(kind, row) + self._proposed_text(kind, row, active, was if active else None, impact))
        note = f'<p>Note: {e(row["note"])}</p>' if said and row["note"] else ""
        return (f'<section class="section" id="{e(kind)}-{e(did)}"><h2>{e(schema.sentence(self.hub._together_name(kind, row)))}</h2>'
                f'{note}{drawn}</section>')

    def _code_of(self, kind: str, row: dict) -> str:
        """What a proposed block or own action does, whole, for that is what Approve signs. "" for another kind, and for a text that
        cannot be read: what is wrong with it is said below."""
        try:
            if kind == "action":
                return self._action_body(actions.parse(row["source"]))
            return self._block_runs(blocks.parse(row["source"], self.hub.pack)) if kind == "block" else ""
        except DefinitionError:
            return ""

    def _decide_together(self, me: dict, tid: str, stopped: bool) -> str:
        """One Approve and one Decline for the whole change; in place of Approve, why this person or anyone may not. It is asked of one of
        them, any, for all (``approval_refusal``); ``stopped``: the top of the page says why nobody may."""
        hub = self.hub
        kind, row = next(((k, r) for k, r in hub.rows_together(tid) if hub._by_setup_flow(k, r)), hub.rows_together(tid)[0])
        refused, said = hub.approval_refusal(me, row), ""
        if not stopped and not (me["kind"] == "person" and hub.is_policy_owner(me)):
            said = f'<p class="muted">It waits for {e(hub.policy_owners_words())}{" who did not propose it" if hub.second_person_asked(row)[0] else ""}.</p>'
        elif not stopped and refused and not hub.may_approve_alone(me, refused) and not hub.approve_refusal(me, kind, row):
            said = f'<p class="muted">You may not approve this: {e(refused)}.</p>'
        return (f'<section class="card" id="decide"><h2>The decision</h2>{said}<div class="filters">'
                + self.decision(me, kind, row, f"/define/together/{e(tid)}", '<p class="muted">None of it can be approved, as said at the top of this page.</p>' if stopped else None)
                + "</div></section>")

    def _decided(self, rows: list[tuple[str, dict]]) -> str:
        """What became of the change, and each definition's own page."""
        hub, (kind, row) = self.hub, rows[0]
        if row.get("replaced_by"):
            said = "<p>Replaced by a later change that carries it, now approved.</p>"
        elif row.get("approved_by"):
            did = row[hub.KINDS[kind][1]]
            by = self._approved_by(row, hub.versions_approved_alone(f"{kind}.approved", f"{kind}:{did}"))
            said = f'<p>Approved by {by} on {self._at(row["approved_at"])}.</p>'
        else:
            ev = hub.db.events.find_one({"action": f"{kind}.withdrawn", "subject": f"{kind}:{row[hub.KINDS[kind][1]]}",
                                         "data.version": row["version"]}) or {"actor": row["author"], "data": {}}
            why = ev["data"].get("reason")
            said = (f'<p>{"Withdrawn" if ev["actor"] == row["author"] else "Declined"} by {self.who(ev["actor"])}'
                    f'{": " + e(why) if why else ""}. None of it came into force.</p>')
        page = lambda k: f"/define/{hub.PAGES[k][0]}/" if k in hub.PAGES else f"/{k}s/"  # noqa: E731
        links = "".join(f'<li><a href="{page(k)}{e(r[hub.KINDS[k][1]])}#v{r["version"]}">'
                        f'{e(schema.sentence(hub._together_name(k, r)))}</a>, v{r["version"]}</li>' for k, r in rows)
        return f'<div class="card" role="status">{said}<ul>{links}</ul></div>'

    def post_together(self, req, tid, verb):
        hub, me, f = self.hub, req["me"], self.form(req)
        if verb == "approve":
            hub.approve_together(me, tid, alone=self._alone_reason(req, f), comment=f.get("comment", ""))
        else:
            from ..hub import NotFound
            rows = hub.rows_together(tid)
            if not rows:
                raise NotFound("there is no such proposed change")
            kind, row = rows[0]   # withdrawing one closes them all
            hub.withdraw(me, kind, row[hub.KINDS[kind][1]], row["version"], f.get("reason", ""))
        raise self._redirect(f"/define/together/{tid}")

    def _who_decides(self, did: str) -> list[tuple[str, list[str]]]:
        """Who signs off the work on a record type, in one place: each role that holds a decision (a gate or an approval)
        in a workflow that runs on its records, with the decisions it holds, "Approve the document for use (Controlled
        document)". Said once here, not hunted for in each workflow and its prose."""
        hub = self.hub
        rt = hub.record_types().get(did)
        held: dict[str, list[str]] = {}
        for w in hub.workflows():
            wf = w["workflow"]
            try:
                runs_on = (did in hub.engine.start_on(wf) or bool(wf.record and rt is not None and rt.is_a(wf.record))) \
                    and not hub.runs_instead(rt, wf.id)
            except Exception:  # noqa: BLE001 - a workflow about something since removed: it holds nothing here
                continue
            if not runs_on:
                continue
            for st in wf.steps:
                if st.kind in ("gate", "hold") and st.role:
                    said = f"{st.title} ({wf.title})"
                    if said not in held.setdefault(st.role, []):
                        held[st.role].append(said)
        return [((hub.db.roles.get(role) or {}).get("name") or role, what) for role, what in sorted(held.items())]

    def _type_summary(self, did: str, version) -> str:
        """A record type in force: its preview (its states and the form people meet, ``type_preview.py``), with what it keeps
        as a table folded under it, then what is signed and who decides, in words. Its JSON is one fold below
        (``page_definition``), and "Propose a change" opens the form."""
        rt = self.hub.record_types().get(did)
        if rt is None:
            return ""
        out = [f'<div class="section"><h2>In force: v{e(str(version))}</h2>']
        if rt.summary:
            out.append(f"<p>{e(rt.summary)}</p>")
        if rt.extends:
            base = self.hub.record_types().get(rt.extends)
            less = [f["label"] for f in base.fields if rt.field(f["name"]) is None] if base else []   # (a person's record has no owner)
            out.append(f'<p class="muted">It builds on <b>{e(base.label if base else rt.extends)}</b> and has all of its fields'
                       f'{" but " + e(" and ".join(less)) if less else ""}.</p>')
        for old, new in rt.instead_of.items():
            title = lambda wid: getattr(self.hub._active_workflow(wid), "title", None) or wid
            if self.hub.runs_instead(rt, old):
                out.append(f'<p class="muted">\u201c{e(title(new))}\u201d runs for its records in place of '
                           f'\u201c{e(title(old))}\u201d.</p>')
        has = next((f["label"] for f in rt.fields if rt.assignee and f["path"] == rt.assignee), "")
        if has:
            out.append(f'<p class="muted">Who has a record is the person in <b>{e(has)}</b>.</p>')
        due = next((f["label"] for f in rt.fields if rt.due and f["path"] == rt.due), "")
        if due:
            out.append(f'<p class="muted">A record is due by <b>{e(due)}</b>.</p>')
        out.append(self.type_preview(rt))
        shared = [f'<li>{e(schema.sentence(name))}: <a href="/define/screens/{e(rt.shared_screens[name])}">{e(sc.title)}</a></li>'
                  for name, sc in self.hub.screens_of(rt).items() if name in rt.shared_screens]
        if shared:
            out.append(f'<h3>Screens it shares</h3><ul>{"".join(shared)}</ul>')
        rows = "".join(
            f'<tr><td>{e(str(f.get("label") or schema.default_label(str(f["name"]))))}</td>'
            f'<td>{e(self._field_kind(f))}</td><td>{"Yes" if f.get("required") else ""}</td></tr>'
            for f in rt.fields if f.get("name") and not f.get("hidden"))
        if rows:
            out.append('<details class="type-keeps"><summary>What it keeps</summary><div class="tablewrap"><table><thead><tr>'
                       '<th scope="col">Field</th><th scope="col">Value</th><th scope="col">Required</th></tr></thead>'
                       f'<tbody>{rows}</tbody></table></div></details>')
        if rt.signatures:
            out.append("<h3>What is signed</h3><ul>" + "".join(
                f"<li>{e(str(g.get('meaning') or 'A signature'))}</li>" for g in rt.signatures) + "</ul>")
        who = self._who_decides(did)
        out.append("<h3>Who decides</h3>" + ("<ul>" + "".join(
            f"<li><b>{e(role)}</b>: {e('; '.join(what))}</li>" for role, what in who) + "</ul>" if who else
            '<p class="muted">No workflow asks anyone to decide on its records.</p>'))
        out.append("</div>")
        return "".join(out)

    def _screen_summary(self, did: str, version) -> str:
        """A screen in force: what it shows, tab by tab, and where it is used."""
        sc = self.hub.screen(did)
        used = "".join(f'<li><a href="/define/types/{e(rt.id)}">{e(rt.label)}</a>: {e(", ".join(names))}</li>'
                       for rt, names in self.hub.shown_as(did))
        kind = specifications.KINDS[specifications.SCREENS]
        used += "".join(f'<li>{e(kind.label)}: {self.record_link(by)}</li>' for by in self.hub.given_as(did))
        tabs = "".join(f'<h3>{e(t["label"] or "Details")}</h3><ul>' + "".join(f"<li><code>{e(n)}</code></li>" for n in t["fields"])
                       + "</ul>" for t in sc.tabs)
        return (f'<div class="section"><h2>In force: v{e(str(version))}</h2>' + (f"<p>{e(sc.summary)}</p>" if sc.summary else "")
                + f'{tabs}<h2>Where it is used</h2>' + (f"<ul>{used}</ul>" if used else '<p class="muted">No record type uses it yet: '
                  'one does once its <code>screens</code> name it.</p>') + "</div>")

    @staticmethod
    def _field_kind(f: dict) -> str:
        """A field's kind of value, in the words the form uses."""
        return schema.field_type_words(f)

    def retire_section(self, req, kinds: str, did: str, active: bool) -> str:
        """The Retire part of a definition's page (a type's, a view's, a skill's, and a workflow's, block's or action's
        own): a proposal waiting for a second policy owner (approve or withdraw it), or, for a policy owner, what keeps it
        in use now (each with the page that changes it) or the form that proposes retiring it. A retired one says so."""
        kind, _, noun = KINDS[kinds]
        hub, me = self.hub, req["me"]
        owner = me["kind"] == "person" and hub.is_policy_owner(me)
        if kind in ("workflow", "type", "view") and (hub.leave_out_state(kind, did) or hub.leave_out_request(kind, did)
                                                     or (active and hub.module_of(kind, did))):
            return self.not_used_section(req, kind, did)   # what a module brings is not used here, not retired
        if not active:
            return ""
        asked = hub.retire_request(kind, did)
        if asked:
            btns = ""
            two, may = hub.second_person_asked({"rule": asked.get("rule")})
            if owner and not (two and asked["by"] == me["id"]):
                btns += (f'<form method="post" action="/define/{kinds}/{e(did)}/approve-retire" class="inline">'
                         f'<button class="danger" data-confirm="Retire {e(did)}?">Approve and retire</button></form>')
            elif owner and may and hub.may_approve_alone(me, "you proposed it"):
                btns += self._alone_form(me, f"/define/{kinds}/{e(did)}/approve-retire")
            if owner or asked["by"] == me["id"]:
                btns += (f'<form method="post" action="/define/{kinds}/{e(did)}/withdraw-retire" class="inline">'
                         f'<button class="secondary">Withdraw the proposal</button></form>')
            return (f'<div class="section" id="retire"><h2>Retire</h2><div class="card"><p><b>Waiting for '
                    f'{"a second policy owner" if two else "a policy owner"}:</b> {self.who(asked["by"])} proposed stopping it: {e(asked["reason"])}</p>'
                    f'<div class="filters">{btns}</div></div></div>')
        if not owner:
            return ""
        table, col = hub.KINDS[kind]
        mine = hub.db[table].find_one({col: did, "status": "active"}) or {}
        if kind == "workflow" and hub.workflow_module(did, mine):
            return self.not_used_section(req, kind, did)   # a workflow found by the module that ships it, whatever the row says
        blockers = hub.retire_blockers(kind, did)
        if blockers:
            items = self.told_uses(blockers)
            return (f'<div class="section" id="retire"><h2>Retire</h2><p class="muted">It cannot be retired while it is '
                    f'in use:</p><ul>{items}</ul></div>')
        what = {"workflow": "Stop using it. Work already under way finishes on the version it began on; the records "
                            "it walked keep their history. Another policy owner approves it before it stops.",
                "block": "Stop using it. Another policy owner approves it before it stops.",
                "screen": "Stop using it. Another policy owner approves it before it stops.",
                "action": "Stop using it. No workflow can use it after that; work already under way finishes with the "
                          "version it began with. Another policy owner approves it before it stops."}.get(
            kind, "Stop using it. Records of a retired type stay readable, with their history and signatures, but are "
                  "not written. Another policy owner approves it before it stops.")
        return (f'<div class="section" id="retire"><h2>Retire</h2><p class="muted">{e(what)}</p>'
                f'<form method="post" action="/define/{kinds}/{e(did)}/retire"><label>Why *'
                f'<input name="reason" required></label><button class="danger">Propose stopping it</button>'
                f'</form></div>')

    # ------------------------------------------------------------------------------------------ not used here
    @staticmethod
    def _not_used_form(kind: str, did: str, back: str, out: bool, hint: str = "") -> str:
        """The proposal: why, and which others it is about, then the button (a second policy owner approves)."""
        return (f'<form method="post" action="/define/not-used/{kind}/{e(did)}/propose" class="card">'
                f'<input type="hidden" name="back" value="{e(back)}">'
                f'<label>Why *<input name="reason" required></label>'
                f'<label>Together with<input name="together" placeholder="ids of others, if the change is about more than '
                f'this one" autocomplete="off"></label>{hint}'
                f'<button class="{"secondary" if out else "primary"}">{"Use it here again" if out else "Not used here"}'
                f'</button></form>')

    def _not_used_waiting(self, ask: dict, kind: str, me: dict, owner: bool, back: str) -> str:
        """A proposal waiting for a second policy owner: who asked, what, why, and its buttons."""
        hub = self.hub
        names = ", ".join([ask["id"], *[d for _, d in ask.get("with") or []]])
        what = "not using" if ask["mode"] == "leave" else "using again"
        btns = ""
        two, may = hub.second_person_asked({"rule": ask.get("rule")})
        if owner and not (two and ask["by"] == me["id"]):
            btns += (f'<form method="post" action="/define/not-used/{ask["kind"]}/{e(ask["id"])}/approve" class="inline">'
                     f'<input type="hidden" name="back" value="{e(back)}"><button class="primary">Approve and sign</button></form>')
        elif owner and may and hub.may_approve_alone(me, "you proposed it"):
            btns += self._alone_form(me, f"/define/not-used/{ask['kind']}/{e(ask['id'])}/approve",
                                     f'<input type="hidden" name="back" value="{e(back)}">')
        if owner or ask["by"] == me["id"]:
            btns += (f'<form method="post" action="/define/not-used/{ask["kind"]}/{e(ask["id"])}/withdraw" class="inline">'
                     f'<input type="hidden" name="back" value="{e(back)}"><button class="secondary">Withdraw the proposal'
                     f'</button></form>')
        return (f'<p><b>Waiting for {"a second policy owner" if two else "a policy owner"}:</b> {self.who(ask["by"])} proposed {what} {e(names)} here: '
                f'{e(ask["reason"])}</p><div class="filters">{btns}</div>')

    def not_used_section(self, req, kind: str, did: str) -> str:
        """The part of a module's workflow, record type or view that says whether this organization uses it: not used here
        (and from where: its pack or a change made here), a proposal waiting for a second policy owner, or, for a policy owner,
        what keeps it in use or the form that proposes it is not used here. Used again is the same proposal reversed."""
        from ..leaveout import NOUNS, PAGES
        hub, me = self.hub, req["me"]
        owner = me["kind"] == "person" and hub.is_policy_owner(me)
        noun = NOUNS[kind]
        state = hub.leave_out_state(kind, did)
        ask = hub.leave_out_request(kind, did)
        back = PAGES[kind].format(did) if hub.has_versions(kind, did) else \
            {"workflow": "/workflows"}.get(kind, f"/define/{kind}s")
        top = '<div class="section" id="not-used"><h2>Not used here</h2>'
        if state:
            top += (f'<p>This {noun} is <b>not used here</b>'
                    + (" (from the organization's pack)" if state == "pack" else "") + ': it is not in force for this organization.</p>')
        if ask:
            return top + self._not_used_waiting(ask, kind, me, owner, back) + "</div>"
        if not owner:
            return top + "</div>" if state else ""
        if state:
            return top + ('<p class="muted">Using it here again is a proposal: a second policy owner approves it, and the '
                          'module\'s version comes back in force.</p>' + self._not_used_form(kind, did, back, True) + "</div>")
        blockers = hub.leave_out_blockers([(kind, did)])
        if blockers:
            items = self.told_uses(blockers)
            return (top + f'<p class="muted">It comes with the {e(hub.module_of(kind, did) or "")} module, and it is in use '
                    f'here, so it cannot be said to be not used yet:</p><ul>{items}</ul>'
                    f'<p class="muted">Change those first, or propose them together with it.</p>'
                    + self._not_used_form(kind, did, back, False) + "</div>")
        return (top + f'<p class="muted">It comes with the {e(hub.module_of(kind, did) or "")} module. Say it is not used '
                f'here: it stops being in force. {"Work already under way finishes on the version it began on. " if kind == "workflow" else "Records of it stay readable, with their history and signatures. " if kind == "type" else ""}'
                f'Another policy owner approves it before it stops.</p>'
                + self._not_used_form(kind, did, back, False) + "</div>")

    def not_used_list(self, me: dict, kind: str) -> str:
        """What this organization does not use of its modules, of one kind, listed under that kind's page so it can be
        found and brought back: the id, where it was said (the organization's pack, or here), and a policy owner's button."""
        from ..leaveout import NOUNS, PAGES
        hub = self.hub
        entries = hub.left_out_entries(kind)
        if kind == "view" and hub.view_type():   # (one that was limited while it was here is still named to nobody else)
            reach = self.reach_of(me)
            entries = [x for x in entries if not reach.limit_kept_from(hub.view_ref(x["id"]))]
        if not entries:
            return ""
        owner = me["kind"] == "person" and hub.is_policy_owner(me)
        back = {"workflow": "/workflows"}.get(kind, f"/define/{kind}s")
        rows = []
        for ent in entries:
            did = ent["id"]
            named = (f'<a href="{e(PAGES[kind].format(did))}">{e(did)}</a>'
                     if hub.has_versions(kind, did) else f"<code>{e(did)}</code>")
            say = "From the organization's pack" if ent["state"] == "pack" else "Set here"
            if ent["request"]:
                act = self._not_used_waiting(ent["request"], kind, me, owner, back)
            elif owner:
                act = (f'<form method="post" action="/define/not-used/{kind}/{e(did)}/propose" class="inline">'
                       f'<input type="hidden" name="back" value="{e(back)}">'
                       f'<label class="visually-hidden" for="nu-{e(did)}">Why</label>'
                       f'<input id="nu-{e(did)}" name="reason" placeholder="Why" required>'
                       f'<label class="visually-hidden" for="nt-{e(did)}">Together with</label>'
                       f'<input id="nt-{e(did)}" name="together" placeholder="Together with (ids)" autocomplete="off">'
                       f'<button class="secondary">Use it here again</button></form>')
            else:
                act = ""
            rows.append(f"<tr><td>{named}</td><td>{say}</td><td>{act}</td></tr>")
        return (f'<div class="section" id="not-used"><h2>Not used here</h2><p class="muted">These {NOUNS[kind]}s come with a '
                f'module, and this organization does not use them. Using one here again is a proposal a second policy owner '
                f'approves.</p><div class="tablewrap"><table><thead><tr><th scope="col">{e(NOUNS[kind].capitalize())}</th>'
                f'<th scope="col">Said by</th><th scope="col"><span class="visually-hidden">Change</span></th></tr></thead>'
                f'<tbody>{"".join(rows)}</tbody></table></div></div>')

    def post_not_used(self, req, kind, did, verb):
        """Propose, approve or withdraw "not used here" (or using it here again) for a workflow, record type or view."""
        from ..leaveout import PAGES
        f, hub, me = self.form(req), self.hub, req["me"]
        back = str(f.get("back") or "")
        if not back.startswith("/") or back.startswith("//") or "\\" in back:
            back = PAGES[kind].format(did)
        if verb == "propose":
            hub.propose_leave_out(me, kind, did, f.get("reason", ""), f.get("together", ""))
        elif verb == "approve":
            hub.approve_leave_out(me, kind, did, self._alone_reason(req, f))
        else:
            hub.withdraw_leave_out(me, kind, did)
        raise self._redirect(back)

    def _name_of(self, kind: str, did: str, versions: list[dict]) -> str:
        """What a definition is called on its page: a record type's label (the newest text's when none is in force),
        else its id."""
        if kind != "type":
            return setup_flow.name_of(did) if kind == setup_flow.KIND else did
        rt = self.hub.record_types().get(did)
        if rt is not None and rt.label:
            return str(rt.label)
        for v in sorted(versions, key=lambda v: v["status"] == "draft"):   # one still being written names it only when nothing else does
            label = _doc(v["source"]).get("label")
            if isinstance(label, str) and label.strip():
                return label
        return schema.default_label(did)

    # ------------------------------------------------------------------------------------------ change one
    def _in_force(self, kind: str, did: str | None) -> str | None:
        """The text of the version in force (or the newest one, a draft last of all), None for a new definition."""
        from ..hub import NotFound
        if not did:
            return None
        versions = self.hub.definition_versions(kind, did)
        if not versions:
            raise NotFound(f"there is no {KINDS[kind + 's'][2]} {did!r}")
        return min(versions, key=lambda v: {"active": 0, "draft": 2}.get(v["status"], 1))["source"]

    @staticmethod
    def _module_aside(additions: list[tuple[str, str]]) -> str:
        """What modules added to the definition, read only, beside the editor: kept as it is on save."""
        if not additions:
            return ""
        parts = []
        for mid, text in additions:
            try:
                doc = remarks.loads(text)
            except remarks.TextError:
                doc = {}
            fields = "".join(f'<li><b>{e(str(f.get("label") or schema.default_label(str(f.get("name", "")))))}</b> '
                             f'<code>{e(str(f.get("name", "")))}</code> <span class="muted">'
                             f'{e(schema.field_type_words(str(f.get("type", "string"))))}{", required" if f.get("required") else ""}</span></li>'
                             for f in doc.get("field", []) if isinstance(f, dict))
            parts.append(f'<section class="fb-module" aria-label="Added by the {e(mid)} module"><h3>Added by the '
                         f'<span class="loz new">{e(mid)}</span> module</h3>'
                         + (f'<ul class="fb-mod-fields">{fields}</ul>' if fields else "")
                         + f'<details><summary>Its text</summary><pre class="code">{e(text)}</pre></details></section>')
        return ('<aside class="fb-aside card" aria-labelledby="fb-mods-h"><h2 id="fb-mods-h">From modules</h2>'
                '<p class="muted">Read only. What a module adds stays as it is when you save, after the organization\'s '
                'own text; it changes with the module (upgrade or remove it).</p>' + "".join(parts) + '</aside>')

    def page_definition_edit(self, req, kinds, did=None, *, source=None, note="", problems=None):
        """The editor: for a record type the form-based builder (``?as=json``: the text); for others the text. Only
        what the organization owns is edited; what modules added is shown beside it, read only."""
        kind, title, noun = KINDS[kinds]
        if kind == setup_flow.KIND:
            did = did or setup_flow.FLOW
            if source is None and req["query"].get("as") != "json":
                return self.page_setup_flow_edit(req, did)
        space = None
        if kind == "view":
            space = self.view_space_asked(req, did)
            if where := self.view_where(req, did, space):
                return where
            now = self._view_to_change(req["me"], did, space)
            in_force = now.source if now else None
        else:
            in_force = self._in_force(kind, did)
        additions = schema.module_additions(in_force or "")
        begun = self._begun(req, kind, did)
        written, said, _ = self._draft_opened(req, kind, did) if source is None else (None, "", None)
        if written is not None:
            note = said
        if kind == "type" and source is None and req["query"].get("as") not in ("json", "toml"):
            own = written if written is not None else schema.own_text(in_force) if in_force else ""
            doc = remarks.raw(own) if own.strip() else {}   # remarks and all: the form carries them as the keys it has no control for
            return self._builder(req, did, doc, note=note)
        opens = written if written is not None else in_force
        if kind == "gate" and source is None and req["query"].get("as") != "json" and self._as_condition(opens):
            return self.gate_form(req, did, remarks.raw(opens) if opens else {}, note=note)
        if source is None:
            [source] = as_written(kind, written if written is not None else schema.own_text(in_force) if in_force else "")
        probs = ('<div class="flash error" role="alert"><p>It was not saved. Fix these first:</p><ul>'
                 + "".join(f"<li>{e(p)}</li>" for p in self.told(problems)) + "</ul></div>") if problems else ""
        to_form = ('<button class="secondary" formaction="/define/views/design-from-text" formnovalidate>'
                   'Edit on the canvas</button>') if kind == "view" else ""
        views = self._type_views("json") if kind == "type" else ""
        editor = (f'<form method="post" action="/define/{kinds}/propose" class="card">{self._begun_field(begun)}{views}<label>{e(noun.capitalize())} '
                  f'({"Markdown" if kind == "skill" else "JSON"}) *<textarea name="source" rows="28" class="code" spellcheck="false" required '
                  f'data-check="/api/define/{kinds}/check{f"?space={e(urllib.parse.quote(space, safe=''))}" if space else ""}" data-status="def-status" aria-describedby="def-status">'
                  f'{e(source)}</textarea></label><div class="status" id="def-status" aria-live="polite" '
                  f'data-checked="1">{self._check_status(kind, source, space)}</div>'
                  + (f'<input type="hidden" name="did" value="{e(did)}">' if did else f'<input type="hidden" name="space" value="{e(space)}">' if space else "")
                  + (self.view_version_field(did) + f'<label>What changes and why<input name="note" value="{e(note)}"></label>' if kind == "view" else
                     f'<label>What changes and why *<input name="note" value="{e(note)}" required></label>') +
                  f'<div class="actions"><button class="primary">{"Save" if kind == "view" else "Propose"}</button>{self.view_and_me(problems) if kind == "view" else ""}{self._keep_button(kind)}{to_form}</div></form>')
        said = "Everyone who sees the view sees the change once it is saved." if kind == "view" else \
            self.then_approved(req["me"])
        body = (f'<p class="muted">{said}</p>{self.view_for(req["me"], now) if kind == "view" else ""}{self._draft_said(req["me"], kind, did, begun)}{probs}'
                f'<details class="card"><summary>How to write {schema.a_an(e(noun))}</summary><ul>{HELP[kind]}{HELP_REMARK if kind != "skill" else ""}</ul></details>'
                + (f'<div class="fb-layout">{editor}{self._module_aside(additions)}</div>' if additions else editor))
        name = did if did and kind == "view" else self._name_of(kind, did, self.hub.definition_versions(kind, did)) if did else ""
        crumbs = [(f"/define/{kinds}", title)] + ([(f"/define/{kinds}/{did}", name)] if did else [])
        return self.layout(req, f"{'Change' if kind == 'view' else 'Propose a change'}: {name}" if did else f"New {noun}", body, crumbs=crumbs,
                           actions=self.skill_file_form() if kind == "skill" and not did else "")

    # ------------------------------------------------------------------------------------------ a skill as a file
    @staticmethod
    def skill_file_link(sid: str) -> str:
        return f'<a class="btn subtle" href="/define/skills/{e(sid)}/file" download>Save as a file</a>'

    @staticmethod
    def skill_file_form() -> str:
        """Reading a skill's file into the editor."""
        return ('<form method="post" action="/define/skills/from-file" enctype="multipart/form-data" class="inline">'
                '<label class="btn secondary" style="cursor:pointer">From a file '
                '<input type="file" name="file" accept=".md,.json,text/markdown,application/json" required '
                'onchange="this.form.submit()" style="width:0;height:0;opacity:0;position:absolute"></label>'
                '<noscript><button class="secondary">Read it in</button></noscript></form>')

    def page_skill_file(self, req, did):
        """The skill in force as a file that a module or an overlay may ship (``skills/<id>.md``), for whoever may read its page."""
        from ..hub import NotFound
        row = next((v for v in self.hub.definition_versions("skill", did) if v["status"] == "active"), None)
        if row is None:
            raise NotFound(f"there is no skill {did!r} in force")
        [text] = as_written("skill", row["source"])
        kind, suffix = ("text/markdown", "md") if text_files.is_markdown(text) else ("application/json", "json")
        return Download(({"Content-Type": f"{kind}; charset=utf-8", "Content-Disposition": f'attachment; filename="{did}.{suffix}"',
                          "Content-Security-Policy": "default-src 'none'; sandbox"}, text.encode("utf-8")))

    def post_skill_file(self, req):
        """A skill's file, Markdown or JSON, opened in the editor: nothing is saved until it is proposed there, as any change is."""
        from ..hub import Invalid
        f = multipart(req).get("file")
        if not isinstance(f, tuple) or not f[2]:
            raise Invalid("Choose a skill's file, a .md or a .json.")
        if len(f[2]) > view_files.MAX_BYTES:
            raise Invalid(f"the file is too large for a skill (over {view_files.MAX_BYTES // 1024} KB)")
        try:
            [text] = as_written("skill", f[2].decode("utf-8"))
        except UnicodeDecodeError:
            raise Invalid("the file could not be read as a skill: it is not a text file") from None
        did = _doc(text).get("id")
        did = did if isinstance(did, str) and self.hub.definition_versions("skill", did) else None
        return self.page_definition_edit({**req, "method": "GET"}, "skills", did, source=text)

    @staticmethod
    def _as_condition(source: str | None) -> bool:
        """Whether a gate's text is one the form writes: a condition, not a module's code. (None: a new one is.)"""
        try:
            return not source or "code" not in remarks.raw(source)
        except remarks.TextError:
            return False

    def _check_text(self, kind: str, source: str, space: str | None = None) -> None:
        """DefinitionError with every problem of a text, a view's as it stands in its ``space``."""
        self.hub.check_view_text(source, space) if kind == "view" else self.hub.check_definition(kind, source)

    def _check_status(self, kind, source, space: str | None = None) -> str:
        """The check's verdict on the text as the page opens, rendered here so the page never depends on a
        request it may not get to finish (the script re-checks as you type)."""
        if not source.strip():
            return ""
        try:
            self._check_text(kind, source, space)
        except Exception as exc:  # noqa: BLE001 - every problem comes back in plain words
            problems = self.told(getattr(exc, "problems", [str(exc)]))
            n = len(problems)
            return (f'<span class="loz bad">{n} problem{"" if n == 1 else "s"}</span><ul class="ed-problems">'
                    + "".join(f"<li>{e(p)}</li>" for p in problems) + "</ul>")
        return '<span class="loz done">ready</span> Nova accepts this.'

    def post_definition_propose(self, req, kinds):
        from ..hub import Invalid
        kind, _, _ = KINDS[kinds]
        if kind == "view":
            self.save_view_from(req, lambda req, did, **k: self.page_definition_edit(req, "views", did, **k))
        f = self.form(req)
        doc = self.gate_from_form(f) if kind == "gate" and "source" not in f else None   # the form's controls, not the text
        try:
            out = self._kept_or_proposed(req["me"], kind, f.get("source", "") if doc is None else json_dumps(doc), f.get("note", ""),
                                         self._begun(req, kind, None), bool(f.get("keep")))
        except Invalid as exc:
            if doc is not None:
                return self.gate_form(req, f.get("did") or None, doc, note=f.get("note", ""), problems=exc.problems or [str(exc)])
            try:
                did = remarks.loads(schema.own_text(f.get("source", ""))).get("id")
            except remarks.TextError:
                did = f.get("did")
            did = did if isinstance(did, str) and self.hub.definition_versions(kind, did) else None
            return self.page_definition_edit(req, kinds, did, source=f.get("source", ""), note=f.get("note", ""),
                                             problems=exc.problems or [str(exc)])
        raise self._redirect(f"/define/{kinds}/{out[f'{kind}_id']}#v{out['version']}")

    # ------------------------------------------------------------------------------------------ the type builder
    @staticmethod
    def _type_views(now: str) -> str:
        """The three ways a record type is seen while it is changed, on top of each: a button for each, which takes what the page
        holds along, unsaved (``post_type_build``). The first button of a form is what Enter presses, so on the pages of the
        text that is Propose, unseen, as it was before these stood there (the builder has its own, Check)."""
        here = ' class="on" aria-current="true"'
        buttons = "".join(f'<button type="submit" formaction="/define/types/build" formnovalidate name="op" value="{op}"'
                          f'{here if op == now else ""}>{words}</button>'
                          for op, words in (("form", "Form"), ("preview", "Preview"), ("json", "Text")))
        enter = "" if now == "form" else '<button class="visually-hidden" tabindex="-1" aria-hidden="true">Propose</button>'
        return f'{enter}<div class="ed-tabs" role="group" aria-label="See the record type as">{buttons}</div>'

    def _type_draft(self, req, did, source: str, note: str = ""):
        """An unsaved change to a record type as people would meet it: what is wrong with it, then the preview an approver reads
        (``_proposed_type``), its changes from the version in force marked. The text goes along as it is, in a hidden field, so
        the form and the text come back with everything that was in them."""
        hub, problems = self.hub, []
        try:
            whole = hub.with_module_additions("type", source)   # with the fields modules added, which people meet too
            hub.check_definition("type", whole)
        except Exception as exc:  # noqa: BLE001 - every problem, in plain words
            whole, problems = source, self.told(getattr(exc, "problems", None) or [str(exc)])
        tid = _doc(whole).get("id")
        versions = hub.definition_versions("type", tid) if isinstance(tid, str) else []
        active = next((v for v in versions if v["status"] == "active"), None)
        drawn = self._proposed_type(whole, active, hub.record_type(tid) if active else None)
        said = ('<div class="flash error" role="alert"><p>Nova does not accept this yet. Fix these first'
                f'{"" if drawn else ": it cannot be shown until then"}.</p><ul>'
                + "".join(f"<li>{e(p)}</li>" for p in problems) + "</ul></div>") if problems else ""
        body = (f'<p class="muted">Nothing is saved yet: this is the change as you have it now.</p>'
                f'<form method="post" action="/define/types/propose" id="type-draft">{self._begun_field(self._begun(req, "type", did))}{self._type_views("preview")}'
                f'<input type="hidden" name="source" value="{e(source)}">'
                + (f'<input type="hidden" name="did" value="{e(did)}">' if did else "") + f'</form>{said}{drawn}'
                f'<div class="card"><label>What changes and why *<input form="type-draft" name="note" value="{e(note)}" required>'
                f'</label><div class="actions"><button form="type-draft" class="primary">Propose</button>'
                f'<button form="type-draft" class="secondary" name="keep" value="1" formnovalidate>Keep as a draft</button></div></div>')
        return self._type_page(req, did, body)

    def _type_page(self, req, did, body: str):
        """The page a record type is changed on, its form or its preview."""
        name = self._name_of("type", did, self.hub.definition_versions("type", did)) if did else ""
        crumbs = [("/define/types", "Record types")] + ([(f"/define/types/{did}", name)] if did else [])
        return self.layout(req, f"Propose a change: {name}" if did else "New record type", body, crumbs=crumbs)

    def post_type_build(self, req, kinds):
        """The builder's every button: add, remove or move a part (the form comes back with it), check, propose, or see the
        type as its form, its preview or its text (``_type_views``). The pages of the preview and of the text send the type as its
        ``source``, the form sends its controls. Works as plain form posts; the text it proposes is what the text editor would."""
        from ..hub import Invalid
        f = self.form(req)
        op = str(_one(f, "op") or "check")
        did = _one(f, "t.did") or _one(f, "did") or None
        did = did if did and self.hub.definition_versions("type", did) else None
        note = _one(f, "note")
        verb, _, arg = op.partition(":")
        if "source" in f:  # from the text, or from the preview of it: the text itself, as it was written
            source = _one(f, "source")
            if verb == "form":
                try:
                    doc = remarks.raw(schema.own_text(source))
                    problems = not_for_form(doc)
                except remarks.TextError as exc:
                    problems = [f"The record type is {exc}"]
                if problems:
                    return self.page_definition_edit(req, "types", did, source=source, note=note, problems=problems)
                return self._builder(req, did, doc, note=note)
        else:
            doc = doc_from_form(f, self._parent_of)
            if verb == "form":
                return self._builder(req, did, doc, note=note)
            if arg[:1].isdigit() and len(doc.get("field") or []) < _count(f, "f.n"):
                return self._builder(req, did, doc, note=note)  # a field went with its place: the button's number is of the rows before
            parent = self._parent_of(doc)
            if apply_op(doc, verb, arg, parent):
                return self._builder(req, did, doc, note=note, focus=focus_after(doc, verb, arg, parent))
            if verb in ("check", "propose", "keep") and (why := _no_first_one(doc)):
                return self._builder(req, did, doc, note=note, problems=[why])
            source = json_dumps(doc)
        if verb == "preview":
            return self._type_draft(req, did, source, note)
        if "source" in f or verb in ("json", "toml"):  # "toml": the older name of the button
            return self.page_definition_edit(req, "types", did, source=source, note=note)
        try:
            if verb in ("propose", "keep"):
                out = self._kept_or_proposed(req["me"], "type", source, note, self._begun(req, "type", did), verb == "keep")
            else:
                self.hub.check_definition("type", self.hub.with_module_additions("type", source))
        except Invalid as exc:
            return self._builder(req, did, doc, note=note, problems=exc.problems or [str(exc)])
        except Exception as exc:  # noqa: BLE001 - a DefinitionError: every problem, in plain words
            return self._builder(req, did, doc, note=note, problems=list(getattr(exc, "problems", [str(exc)])))
        if verb in ("propose", "keep"):
            raise self._redirect(f"/define/types/{out['type_id']}#v{out['version']}")
        return self._builder(req, did, doc, note=note, notice="Nova accepts this. Propose it when it is ready.",
                             ok=True)

    def _parent_of(self, doc: dict):
        """The record type of the organization ``doc`` extends; None for one that extends none, or a core base type (which has
        no page, no lifecycle and no version: ``schema.fields_above`` reads its fields)."""
        ext = doc.get("extends")
        return self.hub.record_types().get(ext) if isinstance(ext, str) else None

    def _builder(self, req, did, doc, *, note="", problems=None, notice="", ok=False, focus=""):
        body, additions, _ = self._builder_form(did, doc, note=note, problems=problems, notice=notice, ok=ok, focus=focus)
        begun = self._begun(req, "type", did)
        body = (f'<p class="muted">{self.then_approved(req["me"])}</p>{self._draft_said(req["me"], "type", did, begun)}{self._begun_field(begun, "type-builder")}'
                + (f'<div class="fb-layout"><div class="fb-main">{body}</div>{self._module_aside(additions)}</div>' if additions else body))
        return self._type_page(req, did, body)

    def _builder_form(self, did, doc, *, note="", problems=None, notice="", ok=False, focus=""):
        """The type builder's form for ``doc``, the module additions beside it, and the labels of the types."""
        hub = self.hub
        in_force = self._in_force("type", did)
        additions = schema.module_additions(in_force or "")
        mod_fields = [str(x.get("name")) for _, t in additions for x in _doc(t).get("field", [])
                      if isinstance(x, dict) and x.get("name")]
        known = hub.record_types()
        types = sorted(set(known) | set(schema.bases()))
        labels = {t: str(getattr(known.get(t) or schema.bases().get(t), "label", "") or t) for t in types}
        parent = self._parent_of(doc)  # a type of the organization: its fields and lifecycle are inherited
        saved = known.get(did) if did else None
        workflow_moves = [t for t in (saved.lifecycle or {}).get("transition", []) if t.get("by") == "workflow"] \
            if saved is not None and saved.lifecycle else []
        walked = {x for t in workflow_moves for x in (*t["from"], t["to"])}  # its workflow says where the work is finished in these
        finished = {x: x in saved.lifecycle["terminal"] and x not in saved.lifecycle["unmarked"] for x in walked}
        classes = [(d["id"], d.get("name") or d["id"]) for d in hub.data_classes()]
        under = saved if saved is not None and saved.lifecycle else parent  # the lifecycle a type under another has
        in_force = list((under.lifecycle or {}).get("transition", [])) if parent is not None and parent.lifecycle \
            and under is not None else []
        body = render_builder(doc, did=did, types=types, classes=classes, module_fields=mod_fields,
                              summaries={t: rt.summary for t in types if (rt := known.get(t) or schema.bases().get(t)) is not None},
                              problems=self.told(problems or []), note=note, notice=notice, ok=ok, focus=focus, labels=labels,
                              parent=parent, workflow_moves=workflow_moves, in_force_moves=in_force, finished=finished,
                              above=schema.fields_above(doc, parent), spaces=hub.space_types(),
                              kinds_of=lambda ups: [t for t in types if (rt := known.get(t) or schema.bases().get(t)) is not None
                                                    and any(rt.is_a(up) for up in ups)])
        return body, additions, labels

    def api_definition_check(self, req, kinds):
        kind, _, _ = KINDS[kinds]
        space = str(req["query"].get("space") or "") if kind == "view" else ""
        try:
            self._check_text(kind, str(self.body_json(req).get("source", "")), space if space and not self.hub.view_change_refusal(req["me"], space, "create") else None)
        except Exception as exc:  # noqa: BLE001 - every problem comes back in plain words
            return {"ok": False, "problems": self.told(getattr(exc, "problems", [str(exc)]))}
        return {"ok": True, "problems": []}

    def post_definition_verb(self, req, kinds, did, ver, verb):
        kind, _, _ = KINDS[kinds]
        me = req["me"]
        if verb == "approve":
            self.hub.approve(me, kind, did, int(ver), alone=self._alone_reason(req, f := self.form(req)), comment=f.get("comment", ""))
        elif verb == "withdraw":
            self.hub.withdraw(me, kind, did, int(ver), self.form(req).get("reason", ""))
        elif verb == "send":
            self.hub.send_draft(me, kind, did, int(ver), self.form(req).get("note", ""))
        elif verb == "drop":
            self.hub.drop_draft(me, kind, did, int(ver))
        else:
            out = self.hub.roll_back(me, kind, did, int(ver))
            raise self._redirect(f"/define/{kinds}/{did}#v{out['version']}")
        raise self._redirect(f"/define/{kinds}/{did}")

    def default_section(self, me: dict, what: str, did: str) -> str:
        """Of a definition, or a specification (``what``: its kind, or its type), that says something else than what it came with: going
        back to that, for whoever may propose it. Empty of any other, and while a proposal to go back waits."""
        may = me["kind"] == "person" and (self.hub.may_write(me, what) if what in specifications.KINDS else self.hub.is_policy_owner(me))
        by = self.hub.default_differs(what, did) if may else None
        if by is None:
            return ""
        return (f'<div class="section" id="default"><h2>Back to the default</h2><p class="muted">What is in force is not what came with {e(by)}. '
                f'Going back is a new version: a second policy owner approves it before it counts.</p>'
                f'<form method="post" action="/define/default/{e(what)}/{e(did)}"><button class="secondary">Propose the default</button></form></div>')

    def post_default(self, req, what, did):
        from ..hub import NotFound
        if what not in (*self.hub.KINDS, *specifications.KINDS):
            raise NotFound(f"there is no kind of definition {what!r}")
        self.hub.propose_default(req["me"], what, did)
        raise self._redirect(f"/records/{what}/{did}" if what in specifications.KINDS else self._page_of(what, did))

    def post_definition_retire(self, req, kinds, did, verb="retire"):
        """Propose retiring a definition; a second policy owner approves (or anyone of them withdraws) it."""
        kind, _, _ = KINDS[kinds]
        own = OWN_PAGES.get(kinds)
        page = f"{own}/{did}" if own else f"/define/{kinds}/{did}"
        if verb == "retire":
            self.hub.retire(req["me"], kind, did, self.form(req).get("reason", ""))
            raise self._redirect(page)
        if verb == "approve-retire":
            self.hub.approve_retirement(req["me"], kind, did, self._alone_reason(req, self.form(req)))
            raise self._redirect(own or f"/define/{kinds}")
        self.hub.withdraw_retirement(req["me"], kind, did)
        raise self._redirect(page)


# ============================================================================================== the type builder
# A record type as a form: its basics, fields, what it is part of, its lifecycle and its screens. The form is read
# into the same document the JSON holds (``doc_from_form``), written as JSON (``json_dumps``) and checked by the same
# validator; what the form does not show (a field's path, a type's signatures...) rides along, unchanged, in hidden
# inputs and is listed, so nothing is lost on the way through. Every button is a plain submit (``op``).
TOP_FORM = ("id", "extends", "abstract", "label", "plural", "key", "summary", "scheme", "order", "assignee", "due", "field",
            "lifecycle", "screen", "unique", "check")
FIELD_FORM = ("name", "label", "type", "required", "choices", "target", "help", "scale", "unit", "default", "identifier",
              "column", "min_rows", "max_rows")
SEVERAL = ("member", "reference", "choice")  # the kinds of field the form asks "May hold several" of
COLUMN_FORM = ("name", "label", "type", "required", "choices", "scale")
CHECK_FORM = ("when", "must", "message")
LC_FORM = ("field", "states", "initial", "locked", "terminal", "transition")
TR_FORM = ("from", "to", "by", "label", "requires")
SCREEN_FORM = ("id", "on", "tab", "fields", "label")
TAB_FORM = ("label", "fields")


SELF = "."  # how the form's lists of types name the type being written: it has no id yet, or one that may still change


def _one(f: dict, k: str) -> str:
    v = f.get(k, "")
    return str(v[-1] if isinstance(v, list) else v)


def _many(f: dict, k: str) -> list[str]:
    v = f.get(k)
    vals = v if isinstance(v, list) else [] if v is None else [v]
    out = []
    for x in vals:
        if x and x not in out:
            out.append(x)
    return out


def _count(f: dict, k: str) -> int:
    v = _one(f, k)
    return min(int(v), 500) if v.isdigit() else 0


def _split(words: str) -> list[str]:
    return [w.strip() for w in words.split(",") if w.strip()]


def _json(v: str) -> dict:
    try:
        out = json.loads(v) if v else {}
    except ValueError:
        return {}
    return out if isinstance(out, dict) else {}


def _doc(text: str) -> dict:
    try:
        return remarks.loads(text)
    except remarks.TextError:
        return {}


def _aot(v) -> bool:
    return isinstance(v, list) and bool(v) and all(isinstance(x, dict) for x in v)


def _tk(k: str) -> str:
    return str(k)


def _tv(v) -> str:
    """A value as it is shown beside a table's other settings: JSON, on one line."""
    return json.dumps(v, ensure_ascii=False, default=decimals.jsonable)


def json_dumps(doc: dict) -> str:
    """A record type's document as its text (``remarks.dumps``): its own keys, then its fields, lifecycle, other tables and
    screens, a ``remark`` first in its table."""
    def rank(k):
        v = doc[k]
        return -1 if k == remarks.REMARK else 0 if not (_aot(v) or isinstance(v, dict)) else {"field": 1, "lifecycle": 2,
                                                                                               "screen": 4}.get(k, 3)
    return remarks.dumps(_remark_first({k: doc[k] for k in sorted(doc, key=rank)}))


def _remark_first(node):
    """The data with a ``remark`` first in each table (where the writer's text has it), so a form that carried it along as
    one more key of its table leaves the text as it was."""
    if isinstance(node, dict):
        out = {k: _remark_first(v) for k, v in node.items() if k != remarks.REMARK}
        return {remarks.REMARK: node[remarks.REMARK], **out} if remarks.REMARK in node else out
    if isinstance(node, list):
        return [_remark_first(x) for x in node]
    return node


def not_for_form(doc: dict) -> list[str]:
    """The parts of a record type's text that are not in the shape the form shows them in (its fields one table, not a list; a
    choice's choices one word): opened there they would be lost or taken apart, so the text says so and stays. The check
    refuses each of them too, whatever the view."""
    def of(node, key) -> list[dict]:
        return [x for x in node.get(key) or [] if isinstance(x, dict)] if isinstance(node.get(key), list) else []
    lc = doc["lifecycle"] if isinstance(doc.get("lifecycle"), dict) else {}
    fields, moves, screens = of(doc, "field"), of(lc, "transition"), of(doc, "screen")
    tables = [("field", doc, "field"), ("screen", doc, "screen"), ("lifecycle.transition", lc, "transition"),
              *((f"field {f.get('name')}: column", f, "column") for f in fields),
              *((f"screen {x.get('id')}: tab", x, "tab") for x in screens)]
    lists = [("lifecycle.states", lc, "states"), ("lifecycle.locked", lc, "locked"),
             ("lifecycle.terminal", lc, "terminal"),
             *((f"field {f.get('name')}: choices", f, "choices") for f in fields),
             *((f"field {f.get('name')}: column {c.get('name')}: choices", c, "choices") for f in fields for c in of(f, "column")),
             *((f"lifecycle.transition to {t.get('to')!r}: requires", t, "requires") for t in moves),
             *((f"screen {x.get('id')}: fields", t, "fields") for x in screens for t in [x, *of(x, "tab")])]
    said = "{} is not {}, so the form cannot show it"
    return ([] if isinstance(doc.get("lifecycle", {}), dict) else [said.format("lifecycle", "one table")]) + [
        said.format(k, "the name of one field") for k in ("assignee", "due") if not isinstance(doc.get(k, ""), str)] + [
        said.format(where, "a list of tables") for where, node, key in tables if node.get(key) and not _aot(node[key])] + [
        said.format(where, "a list of words") for where, node, key in lists
        if node.get(key) and not (isinstance(node[key], list) and not any(isinstance(x, (dict, list)) for x in node[key]))]


def doc_from_form(f: dict, parent_of=None) -> dict:
    """The builder's form, read into a record type's document (what ``remarks.raw`` would read from its text). ``parent_of``: the
    organization's type that a document extends, if any (``DefinitionPages._parent_of``)."""
    s = lambda k: _one(f, k).strip()  # noqa: E731
    doc: dict = {}
    for k in ("id", "extends", "label", "plural", "summary", "scheme", "assignee", "due"):
        if s(f"t.{k}"):
            doc[k] = s(f"t.{k}")
    if s("t.abstract"):
        doc["abstract"] = True
    if s("t.key"):
        doc["key"] = s("t.key").upper()
    if s("t.order"):
        doc["order"] = int(s("t.order")) if re.fullmatch(r"-?\d{1,9}", s("t.order")) else s("t.order")
    keep = _json(_one(f, "t.keep"))
    for k, v in keep.items():
        if not (isinstance(v, dict) or _aot(v)) and k not in TOP_FORM or k == "key" and isinstance(v, dict):
            doc.setdefault(k, v)  # a key taken from a record (key = { from = ... }) rides along: the box shows it
    fields = []
    for i in range(_count(f, "f.n")):
        p = f"f.{i}."
        fd: dict = {"name": s(p + "name")}
        if s(p + "label"):
            fd["label"] = s(p + "label")
        _written_defaults(s, p, fd)
        choices = _many(f, p + "choices")
        choices += [c for c in _split(s(p + "add")) if c not in choices]
        theirs = _many(f, p + "choices_above")  # a field it narrows: the choices it is given, to untick
        if choices and (not theirs or set(choices) != set(theirs) or s(p + "choices_kept")) or theirs and not choices:
            fd["choices"] = choices
        target = [doc.get("id", "") if t == SELF else t for t in _many(f, p + "target")]
        if target:
            fd["target"] = target[0] if len(target) == 1 and not s(p + "target_list") else target  # a list of one stays a list
        if s(p + "help"):
            fd["help"] = s(p + "help")
        _field_extras(f, p, fd, s)
        for k, v in _json(_one(f, p + "more")).items():
            fd.setdefault(k, v)
        fields.append(fd)
    owner, pf = (s("t.owner"), s("t.part_field")) if s("t.kept") == "part" else ("", "")
    if owner:  # part of a record of the owner type: through a required reference to it
        name = pf or owner[:1].lower() + re.sub(r"\W", "_", owner[1:])
        fd = next((x for x in fields if x["name"] == name), None)
        if fd is None:
            fields.append({"name": name, "type": "reference", "required": True, "target": owner})
        else:
            fd["type"] = "reference"
            have = fd.get("target")
            if owner not in ([have] if isinstance(have, str) else list(have or [])):
                fd["target"] = owner
            fd["required"] = True
        doc["part_of"] = name
    elif pf:
        doc["part_of"] = pf
    gone = _kept_where(f, doc, fields, parent_of(doc) if parent_of else None)
    if fields:
        doc["field"] = fields
    if s("lc.narrow"):  # a type under another: only the moves it narrows are its own (the states are its parent's)
        lc: dict = {}
        rows = [_json(_one(f, f"tr.{i}.raw")) for i in range(_count(f, "tr.n"))]
        lc_rows = [r for r in rows if r]
        if s("nr.move") and s("nr.how") in ("drop", "workflow"):
            lc_rows.append({"label": s("nr.move"), **({"drop": True} if s("nr.how") == "drop" else {"by": "workflow"})})
        if lc_rows:
            lc["transition"] = lc_rows
        if _many(f, "lc.terminal"):
            lc["terminal"] = _many(f, "lc.terminal")
        for k, v in _json(_one(f, "lc.more")).items():
            lc.setdefault(k, v)
        if lc:
            doc["lifecycle"] = lc
    elif s("lc.on"):
        lc = {"field": s("lc.field") or "status"}
        states = _many(f, "lc.states")
        states += [x for x in _split(s("lc.add")) if x not in states]
        fd = next((x for x in fields if x["name"] == lc["field"]), None)
        if fd is not None and fd.get("type") == "choice":
            fd["choices"] = states  # the states are its field's choices: one list, kept in one place
        elif states:
            lc["states"] = states
        if s("lc.initial"):
            lc["initial"] = s("lc.initial")
        if _many(f, "lc.locked"):
            lc["locked"] = _many(f, "lc.locked")
        if _many(f, "lc.terminal"):
            lc["terminal"] = _many(f, "lc.terminal")
        for k, v in _json(_one(f, "lc.more")).items():
            lc.setdefault(k, v)
        moves = []
        for i in range(_count(f, "tr.n")):
            p = f"tr.{i}."
            t: dict = {}
            if _many(f, p + "from"):
                t["from"] = _many(f, p + "from")
            t["to"] = s(p + "to")
            if s(p + "by") and s(p + "by") != "anyone":
                t["by"] = s(p + "by")
            if s(p + "label"):
                t["label"] = s(p + "label")
            if _many(f, p + "requires"):
                t["requires"] = _many(f, p + "requires")
            for k, v in _json(_one(f, p + "more")).items():
                t.setdefault(k, v)
            moves.append(t)
        if moves:
            lc["transition"] = moves
        doc["lifecycle"] = lc
    for k, v in keep.items():
        if (isinstance(v, dict) or _aot(v)) and k not in TOP_FORM:
            doc.setdefault(k, v)
    if "u.n" in f:
        keys = []
        for i in range(_count(f, "u.n")):
            names = _many(f, f"u.{i}.fields")
            if names:
                # one name stays a list when the stored key was one ([["number"]]): saved unchanged, it is no change
                keys.append(names if len(names) > 1 or s(f"u.{i}.list") else names[0])
        if keys:
            doc["unique"] = keys
    elif "unique" in keep:
        doc["unique"] = keep["unique"]
    if "c.n" in f:
        checks = []
        for i in range(_count(f, "c.n")):
            p = f"c.{i}."
            ck = {k: s(p + k) for k in CHECK_FORM if s(p + k)}
            for k, v in _json(_one(f, p + "more")).items():
                ck.setdefault(k, v)
            if ck:
                checks.append(ck)
        if checks:
            doc["check"] = checks
    elif "check" in keep:
        doc["check"] = keep["check"]
    screens = []
    for i in range(_count(f, "s.n")):
        p = f"s.{i}."
        sc: dict = {"id": s(p + "id")}
        if _many(f, p + "on"):
            sc["on"] = _many(f, p + "on")
        tabs = []
        for j in range(_count(f, p + "tn")):
            q = f"{p}t.{j}."
            tab: dict = {"label": s(q + "label")} if s(q + "label") else {}
            tab["fields"] = _many(f, q + "fields")
            for k, v in _json(_one(f, q + "more")).items():
                tab.setdefault(k, v)
            tabs.append(tab)
        if tabs and s(p + "own"):
            sc.update(tabs.pop(0))   # its first tab was written on the screen itself: it stays written there
        if tabs:
            sc["tab"] = tabs
        for k, v in _json(_one(f, p + "more")).items():
            sc.setdefault(k, v)
        screens.append(sc)
    if screens:
        doc["screen"] = screens
    for name in gone:
        _without_field(doc, name)
    return doc


def _kept_where(f: dict, doc: dict, fields: list, parent) -> list[str]:
    """Where a type's records are kept, as the form's question says it (``render_builder``, "Where its records are kept"), written into
    ``doc`` and its ``fields``: ``owner``, the types that may own one, its own kind among them, and with that one what makes owner and
    parent one place (``places.moves_by_place``): the ``parent`` field of its tree narrowed to itself, else ``"parent": "owned_by"``. What
    the text says of these stays as it was written while the answer is the same. Returns the names of the fields that went with a
    place taken away."""
    s = lambda k: _one(f, k).strip()  # noqa: E731
    me, kept, was, places = doc.get("id", ""), s("t.kept"), s("t.in_was"), _many(f, "t.in")
    if kept == "above":  # its parent's owners, or some of them: all of them is what it has without a word
        if set(places) != set(_many(f, "t.in_above")) or s("t.in_said"):
            doc["owner"] = places[0] if len(places) == 1 and not s("t.in_list") else places
        return []
    if not kept:
        return []
    itself, says_parent = kept == "in" and bool(s("t.in_own")), "parent" in doc  # (over a field of its own: it stays)
    if kept != "in":
        places = []
    if itself:
        places.insert(int(was) if was.isdigit() else len(places), me)
    tree = "" if says_parent else _tree_field(doc, parent)
    row = next((x for x in fields if x["name"] == tree), None) if tree else None
    on = (row or {}).get("target") or []
    on = [on] if isinstance(on, str) else list(on)
    if places:
        doc["owner"] = places[0] if len(places) == 1 and not s("t.in_list") else places
        if s("t.hidden"):
            doc["hidden"] = True
        if s("t.owner_is_parent") and (itself or not was) or itself and not was and not tree and not says_parent:
            doc["parent"] = schema.OWNER_FIELD
    if itself and not was and tree and me not in on:  # newly under its own kind: the field that names the one it is under
        if row is None:
            fields.append(row := {"name": tree})
        row["target"] = [*on, me]
    elif was and not itself and me in on:
        row["target"] = [t for t in on if t != me]
        if not row["target"]:  # as the type above has it again
            for k in ("target", "type", "rel"):
                row.pop(k, None)
            if set(row) == {"name"}:
                fields.remove(row)
    gone = [schema.OWNER_FIELD] if s("t.in_had") and not places else []
    was_part = {"name": s("t.part_field"), "type": "reference", "required": True, "target": s("t.owner")}
    if s("t.part_had") and kept != "part" and was_part in fields:  # the field the form added for it, with nothing else said of it
        gone.append(was_part["name"])
    fields[:] = [x for x in fields if x["name"] not in gone]
    return gone


def _tree_field(doc: dict, parent) -> str:
    """The field by which a type sits under its own kind that it has from the type above it (``Page``'s ``parent``); empty for a type
    that has none, whose owner is then what it sits under."""
    rt = parent or schema.bases().get(str(doc.get("extends") or ""))
    held = (doc.get("base") if isinstance(doc.get("base"), dict) else {}).get("parent")
    if rt is None or not rt.parent or held is False or rt.owner and rt.parent == rt.owner["path"]:
        return ""
    return held if isinstance(held, str) else next((x["name"] for x in rt.fields if x["path"] == rt.parent), "")


def _without_field(doc: dict, name: str) -> None:
    """Takes a field that is gone out of the places of a type that name fields: its unique keys, moves and screens."""
    if isinstance(doc.get("unique"), list):
        keys = [[n for n in ([k] if isinstance(k, str) else k) if n != name] if name in k else k for k in doc["unique"]]
        doc["unique"] = [k for k in keys if k]
        if not doc["unique"]:
            doc.pop("unique")
    for t in (doc.get("lifecycle") or {}).get("transition") or []:
        if name in (t.get("requires") or []):
            t["requires"] = [n for n in t["requires"] if n != name]
            if not t["requires"]:
                t.pop("requires")
    for sc in doc.get("screen") or []:
        for tab in [*([sc] if "fields" in sc else []), *(sc.get("tab") or [])]:
            tab["fields"] = [n for n in tab.get("fields") or [] if n != name]


def _no_first_one(doc: dict) -> str:
    """Why no record of the type could ever be made, when it says its records are kept only under one another."""
    own = doc.get("owner")
    if not doc.get("id") or own not in (doc["id"], [doc["id"]]):
        return ""
    label = schema.mid_sentence(str(doc.get("label") or doc["id"]))
    return f"owner: {schema.a_an(label)} kept only under another {label} would have no first one: tick another place for it too"


def _written_defaults(s, p: str, fd: dict) -> None:
    """A field's or column's type and whether it is required, as the controls say, keeping what the text wrote: a
    ``"type": "string"`` or a ``"required": false`` the writer set out is only what the default says, but it was
    written, so it stays (a hidden ``type_kept`` or ``required_kept`` rides along with it, ``_kept_defaults``)."""
    typ = s(p + "type")
    inherited = s(p + "type_inherited")  # a narrowing that gave no type shows its parent's: left alone, it stays unsaid
    if typ and (typ != inherited if inherited else typ != "string" or s(p + "type_kept")):
        fd["type"] = typ
    if s(p + "required"):
        fd["required"] = True
    elif s(p + "required_kept"):
        fd["required"] = False


def _kept_defaults(p: str, d: dict) -> str:
    """The hidden controls that say the text wrote out what the default says (``_written_defaults``)."""
    return ((f'<input type="hidden" name="{p}type_kept" value="1">' if d.get("type") == "string" else "")
            + (f'<input type="hidden" name="{p}required_kept" value="1">' if d.get("required") is False else ""))


def _field_extras(f: dict, p: str, fd: dict, s) -> None:
    """What the form says of a field beyond its name, label, type, required, choices, target and help: its decimal
    places and unit, whether it names a record, what a new record's form starts it with, and a table's columns and
    rows. A control the field's type does not use is read only when it holds something, so the check says so."""
    typ = fd.get("type") or s(p + "type_inherited") or "string"
    if s(p + "scale"):
        fd["scale"] = int(s(p + "scale")) if re.fullmatch(r"\d{1,3}", s(p + "scale")) else s(p + "scale")
    if s(p + "unit"):
        fd["unit"] = s(p + "unit")
    if s(p + "identifier"):
        fd["identifier"] = True
    if typ == "list" and s(p + "holds") == "people":
        fd["people"] = True
    if typ in SEVERAL and s(p + "several"):
        fd["list"] = True
    dflt = {"date": "d.today", "datetime": "d.today", "member": "d.me", "boolean": "d.bool", "choice": "d.choice"}.get(typ)
    if dflt and s(p + dflt):
        v = s(p + dflt)
        fd["default"] = (v == "true") if typ == "boolean" else v
    for k in ("min_rows", "max_rows"):
        if s(p + k):
            fd[k] = int(s(p + k)) if re.fullmatch(r"\d{1,4}", s(p + k)) else s(p + k)
    cols = []
    for j in range(_count(f, p + "c.n")):
        q = f"{p}c.{j}."
        c: dict = {"name": s(q + "name")}
        if s(q + "label"):
            c["label"] = s(q + "label")
        _written_defaults(s, q, c)
        words = _split(s(q + "choices"))
        if words:
            c["choices"] = words
        if s(q + "scale"):
            c["scale"] = int(s(q + "scale")) if re.fullmatch(r"\d{1,3}", s(q + "scale")) else s(q + "scale")
        for k, v in _json(_one(f, q + "more")).items():
            c.setdefault(k, v)
        cols.append(c)
    if cols:
        fd["column"] = cols


def _asked_of_new(doc: dict, parent) -> list[str]:
    """What a new create screen starts with: the fields a record must have, those the type has without writing them first. Its
    state is left out: its lifecycle gives it."""
    own_lc = doc.get("lifecycle") if isinstance(doc.get("lifecycle"), dict) else None
    state = ((parent.lifecycle if parent is not None else None) or {}).get("field") \
        or (own_lc.get("field") or "status" if own_lc is not None else None)

    def needed(x: dict) -> bool:
        """Whether a field it writes is required, as it says or, where it does not say, as the field it narrows is."""
        under, _ = schema.field_under(doc, x, parent) or ({}, "")
        return bool(under.get("required") or x.get("required"))
    own = [x for x in doc.get("field") or [] if isinstance(x, dict) and x.get("name")]
    return [n for n in [*(f["name"] for f, _ in schema.fields_above(doc, parent) if f["required"]),
                        *(x["name"] for x in own if needed(x))] if n != state]


def apply_op(doc: dict, verb: str, arg: str, parent=None) -> bool:
    """Add, remove or move a part of the document, for a button of the builder; False for any other button. ``parent``: the
    organization's type it extends, if any."""
    nums = [int(x) for x in arg.split(".") if x.isdigit()]
    i = nums[0] if nums else -1
    fields = doc.get("field") if isinstance(doc.get("field"), list) else []
    lc = doc.get("lifecycle") if isinstance(doc.get("lifecycle"), dict) else None
    screens = doc.get("screen") if isinstance(doc.get("screen"), list) else []
    moves = (lc or {}).get("transition") if isinstance((lc or {}).get("transition"), list) else []
    if verb == "add-field":
        doc["field"] = fields + [{"name": ""}]
    elif verb == "change-field":
        if any(f["name"] == arg for f, _ in schema.fields_above(doc, parent)):
            doc["field"] = fields + [{"name": arg}]
    elif verb == "del-field":
        if 0 <= i < len(fields):
            fields.pop(i)
    elif verb in ("up-field", "down-field"):
        order = _movable(fields, parent)
        at = order.index(i) + (-1 if verb == "up-field" else 1) if i in order else -1
        if 0 <= at < len(order):
            fields[i], fields[order[at]] = fields[order[at]], fields[i]
    elif verb == "add-col":
        if 0 <= i < len(fields):
            fields[i]["column"] = list(fields[i].get("column") or []) + [{"name": ""}]
    elif verb == "del-col":
        cols = fields[i].get("column") if 0 <= i < len(fields) and isinstance(fields[i].get("column"), list) else []
        if len(nums) > 1 and 0 <= nums[1] < len(cols):
            cols.pop(nums[1])
    elif verb == "add-unique":
        doc["unique"] = list(doc.get("unique") or []) + [[]]
    elif verb == "del-unique":
        keys = doc.get("unique") if isinstance(doc.get("unique"), list) else []
        if 0 <= i < len(keys):
            keys.pop(i)
            if not keys:
                doc.pop("unique")
    elif verb == "add-check":
        doc["check"] = list(doc.get("check") or []) + [{"must": ""}]
    elif verb == "del-check":
        checks = doc.get("check") if isinstance(doc.get("check"), list) else []
        if 0 <= i < len(checks):
            checks.pop(i)
            if not checks:
                doc.pop("check")
    elif verb == "add-narrow":
        pass  # the move it narrows is read from the form (``doc_from_form``), with the rows it already has
    elif verb == "add-lifecycle":
        if lc is None:
            st = next((x for x in fields if x.get("name") == "status"), None)
            if st is None:
                st = {"name": "status", "type": "choice", "choices": ["open", "done"]}
                doc["field"] = fields + [st]
            states = list(st.get("choices") or ["open", "done"])
            doc["lifecycle"] = {"field": "status", "initial": states[0],
                                **({"terminal": ["done"]} if states == ["open", "done"] else {})}
            if st.get("type") != "choice":
                doc["lifecycle"]["states"] = states
            if len(states) > 1:
                doc["lifecycle"]["transition"] = [{"from": [states[0]], "to": states[1]}]
    elif verb == "del-lifecycle":
        doc.pop("lifecycle", None)
    elif verb == "add-trans":
        if lc is not None:
            lc["transition"] = moves + [{"to": ""}]
    elif verb == "del-trans":
        if 0 <= i < len(moves):
            moves.pop(i)
    elif verb == "add-screen":
        shared = doc.get("screens") if isinstance(doc.get("screens"), dict) else {}
        if "create" not in shared and not any("create" in (x.get("on") or []) or x.get("id") == "create" for x in screens):
            new = {"id": "create", "on": ["create"],
                   "tab": [{"label": "Main", "fields": _asked_of_new(doc, parent)}]}
        else:
            new = {"id": "", "tab": [{"fields": []}]}
        doc["screen"] = screens + [new]
    elif verb == "del-screen":
        if 0 <= i < len(screens):
            screens.pop(i)
    elif verb == "add-tab":
        if 0 <= i < len(screens):
            screens[i]["tab"] = list(screens[i].get("tab") or []) + [{"fields": []}]
    elif verb == "del-tab":
        if 0 <= i < len(screens) and len(nums) > 1 and 0 <= nums[1] < len(_screen_tabs(screens[i])):
            own = "fields" in screens[i]   # its first tab is written on the screen itself
            if own and nums[1] == 0:
                for k in ("fields", "label"):
                    screens[i].pop(k, None)
            else:
                screens[i]["tab"].pop(nums[1] - own)
    elif verb in ("up-on", "down-on"):  # a field in a tab's order: the screen, the tab, the place it is in
        on = _tab_fields(doc, nums)
        j = nums[2] + (-1 if verb == "up-on" else 1) if on else -1
        if on and 0 <= nums[2] < len(on) and 0 <= j < len(on):
            on[nums[2]], on[j] = on[j], on[nums[2]]
    else:
        return False
    return True


def _tab_fields(doc: dict, nums: list[int]) -> list:
    """The fields on the tab that a button's numbers name (screen, tab, place); none where there is no such tab."""
    tab = _at(_screen_tabs(_at(doc.get("screen"), nums[0])), nums[1]) if len(nums) == 3 else {}
    return tab.get("fields") or []


def _at(items, i: int) -> dict:
    return items[i] if isinstance(items, list) and 0 <= i < len(items) and isinstance(items[i], dict) else {}


def _movable(fields: list, parent) -> list[int]:
    """The places, among the fields a type writes, of those that stand where it writes them: each one, but under another record
    type (``parent``) a field it narrows, which stands where its parent has it."""
    return [k for k, x in enumerate(fields) if parent is None or not isinstance(x, dict) or parent.field(str(x.get("name"))) is None]


def _moved(before: str, order: list[int], i: int, up: bool) -> str:
    """The button to press again after a move up or down: the same one of the part in its new place, or the other where the
    part is now first or last. ``order``: the places it may be in; ``before``: the start of a button's id."""
    to = order.index(i) + (-1 if up else 1) if i in order else 0
    to = min(max(to, 0), max(len(order) - 1, 0))
    return f"{before}{order[to] if order else 0}-{'up' if to and (up or to == len(order) - 1) else 'down'}"


def focus_after(doc: dict, verb: str, arg: str, parent=None) -> str:
    """Where the keyboard goes after a button that changed the form: the part it added or moved."""
    i = int(arg.split(".")[0]) if arg.split(".")[0].isdigit() else 0
    n = lambda k, d=doc: len(d.get(k) or [])  # noqa: E731
    if verb in ("up-field", "down-field"):
        return _moved("b-f", _movable(doc.get("field") or [], parent), i, verb == "up-field")
    if verb in ("up-on", "down-on"):
        at = [int(x) for x in arg.split(".") if x.isdigit()]
        on = _tab_fields(doc, at)
        return _moved(f"b-s{at[0]}-t{at[1]}-o", list(range(len(on))), at[2], verb == "up-on") if on else ""
    return {"add-field": f"b-f{n('field') - 1}-name", "change-field": f"b-f{n('field') - 1}-label", "add-lifecycle": "b-lc-field",
            "add-trans": f"b-tr{n('transition', doc.get('lifecycle') or {}) - 1}-to",
            "add-screen": f"b-s{n('screen') - 1}-id", "add-tab": f"b-s{i}-add-tab"}.get(verb, "")


def _screen_tabs(sc: dict) -> list[dict]:
    """A screen's tabs; its own ``fields`` (and ``label``) are its first tab."""
    tabs = [t for t in (sc.get("tab") or []) if isinstance(t, dict)]
    if "fields" in sc:
        tabs.insert(0, {"label": sc.get("label", ""), "fields": sc["fields"]})
    return tabs


def locate(problem: str, doc: dict) -> str | None:
    """The form control (or part) a validator problem is about: ``field status: a choice needs choices`` is the
    choices of the field named status. None: the problem is about the type as a whole."""
    fields = [x for x in doc.get("field") or [] if isinstance(x, dict)]
    names = [str(x.get("name", "")) for x in fields]
    lc = doc.get("lifecycle") if isinstance(doc.get("lifecycle"), dict) else {}
    moves = [t for t in lc.get("transition") or [] if isinstance(t, dict)]
    screens = [x for x in doc.get("screen") or [] if isinstance(x, dict)]
    m = re.match(r"field (\S+?):(.*)", problem, re.S)
    if m:
        tok, rest = m.group(1), m.group(2)
        i = names.index(tok) if tok in names else int(tok) - 1 if tok.isdigit() and 0 < int(tok) <= len(fields) \
            else None
        if i is None:
            return None
        sub = ("choices" if "choice" in rest else "target" if "target" in rest or "record type" in rest
               else "type" if "unknown type" in rest else "name" if "a name is" in rest or "share this name" in rest
               else "label" if "label" in rest else "help" if rest.strip().startswith("help") else
               "scale" if "scale" in rest else "unit" if rest.strip().startswith("unit")
               else "identifier" if rest.strip().startswith("identifier")
               else {"choice": "default-choice", "boolean": "default-bool", "member": "default-me"}.get(
                   str(fields[i].get("type", "string")), "default") if rest.strip().startswith("default")
               else "min_rows" if "min_rows" in rest else "max_rows" if "max_rows" in rest else "")
        return f"b-f{i}-{sub}" if sub else f"b-f{i}"
    if problem.startswith("unique"):
        return "b-unique"
    if problem.startswith("check"):
        return "b-checks"
    if problem.startswith("lifecycle"):
        m = re.match(r"lifecycle\.transition to (['\"])(.*?)\1", problem)
        if m:
            i = next((k for k, t in enumerate(moves) if str(t.get("to", "")) == m.group(2)), None)
            return f"b-tr{i}" if i is not None else "b-lc"
        m = re.match(r"lifecycle\.transition: '(.*?)' is not one", problem)
        if m:
            i = next((k for k, t in enumerate(moves) if m.group(1) == t.get("to") or m.group(1) in (
                [t["from"]] if isinstance(t.get("from"), str) else t.get("from") or [])), None)
            return f"b-tr{i}" if i is not None else "b-lc"
        for k in ("initial", "field", "states", "locked", "terminal"):
            if problem.startswith(f"lifecycle.{k}") or (k == "states" and "list its states" in problem):
                return f"b-lc-{k}"
        return "b-lc"
    m = re.match(r"screen ([a-z0-9-]+)", problem)
    if m:
        i = next((k for k, sc in enumerate(screens) if sc.get("id") == m.group(1)), None)
        return f"b-s{i}" if i is not None else None
    if problem.startswith("screen:"):
        i = next((k for k, sc in enumerate(screens) if f" {sc.get('id')} " in f" {problem} "
                  or repr(str(sc.get("id"))) in problem), None)
        return f"b-s{i}" if i is not None else None
    for k in ("id", "extends", "abstract", "label", "plural", "key", "summary", "scheme", "order", "assignee", "due"):
        if problem.startswith(f"{k}:") or k == "key" and problem.startswith("key.from:"):
            return f"b-{k}"
    if problem.startswith("part_of:"):
        return "b-owner"
    if problem.startswith(("owner:", "hidden:")):
        return "b-in"
    return None


def _column_form(p: str, a: str, j: int, c: dict, text, select, btn, title: str) -> str:
    """One column of a table field, as controls: ``doc_from_form`` reads them back (``_field_extras``)."""
    q, b = f"{p}c.{j}.", f"{a}-c{j}"
    typ = str(c.get("type", "string"))
    words = str(c.get("label") or (schema.default_label(str(c.get("name"))) if c.get("name") else "New column"))
    ch = ", ".join(str(x) for x in c.get("choices") or [])
    return (f'<fieldset class="fb-field fb-col"><legend>Column {j + 1}: {e(words)}</legend>{_kept_defaults(q, c)}'
            f'<div class="fb-grid">'
            + text(f"{b}-name", q + "name", "Name", c.get("name", ""), help_="Letters, digits, _.")
            + text(f"{b}-label", q + "label", "Label", c.get("label", ""))
            + select(f"{b}-type", q + "type", "Type", [(t, schema.field_type_words(t)) for t in schema.COLUMN_TYPES], typ)
            + f'<div class="field fb-req"><label class="switch-row"><input type="checkbox" class="switch" '
              f'name="{q}required" value="1"{" checked" if c.get("required") else ""}> Required</label></div></div>'
            + '<div class="fb-grid">'
            + text(f"{b}-choices", q + "choices", "Choices (for a choice)", ch, help_="Separate them with commas.")
            + text(f"{b}-scale", q + "scale", "Decimal places (for a decimal)", c.get("scale", ""),
                   extra=' inputmode="numeric"') + '</div>'
            + more_hidden(q + "more", c, COLUMN_FORM)
            + '<div class="actions fb-row-actions">' + btn(f"del-col:{a[3:]}.{j}", "Remove column",
                                                          aria=f"Remove column {words} of {title}") + '</div></fieldset>')


def more_hidden(name: str, d: dict, keys) -> str:
    """What a part says that its controls do not: carried along, unchanged, in a hidden input."""
    rest = {k: v for k, v in d.items() if k not in keys}
    if not rest:
        return ""
    return (f'<input type="hidden" name="{name}" value="{e(json.dumps(rest, ensure_ascii=False, default=str))}">'
            f'<p class="fb-more muted">Also in its text (change it under Text): '
            + " · ".join(f"<code>{e(_tk(str(k)))} = {e(_tv(v))}</code>" for k, v in rest.items()) + "</p>")


def _ends_note(ends: list[str]) -> str:
    one = len(ends) == 1
    return (f'<p class="muted" id="b-lc-ends">No move leaves {" or ".join(f"<b>{e(x)}</b>" for x in ends)}. Tick {"it" if one else "them"} in '
            f'Finished in when the work on a record is finished there, or add a move out.</p>')


def _move_words(t: dict) -> str:
    """What a type under another says of one of its parent's moves (or one its workflow makes), in words."""
    label = str(t.get("label") or "")
    if t.get("drop") is True:
        return f"Not offered: {label}. Its records never make this move."
    if "to" in t:
        frm = t.get("from")
        frm = [frm] if isinstance(frm, str) else list(frm or [])
        held = [w for w, k in (("a check", "check"), ("fields to fill", "requires")) if t.get(k)]
        return (f"Its workflow's move {label}: from {', '.join(map(str, frm))} to {t['to']}"
                + (f", held back by {' and '.join(held)}" if held else ""))
    if t.get("by") == "workflow":
        return f"Left to its workflow: {label}. No person makes it by hand."
    return label + (f" (from {', '.join(map(str, [t['from']] if isinstance(t['from'], str) else t['from']))} only)"
                    if t.get("from") else "")


def _narrowing_form(parent, parent_words, lc, in_force, own_note, errs, at, err, select, btn, more, chips) -> str:
    """The lifecycle of a type under another: the states, and the moves, are its parent's; what it says is which of
    those moves it narrows. Each row of its own text is kept exactly as it is (a move its workflow makes with its
    checks included), whatever the form does not understand."""
    pdoc = parent.doc.get("lifecycle") if isinstance(parent.doc.get("lifecycle"), dict) else {}
    pwords = pdoc.get("labels") if isinstance(pdoc.get("labels"), dict) else {}
    pmoves = [str(t.get("label") or pwords.get(t.get("to")) or schema.state_words(t.get("to")))
              for t in pdoc.get("transition") or [] if isinstance(t, dict)]
    moves = [t for t in lc.get("transition") or [] if isinstance(t, dict)]
    said = {t.get("label") for t in moves}
    states = [str(x) for x in parent.states()]
    plc = parent.lifecycle or {}
    theirs, own = [x for x in plc.get("terminal") or [] if x not in plc["unmarked"]], [str(x) for x in lc.get("terminal") or []]
    ends = [x for x in (no_move_leaves(states, in_force, plc.get("final") or []) if in_force else []) if x not in {*theirs, *own}]
    out = [f'<fieldset class="fb-lc fb-narrow"{at("b-lc")}><legend class="visually-hidden">Lifecycle</legend>{err("b-lc")}'
           f'<input type="hidden" name="lc.on" value="1"><input type="hidden" name="lc.narrow" value="1">'
           f'<p>Its lifecycle is {e(parent_words)}&#39;s, read only here: the states '
           + ", ".join(f"<b>{e(x)}</b>" + (" (finished)" if x in {*theirs, *own} else "") for x in states)
           + f'. A type under it narrows its moves, never changes them.</p>',
           chips("b-lc-terminal", "lc.terminal", "Finished in too", [(x, x) for x in states if x not in theirs or x in own], own,
                 help_=f"Other states in which the work on one of these records is finished, beside {parent_words}'s."),
           own_note, more("lc.more", lc, ("transition", "terminal")), '</fieldset>']
    if ends:
        out.insert(-1, _ends_note(ends))
    out.append(f'<h3 class="fb-h3" id="b-lc-trans">Moves it narrows</h3>'
               f'<input type="hidden" name="tr.n" value="{len(moves)}">')
    if not moves:
        out.append(f'<p class="muted">None: it makes every move {e(parent_words)} does.</p>')
    for i, t in enumerate(moves):
        a = f"b-tr{i}"
        out.append(f'<div class="fb-field"{at(a)}>{err(a)}<p>{e(_move_words(t))}</p>'
                   f'<input type="hidden" name="tr.{i}.raw" value="{e(json.dumps(t, ensure_ascii=False, default=str))}">'
                   f'<div class="actions fb-row-actions">' + btn(f"del-trans:{i}", "Remove",
                                                                aria=f"Remove {t.get('label') or 'move'}") + '</div></div>')
    free = [m for m in pmoves if m not in said]
    if free:
        out.append('<div class="fb-grid">'
                   + select("b-nr-move", "nr.move", "A move of " + parent_words, [(m, m) for m in free], "",
                            blank="Choose…")
                   + select("b-nr-how", "nr.how", "What happens to it",
                            [("drop", "Not offered: its records never make it"),
                             ("workflow", "Left to its workflow: nobody makes it by hand")], "", blank="Choose…")
                   + '</div><div class="actions">' + btn("add-narrow", "Narrow it", cls="secondary") + '</div>')
    return "".join(out)


def no_move_leaves(states, moves, final=()) -> list[str]:
    """The states no move leaves (nothing starts after one), in the order of ``states``; whether the work is finished in a state is
    what the type and its workflow mark (``terminal``). A move from
    any state (``*``) leaves every state but a final one, as ``schema.leaves`` has it."""
    out = []
    for st in states:
        if st in final:
            out.append(st)
            continue
        for t in moves:
            frm = t.get("from") if isinstance(t, dict) else None
            frm = ["*"] if frm is None else [frm] if isinstance(frm, str) else list(frm)
            if st in frm or "*" in frm:
                break
        else:
            out.append(st)
    return out


def _type_options(types, labels) -> list[tuple[str, str]]:
    """A type for each of ``types`` in its label's words; two with one label say which is which."""
    words = {t: str((labels or {}).get(t) or t) for t in types}
    return [(t, words[t] if list(words.values()).count(words[t]) == 1 else f"{words[t]} ({t})") for t in types]


def render_builder(doc: dict, *, did, types, classes, module_fields, problems, note, notice, ok, focus, labels=None,
                   parent=None, workflow_moves=(), in_force_moves=(), above=(), kinds_of=None, spaces=(), finished=None,
                   summaries=None) -> str:
    """The builder's form for ``doc``: what ``doc_from_form`` reads back into the same document. ``parent``: the type
    it extends, when that is one of the organization's (its lifecycle is its own: the form edits only the moves it
    narrows). ``above``: the fields it has without writing them (``schema.fields_above``), which are listed, each with a
    button to change it for this type, and may be ticked wherever a field is named. ``kinds_of``: which of ``types`` stand where
    one of some types is asked for. ``summaries``: what each of ``types`` is, in a line. ``spaces``: those of ``types`` whose
    records are spaces. ``finished``: for each state its workflow in force has, whether that says the work is finished there."""
    fields = [x for x in doc.get("field") or [] if isinstance(x, dict)]
    names = [str(x.get("name", "")) for x in fields]
    parent_words = str((labels or {}).get(parent.id) or parent.id) if parent is not None else ""
    base_words = str((labels or {}).get(str(doc.get("extends") or "")) or doc.get("extends") or "")
    from_words = parent_words or base_words
    inherited = [f for f, of in above if of]
    narrow = parent is not None and bool(parent.lifecycle)
    given = {**{f["name"]: f" (from {from_words})" if of else " (its owner)" for f, of in above},
             **dict.fromkeys(module_fields, " (module)"), **dict.fromkeys(names, "")}
    # in the order the type has them: what its parent writes, narrowed or not, then its own, then what the core gives it
    first = [x["name"] for x in parent.doc.get("field") or [] if x["name"] in given] if parent is not None else []
    theirs = [f["name"] for f in parent.fields if f["name"] in given] if parent is not None else []
    own = [n for n in names if n not in theirs or n == schema.OWNER_FIELD]
    pick_opts = [(n, n + given[n]) for n in dict.fromkeys(
        [*first, *own, *module_fields, *(f["name"] for f, of in above if not of), *theirs, *given]) if n]
    unseen = {f["name"] for f, _ in above if f["show"] is False}  # no form draws one: not offered for a screen
    screen_opts = [(n, words) for n, words in pick_opts if n not in unseen]
    uniq = doc.get("unique")
    uniq_ok = uniq is None or (isinstance(uniq, list) and all(
        isinstance(k, str) or (isinstance(k, list) and all(isinstance(n, str) for n in k)) for k in uniq))
    checks = doc.get("check")
    checks_ok = checks is None or (isinstance(checks, list) and all(isinstance(c, dict) for c in checks))
    lc = doc.get("lifecycle") if isinstance(doc.get("lifecycle"), dict) else None
    lcf = str((lc or {}).get("field") or "status")
    lcfd = next((x for x in fields if x.get("name") == lcf), None)
    lc_owns = lc is not None and not narrow and lcfd is not None and lcfd.get("type") == "choice"
    states = [str(x) for x in ((lc or {}).get("states") or (lcfd or {}).get("choices") or [])] if lc else []
    # where its records are kept: asked here, but for a type under one that says it, which only names some of its parent's owners
    asks_kept = parent is None or not parent.owner
    held = doc.get("owner")
    held = [held] if isinstance(held, str) else held
    held = held if isinstance(held, list) and held and all(isinstance(t, str) for t in held) else []
    in_keys = [k for k, on in (("owner", held and not (parent is not None and parent.part_of)), ("hidden", asks_kept and held and doc.get("hidden") is True),
                               ("parent", asks_kept and held and doc.get("parent") == schema.OWNER_FIELD),
                               ("part_of", asks_kept and isinstance(doc.get("part_of"), str))) if on]
    po = doc.get("part_of") if "part_of" in in_keys else None
    pofd = next((x for x in fields if x.get("name") == po and x.get("type") == "reference"), None)
    owner = ""
    if pofd is not None:
        tg = pofd.get("target")
        owner = tg if isinstance(tg, str) else (tg or [""])[0]
    from_record = isinstance(doc.get("key"), dict)  # keyed from a record: its code starts each key
    keep = {k: v for k, v in doc.items() if (k not in TOP_FORM or k == "key" and from_record
                                             or k == "unique" and not uniq_ok or k == "check" and not checks_ok)
            and k not in in_keys}
    errs: dict = {}
    loose = []
    for p in problems:
        a = locate(p, doc)
        (errs.setdefault(a, []) if a else loose).append(p)

    def err(a):
        return (f'<ul class="fb-errors" id="{a}-err">' + "".join(f"<li>{e(p)}</li>" for p in errs[a]) + "</ul>"
                if a in errs else "")

    def at(a, help_id=""):
        by = " ".join(x for x in (help_id, f"{a}-err" if a in errs else "") if x)
        return (f' id="{a}"' + (' aria-invalid="true"' if a in errs else "")
                + (f' aria-describedby="{by}"' if by else "") + (" autofocus" if a == focus else ""))

    def text(a, name, label, value, *, help_="", req=False, extra=""):
        hid = f"{a}-help" if help_ else ""
        ctl = (f'<input name="{name}" value="{e("" if value is None or value is False else str(value))}"{at(a, hid)}{" required" if req else ""}{extra}>')
        return (f'<div class="field"><label>{e(label)}{" *" if req else ""}{ctl}</label>'
                + (f'<small class="help" id="{hid}">{help_}</small>' if help_ else "") + f'{err(a)}</div>')

    def select(a, name, label, options, chosen, *, blank=None, multiple=False, lines=None, help_=""):
        chosen = [chosen] if isinstance(chosen, str) else [str(c) for c in chosen or []]
        opts = list(options) + [(c, c) for c in chosen if c and c not in [v for v, _ in options]]
        if multiple:  # the ones picked first, in the order they were saved: a browser posts them in this order
            words = dict(opts)
            opts = [(c, words[c]) for c in chosen if c in words] + [(v, t) for v, t in opts if v not in chosen]
        html_ = ((f'<option value="">{e(blank)}</option>' if blank is not None else "")
                 + "".join(option(Choice(v, t, (lines or {}).get(v, "")), v in chosen) for v, t in opts))
        hid = f"{a}-help" if help_ else ""
        size = f' size="{min(max(len(opts), 2), 6)}"' if multiple else ""
        return (f'<div class="field"><label>{e(label)}<select name="{name}"{at(a, hid)}'
                f'{" multiple" + size if multiple else ""}>{html_}</select></label>'
                + (f'<small class="help" id="{hid}">{help_}</small>' if help_ else "") + f'{err(a)}</div>')

    def chips(a, name, legend, options, chosen, *, help_=""):
        chosen = [str(c) for c in chosen or []]
        order = chosen + [v for v, _ in options if v not in chosen]
        words = dict(options)
        boxes = "".join(f'<label class="radio multi"><input type="checkbox" class="opt-input" name="{name}" '
                        f'value="{e(v)}"{" checked" if v in chosen else ""}> <span>{e(words.get(v, v))}</span></label>'
                        for v in order)
        hid = f"{a}-help" if help_ else ""
        return (f'<fieldset class="choices options fb-chips"{at(a, hid)}><legend>{e(legend)}</legend>'
                + (boxes or '<span class="muted">None yet.</span>') + '</fieldset>'
                + (f'<small class="help" id="{hid}">{help_}</small>' if help_ else "") + err(a))

    def btn(op, words, *, cls="subtle", aria="", id_=""):
        return (f'<button type="submit" class="{cls}" name="op" value="{e(op)}" formnovalidate'
                + (f' aria-label="{e(aria)}"' if aria else "") + (f'{at(id_)}' if id_ else "") + f'>{e(words)}</button>')

    def order(a, where, names, words):
        """The fields ticked for a tab, one under another, each with the buttons that move it: nothing for fewer than two."""
        if len(names) < 2:
            return ""
        return (f'<details class="fb-order"{" open" if focus.startswith(a) else ""}><summary>Change their order</summary><ol>' + "".join(
            f'<li>{e(words.get(n, n))} '
            + (btn(f"up-on:{where}.{k}", "Move up", aria=f"Move {words.get(n, n)} up", id_=f"{a}{k}-up") if k else "")
            + (btn(f"down-on:{where}.{k}", "Move down", aria=f"Move {words.get(n, n)} down", id_=f"{a}{k}-down") if k < len(names) - 1 else "")
            + '</li>' for k, n in enumerate(names)) + '</ol></details>')

    def more(name, d, keys):
        rest = {k: v for k, v in d.items() if k not in keys}
        if not rest:
            return ""
        return (f'<input type="hidden" name="{name}" value="{e(json.dumps(rest, ensure_ascii=False, default=str))}">'
                f'<p class="fb-more muted">Also in its text (change it under Text): '
                + " · ".join(f"<code>{e(_tk(str(k)))} = {e(_tv(v))}</code>" for k, v in rest.items()) + "</p>")

    def where_kept():
        """The question of where the type's records are kept, with the answer its text gives (``_kept_where`` reads it back)."""
        opts = _type_options([t for t in [*(t for t in types if t in spaces), *(t for t in types if t not in spaces)] if t != tid], labels)
        listed = '<input type="hidden" name="t.in_list" value="1">' if isinstance(doc.get("owner"), list) else ""
        top = '<fieldset class="fb-part fb-kept"><legend>Where its records are kept</legend>'
        if not asks_kept:
            theirs = parent.owner["target"]
            named = ", ".join(w for _, w in _type_options(theirs, labels))
            if parent.part_of:
                return f'{top}<p class="muted">Only as a part of another record, as {e(from_words)} has it: {e(named)}.</p></fieldset>'
            return (f'{top}<input type="hidden" name="t.kept" value="above">{listed}'
                    + "".join(f'<input type="hidden" name="t.in_above" value="{e(t)}">' for t in theirs)
                    + ('<input type="hidden" name="t.in_said" value="1">' if set(held) == set(theirs) else "")
                    + chips("b-in", "t.in", f"In any of these, as {from_words} has it", _type_options(theirs, labels),
                            held if "owner" in doc else theirs, help_="Untick those this type is not kept in.") + '</fieldset>')
        now = "part" if po else "in" if held else "own"
        itself = held.index(tid) if tid in held else None
        tree = _tree_field(doc, parent)

        def answer(v, words, more_=""):
            return (f'<label class="radio"><input type="radio" name="t.kept" value="{v}"{at("b-kept") if v == now else ""}'
                    f'{" checked" if v == now else ""}> {words}</label>' + (f'<div data-kept="{v}">{more_}</div>' if more_ else ""))
        own_kind = (f'<label class="switch-row"><input type="checkbox" class="switch" name="t.in_own" value="1"'
                    f'{at("b-in-own", "b-in-own-help")}{" checked" if itself is not None else ""}> Under another of its own kind</label>'
                    '<small class="help" id="b-in-own-help">Its records then nest, one under another, and are dragged from place to place.</small>'
                    ) if parent is None or tree or itself is not None else ""
        return (top + "".join(f'<input type="hidden" name="{k}" value="{v}">' for k, v, on in (
            ("t.in_had", 1, held), ("t.in_was", itself, itself is not None), ("t.owner_is_parent", 1, "parent" in in_keys),
            ("t.part_had", 1, po)) if on) + listed
            + answer("own", "On their own")
            + answer("in", "In any of these", chips("b-in", "t.in", "Kept in", opts, [t for t in held if t != tid],
                     help_="A record is always kept in one of them. Which spaces offer the type is said by each space, not here.") + own_kind
                     + ('<label class="switch-row"><input type="checkbox" class="switch" name="t.hidden" value="1" checked> Reached only through '
                        'the record it is kept in: not listed on its own</label>' if "hidden" in in_keys else ""))
            + answer("part", "Only as a part of another record", '<div class="fb-grid">'
                     + select("b-owner", "t.owner", "Part of", _type_options(types, labels), owner, blank="Choose…", lines=summaries,
                              help_="A record that exists only inside one record of this type, and is reached through it.")
                     + text("b-part-field", "t.part_field", "Through the field", po or "",
                            help_="A required reference to that record; added if it has none.") + '</div>')
            + '</fieldset>')

    out = []
    if notice:
        out.append(f'<div class="flash {"success" if ok else "warning"}" role="status"><p>{e(notice)}</p></div>')
    if problems:
        out.append('<div class="flash error" role="alert"><p>It was not saved. Fix these first:</p><ul>' + "".join(
            f'<li><a href="#{locate(p, doc)}">{e(p)}</a></li>' if locate(p, doc) else f"<li>{e(p)}</li>"
            for p in problems) + "</ul></div>")
    form = ['<form method="post" action="/define/types/build" class="card fb" id="type-builder">',
            '<button type="submit" name="op" value="check" formnovalidate class="visually-hidden" tabindex="-1" '
            'aria-hidden="true">Check</button>',
            f'<input type="hidden" name="t.did" value="{e(did or "")}">', DefinitionPages._type_views("form"),
            '<h2 class="fb-h">Basics</h2>']
    if did:
        idf = text("b-id", "t.id", "Id", doc.get("id", did), extra=" readonly",
                   help_="The id stays: records of the type carry it.")
    else:
        idf = text("b-id", "t.id", "Id", doc.get("id", ""), req=True,
                   help_="Letters, digits and dashes, starting with a letter: <code>SiteNote</code>.")
    form.append('<div class="fb-grid">' + idf
                + text("b-label", "t.label", "Label", doc.get("label", ""), help_="What one record is called, e.g. Site note.")
                + text("b-plural", "t.plural", "Plural", doc.get("plural", ""), help_="What several are called, e.g. Site notes.")
                + (text("b-key", "t.key_from", "Key", f"from {(doc['key'] or {}).get('from', '')}", extra=" readonly",
                        help_="Each record is keyed by the code of the record it points at (WEB-12 for one whose "
                              "client is coded WEB). Change it in the type&#39;s JSON.")
                   if from_record else
                   text("b-key", "t.key", "Key", doc.get("key", ""),
                        extra=f' placeholder="{e(schema.default_key(str(doc.get("label") or "")))}" maxlength="8" '
                              'pattern="[A-Za-z][A-Za-z0-9]{0,7}" autocapitalize="characters"',
                        help_="Starts each of its records&#39; keys, as ENG starts ENG-12: one to eight letters and "
                              "digits. Left blank, it is taken from the label. Once records have it, it stays."))
                + select("b-scheme", "t.scheme", "Scheme", classes, doc.get("scheme", ""),
                         blank="Choose…", help_="Which lists of groups say who may view, create, edit, delete and move its records.")
                + text("b-order", "t.order", "Order", doc.get("order", ""), extra=' inputmode="numeric"',
                       help_="Where it sits on a subject's page (lower first).")
                + '</div>')
    tid = str(doc.get("id") or did or "")
    form.append('<fieldset class="fb-part"><legend>Based on</legend><div class="fb-grid">'
                + select("b-extends", "t.extends", "Based on", _type_options([t for t in types if t != tid], labels),
                         str(doc.get("extends") or ""), blank="Nothing: a type of its own", lines=summaries,
                         help_="Its records are records of that type too: it has that type&#39;s fields, access class, "
                               "key and lifecycle, and adds its own fields or narrows that type&#39;s (a field it "
                               "repeats gives only what it changes).")
                + '<div class="field"><label class="radio"><input type="checkbox" name="t.abstract" value="1"'
                + f'{at("b-abstract", "b-abstract-help")}{" checked" if doc.get("abstract") else ""}> Only the '
                'types under it have records</label><small class="help" id="b-abstract-help">Abstract: a record is always one '
                'of the types under it, and lists of it show them all.</small>' + err("b-abstract") + '</div>'
                + '</div></fieldset>')
    form.append(f'<div class="field"><label>Summary<textarea name="t.summary" rows="2"{at("b-summary")}>'
                f'{e(str(doc.get("summary", "")))}</textarea></label>{err("b-summary")}</div>')
    form.append(where_kept())

    def of_types(kinds):   # the fields of one value of these types: its own (one that narrows another's has its type), then the rest
        own = {}
        for fd in fields:
            n = str(fd.get("name") or "")
            under = (parent.field(n) if parent is not None else schema.repeated_base_field(doc, n)) if n else None
            own[n] = {**{k: (under or {}).get(k) for k in ("type", "list", "path", "label")}, **fd}
        every = {**own, **{f["name"]: f for f, _ in above if f["name"] not in own}}
        return [(n, str(f.get("label") or schema.default_label(n))) for n, f in every.items()
                if n and f.get("type") in kinds and not f.get("list") and "*" not in str(f.get("path") or "")]

    def as_above(key, none):   # left alone, the type does as the one it is based on
        up = parent if parent is not None else schema.bases().get(str(doc.get("extends") or ""))
        fd = next((f for f in up.fields if f["path"] == getattr(up, key)), None) if up is not None and getattr(up, key) else None
        return f"As its {parent_words or base_words}: {fd['label']}" if fd else none
    form.append('<fieldset class="fb-part"><legend>Who has it</legend><div class="fb-grid">'
                + select("b-assignee", "t.assignee", "The field that says who has a record", of_types(("member",)), str(doc.get("assignee") or ""),
                         blank=as_above("assignee", "No field: the record's own assignee"),
                         help_="Every record has an assignee. Pick a field only when these records name that person already, "
                               "such as an owner: it is then the one answer.")
                + select("b-due", "t.due", "The field that says when it is due", of_types(("date", "datetime")), str(doc.get("due") or ""),
                         blank=as_above("due", "No field says"),
                         help_="Past this date a record is urgent to whoever has it, until it is finished.")
                + '</div></fieldset>')
    # ---- fields
    form.append(f'<h2 class="fb-h">Fields</h2><input type="hidden" name="f.n" value="{len(fields)}">')
    ftypes = sorted(((t, schema.field_type_words(t)) for t in schema.FIELD_TYPES), key=lambda o: o[1].casefold())
    movable = _movable(fields, parent)
    parent_state = ((parent.lifecycle or {}).get("field") if parent is not None else None)

    def field_row(i, fd):
        p, a = f"f.{i}.", f"b-f{i}"
        name = str(fd.get("name", ""))
        # the field this one only changes, its parent's, its core base's or the core's reference to its owner: what it says is
        # what holds for this type, and what may not change is said in words, unless the text says something of it
        under, of = schema.field_under(doc, fd, parent) or ({}, "")
        whose = (from_words if of else "its owner") if under else ""
        asks = lambda k: not under or k in fd  # noqa: E731
        said = fd.get("type")  # a narrowing that gives no type of its own is the field it narrows: its kind
        typ = str(said or under.get("type") or "string")
        kind = {**({"list": under["list"]} if under else {}), **fd, "type": typ}
        title = str(fd.get("label") or under.get("label") or (schema.default_label(name) if name else "New field"))
        tg = fd.get("target")
        tg = [tg] if isinstance(tg, str) else [str(x) for x in tg or []]
        is_lc = lc is not None and lc_owns and name == lcf
        theirs = [str(c) for c in under.get("choices") or []]
        ch_now = [str(c) for c in (fd["choices"] if "choices" in fd else theirs)]
        show_ch = typ == "choice" or bool(fd.get("choices"))
        show_tg = typ == "reference" and name != schema.OWNER_FIELD or bool(tg)
        needed = bool(under.get("required")) and fd.get("required") is not False  # the type above requires it: it stays so

        def blank(k):
            """What holds for a box left blank, where the field above says it."""
            return f"Left blank: {e(str(under[k]))}, as {e(whose)} has it." if under.get(k) and of else \
                f"Left blank: {e(str(under[k]))}." if under.get(k) else ""
        if is_lc:
            ch = '<p class="muted fb-note">Its choices are the lifecycle\'s states, below.</p>'
        elif under and name == parent_state and "choices" not in fd:
            ch = f'<p class="muted fb-note">Its choices are the states of {e(whose)}&#39;s lifecycle.</p>'
        elif under:
            ch = ("".join(f'<input type="hidden" name="{p}choices_above" value="{e(c)}">' for c in theirs)
                  + (f'<input type="hidden" name="{p}choices_kept" value="1">' if set(fd.get("choices") or []) == set(theirs) else "")
                  + chips(f"{a}-choices", p + "choices", "Choices", [(c, c) for c in theirs], ch_now,
                          help_=f"{e(whose)}&#39;s. Untick those this type does without.")) if theirs else ""
        else:
            ch = (chips(f"{a}-choices", p + "choices", "Choices", [(str(c), str(c)) for c in fd.get("choices") or []],
                        fd.get("choices") or [], help_="Untick a choice to drop it.")
                  + text(f"{a}-add", p + "add", "Add choices", "", help_="Separate them with commas."))

        # what the row asks of what the field holds: where the text says it of another kind, it rides along with the rest
        holds = {k for k, on in (("people", typ == "list"), ("list", typ in SEVERAL and not is_lc)) if on and not under and fd.get(k) is True}

        def when(kinds, on, body, cls=""):
            """A part of the row for some kinds of field: unseen while it is of another, and left out where its kind cannot change."""
            if not on and under and not asks("type"):
                return ""
            return f'<div class="fb-when{cls}" data-fb-for="{kinds}"{"" if on else " hidden"}>{body}</div>'
        opened = " open" if (not name or any(k == a or k.startswith(a + "-") for k in errs)
                             or focus.startswith(a + "-")) else ""
        gist = " · ".join([schema.field_type_words(kind)] + (["required"] if fd.get("required") or needed else [])
                          + ([f"narrows the field from {schema.mid_sentence(from_words)}"] if of else
                             ["names the record it belongs to"] if under else [])
                          + ([", ".join(map(str, fd.get("choices") or []))] if fd.get("choices") and not is_lc else [])
                          + (["→ " + ", ".join("this type" if t == tid else dict(_type_options(tg, labels)).get(t, t) for t in tg)] if tg else []))
        above_dflt = under.get("form_default")
        dflt = fd.get("default", above_dflt)
        kept = above_dflt is not None and "default" not in fd  # a new record starts so already: a type under it cannot undo it

        def starts(k, value, words, id_):
            """The switch for what a new record's form starts a field with; on and locked where the field above says it."""
            if dflt == value and kept:
                return (f'<label class="switch-row"><input type="checkbox" class="switch"{at(id_)} checked disabled> {words}</label>'
                        f'<small class="help">As {e(whose)} has it.</small>')
            return (f'<label class="switch-row"><input type="checkbox" class="switch" name="{p}{k}" value="{value}"'
                    f'{at(id_)}{" checked" if dflt == value else ""}> {words}</label>')

        # what a new record starts as when the list is left alone
        alone = f"As {whose} has it: {({True: 'Yes', False: 'No'}).get(above_dflt, above_dflt)}" if kept else "Not chosen"
        cols = [c for c in fd.get("column") or [] if isinstance(c, dict)]
        rows = f"Left blank: as {e(whose)} has it." if under else ""
        extras = "".join([
            "" if under else when("list", typ == "list", select(
                f"{a}-holds", p + "holds", "What it lists", [("people", "People")], "people" if "people" in holds else "", blank="Words",
                help_="Words are typed, one per line. People, and groups of them, are picked by name.")),
            "" if under or is_lc else when(" ".join(SEVERAL), typ in SEVERAL, (
                f'<label class="switch-row"><input type="checkbox" class="switch" name="{p}several" value="1"{at(f"{a}-several")}'
                f'{" checked" if "list" in holds else ""}> May hold several</label>')),
            when("decimal", typ == "decimal" or "scale" in fd, text(
                f"{a}-scale", p + "scale", "Decimal places", fd.get("scale", ""), extra=' inputmode="numeric"',
                help_="Kept exactly, as many places after the point as this: 2 for money.")) if asks("scale") else "",
            when("number decimal", typ in ("number", "decimal") or "unit" in fd, text(
                f"{a}-unit", p + "unit", "Unit", fd.get("unit", ""), extra=' maxlength="20"',
                help_="Shown beside the value, e.g. kg or %.")) if asks("unit") else "",
            when("string", typ == "string" or bool(fd.get("identifier")),
                 f'<label class="switch-row"><input type="checkbox" class="switch" name="{p}identifier" value="1"'
                 f'{at(f"{a}-identifier")}{" checked" if fd.get("identifier") else ""}> What people name a record by '
                 f'(a number or a code)</label>') if asks("identifier") else "",
            when("date datetime", typ in ("date", "datetime") or dflt == "today",
                 starts("d.today", "today", "A new record starts at today's date", f"{a}-default")),
            when("member", typ == "member" or dflt == "me",
                 starts("d.me", "me", "A new record starts as the person making it", f"{a}-default-me")),
            when("boolean", typ == "boolean" or isinstance(dflt, bool), select(
                f"{a}-default-bool", p + "d.bool", "A new record starts as", [("true", "Yes"), ("false", "No")],
                "" if not isinstance(fd.get("default"), bool) else "true" if fd["default"] else "false", blank=alone)),
            "" if is_lc or under and name == parent_state else
            when("choice", typ == "choice" or isinstance(dflt, str) and dflt not in ("today", "me"), select(
                f"{a}-default-choice", p + "d.choice", "A new record starts as", [(c, c) for c in ch_now],
                fd["default"] if isinstance(fd.get("default"), str) and fd["default"] not in ("today", "me") else "",
                blank=alone, help_="One of its choices, put in when a person makes a record.")),
            when("table", typ == "table" or bool(cols), (
                f'<input type="hidden" name="{p}c.n" value="{len(cols)}"><h4 class="fb-h3">Columns</h4>'
                + "".join(_column_form(p, a, j, c, text, select, btn, title) for j, c in enumerate(cols))
                + '<div class="actions">' + btn(f"add-col:{i}", "Add a column", aria=f"Add a column to {title}") + '</div>'
                if asks("column") else "") + '<div class="fb-grid">'
                + text(f"{a}-min_rows", p + "min_rows", "Fewest rows", fd.get("min_rows", ""), extra=' inputmode="numeric"', help_=rows)
                + text(f"{a}-max_rows", p + "max_rows", "Most rows", fd.get("max_rows", ""), extra=' inputmode="numeric"', help_=rows)
                + '</div>', cls=" fb-columns")])
        # the type itself, which has no id yet or may still change it, and the others: under a field it narrows, those under its target
        within = kinds_of(under["target"]) if under.get("target") and kinds_of else types
        points = [(SELF, "This type"), *_type_options([t for t in within if t != tid], labels)]
        return (
            f'<div class="fb-field fb-fd"{at(a)}>{_kept_defaults(p, fd)}'
            + (f'<input type="hidden" name="{p}type_inherited" value="{e(typ)}">' if under and not said else "")
            + f'<details{opened}><summary><b>{i + 1}. {e(title)}</b>'
            + (f' <code>{e(name)}</code>' if name else "") + f' <span class="muted">{e(gist)}</span></summary>'
            f'<div class="fb-body" role="group" aria-label="{e(title)}">{err(a)}'
            + (f'<input type="hidden" name="{p}name" value="{e(name)}"><p class="muted fb-note"><code>{e(name)}</code>: '
               f'{e(schema.field_type_words(under))}, {f"as {e(whose)} has it" if of else "the record this one belongs to"}. What you '
               f'change here holds for this type only.</p>' if under else "") + '<div class="fb-grid">'
            + ("" if under else
               text(f"{a}-name", p + "name", "Name", name, req=False, help_="The key in the record: letters, digits, _."))
            + text(f"{a}-label", p + "label", "Label", fd.get("label", ""), help_=blank("label"))
            + (select(f"{a}-type", p + "type", "Type", ftypes, typ).replace("<select ", "<select data-fb-type ", 1) if asks("type") else "")
            + ('<div class="field fb-req"><label class="switch-row"><input type="checkbox" class="switch" checked disabled> Required</label>'
               f'<small class="help">{f"{e(whose)} requires it." if of else "Every record of the type has one."}</small>'
               + (f'<input type="hidden" name="{p}required" value="1">' if fd.get("required") else "") + '</div>' if needed else
               '<div class="field fb-req"><label class="switch-row"><input type="checkbox" class="switch" '
               f'name="{p}required" value="1"{" checked" if fd.get("required") else ""}> Required</label></div>')
            + '</div>'
            + when("choice", show_ch, ch)
            + when("reference", show_tg, (
                f'<input type="hidden" name="{p}target_list" value="1">' if isinstance(fd.get("target"), list) else "")
                + select(f"{a}-target", p + "target", "Points at", points, [SELF if t == tid else t for t in tg], multiple=True, lines=summaries,
                         help_=(f"Left alone: {e(', '.join(w for _, w in _type_options(under['target'], labels)))}, as {e(whose)} has it. Or some of "
                                "these" if under.get("target") else "The record types it may refer to")
                         + '<span class="by-ctrl"> (Ctrl or ⌘ to pick several)</span>.'))
            + extras
            + text(f"{a}-help", p + "help", "Help", fd.get("help", ""), help_=blank("help"))
            + more(p + "more", fd, (*FIELD_FORM, *holds)) + '</div></details>'
            + '<div class="actions fb-row-actions">'
            + (btn(f"up-field:{i}", "Move up", aria=f"Move {title} up", id_=f"{a}-up") if i in movable[1:] else "")
            + (btn(f"down-field:{i}", "Move down", aria=f"Move {title} down", id_=f"{a}-down") if i in movable[:-1] else "")
            + (f'<span class="muted">In {e(whose)}&#39;s order</span>' if i not in movable else "")
            + (btn(f"del-field:{i}", f"Leave it as {whose} has it" if of else "Leave it as it was", aria=f"Leave {title} as {whose} has it" if of else
                   f"Leave {title} as it was") if under else btn(f"del-field:{i}", "Remove", aria=f"Remove {title}")) + '</div></div>')
    form += [field_row(i, fd) for i, fd in enumerate(fields)]
    if above:
        where = "" if not inherited else f': {e(from_words)} comes with Nova' if parent is None else \
            f', said on <a href="/define/types/{e(urllib.parse.quote(parent.id))}">{e(from_words)}</a>'
        form.append(f'<details class="fb-inherited"{" open" if parent is None else ""}><summary><b>'
                    + (f"Fields from {e(from_words)}" if inherited else "The field that names its owner") + '</b> '
                    f'<span class="muted">{len(above)}{where}</span></summary>'
                    '<ul class="fb-mod-fields">' + "".join(
                        f'<li><b>{e(str(x.get("label") or x["name"]))}</b> <code>{e(x["name"])}</code> '
                        f'<span class="muted">{e(schema.field_type_words(x["type"]))}{", required" if x.get("required") else ""} · '
                        f'{f"from {e(from_words)}" if of else "its owner"}</span> '
                        + btn(f"change-field:{x['name']}", "Change it here", aria=f"Change {x.get('label') or x['name']} here") + '</li>'
                        for x, of in above)
                    + '</ul><p class="muted">Change one here to give it a label, help or a rule for this type only. '
                    + (f"It stays where {e(from_words)} has it: a screen gives another order." if parent is not None else
                       "It then stands where you put it among the fields above.") + '</p></details>')
    if module_fields:
        form.append(f'<p class="muted">Fields a module adds ({e(", ".join(module_fields))}) are listed beside the '
                    f'form: they are kept as they are.</p>')
    form.append('<div class="actions">' + btn("add-field", "Add field", cls="secondary") + '</div>')
    # ---- lifecycle
    form.append('<h2 class="fb-h">Lifecycle</h2>')
    own = doc.get("workflow")
    own = str((own.get("id") if isinstance(own, dict) else own) or "")
    own_note = ""
    if own:  # its own workflow's edges are its moves too: said where they are changed, not listed here
        own_note = (f'<p class="muted" id="b-lc-own">The moves its workflow makes are that workflow\'s edges, changed '
                    f'at <a href="/workflows/{e(urllib.parse.quote(own))}">/workflows/{e(own)}</a>. The moves '
                    f'listed here are the ones people make by hand.</p>')
    if narrow:
        form.append(_narrowing_form(parent, parent_words, lc or {}, in_force_moves, own_note, errs, at, err, select, btn,
                                    more, chips))
    elif lc is None:
        form.append('<p class="muted">No lifecycle: its records have no states to move through.</p>'
                    '<div class="actions">' + btn("add-lifecycle", "Add a lifecycle", cls="secondary") + '</div>')
    else:
        moves = [t for t in lc.get("transition") or [] if isinstance(t, dict)]
        flow = finished or {}  # what its workflow says, beside what it marks itself
        done = {*(str(x) for x in lc.get("terminal") or []), *(x for x, over in flow.items() if over)}
        ends = [x for x in (no_move_leaves(states, [*moves, *workflow_moves], lc.get("final") or []) if (moves or workflow_moves) else [])
                if x not in done and x not in flow]
        st_opts = [(x, x) for x in states]
        st_chips = [(x, x + (" (finished)" if x in done else "")) for x in states]
        form.append(f'<fieldset class="fb-lc"{at("b-lc")}><legend class="visually-hidden">Lifecycle</legend>'
                    f'{err("b-lc")}<input type="hidden" name="lc.on" value="1"><div class="fb-grid">'
                    + select("b-lc-field", "lc.field", "State field", pick_opts, lcf,
                             help_="The field that holds a record's state.")
                    + select("b-lc-initial", "lc.initial", "Starts in", st_opts, str(lc.get("initial") or ""),
                             blank="Choose…") + '</div>'
                    + chips("b-lc-states", "lc.states", "States", st_chips, states,
                            help_="In order. Untick a state to drop it.")
                    + text("b-lc-add", "lc.add", "Add states", "", help_="Separate them with commas.")
                    + chips("b-lc-locked", "lc.locked", "Locked in", st_opts, lc.get("locked") or [],
                            help_="States in which people change nothing but the state.")
                    + chips("b-lc-terminal", "lc.terminal", "Finished in", st_opts, lc.get("terminal") or [],
                            help_="States in which the work on a record is finished. One that no move leaves is ticked. A state of its workflow is "
                                  "marked there.")
                    + more("lc.more", lc, LC_FORM) + '</fieldset>')
        if ends:
            form.append(_ends_note(ends))
        form.append(own_note)
        form.append(f'<h3 class="fb-h3" id="b-lc-trans">Moves</h3><input type="hidden" name="tr.n" value="{len(moves)}">')
        for i, t in enumerate(moves):
            p, a = f"tr.{i}.", f"b-tr{i}"
            frm = t.get("from") or []
            frm = [frm] if isinstance(frm, str) else [str(x) for x in frm]
            words = str(t.get("label") or (f"Move to {t.get('to')}" if t.get("to") else "New move"))
            form.append(
                f'<fieldset class="fb-field"{at(a)}><legend>{e(words)}</legend>{err(a)}'
                + chips(f"{a}-from", p + "from", "From", st_opts + [("*", "Any state")], frm,
                        help_="None ticked: from any state.")
                + '<div class="fb-grid">'
                + select(f"{a}-to", p + "to", "To", st_opts, str(t.get("to") or ""), blank="Choose…")
                + select(f"{a}-by", p + "by", "Who moves it",
                         [("anyone", "Anyone who may write it"), ("workflow", "Not by hand (a workflow or a signature)")],
                         str(t.get("by") or "anyone"))
                + text(f"{a}-label", p + "label", "Button label", t.get("label", "")) + '</div>'
                + chips(f"{a}-requires", p + "requires", "Fields it requires", pick_opts, t.get("requires") or [],
                        help_="Filled in before the move is made.")
                + more(p + "more", t, TR_FORM)
                + '<div class="actions fb-row-actions">' + btn(f"del-trans:{i}", "Remove", aria=f"Remove {words}")
                + '</div></fieldset>')
        form.append('<div class="actions">' + btn("add-trans", "Add a move", cls="secondary")
                    + btn("del-lifecycle", "Remove the lifecycle") + '</div>')
    # ---- unique
    if uniq_ok:
        keys = [[k] if isinstance(k, str) else list(k) for k in uniq or []]
        form.append(f'<h2 class="fb-h" id="b-unique">Unique</h2><p class="muted">Fields, or groups of fields that '
                    f'together, whose values no two records share (an invoice number; a part and its serial).</p>'
                    f'<input type="hidden" name="u.n" value="{len(keys)}">{err("b-unique")}')
        for i, names_ in enumerate(keys):
            form.append(f'<div class="fb-field">'
                        + (f'<input type="hidden" name="u.{i}.list" value="1">' if not isinstance(uniq[i], str) else "")
                        + chips(f"b-u{i}", f"u.{i}.fields", f"Unique {i + 1}: fields", pick_opts,
                                                          names_)
                        + '<div class="actions fb-row-actions">' + btn(f"del-unique:{i}", "Remove",
                                                                        aria=f"Remove unique {i + 1}") + '</div></div>')
        form.append('<div class="actions">' + btn("add-unique", "Add a unique key", cls="secondary") + '</div>')
    # ---- checks
    if checks_ok:
        rows = [c for c in checks or []]
        form.append(f'<h2 class="fb-h" id="b-checks">Checks</h2><p class="muted">A rule a record must meet whenever it '
                    f'is saved: a condition over <code>record</code> (<code>record.amount &gt; 0</code>), what to tell '
                    f'the person when it fails, and optionally when it applies.</p>'
                    f'<input type="hidden" name="c.n" value="{len(rows)}">{err("b-checks")}')
        for i, ck in enumerate(rows):
            p, a = f"c.{i}.", f"b-c{i}"
            form.append(f'<fieldset class="fb-field"{at(a)}><legend>Check {i + 1}</legend>{err(a)}<div class="fb-grid">'
                        + text(f"{a}-must", p + "must", "It must hold", ck.get("must", ""),
                               help_="A condition over record.")
                        + text(f"{a}-message", p + "message", "Otherwise say", ck.get("message", ""))
                        + text(f"{a}-when", p + "when", "Only when", ck.get("when", ""),
                               help_="Left empty: always.") + '</div>'
                        + more(p + "more", ck, CHECK_FORM)
                        + '<div class="actions fb-row-actions">' + btn(f"del-check:{i}", "Remove",
                                                                        aria=f"Remove check {i + 1}") + '</div></fieldset>')
        form.append('<div class="actions">' + btn("add-check", "Add a check", cls="secondary") + '</div>')
    # ---- screens
    screens = [x for x in doc.get("screen") or [] if isinstance(x, dict)]
    form.append(f'<h2 class="fb-h">Screens</h2><input type="hidden" name="s.n" value="{len(screens)}">')
    shared = doc.get("screens") if isinstance(doc.get("screens"), dict) else {}
    if shared:
        form.append('<p class="muted">Shared with other record types: ' + ", ".join(
            f'{e(str(n))} is <a href="/define/screens/{e(str(sid))}">{e(str(sid))}</a>' for n, sid in shared.items())
            + '. Which ones it uses is changed under Text.</p>')
    elif not screens:
        form.append('<p class="muted">No screens: forms show every field, in order.</p>')
    for i, sc in enumerate(screens):
        p, a = f"s.{i}.", f"b-s{i}"
        tabs = _screen_tabs(sc)
        on = sc.get("on") or []
        on = [on] if isinstance(on, str) else on
        part = [f'<fieldset class="fb-field"{at(a)}><legend>Screen {e(str(sc.get("id") or i + 1))}</legend>{err(a)}'
                + '<div class="fb-grid">' + text(f"{a}-id", p + "id", "Id", sc.get("id", ""),
                                                 help_="Lower case: create, edit, view, or a move's own.") + '</div>'
                + chips(f"{a}-on", p + "on", "Shown to", [(o, o) for o in schema.OPS], on),
                f'<input type="hidden" name="{p}tn" value="{len(tabs)}">'
                + (f'<input type="hidden" name="{p}own" value="1">' if "fields" in sc else "")]
        for j, tab in enumerate(tabs):
            q = f"{p}t.{j}."
            on_it = [str(n) for n in tab.get("fields") or []]
            part.append(f'<div class="fb-tab">' + text(f"{a}-t{j}-label", q + "label", f"Tab {j + 1}",
                                                         tab.get("label", ""))
                        + chips(f"{a}-t{j}-fields", q + "fields", "Fields on it, in order", screen_opts, on_it)
                        + order(f"{a}-t{j}-o", f"{i}.{j}", on_it, dict(screen_opts))
                        + more(q + "more", tab, TAB_FORM)
                        + '<div class="actions">' + btn(f"del-tab:{i}.{j}", "Remove tab",
                                                        aria=f"Remove tab {j + 1}") + '</div></div>')
        part.append(more(p + "more", sc, SCREEN_FORM) + '<div class="actions fb-row-actions">'
                    + btn(f"add-tab:{i}", "Add tab", id_=f"{a}-add-tab")
                    + btn(f"del-screen:{i}", "Remove screen", aria=f"Remove screen {sc.get('id') or i + 1}")
                    + '</div></fieldset>')
        form.append("".join(part))
    form.append('<div class="actions">' + btn("add-screen", "Add screen", cls="secondary") + '</div>')
    if keep:
        form.append(f'<input type="hidden" name="t.keep" value="{e(json.dumps(keep, ensure_ascii=False, default=str, sort_keys=True))}">'
                    '<details class="fb-keep"><summary>Other settings (change them under Text)</summary>'
                    f'<pre class="code">{e(json_dumps(keep))}</pre></details>')
    if loose:
        form.append('<ul class="fb-errors">' + "".join(f"<li>{e(p)}</li>" for p in loose) + '</ul>')
    form.append(f'<h2 class="fb-h">Propose it</h2><label>What changes and why *<input name="note" value="{e(note)}" '
                f'required></label><div class="actions">'
                '<button type="submit" class="primary" name="op" value="propose">Propose</button>'
                + btn("check", "Check", cls="secondary") + btn("preview", "Preview", cls="secondary")
                + btn("keep", "Keep as a draft", cls="secondary")
                + '</div></form>')
    out.append("".join(form))
    return "".join(out)
