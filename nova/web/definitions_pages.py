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
import unicodedata
import urllib.parse
from html import escape as e

from .. import agent_reads, actions, approval_rules, blocks, remarks, permission_lines, screen_rows, screen_widgets
from .. import schema
from .. import screens as screensmod
from .. import decimals
from .. import files_in
from .. import gates
from .. import setup_flow
from .. import specifications
from .. import text_files
from .. import type_changes
from .. import type_keys
from .. import view_files
from .. import workflow_naming
from .. import workflow_says
from ..definition_records import type_of
from ..setup_space import SETUP_REF
from ..workflows import DefinitionError
from .settings_form_pages import SettingsFormPages
from . import definitions_kept
from . import from_file
from . import setup_flow_pages
from .draft_pages import DraftPages, Says, as_written
from .screen_kind import ScreenPages
from .picker import Choice, mark, option
from .records_pages import Download, multipart
from .setup_flow_pages import SetupFlowPages

KINDS = {"types": ("type", "Record types", "record type"), "screens": ("screen", "Screens", "screen"),
         "views": ("view", "Views", "view"), "skills": ("skill", "Skills", "skill"), "workflows": ("workflow", "Workflows", "workflow"),
         "gates": ("gate", "Gates", "gate"), "setup": ("setup", "Setup's workflow", "workflow"), "blocks": ("block", "Blocks", "block"), "actions": ("action", "Actions", "action"),
         "settings": ("settings", "Settings pages", "settings page")}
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
    "settings": ('<li><code>id</code>, <code>title</code> and <code>summary</code> (what they are for).</li><li><code>"field"</code>, a list: each '
                 'has a <code>name</code>, a <code>label</code>, a <code>kind</code> (text, long, number with its '
                 '<code>min</code> and <code>max</code>, amount, date, yes_no, choice with its <code>choices</code>, words: a list of '
                 'short texts, ticked where it names <code>choices</code>, person, group, url), <code>help</code>, <code>required</code> and <code>default</code> (the value to begin '
                 'with).</li><li>Everybody here reads settings: none holds a password or a key.</li>'),
}


# said under the help of every kind but a skill: the text is JSON, and a table is explained in a remark of its own
HELP_REMARK = ('<li>The text is JSON, written in one layout whatever you type. It has no comments: to explain a table, '
               'give it <code>"remark": "..."</code> (any table: a type, a field, a state, a widget; for more than one line, '
               'a list of lines). A remark is for people: it is read by nothing that runs, and by no agent. A change '
               'of remarks or layout alone needs no approval.</li>')


class DefinitionPages(DraftPages, SetupFlowPages, ScreenPages, SettingsFormPages):
    """Mixed into the web App."""

    def definition_routes(self, R):
        k = "(?P<kinds>types|screens|views|skills|gates|setup|settings)"
        self.setup_flow_routes(R)
        R("GET", rf"/define/{k}/new", self.page_definition_edit)
        R("POST", rf"/define/{k}/propose", self.post_definition_propose)
        R("POST", r"/define/(?P<kinds>types)/build", self.post_type_build)
        self.screen_routes(R)
        R("POST", r"/define/settings/build", self.post_settings_build)
        R("POST", rf"/api/define/{k}/check", self.api_definition_check)
        R("POST", r"/define/(?P<kinds>types|screens|views|skills)/from-file", self.post_definition_file)
        R("POST", r"/(?P<kinds>workflows)/from-file", self.post_definition_file)
        R("POST", r"/define/skills/(?P<did>[\w-]+)/check", self.post_skill_check)
        R("GET", r"/define/skills/(?P<did>[\w-]+)/file", self.page_skill_file)
        R("GET", rf"/define/{k}/(?P<did>[\w-]+)", self.page_definition)
        R("GET", rf"/define/{k}/(?P<did>[\w-]+)/edit", self.page_definition_edit)
        R("POST", rf"/define/{k}/(?P<did>[\w-]+)/(?P<ver>\d{{1,9}})/(?P<verb>approve|withdraw|rollback|send|drop)".replace("|views", ""),
          self.post_definition_verb)
        R("POST", r"/define/together", self.post_join)
        R("GET", r"/define/together/(?P<tid>[\w-]+)", self.page_together)
        R("POST", r"/define/together/(?P<tid>[\w-]+)/(?P<verb>approve|withdraw)", self.post_together)
        R("POST", r"/define/(?P<kinds>types|screens|skills|gates|workflows|blocks|actions|settings)/(?P<did>[\w.-]+)/"
                  r"(?P<verb>retire|approve-retire|withdraw-retire)",
          self.post_definition_retire)
        R("POST", r"/define/default/(?P<what>[A-Za-z]+)/(?P<did>[\w.-]+)", self.post_default)
        R("POST", r"/define/not-used/(?P<kind>workflow|type|view)/(?P<did>[\w-]+)/(?P<verb>propose|approve|withdraw)",
          self.post_not_used)

    def from_chat_note(self, kind: str, did: str, version: int, author: str, event: tuple[str, str] | None = None) -> str:
        """One line above a proposed version's changes when a model wrote it from the chat (its ``<kind>.proposed`` event
        says ``via: "model"``, ``nova/mcp_setup.py``): the approver reads it as they would anything a model wrote."""
        action, subject = event or (f"{kind}.proposed", f"{kind}:{did}")
        ev = self.hub.db.events.find_one({"action": action, "subject": subject, "data.version": version})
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
        return says._replace(body=self.came_from(req["me"], kind, did) + says.body + self.used_section(req["me"], kind, did) + self.default_section(req["me"], kind, did))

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
        if hub._by_setup_flow(kind) and flow.move(at := hub.setup_stage_of(row), setup_flow.IN_FORCE) is None:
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
        return (self.settings_search_box() + self.closed_spaces_section(me) + self.unopened_work_section(me) + self.waiting_holds_section(me) + self.org_key_reminder(me) + self.next_steps(me) + self.setup_team(me)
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
        if kind == "screen":
            versions = screen_widgets.rows_told(hub, me, versions)
        active = next((v for v in versions if v["status"] == "active"), None)
        owner = me["kind"] == "person" and hub.is_policy_owner(me)
        main = []
        if active:
            text = (f'<details class="section"><summary>The text of v{active["version"]} (JSON)</summary>'
                    f'<pre class="code">{e(active["source"])}</pre></details>')
            summary = self._type_summary(me, did, active["version"]) if kind == "type" else \
                self._screen_summary(me, did, active["version"]) if kind == "screen" else \
                self.gate_summary(gates.parse(active["source"]), f"In force: v{active['version']}") if kind == "gate" else \
                self.settings_form_summary(me, did, active["source"], active["version"]) if kind == "settings" else \
                f'<div class="section"><h2>In force: v{active["version"]}</h2>{self.flow_text_said(active["source"])}</div>' if kind == setup_flow.KIND else ""
            main.append(summary + text if summary else
                        f'<div class="section"><h2>In force: v{active["version"]}</h2>'
                        f'<pre class="code">{e(as_written(kind, active["source"])[0])}</pre></div>')
        if kind == "skill" and active:
            main.append(self.skill_check_section(me, did, active["source"]))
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
                if kind == "screen" and (pick := v.get("pick")):
                    chat += self._pick_said(me, pick)
                was = hub.record_type(did) if kind == "type" and active else None
                # below the table, not in it: a form in a table's cell does not fold to a phone's width
                proposals.append(f'<div class="card"><h3>Before you approve v{v["version"]}</h3>{chat}'
                                 f'{self.gate_stands_html(me, did, v["source"]) if kind == "gate" else ""}'
                                 f'{self.gate_try_html(req, did, v) if kind == "gate" else ""}'
                                 f'{self._proposed_text(kind, v, active, was, self._impact_notes(impact))}'
                    f'{self._still_to_say(v["source"], None) if kind == "type" else ""}'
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
        if kind == "type" and active:
            main.insert(0, self._still_to_say(active["source"], did) + self._drawn_said(me, did))
        if kind == "type":
            main.insert(0, self._flash(req=req) + self.type_access_waiting(req, did))
        edit = "" if kind == "settings" and not owner else \
            f'<a class="btn" href="/define/{kinds}/{e(did)}/edit">{"Edit" if kind == "screen" else "Propose a change"}</a>'
        return Says(name, "".join(main), (f"/define/{kinds}", title), edit + (self.skill_file_link(did) if kind == "skill" and active else ""))

    def _drawn_said(self, me: dict, did: str | None) -> str:
        """Where the screens that a type's text draws are now (``screen_rows.said_of``); nothing for a type that draws none."""
        got = screen_rows.said_of(self.hub, did) if did else []
        if not got:
            return ""
        lines = []
        for name, sid, edited, why in got:
            edit = (f' <a href="/define/screens/{e(sid)}/edit" aria-label="Edit the screen of {e(name)}">Edit it</a>'
                    if sid and self._may_screen(me, sid) and not self._shut_definition(me, "screen", sid) else "")
            if sid is None:
                lines.append(f"<li>“{e(name)}” is only in this text, as it can't be a screen of its own: {e(why)}.</li>")
                continue
            sc = self.hub.screen(sid)
            link = f'<a href="/define/screens/{e(sid)}">{e(sc.title if sc else sid)}</a>' if not self._shut_definition(me, "screen", sid) else "a screen you may not open"
            lines.append(f"<li>“{e(name)}” is the screen {link}, edited since: where a screen specification names it, what it shows "
                         f"counts, and not what this text says.{edit}</li>" if edited else
                         f"<li>“{e(name)}” is also the screen {link}. A change here is written into it. Once the screen itself is edited, "
                         f"it is shown as it was left.{edit}</li>")
        return ('<div class="card" id="drawn-screens"><h3>Where the screens in this text are now</h3><p>A screen is now a screen of '
                'its own, which the screen specifications name.</p><ul>' + "".join(lines) + "</ul></div>")

    def _still_to_say(self, source: str, in_force: str | None) -> str:
        """What is still to be said of a type's records, a line each with where: the states they move through, while one that names no access
        scheme (#783) has no lifecycle and no workflow is given it, and who may see and make them, while nobody is on a list. One that names
        no scheme and goes by the line of a type above it says that. ``in_force``: the type's id where ``source`` is the version in force; None
        for a proposed one."""
        hub = self.hub
        try:
            rt = hub.record_types()[in_force] if in_force else \
                hub.check_definition("type", hub.with_module_additions("type", source), legacy=True)
        except Exception:  # noqa: BLE001 - one that no longer checks is said so beside this
            return ""
        own = remarks.raw(schema.own_text(source)).get("scheme")
        line = above = None
        if not own and permission_lines.written(hub):
            line = permission_lines.by_type_of(permission_lines.in_force(hub, permission_lines.STANDARD))(rt)
            if line is not None and rt.id not in line["types"]:
                above = next((t for t in rt.ancestors if t in line["types"]), None)
                if above and rt.data_class != hub.record_types_for_reading()[above].data_class:
                    above = None
        inherited = ""
        if above:
            said = hub.record_types_for_reading()[above].label
            inherited = (f'<p class="muted fb-still">Who may do what with its records: as {e(said)} has it, by '
                         f'<a href="/records/{permission_lines.STANDARD}">Standard</a>.</p>')
        if rt.data_class not in {schema.unsaid_scheme(t) for t in (rt.id, *rt.ancestors)}:
            return inherited
        out = []
        if not rt.lifecycle and not remarks.raw(schema.own_text(source)).get("workflow") \
                and not any(x["type"] in (rt.id, *rt.ancestors) for x in specifications.workflows_given(hub)):
            kind = specifications.kind_of(hub, specifications.WORKFLOWS)
            out.append('Its records have no states until a workflow is applied to them: give it one of the <a href="/workflows">workflows</a> '
                       f'in a <a href="/records/{kind}">{schema.mid_sentence(specifications.KINDS[kind].label)}</a>.')
        nobody = []   # what of seeing and making its records nobody will be able to do
        if rt.id not in hub.record_types():
            nobody = [verb for act, verb in (("view", "see"), ("create", "make")) if not (above and permission_lines.on(line, act))]
        elif not any(hub.scheme_viewers(x.partition(":")[2]) for x in hub.lists_anywhere(rt.id)):
            nobody = ["see", "make"]
        if nobody:
            where = '<a href="/records/PermissionSpecification">permission specification</a>'
            out.append(f"Nobody may {' or '.join(nobody)} its records until a {where} says who.")
        return inherited + "".join(f'<div class="flash warning fb-still"><p>{x}</p></div>' for x in out)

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
        impact = self.checked_note(kind, v["source"]) + impact
        preview = self._proposed_type(v["source"], active, was) if kind == "type" else self.flow_text_said(v["source"]) if kind == setup_flow.KIND \
            else self._proposed_screen(v) if kind == "screen" else ""
        return (f'{preview}{impact}<details{"" if preview else " open"}><summary>Changes to the text</summary>'
                f'<pre class="diff">{self._diff(diff)}</pre></details>')

    def _proposed_screen(self, v: dict) -> str:
        """A proposed screen in words, for whoever approves it: its tabs in order, and on each the fields by the names people
        read them by, with their widths. "" for a text that is no screen, whose difference is then what there is to read."""
        try:
            sc = screensmod.parse(v["source"])
        except DefinitionError:
            return ""
        rt = self.hub.record_type(sc.of_type) if sc.of_type else None

        def entry(t, n):
            if w := t.get("widgets", {}).get(n):
                words = w["title"] or schema.default_label(w["widget"].rpartition(".")[2])
            else:
                f = (rt.field(rt.own_field_name(n) or n) if rt is not None else None) or {}
                words = f.get("label") or schema.default_label(n)
            wide = "placed" if n in t.get("at", {}) else f'{t["widths"][n]} of 12 columns' if n in t.get("widths", {}) else ""
            return f"<li>{e(str(words))}" + (f' <span class="muted">{wide}</span>' if wide else "") + "</li>"

        tabs = "".join(f'<h4>{e(t["label"] or "Details")}</h4><ul>' + "".join(entry(t, n) for n in t.get("order", t["fields"])) + "</ul>"
                       for t in sc.tabs)
        return f'<div class="screen-proposed"><p>As version {e(str(v["version"]))} shows it:</p>{tabs}</div>'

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
            if not files_in.kept(hub, tid):
                raise NotFound("there is no such proposed change")
            return self.layout(req, "A change to specifications", self.specifications_together(me, tid), crumbs=[("/", "Your work")])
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
        named = hub.named_in(rows)
        moved = workflow_naming.moved_on(hub, named) if named else ""
        chat = next(filter(None, (self.from_chat_note(k, d, r["version"], r["author"]) for k, d, r in parts)), "")
        names = {(kind, did): e(schema.sentence(hub._together_name(kind, row))) for kind, did, row in parts}
        links = "".join(f'<li><a href="#{e(kind)}-{e(did)}">{name}</a></li>' for (kind, did), name in names.items())
        if named:
            drawn += self._named_line(me, named, rows)
            links += f'<li><a href="#named">{e(schema.sentence(specifications.called(hub, named["ref"], me)))}</a></li>'
        stop = "".join(f"<p>{names[kind, did]} has changed since: version {newer} was approved after this was proposed.</p>"
                       for kind, did, newer in hub.stale_together(tid))
        if stop:
            stop += "<p>None of it can be approved: propose all of it again on what is in force.</p>"
        elif moved:
            stop = f"<p>{e(moved)}.</p>"
        elif unfit:
            stop = "<p>None of it can be approved: it does not fit what is in force now, as said below.</p>"
        specs, more, shut = self.brought_specifications(me, tid)
        if specs:
            links += '<li><a href="#specifications">Specifications</a></li>'
        if shut and not stop:
            stop = "<p>You may not approve this: part of it is a specification you may not open.</p>"
        said = f'<div class="flash warning stale" role="status">{stop}</div>' if stop else ""
        # (what a workflow proposed with its line reaches is said under the specification; on its own it reaches nothing yet)
        reaching = [(kind, did) for kind, did, _ in parts if not (named and (kind, did) == ("workflow", named["workflow"]))]
        return (f'{chat}{said}<nav aria-label="On this page"><ul>{links}<li><a href="#decide">The decision</a></li></ul></nav>'
                f'{drawn}{self._for_this_approver(me, parts)}{specs}{self.views_note(gone)}{self.reach_note(me, reaching)}{self._decide_together(me, tid, bool(stop), more)}')

    def _for_this_approver(self, me: dict, parts: list[tuple]) -> str:
        """What a definition's own page says to the one who reads it and nobody else, so it is no part of what is worked out once for
        all (``_worked_out``): what an action that stands for a module's gives and where it runs, when a workflow runs by the clock,
        and what a step would fail on as things stand."""
        from ..hub import HubError
        hub, out = self.hub, ""
        for kind, did, row in parts:
            said, notes = "", []
            try:
                if kind == "action":
                    said = self._stands_in(me, did, actions.parse(row["source"]))
                elif kind == "workflow":
                    wf = hub.workflow(did, row["version"])[0]
                    notes = [*([self.clock_words(me, wf)] if wf.in_spaces else []), *hub.action_check_notes(did, row["version"], me)]
            except (HubError, DefinitionError):
                pass   # what is wrong with it is said where it is drawn
            if notes:
                said += self._impact_notes(notes)
            if said:
                out += f'<section class="section"><h2>{e(schema.sentence(hub._together_name(kind, row)))}</h2>{said}</section>'
        return out

    def _named_line(self, me: dict, named: dict, rows: list[tuple[str, dict]]) -> str:
        """The line of a workflow specification that is proposed with a workflow: what it says, and the spaces that use it."""
        hub, ref = self.hub, named["ref"]
        rt = hub.record_type(named["type"])
        title = next((hub._together_name(k, r) for k, r in rows if r.get("named_in")), named["workflow"])
        over = ""
        if not self._record_closed(me, ref):   # what its own page tells whoever signs it, read with the workflow as it will be
            kind, rid = ref.split("/", 1)
            source = next((r["source"] for _, r in rows if r.get("named_in")), "")
            new = {named["workflow"]: source} if source and hub._active_workflow(named["workflow"]) is None else {}
            with specifications.proposing(new):
                over = self.specification_over(me, hub.record_type(kind), ref, hub.records.read(kind, rid))
        return (f'<section class="section" id="named"><h2>{e(schema.sentence(specifications.called(hub, ref, me)))}</h2>'
                f'<p>{self.record_link(ref)} gets a line: {e(rt.plural if rt else named["type"])} follow {e(title)}.</p>{over}</section>')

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
        # a screen with a picture reads otherwise for whoever may not open it (``screen_widgets.told``): never kept for the next reader
        if any(kind == "screen" and any("picture" in r["source"] for r in self.hub.definition_versions(kind, did)) for kind, did, _ in parts):
            return None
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
        if kind == "screen":
            [row], versions = (screen_widgets.rows_told(self.hub, self._local.me, x) for x in ([row], versions))
        active = next((x for x in versions if x["status"] == "active"), None)
        wrong = [*got["problems"], *got["broken"]]
        if row.get("named_in"):   # it is named with this change, as said below
            got = {**got, "impact": [n for n in got["impact"] if workflow_naming.UNNAMED not in n]}
        if wrong:
            impact = ('<div class="error" role="alert"><p>It does not fit what is in force now:</p><ul>'
                      + "".join(f"<li>{e(schema.sentence(p))}</li>" for p in wrong) + "</ul></div>")
        elif unfit and not got["impact"]:
            impact = '<p class="muted">What else it changes is not worked out while another of them has problems.</p>'
        else:
            impact = self._impact_list(got["impact"]) if kind == "workflow" else self._impact_notes(got["impact"])
        drawn = (self._proposed_flow(row, versions, impact, f"set-{did}") if kind == "workflow" else
                 self._code_of(kind, row) + (self.gate_stands_html(self._local.me, did, row["source"]) if kind == "gate" else "")
                 + self._proposed_text(kind, row, active, was if active else None, impact))
        if kind == "workflow":
            drawn += self.version_records(self._local.me, row)
        note = f'<p>Note: {e(row["note"])}</p>' if said and row["note"] else ""
        return (f'<section class="section" id="{e(kind)}-{e(did)}"><h2>{e(schema.sentence(self.hub._together_name(kind, row)))}</h2>'
                f'{note}{drawn}</section>')

    def _code_of(self, kind: str, row: dict) -> str:
        """What a proposed block or own action does, whole, for that is what Approve signs. "" for another kind, and for a text that
        cannot be read: what is wrong with it is said below."""
        try:
            if kind == "action":
                return self._action_body(actions.parse(row["source"]), self._local.me)
            return self._block_runs(blocks.parse(row["source"], self.hub.pack)) if kind == "block" else ""
        except DefinitionError:
            return ""

    def _decide_together(self, me: dict, tid: str, stopped: bool, more: str = "") -> str:
        """One Approve and one Decline for the whole change; in place of Approve, why this person or anyone may not. It is asked of one of
        them, any, for all (``approval_refusal``); ``stopped``: the top of the page says why nobody may."""
        hub = self.hub
        kind, row = next(((k, r) for k, r in hub.rows_together(tid) if hub._by_setup_flow(k)), hub.rows_together(tid)[0])
        refused, said = hub.approval_refusal(me, row), ""
        if not stopped and not (me["kind"] == "person" and hub.is_policy_owner(me)):
            said = f'<p class="muted">It waits for {e(hub.policy_owners_words())}{" who did not propose it" if hub.second_person_asked(row)[0] else ""}.</p>'
        elif not stopped and refused and not hub.may_approve_alone(me, refused) and not hub.approve_refusal(me, kind, row):
            said = f'<p class="muted">You may not approve this: {e(refused)}.</p>'
        return (f'<section class="card" id="decide"><h2>The decision</h2>{said}<div class="filters">'
                + self.decision(me, kind, row, f"/define/together/{e(tid)}", '<p class="muted">None of it can be approved, as said at the top of this page.</p>' if stopped else None, more)
                + "</div></section>")

    def _decided(self, rows: list[tuple[str, dict]]) -> str:
        """What became of the change, and each definition's own page."""
        hub, (kind, row) = self.hub, rows[0]
        named = hub.named_in(rows)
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
        if named:
            links += f"<li>{self.record_link(named['ref'])}</li>"
        links += "".join(f"<li>{self.record_link(ref)}</li>" for ref in (files_in.kept(hub, row["together"]) or {}).get("specs", ()))
        return f'<div class="card" role="status">{said}<ul>{links}</ul></div>'

    def post_together(self, req, tid, verb):
        hub, me, f = self.hub, req["me"], self.form(req)
        if verb == "approve":
            alone = self._alone_reason(req, f)
            hub.approve_together(me, tid, alone=alone, comment=f.get("comment", ""), specs_seen=self.specs_signed(req, tid, f),
                                 records_seen={k.partition(":")[2]: v for k, v in f.items() if k.startswith("_records:")})
        else:
            from ..hub import NotFound
            rows = hub.rows_together(tid)
            if rows:
                kind, row = rows[0]   # withdrawing one closes them all
                hub.withdraw(me, kind, row[hub.KINDS[kind][1]], row["version"], f.get("reason", ""))
            elif files_in.waiting(hub, tid):
                with hub.db:
                    files_in.withdraw(hub, me, tid, f.get("reason", ""))
            else:
                raise NotFound("there is no such proposed change")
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

    def _type_summary(self, me: dict, did: str, version) -> str:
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
        if by := rt.made_by:
            wf = self.hub._active_workflow(by["workflow"])
            title = e(getattr(wf, "title", None) or by["workflow"])
            lent = " An earlier version of this type said so, and it holds until a version of that workflow says it." if by.get("lent") else ""
            out.append(f'<p class="muted">Nobody makes one by hand: only the workflow \u201c{title}\u201d does ({e(by["says"])}).{lent}</p>')
        out.append(self.type_preview(rt))
        out.append(self._type_screens(me, rt))
        rows = "".join(
            f'<tr><td>{e(str(f.get("label") or schema.default_label(str(f["name"]))))}{mark(self.hub.field_origin(rt.id, f["name"]))}</td>'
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

    def _pick_said(self, me: dict, pick: dict) -> str:
        """Where a screen that was made for a space goes once it is approved."""
        rt = self.hub.record_type(pick["type"])
        if rt is None or self._record_closed(me, pick["spec"]):
            return ""
        return (f'<p class="muted">Made for {e(rt.label)}, {e(specifications.ACTIONS.get(pick["name"], pick["name"]))}, in '
                f'{self.record_link(pick["spec"])}: once approved it is put there, and that change waits for its own approval.</p>')

    def _screen_summary(self, me: dict, did: str, version) -> str:
        """A screen in force: what it shows, tab by tab, and where it is used."""
        sc = self.hub.screen(did)
        used = "".join(f'<li><a href="/define/types/{e(rt.id)}">{e(rt.label)}</a>: {e(", ".join(names))}</li>'
                       for rt, names in self.hub.shown_as(did))
        kind = specifications.KINDS[specifications.kind_of(self.hub, specifications.SCREENS)]
        used += "".join(f'<li>{e(kind.label)}: {self.record_link(by)}</li>' for by in self.hub.given_as(did))
        def laid(t, n):
            words = "placed" if n in t.get("at", {}) else f'{t["widths"][n]} of 12 columns' if n in t.get("widths", {}) else ""
            return f' <span class="muted">{words}</span>' if words else ""
        def named(t, n):   # a widget by its kind alone: what it is titled may be a picture's, which not every reader may open
            w = t.get("widgets", {}).get(n)
            return e(schema.default_label(w["widget"].rpartition(".")[2])) if w else f"<code>{e(n)}</code>"
        tabs = "".join(f'<h3>{e(t["label"] or "Details")}</h3><ul>' + "".join(f"<li>{named(t, n)}{laid(t, n)}</li>" for n in t.get("order", t["fields"]))
                       + "</ul>" for t in sc.tabs)
        of = self.hub.record_type(sc.of_type) if sc.of_type else None
        is_for = f'<p>For <a href="/define/types/{e(of.id)}">{e(of.label)}</a>. ' if of is not None else "<p>"
        is_for += ("" if sc.shows is None else "Shown as a record's page." if sc.shows else "Filled in as a form.") + "</p>"
        pick = next((v.get("pick") for v in self.hub.definition_versions("screen", did) if v["version"] == version), None)
        waits = self._pick_said(me, pick) if pick and not any(
            g["by"] == pick["spec"] and g["screen"] == did for g in specifications.screens_given(self.hub)) else ""
        return (f'<div class="section"><h2>In force: v{e(str(version))}</h2>' + (f"<p>{e(sc.summary)}</p>" if sc.summary else "") + is_for + waits
                + f'{tabs}<h2>Where it is used</h2>' + (f"<ul>{used}</ul>" if used else '<p class="muted">No record type uses it yet: '
                  f'one does once {schema.a_an(schema.mid_sentence(kind.label))} picks it.</p>') + "</div>")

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
            back = kind == "action" and hub.replaced(did)
            btns = ""
            two, may = hub.second_person_asked({"rule": asked.get("rule")})
            refused = two and bool(hub.no_second_person(me["id"], asked["by"]))
            if owner and not refused:
                btns += (f'<form method="post" action="/define/{kinds}/{e(did)}/approve-retire" class="inline">'
                         f'<button class="danger" data-confirm="{"Put the module’s own back" if back else f"Retire {e(did)}"}?">'
                         f'{"Approve the default" if back else "Approve and retire"}</button></form>')
            elif owner and may and hub.may_approve_alone(me, "you proposed it"):
                btns += self._alone_form(me, f"/define/{kinds}/{e(did)}/approve-retire")
            if owner and two and (held := hub.held_words(me["id"], asked["by"])):
                btns = f'<p class="muted">{e(held)}</p>' + btns
            if owner or asked["by"] == me["id"]:
                btns += (f'<form method="post" action="/define/{kinds}/{e(did)}/withdraw-retire" class="inline">'
                         f'<button class="secondary">Withdraw the proposal</button></form>')
            again = agent_reads.whole_again(hub, did) if kind == "action" else ""
            warned = f'<div class="flash warning"><p>Once approved, {e(again)}.</p></div>' if again else ""
            return (f'<div class="section" id="retire"><h2>{"Back to the default" if back else "Retire"}</h2><div class="card">{warned}<p><b>Waiting for '
                    f'{"a second policy owner" if two else "a policy owner"}:</b> {self.who(asked["by"])} proposed stopping it: {e(asked["reason"])}</p>'
                    f'<div class="filters">{btns}</div></div></div>')
        if not owner:
            return ""
        table, col = hub.KINDS[kind]
        mine = hub.db[table].find_one({col: did, "status": "active"}) or {}
        if kind == "workflow" and hub.workflow_module(did, mine):
            return self.not_used_section(req, kind, did)   # a workflow found by the module that ships it, whatever the row says
        if kind == "action" and hub.replaced(did):   # stopping a version of a module's action is going back to the module's
            return (f'<div class="section" id="retire"><h2>Back to the default</h2><p class="muted">The module’s own action runs again. '
                    f'Work already under way finishes with the version it began with. Another policy owner approves it before it counts.</p>'
                    f'<form method="post" action="/define/{kinds}/{e(did)}/retire"><label>Why *'
                    f'<input name="reason" required></label><button class="secondary">Propose the default</button></form></div>')
        blockers = hub.retire_blockers(kind, did)
        if blockers:
            items = self.told_uses(blockers)
            return (f'<div class="section" id="retire"><h2>Retire</h2><p class="muted">It cannot be retired while it is '
                    f'in use:</p><ul>{items}</ul></div>')
        what = {"workflow": "Stop using it. Work already under way finishes on the version it began on; the records "
                            "it walked keep their history. Another policy owner approves it before it stops.",
                "block": "Stop using it. Another policy owner approves it before it stops.",
                "screen": "Stop using it. Another policy owner approves it before it stops.",
                "settings": "Stop using it. Its page leaves Settings; what was filled in is kept. Another policy owner approves it before it stops.",
                "action": "Stop using it. No workflow can use it after that; work already under way finishes with the "
                          "version it began with. Another policy owner approves it before it stops."}.get(
            kind, "Stop using it. Records of a retired type stay readable, with their history and signatures, but are "
                  "not written. Another policy owner approves it before it stops.")
        return (f'<div class="section" id="retire"><h2>Retire</h2><p class="muted">{e(what)}</p>'
                f'<form method="post" action="/define/{kinds}/{e(did)}/retire"><label>Why *'
                f'<input name="reason" required></label><button class="danger">Propose stopping it</button>'
                f'</form></div>')

    def _signers_without(self, workflows: list) -> str:
        """For whoever approves that ``workflows`` are not used here: who may sign what once they are gone, where that changes.
        (A proposal to retire one changes nobody's: a workflow that records follow, or the usual one of a type, is not retired.)"""
        lines = workflow_says.signing_changes(self.hub, [("workflow", d, None) for d in workflows]) if workflows else []
        return (f'<div class="flash warning"><p>Once approved:</p><ul>{"".join(f"<li>{e(x)}</li>" for x in lines)}</ul></div>'
                if lines else "")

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
        refused = two and bool(hub.no_second_person(me["id"], ask["by"]))
        if owner and not refused:
            btns += (f'<form method="post" action="/define/not-used/{ask["kind"]}/{e(ask["id"])}/approve" class="inline">'
                     f'<input type="hidden" name="back" value="{e(back)}"><button class="primary">Approve and sign</button></form>')
        elif owner and may and hub.may_approve_alone(me, "you proposed it"):
            btns += self._alone_form(me, f"/define/not-used/{ask['kind']}/{e(ask['id'])}/approve",
                                     f'<input type="hidden" name="back" value="{e(back)}">')
        if owner and two and (held := hub.held_words(me["id"], ask["by"])):
            btns = f'<p class="muted">{e(held)}</p>' + btns
        if owner or ask["by"] == me["id"]:
            btns += (f'<form method="post" action="/define/not-used/{ask["kind"]}/{e(ask["id"])}/withdraw" class="inline">'
                     f'<input type="hidden" name="back" value="{e(back)}"><button class="secondary">Withdraw the proposal'
                     f'</button></form>')
        gone = [d for k, d in [(ask["kind"], ask["id"]), *(ask.get("with") or [])] if k == "workflow"] if ask["mode"] == "leave" else []
        return (f'<p><b>Waiting for {"a second policy owner" if two else "a policy owner"}:</b> {self.who(ask["by"])} proposed {what} {e(names)} here: '
                f'{e(ask["reason"])}</p>{self._signers_without(gone)}<div class="filters">{btns}</div>')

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

    def came_from(self, me: dict, kind: str, did: str) -> str:
        """Near a definition's title: which module or connector brought it, with a link to its page for whoever may open that."""
        hub = self.hub
        mid, changed = hub.brought(kind, did)
        if not mid:
            return ""
        name = e(hub.module_said(mid))
        if ref := hub.module_ref(mid):
            name = name if self._record_closed(me, ref) else f'<a href="{e(self.record_href(ref))}">{name}</a>'
        elif me["kind"] == "person" and hub.is_policy_owner(me):
            name = f'<a href="/modules/{e(mid)}">{name}</a>'
        noun = "connector" if any(c.id == mid for c in hub.pack.connectors) else "module"
        here = ""
        if changed:
            here = ', <a href="#default">changed here</a>' if self.default_section(me, kind, did) else ", changed here"
        return f'<p class="muted came-from">From the {name} {noun}{here}</p>'

    def _module_aside(self, additions: list[tuple[str, str]]) -> str:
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
                             f'{e(schema.field_type_words(str(f.get("type", "string"))))}{", required" if f.get("required") else ""}</span>'
                             f'{mark(self.hub.module_said(mid))}</li>'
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
        if kind == "screen" and source is None and req["query"].get("as") != "json":   # made on the canvas (``screen_kind.py``)
            return self.page_screen(req, did or "")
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
            if kind == "screen" and in_force:
                in_force = screen_widgets.told(self.hub, req["me"], did, in_force)
        additions = schema.module_additions(in_force or "")
        begun = self._begun(req, kind, did)
        written, said, _ = self._draft_opened(req, kind, did) if source is None else (None, "", None)
        if written is not None:
            note = said
        if kind == "type" and source is None and req["query"].get("as") not in ("json", "toml"):
            own = written if written is not None else schema.own_text(in_force) if in_force else ""
            doc = remarks.raw(own) if own.strip() else {}   # remarks and all: the form carries them as the keys it has no control for
            if not did and not own.strip() and (spaces := definitions_kept.space_roots(self.hub)):
                doc = {"owner": definitions_kept.as_owner(spaces)}   # a new type's records are kept in a space
            req["type_fresh"] = not did and not own.strip()   # made on the empty form: it is named by its first text field
            return self._builder(req, did, doc, note=note)
        opens = written if written is not None else in_force
        if kind == "gate" and source is None and req["query"].get("as") != "json" and opens and did and self.hub.module_gate(did):
            # (a version of one's own asks no function of the module's: the form starts from the rest of the module's gate)
            return self.gate_form(req, did, {k: v for k, v in remarks.loads(opens).items() if k != "code"}, note=note)
        if kind == "gate" and source is None and req["query"].get("as") != "json" and self._as_condition(opens):
            return self.gate_form(req, did, remarks.raw(opens) if opens else {}, note=note)
        if kind == "settings" and source is None and req["query"].get("as") != "json":
            return self.settings_form_page(req, did, remarks.raw(opens) if opens else {"field": [{"kind": "text"}]}, note=note)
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
                  f'data-checked="1">{self._check_status(kind, source, space, req["me"])}</div>'
                  + (f'<input type="hidden" name="did" value="{e(did)}">' if did else f'<input type="hidden" name="space" value="{e(space)}">' if space else "")
                  + (self.view_version_field(did) + f'<label>What changes and why<input name="note" value="{e(note)}"></label>' if kind == "view" else
                     f'<label>What changes and why *<input name="note" value="{e(note)}" required></label>') +
                  f'<div class="actions"><button class="primary">{"Save" if kind == "view" else "Propose"}</button>{self.view_and_me(problems) if kind == "view" else ""}{self._keep_button(kind)}{to_form}</div></form>')
        said = "Everyone who sees the view sees the change once it is saved." if kind == "view" else \
            self.then_approved(req["me"])
        body = (f'<p class="muted">{said}</p>{self._drawn_said(req["me"], did) if kind == "type" else ""}{self.view_for(req["me"], now) if kind == "view" else ""}{self._draft_said(req["me"], kind, did, begun)}{probs}'
                f'<details class="card"><summary>How to write {schema.a_an(e(noun))}</summary><ul>{HELP[kind]}{HELP_REMARK if kind != "skill" else ""}</ul></details>'
                + (self.definition_file_card(kind, did, space) if kind in ("type", "screen", "view", "skill") else "")
                + (f'<div class="fb-layout">{editor}{self._module_aside(additions)}</div>' if additions else editor))
        name = did if did and kind == "view" else self._name_of(kind, did, self.hub.definition_versions(kind, did)) if did else ""
        crumbs = [(f"/define/{kinds}", title)] + ([(f"/define/{kinds}/{did}", name)] if did else [])
        return self.layout(req, f"{'Change' if kind == 'view' else 'Propose a change'}: {name}" if did else f"New {noun}", body, crumbs=crumbs)

    # ------------------------------------------------------------------------------------------ a skill as a file
    @staticmethod
    def skill_file_link(sid: str) -> str:
        return f'<a class="btn subtle" href="/define/skills/{e(sid)}/file" download>Save as a file</a>'

    @staticmethod
    def skill_file_form() -> str:
        """Beside the list of skills: a skill's file, opened in the editor (``from_file.py``)."""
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

    # ------------------------------------------------------------------------------------------ any of them from a file
    def definition_file_card(self, kind: str, did: str | None, space: str | None = None) -> str:
        """**From a file** on the editor of a ``kind`` (``from_file.py``). ``did``: the definition changed, None for a new one."""
        address = "/workflows/from-file" if kind == "workflow" else f"/define/{kind}s/from-file"
        hidden = (f'<input type="hidden" name="did" value="{e(did)}">' if did else
                  f'<input type="hidden" name="space" value="{e(space)}">' if space else "")
        return from_file.card(address, kind, new=not did, then="save" if kind == "view" else "propose", hidden=hidden)

    def post_definition_file(self, req, kinds):
        """A definition's file, opened in its editor: nothing is saved until it is kept there, as any change is."""
        from ..hub import Invalid, NotFound
        kind = KINDS[kinds][0]
        form = multipart(req)
        f, did = form.get("file"), str(form.get("did") or "") or None
        # what may not be opened or changed is answered first, as its editor answers it: nothing of the file is read for it
        if kind == "view":
            space = self.view_space_asked({**req, "method": "GET", "query": {"space": str(form.get("space") or "")}}, did)
            self._view_to_change(req["me"], did, space)
        else:
            if kind == "screen":
                self._screen_refusal(req["me"], did or "")
            if did and not (self.hub.versions(did) if kind == "workflow" else self.hub.definition_versions(kind, did)):
                raise NotFound(f"there is no {from_file.WORDS[kind].split(' ', 1)[1]} {did!r}")
        if not isinstance(f, tuple) or not f[2]:
            raise Invalid(f"Choose {from_file.WORDS[kind]}'s file, {'a .md or a .json' if kind == 'skill' else 'a .json'}.")
        name = str(f[0] or "the file")[:200]
        text = from_file.text_of(name, f[2], what=from_file.WORDS[kind])
        from_file.right_kind(name, text, kind)
        [text] = [text] if kind == "view" else as_written(kind, text)
        named = _doc(text).get("id")
        named = named if isinstance(named, str) and re.fullmatch(r"[\w.-]+", named) else None
        if did and kind != "view" and named != did:
            raise Invalid(f"This is the {from_file.WORDS[kind].split(' ', 1)[1]} {did}, and {name} is "
                          f"{named or 'one without an id'}: it keeps its id")
        seen = {**req, "method": "GET", "query": {"as": "json"} if kind != "view" else {}}   # drawn as the page that opens it draws it
        if kind == "view":
            seen["query"] = {"space": space} if space else {}
            return self.page_dashboard_edit(seen, did, source=self.hub.view_from_file(text, did), note=f"Read from the file {name}")
        if not did and named and (named in self._open_workflows(req["me"]) if kind == "workflow" else self.hub.definition_versions(kind, named)):
            did = named   # there is one of that id: its editor, where the change is seen against what is in force
            if kind == "screen":
                self._screen_refusal(req["me"], did)
        if kind == "workflow":
            return self.page_workflow_edit(seen, did, source=text)
        return self.page_definition_edit(seen, kinds, did, source=text)

    @staticmethod
    def _as_condition(source: str | None) -> bool:
        """Whether a gate's text is one the form writes: a condition, not a module's code. (None: a new one is.)"""
        try:
            return not source or "code" not in remarks.raw(source)
        except remarks.TextError:
            return False

    def _check_text(self, kind: str, source: str, space: str | None = None, member: dict | None = None) -> None:
        """DefinitionError with every problem of a text, a view's as it stands in its ``space``."""
        if kind == "view":
            self.hub.check_view_text(source, space, member)
            return
        made = self.hub.check_definition(kind, source)
        if kind == "screen" and member:
            screen_widgets.kept(self.hub, member, made.id, source)   # a picture they may name

    def _check_status(self, kind, source, space: str | None = None, member: dict | None = None) -> str:
        """The check's verdict on the text as the page opens, rendered here so the page never depends on a
        request it may not get to finish (the script re-checks as you type)."""
        if not source.strip():
            return ""
        try:
            self._check_text(kind, source, space, member)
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
        made = {"gate": self.gate_from_form, "settings": self.settings_from_form}.get(kind)
        doc = made(f) if made and "source" not in f else None   # the form's controls, not the text
        try:
            out = self._kept_or_proposed(req["me"], kind, f.get("source", "") if doc is None else json_dumps(doc), f.get("note", ""),
                                         self._begun(req, kind, None), bool(f.get("keep")))
        except Invalid as exc:
            if doc is not None:
                drawn = self.gate_form if kind == "gate" else self.settings_form_page
                return drawn(req, f.get("did") or None, doc, note=f.get("note", ""), problems=exc.problems or [str(exc)])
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
        return self.layout(req, f"Propose a change: {name}" if did else "New record type", body + self.definition_file_card("type", did), crumbs=crumbs)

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
            doc = doc_from_form(f, None if did else lambda label: made_id(label, lambda t: t in schema.bases() or bool(self.hub.definition_versions("type", t))))
            req["type_fresh"] = bool(_one(f, "t.fresh"))
            definitions_kept.read_kept(f, doc, self._parent_of(doc), definitions_kept.space_roots(self.hub), _one, _many)
            if verb == "form":
                return self._builder(req, did, doc, note=note)
            if arg[:1].isdigit() and len(doc.get("field") or []) < _count(f, "f.n"):
                return self._builder(req, did, doc, note=note)  # a field went with its place: the button's number is of the rows before
            parent = self._parent_of(doc)
            if apply_op(doc, verb, arg, parent):
                return self._builder(req, did, doc, note=note, focus=focus_after(doc, verb, arg, parent))
            if not did and req["type_fresh"]:
                definitions_kept.name_new(doc, parent, {rt.key for rt in self.hub.record_types().values()})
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
        body, additions, _ = self._builder_form(did, doc, fresh=bool(req.get("type_fresh")), note=note, problems=problems, notice=notice, ok=ok, focus=focus)
        begun = self._begun(req, "type", did)
        body = (f'<p class="muted">{self.then_approved(req["me"])}</p>{self._drawn_said(req["me"], did)}{self._draft_said(req["me"], "type", did, begun)}{self._begun_field(begun, "type-builder")}'
                + (f'<div class="fb-layout"><div class="fb-main">{body}</div>{self._module_aside(additions)}</div>' if additions else body))
        return self._type_page(req, did, body)

    def _builder_form(self, did, doc, *, fresh=False, note="", problems=None, notice="", ok=False, focus=""):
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
        classes = [(d["id"], d.get("name") or d["id"]) for d in hub.data_classes()]
        saved = known.get(did) if did else None
        if doc.get("owner") == []:  # "Another record" with none picked yet
            problems = ["owner: choose which records, under Kept in" if p.startswith("owner:") else p for p in problems or []]
        body = render_builder(doc, fresh=fresh, written={s for s in saved.screens if not screen_rows.made_of(self.hub, did, s)} if saved is not None else set(), did=did, types=types, classes=classes, module_fields=mod_fields,
                              froms={t: hub.origin("type", t) for t in types},
                              summaries={t: rt.summary for t in types if (rt := known.get(t) or schema.bases().get(t)) is not None},
                              problems=self.told(problems or []), note=note, notice=notice, ok=ok, focus=focus, labels=labels,
                              parent=parent, above=schema.fields_above(doc, parent),
                              spaces=definitions_kept.space_roots(hub), homes=definitions_kept.kept_types(hub),
                              kinds_of=lambda ups: [t for t in types if (rt := known.get(t) or schema.bases().get(t)) is not None
                                                    and any(rt.is_a(up) for up in ups)])
        return body, additions, labels

    def api_definition_check(self, req, kinds):
        kind, _, _ = KINDS[kinds]
        space = str(req["query"].get("space") or "") if kind == "view" else ""
        try:
            self._check_text(kind, str(self.body_json(req).get("source", "")), space if space and not self.hub.view_change_refusal(req["me"], space, "create") else None,
                             req["me"])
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
# A record type as a form: its basics and its fields, which is all a record type is (#783). The form is read into the
# same document the JSON holds (``doc_from_form``), written as JSON (``json_dumps``) and checked by the same validator;
# whatever else the text says (a lifecycle, checks, screens, where its records are kept, a field's path...) rides along,
# unchanged, in hidden inputs and is listed, so nothing is lost on the way through. Every button is a plain submit (``op``).
TOP_FORM = ("id", "extends", "abstract", "label", "plural", "key", "summary", "field")
FIELD_FORM = ("name", "label", "type", "required", "unique", "choices", "target", "help", "scale", "unit", "default", "identifier",
              "column", "min_rows", "max_rows", "assignee", "due", "date")
MARKS = {"assignee": ("member", "This person has the record"), "due": ("date datetime", "The record is due then"),
         "date": ("date datetime", "The record is dated by this")}
SEVERAL = ("member", "reference", "choice")  # the kinds of field the form asks "May hold several" of
COLUMN_FORM = ("name", "label", "type", "required", "choices", "scale")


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
    return remarks.dumps(_remark_first(_in_order(doc)))


def _in_order(doc: dict) -> dict:
    """The entries of a type's document in the order its text holds them."""
    def rank(k):
        v = doc[k]
        return -1 if k == remarks.REMARK else 0 if not (_aot(v) or isinstance(v, dict)) else {"field": 1, "lifecycle": 2,
                                                                                               "screen": 4}.get(k, 3)
    return {k: doc[k] for k in sorted(doc, key=rank)}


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
    fields = of(doc, "field")
    lists = [*((f"field {f.get('name')}: choices", f, "choices") for f in fields),
             *((f"field {f.get('name')}: column {c.get('name')}: choices", c, "choices") for f in fields for c in of(f, "column"))]
    said = "{} is not {}, so the form cannot show it"
    return [said.format(where, "a list of tables") for where, node, key in [
        ("field", doc, "field"), *((f"field {f.get('name')}: column", f, "column") for f in fields)]
        if node.get(key) and not _aot(node[key])] + [
        said.format(where, "a list of words") for where, node, key in lists
        if node.get(key) and not (isinstance(node[key], list) and not any(isinstance(x, (dict, list)) for x in node[key]))]


def _single_keys(unique) -> set[str]:
    """The fields that a type's ``unique`` list names by themselves."""
    keys = unique if isinstance(unique, list) else []
    return {k if isinstance(k, str) else k[0] for k in keys if isinstance(k, str) or isinstance(k, list) and len(k) == 1 and isinstance(k[0], str)}


def made_id(label: str, taken) -> str:
    """A record type's id from its name (``Site note``: ``SiteNote``), one that ``taken`` says no type has; empty for a name with no
    letter to start it with."""
    plain = unicodedata.normalize("NFKD", label).encode("ascii", "ignore").decode()
    base = re.sub(r"^[^A-Za-z]+", "", "".join(w[:1].upper() + w[1:] for w in re.findall(r"[A-Za-z0-9]+", plain)))
    n, out = 1, base
    while out and (out.lower() == "new" or taken(out)):
        n += 1
        out = f"{base}{n}"
    return out


def doc_from_form(f: dict, id_for=None) -> dict:
    """The builder's form, read into a record type's document (what ``remarks.raw`` would read from its text). ``id_for``: the id
    of a new type that was given none, from its name (``made_id``)."""
    s = lambda k: _one(f, k).strip()  # noqa: E731
    doc: dict = {}
    for k in ("id", "extends", "label", "plural", "summary"):
        if s(f"t.{k}") and not (k == "id" and id_for and s("t.id") == s("t.made")):  # one Nova made follows the name
            doc[k] = s(f"t.{k}")
    if id_for and "id" not in doc and (made := id_for(doc.get("label", ""))):
        doc["id"] = made
    if s("t.abstract"):
        doc["abstract"] = True
    if s("t.key"):
        doc["key"] = s("t.key").upper()
    keep = _json(_one(f, "t.keep"))
    if isinstance(keep.get("key"), dict):  # a key taken from a record (key = { from = ... }) rides along: the box shows it
        doc["key"] = keep["key"]
    fields, listed, unlisted = [], {}, set()
    renamed, unsaid = {}, []   # what a type's assignee and due keys name, as their boxes were left
    for i in range(_count(f, "f.n")):
        p = f"f.{i}."
        fd: dict = {"name": s(p + "name")}
        if s(p + "label"):
            fd["label"] = s(p + "label")
        _written_defaults(s, p, fd)
        was = s(p + "unique_listed")  # the name under which the type's ``unique`` list names it, which the tick stands for
        if s(p + "unique"):
            if was:
                listed[was] = fd["name"]
            if not was or s(p + "unique_said"):
                fd["unique"] = True
        elif was:
            unlisted.add(was)
        elif s(p + "unique_no"):
            fd["unique"] = False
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
        for k in MARKS:
            keyed = s(p + k + "_keyed")   # the type's key names this field: its box stands for the key
            if s(p + k):
                if keyed:
                    renamed[k] = fd["name"]
                else:
                    fd[k] = True
            elif keyed:
                unsaid.append(k)
            elif s(p + k + "_no"):
                fd[k] = False
        for k, v in _json(_one(f, p + "more")).items():
            fd.setdefault(k, v)
        fields.append(fd)
    if fields:
        doc["field"] = fields
    for k, v in keep.items():
        if k not in TOP_FORM:
            doc.setdefault(k, v)
    for k, name in renamed.items():
        if isinstance(doc.get(k), str):
            doc[k] = name
    for k in unsaid:
        doc.pop(k, None)
    if isinstance(doc.get("unique"), list) and (unlisted or listed):
        keys = []
        for k in doc["unique"]:
            one = _single_keys([k])
            if one & unlisted:
                continue
            new = listed.get(next(iter(one), ""))
            keys.append(k if not new else new if isinstance(k, str) else [new])
        doc["unique"] = keys
        if not keys:
            doc.pop("unique")
    return doc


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


def apply_op(doc: dict, verb: str, arg: str, parent=None) -> bool:
    """Add, remove or move a part of the document, for a button of the builder; False for any other button. ``parent``: the
    organization's type it extends, if any."""
    nums = [int(x) for x in arg.split(".") if x.isdigit()]
    i = nums[0] if nums else -1
    fields = doc.get("field") if isinstance(doc.get("field"), list) else []
    if verb == "add-field":
        doc["field"] = fields + [{"name": ""}]
    elif verb == "change-field":
        if any(f["name"] == arg for f, _ in schema.fields_above(doc, parent)):
            doc["field"] = fields + [{"name": arg}]
    elif verb == "del-field":
        if 0 <= i < len(fields):
            name = fields.pop(i).get("name")
            if name in _single_keys(doc.get("unique")):  # its tick goes with it
                doc["unique"] = [k for k in doc["unique"] if name not in _single_keys([k])]
                if not doc["unique"]:
                    doc.pop("unique")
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
    else:
        return False
    return True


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
    if verb in ("up-field", "down-field"):
        return _moved("b-f", _movable(doc.get("field") or [], parent), i, verb == "up-field")
    last = len(doc.get("field") or []) - 1
    return {"add-field": f"b-f{last}-name", "change-field": f"b-f{last}-label"}.get(verb, "")


def locate(problem: str, doc: dict) -> str | None:
    """The form control (or part) a validator problem is about: ``field status: a choice needs choices`` is the
    choices of the field named status. None: the problem is about the type as a whole, or what the form does not ask."""
    fields = [x for x in doc.get("field") or [] if isinstance(x, dict)]
    names = [str(x.get("name", "")) for x in fields]
    m = re.match(r"field (\S+?):(.*)", problem, re.S)
    if m:
        tok, rest = m.group(1), m.group(2)
        i = names.index(tok) if tok in names else int(tok) - 1 if tok.isdigit() and 0 < int(tok) <= len(fields) \
            else None
        if i is None:
            return None
        sub = ("unique" if rest.strip().startswith("unique")
               else "choices" if "choice" in rest else "target" if "target" in rest or "record type" in rest
               else "type" if "unknown type" in rest else "name" if "a name is" in rest or "share this name" in rest
               else "label" if "label" in rest else "help" if rest.strip().startswith("help") else
               "scale" if "scale" in rest else "unit" if rest.strip().startswith("unit")
               else "identifier" if rest.strip().startswith("identifier")
               else "assignee" if rest.strip().startswith("assignee") else "due" if rest.strip().startswith("due")
               else "date" if rest.strip().startswith("date (")
               else {"choice": "default-choice", "boolean": "default-bool", "member": "default-me"}.get(
                   str(fields[i].get("type", "string")), "default") if rest.strip().startswith("default")
               else "min_rows" if "min_rows" in rest else "max_rows" if "max_rows" in rest else "")
        return f"b-f{i}-{sub}" if sub else f"b-f{i}"
    for k in ("owner", "title"):
        if problem.startswith(f"{k}:"):
            return {"owner": "b-kept", "title": "b-title"}[k]
    for k in ("id", "extends", "abstract", "label", "plural", "key", "summary"):
        if problem.startswith(f"{k}:") or k == "key" and problem.startswith("key.from:"):
            return f"b-{k}"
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


# Where each thing the form does not ask is said from now on: the words, and the page where it is done (none: in the text).
SAID_IN = {"workflow": ("the workflow", "/workflows"), "gate": ("a gate of the workflow", "/define/gates"),
           "flow": ("a record specification", "/records/RecordSpecification"),
           "permission": ("a permission specification", "/records/PermissionSpecification"),
           "space": ("a specification of the space", "/records/RecordSpecification"),
           "screen": ("a screen", "/define/screens"), "text": ("", None),
           "mark-assignee": ("This person has the record", None), "mark-due": ("The record is due then", None),
           "mark-date": ("The record is dated by this", None)}
SAID_OF = {"check": "gate", "workflow": "workflow", "scheme": "permission", "access": "permission", "members": "permission"}
KEY_WORDS = {"short_title": "How a record is named for short", "link": "Links to other records",
             "links": "Links to other records", "number": "How its records are numbered", "signature": "Signatures",
             "base": "What the rest of Nova reads of its records", "layout": "How its page is laid out", "workflow": "The workflow that walks its records",
             "assignee": "Who has a record", "due": "When a record is due", "order": "Where it sits in lists", "access": "Who reaches its records",
             "members": "Who is in one of its records", "active": "When a record counts as current", "flag_tones": "How its marks read"}
FROM_ABOVE = ("lifecycle", "check", "screen", "screens", "scheme", "order", "assignee", "due", "signature", "workflow")


SCREEN_OF = "Screen: "  # the start of the line of a screen written in the text


def also_written(doc: dict, parent, field_words, classes) -> list[tuple[str, str, str]]:
    """What a type says that its form does not ask (#783), a line each: what it says in a few words, where that is said from now on
    (a key of ``SAID_IN``), and the type above it that says it, if not this one. ``field_words``: the words for a field's name;
    ``classes``: the access schemes, each with its name."""
    def words(key: str, v, src: dict) -> str:
        if key == "lifecycle" and isinstance(v, dict):
            states = v.get("states") or next((x.get("choices") for x in src.get("field") or [] if isinstance(x, dict)
                                              and x.get("name") == v.get("field", "status")), None)
            return f"States: {', '.join(map(str, states))}" if states else "The moves it narrows" if v.get("transition") else "Its lifecycle"
        if key == "check" and isinstance(v, list):
            return schema.counted(len(v), "check") + " a record must meet"
        if key == "screens":
            return "Screens shared with other record types"
        if key == "part_of":
            return f"Its records are part of another, through {field_words(str(v))}"
        if key in ("assignee", "due"):
            return f"{KEY_WORDS[key]}: the field {field_words(str(v))}"
        if key == "order":
            return f"{KEY_WORDS[key]}: {v}"
        if key == "date":
            return f"Its records are dated by {field_words(str(v))}"
        if key == "flag":
            return f"A record is marked out by {field_words(str(v))}"
        if key == "strict":
            return "Keeps values it has no field for" if v is False else "Holds only its fields"
        return KEY_WORDS.get(key) or key.replace("_", " ").capitalize()

    def lines(src: dict, keys, of: str) -> list[tuple[str, str, str]]:
        out = []
        for k in keys:
            if k == "scheme":   # who may do what is a permission specification's to say (#782)
                continue
            if k == "screen" and isinstance(src[k], list):  # a line each
                out += [(SCREEN_OF + str(x.get("id")), "screen", of) for x in src[k] if isinstance(x, dict)]
                continue
            if k in TOP_FORM or k in ("owner", "title") or k == remarks.REMARK or k == "part_of" and "owner" in src or k in ("hidden", "parent") and "owner" in src:
                continue
            if k == "unique":
                alone = _single_keys(src[k])
                keys_ = src[k] if isinstance(src[k], list) else [src[k]]
                out += [("No two records may have the same "
                         + " and ".join(field_words(str(n)) for n in (x if isinstance(x, list) else [x])) + " together", "text", of)
                        for x in keys_ if not _single_keys([x]) & alone]
                continue
            place = f"mark-{k}" if k in MARKS else SAID_OF.get(k) or type_keys.places("").get(k)
            out.append((words(k, src[k], src), place if place in SAID_IN else "text", of))
        return out

    mine = lines(doc, doc, "")
    if parent is None:
        return mine
    theirs = parent.doc
    return mine + lines(theirs, [k for k in theirs if (k in FROM_ABOVE and (k not in doc or k in ("check", "signature", "screen")))
                                 or k == "unique"], parent.id)


def _type_options(types, labels) -> list[tuple[str, str]]:
    """A type for each of ``types`` in its label's words; two with one label say which is which."""
    words = {t: str((labels or {}).get(t) or t) for t in types}
    return [(t, words[t] if list(words.values()).count(words[t]) == 1 else f"{words[t]} ({t})") for t in types]


def render_builder(doc: dict, *, froms=None, did, types, classes, module_fields, problems, note, notice, ok, focus, labels=None,
                   parent=None, above=(), kinds_of=None, summaries=None,
                   written=(), spaces=(), homes=(), fresh=False) -> str:
    """The builder's form for ``doc``: what ``doc_from_form`` reads back into the same document. ``parent``: the type
    it extends, when that is one of the organization's. ``above``: the fields it has without writing them (``schema.fields_above``), which are listed, each with a
    button to change it for this type, and may be ticked wherever a field is named. ``kinds_of``: which of ``types`` stand where
    one of some types is asked for. ``summaries``: what each of ``types`` is, in a line. ``classes``: the access schemes, each
    with its name, for what the type says of its own. ``written``: the screens its
    text in force draws itself, each of which may be made a screen of its own."""
    fields = [x for x in doc.get("field") or [] if isinstance(x, dict)]
    names = [str(x.get("name", "")) for x in fields]
    parent_words = str((labels or {}).get(parent.id) or parent.id) if parent is not None else ""
    base_words = str((labels or {}).get(str(doc.get("extends") or "")) or doc.get("extends") or "")
    from_words = parent_words or base_words
    inherited = [f for f, of in above if of]
    narrow = parent is not None and bool(parent.lifecycle)
    lc = doc.get("lifecycle") if isinstance(doc.get("lifecycle"), dict) else None
    lcf = str((lc or {}).get("field") or "status")
    lc_owns = lc is not None and not narrow and any(x.get("name") == lcf and x.get("type") == "choice" for x in fields)
    from_record = isinstance(doc.get("key"), dict)  # keyed from a record: its code starts each key
    # (in the text's order, so the form is the same after a round by way of the text)
    keep = {k: v for k, v in _in_order(doc).items() if k not in TOP_FORM or k == "key" and from_record}
    listed = _single_keys(doc.get("unique"))  # the fields its ``unique`` list names by themselves: ticked on the form
    theirs_unique = {k[0] for k in parent.unique if len(k) == 1} if parent is not None else set()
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

    def select(a, name, label, options, chosen, *, blank=None, multiple=False, lines=None, from_=None, help_=""):
        chosen = [chosen] if isinstance(chosen, str) else [str(c) for c in chosen or []]
        opts = list(options) + [(c, c) for c in chosen if c and c not in [v for v, _ in options]]
        if multiple:  # the ones picked first, in the order they were saved: a browser posts them in this order
            words = dict(opts)
            opts = [(c, words[c]) for c in chosen if c in words] + [(v, t) for v, t in opts if v not in chosen]
        html_ = ((f'<option value="">{e(blank)}</option>' if blank is not None else "")
                 + "".join(option(Choice(v, t, (lines or {}).get(v, ""), origin=(from_ or {}).get(v, "")), v in chosen) for v, t in opts))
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

    def more(name, d, keys):
        rest = {k: v for k, v in d.items() if k not in keys}
        if not rest:
            return ""
        shown = {k: v for k, v in rest.items() if k != "scheme"}   # (who may do what is a permission specification's to say, #782)
        return (f'<input type="hidden" name="{name}" value="{e(json.dumps(rest, ensure_ascii=False, default=str))}">'
                + (f'<p class="fb-more muted">Also in its text (change it under Text): '
                   + " · ".join(f"<code>{e(_tk(str(k)))} = {e(_tv(v))}</code>" for k, v in shown.items()) + "</p>" if shown else ""))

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
        idf = text("b-id", "t.id", "Id", doc.get("id", ""),
                   help_="Letters, digits and dashes. Left blank, it is made from the name: Site note is <code>SiteNote</code>.")
    tid = str(doc.get("id") or did or "")
    form.append('<div class="fb-grid">'
                + text("b-label", "t.label", "Name", doc.get("label", ""), help_="What one record is called, e.g. Site note.")
                + text("b-plural", "t.plural", "Several of them", doc.get("plural", ""), help_="What several are called, e.g. Site notes.")
                + (text("b-key", "t.key_from", "Key", f"from {(doc['key'] or {}).get('from', '')}", extra=" readonly",
                        help_="Each record is keyed by the code of the record it points at (WEB-12 for one whose "
                              "client is coded WEB). Change it in the type&#39;s JSON.")
                   if from_record else
                   text("b-key", "t.key", "Key", doc.get("key", ""),
                        extra=f' placeholder="{e((schema.default_key if did else schema.new_key)(str(doc.get("label") or "")))}" maxlength="8" '
                              'pattern="[A-Za-z][A-Za-z0-9]{0,7}" autocapitalize="characters"',
                        help_="Starts each of its records&#39; keys, as ENG starts ENG-12: one to eight letters and "
                              "digits. Left blank, it is taken from the name: Deal is DEAL, Engagement is ENG. Once records have it, it stays."))
                + idf + '</div>')
    if not did and tid and tid == made_id(str(doc.get("label") or ""), lambda t: t in types):
        form.append(f'<input type="hidden" name="t.made" value="{e(tid)}">')
    form.append(f'<div class="field"><label>Summary<textarea name="t.summary" rows="2"{at("b-summary")}>'
                f'{e(str(doc.get("summary", "")))}</textarea></label>{err("b-summary")}</div>')
    form.append('<div class="fb-grid">'
                + select("b-extends", "t.extends", "Based on", _type_options([t for t in types if t != tid], labels),
                         str(doc.get("extends") or ""), blank="Nothing: a type of its own", lines=summaries, from_=froms,
                         help_="Its records are records of that type too: it has that type&#39;s fields and what is said of it, "
                               "and adds its own fields or narrows that type&#39;s.")
                + '<div class="field fb-req"><label class="radio"><input type="checkbox" name="t.abstract" value="1"'
                + f'{at("b-abstract")}{" checked" if doc.get("abstract") else ""}> Only the '
                'types under it have records</label>' + err("b-abstract") + '</div></div>')
    # ---- fields
    form.append(f'<h2 class="fb-h">Fields</h2><input type="hidden" name="f.n" value="{len(fields)}">'
                f'<p class="muted">Who may read or change one field is said in a <a href="/records/PermissionSpecification">permission '
                f'specification</a>.</p>')
    ftypes = sorted(((t, schema.field_type_words(t)) for t in schema.FIELD_TYPES), key=lambda o: (o[1].casefold(), o[0]))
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
            ch = ('<p class="muted fb-note">Its choices are the states of its lifecycle: see Also written in this type.</p>'
                  + "".join(f'<input type="hidden" name="{p}choices" value="{e(str(c))}">' for c in fd.get("choices") or []))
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

        # whether no two records may have the same: said by the field, by the type's list, or by the type above
        theirs_say = bool(under) and name in theirs_unique
        ticked = fd.get("unique") is True or name in listed
        if theirs_say:
            uniq = ('<label class="switch-row"><input type="checkbox" class="switch" checked disabled> No two records may have the same</label>'
                    f'<small class="help">As {e(whose)} has it.</small>'
                    + "".join(f'<input type="hidden" name="{p}{k}" value="1">' for k, v in (("unique", True), ("unique_no", False))
                              if fd.get("unique") is v))
        else:
            uniq = ((f'<input type="hidden" name="{p}unique_listed" value="{e(name)}">' if name in listed else "")
                    + (f'<input type="hidden" name="{p}unique_said" value="1">' if name in listed and fd.get("unique") is True else "")
                    + (f'<input type="hidden" name="{p}unique_no" value="1">' if fd.get("unique") is False else "")
                    + f'<label class="switch-row"><input type="checkbox" class="switch" name="{p}unique" value="1"'
                      f'{at(f"{a}-unique")}{" checked" if ticked else ""}> No two records may have the same</label>') + err(f"{a}-unique")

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

        def mark(k):
            """The box of a field that says what it means for the record; ticked and marked ``_keyed`` where the type's key names it."""
            kinds, words = MARKS[k]
            keyed = not under and bool(name) and doc.get(k) == name
            return when(kinds, typ in kinds.split() or keyed or fd.get(k) is True, (
                (f'<input type="hidden" name="{p}{k}_keyed" value="1">' if keyed else "")
                + (f'<input type="hidden" name="{p}{k}_no" value="1">' if fd.get(k) is False else "")
                + f'<label class="switch-row"><input type="checkbox" class="switch" name="{p}{k}" value="1"{at(f"{a}-{k}")}'
                  f'{" checked" if keyed or fd.get(k) is True else ""}> {words}</label>' + err(f"{a}-{k}")))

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
            mark("assignee"), mark("due"), mark("date"),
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
            + when(" ".join(schema.UNIQUE_TYPES), ticked or theirs_say or typ in schema.UNIQUE_TYPES and not kind.get("list"), uniq)
            + when("choice", show_ch, ch)
            + when("reference", show_tg, (
                f'<input type="hidden" name="{p}target_list" value="1">' if isinstance(fd.get("target"), list) else "")
                + select(f"{a}-target", p + "target", "Points at", points, [SELF if t == tid else t for t in tg], multiple=True, lines=summaries, from_=froms,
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
        form.append(f'<details class="fb-inherited"{" open" if parent is None and inherited else ""}><summary><b>'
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
    if fresh:
        form.append('<input type="hidden" name="t.fresh" value="1">')
    form.append(definitions_kept.kept_section(doc, did=did, parent=parent, spaces=list(spaces), homes=list(homes), labels=labels, above=above,
                                              select=select, err=err, at=at))
    # ---- what else the text says
    def field_words(n: str) -> str:
        found = next((x for x in [*fields, *(f for f, _ in above)] if x.get("name") == n), {})
        return schema.mid_sentence(str(found.get("label") or schema.default_label(n)))
    also = also_written(doc, parent, field_words, classes)
    if keep:
        form.append(f'<input type="hidden" name="t.keep" value="{e(json.dumps(keep, ensure_ascii=False, default=str))}">')
    if also:
        rows = []
        for words_, place, of in also:
            said, href = SAID_IN[place]
            where = f'Said from now on in <a href="{href}">{said}</a>.' if href else "Changed in the type&#39;s text."
            if place.startswith("mark-"):   # the field's own box says it
                where = f"Ticked on that field: “{said}”."
            sid, make = words_.removeprefix(SCREEN_OF) if words_.startswith(SCREEN_OF) else "", ""
            if sid and not of and did and sid in written:  # one written in this type's text, in force: it can be made its own
                where = "Written in the type&#39;s text."
                make = (f' <button type="submit" class="subtle" name="make" value="{e(sid)}" formnovalidate formaction="/define/types/'
                        f'{e(urllib.parse.quote(did))}/make-screen" aria-label="Make the {e(sid)} screen a screen of its own">'
                        'Make it a screen of its own</button>')
            whose_ = (f'<a href="/define/types/{e(urllib.parse.quote(of))}">{e(str((labels or {}).get(of) or of))}</a>&#39;s. ' if of else "")
            rows.append(f'<li><b>{e(words_)}</b> <span class="muted">{whose_}{where}</span>{make}</li>')
        form.append(f'<details class="fb-keep"><summary><b>Also written in this type</b> <span class="muted">{len(also)}</span></summary>'
                    f'<ul class="fb-mod-fields">{"".join(rows)}</ul><div class="actions">{btn("json", "Change it as text")}</div></details>')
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
