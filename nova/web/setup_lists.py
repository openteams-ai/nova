"""The list of each kind of thing in Setup (#755): the workflows, the record types, the modules. It is the list of their records, as of any
other type (``RecordPages.page_records``), at one address; the older ones (``/workflows``, ``/define/types``, ``/modules``) lead there with
whatever was asked of them.

:meth:`SetupLists.beside_list` says what such a list has beside the records: a column that says what one of the kind has or where it is used,
the ways to make one, and what there is of the kind that is no record: a draft of a change, what a module brought and the organization does not
use, the gates that are Nova's own, a module that nobody has put in yet."""
from __future__ import annotations

import html
from collections.abc import Callable
from dataclasses import dataclass, field

from .. import actions, connectors, gates, schema, setup_flow
from .. import module_package
from .. import pack as packmod
from .. import views as viewmod
from ..backends import engines
from ..hub import NotFound
from ..definition_records import type_of
from ..module_records import CONNECTOR_TYPE, MODULE_TYPE
from . import setup_flow_pages
from .definitions_pages import KINDS, OWN_PAGES

e = html.escape
STRUCTURE = "/define/structure"
SETUP_ALONE = "/settings/setup"   # Setup's page in an organization that has a type of its own by the name of the space
ABOUT = {   # what each kind is for: over its list, in the search, and to whoever is about to make one
    "type": "What the organization keeps records of, such as a contract or a customer: its fields and its statuses",
    "workflow": "The steps a kind of work goes through, who takes each, and what Nova does by itself",
    "gate": "What has to hold before a record moves on, such as a field that is filled in",
    "action": "Code that does one thing to a record when a workflow asks for it: a module's, or the organization's own",
    "block": "Steps made once, to put into any workflow: a program, a question to an agent, a job on an engine",
    "skill": "What an agent reads before it does a kind of work: how it is done here",
    "view": "Boards, tables and numbers of what the organization keeps",
    "screen": "What a record's page or form shows, and in which order, for one type or several",
    "settings": "What holds for the whole organization that you name yourself, each on a page under Settings"}


@dataclass(frozen=True)
class Beside:
    """What the list of a kind has beside the records themselves (HTML)."""
    above: str = ""
    below: str = ""
    actions: str = ""   # beside the way to make one
    columns: tuple[tuple[str, Callable[[dict], str]], ...] = field(default=())   # after the type's own: the words over it, and what it says of a record


class SetupLists:
    """Mixed into the web App."""

    def setup_list_routes(self, R) -> None:
        R("GET", r"/modules", self.page_modules)
        R("GET", r"/connectors", self.page_connectors)
        R("GET", SETUP_ALONE, self.page_setup_alone)
        for at in OWN_PAGES:
            R("GET", OWN_PAGES[at], lambda req, kinds=at: self.page_of_kind(req, kinds))
        R("GET", rf"/define/(?P<kinds>{'|'.join(k for k in KINDS if k not in OWN_PAGES)})", self.page_of_kind)

    # ------------------------------------------------------------------------------------------ one address
    def list_type(self, kind: str) -> str | None:
        """The type whose list is the list of a kind of definition, or None in an organization that has a type of its own by that id."""
        return self.hub.view_type() if kind == "view" else t if (t := type_of(kind)) in self.hub.definition_types() else None

    def page_of_kind(self, req, kinds: str):
        """The older address of the list of a kind of definition. Where Nova keeps no records of the kind, it is a plain list of them."""
        kind, title, noun = KINDS[kinds]
        if kind == setup_flow.KIND:   # there is one
            raise self._redirect(setup_flow_pages.PAGE)
        me = req["me"]
        if (t := self.list_type(kind)) and self._may_read(me, t):
            raise self._redirect(self._list_href(t, req["query"]))
        beside, rows = self.beside_list(me, kind), ""
        at = OWN_PAGES.get(kinds) or f"/define/{kinds}"
        for x in self._held_definitions(me, kind, at):
            rec = {"id": x.href.rpartition("/")[2]}
            rows += (f'<tr><td><a href="{e(x.href)}">{e(x.name)}</a></td>' + "".join(f"<td>{says(rec)}</td>" for _, says in beside.columns)
                     + f'<td>{schema.counted(x.waits, "change") + " for approval" if x.waits else ""}</td></tr>')
        heads = "".join(f'<th scope="col">{e(words)}</th>' for words in (noun.capitalize(), *(w for w, _ in beside.columns), "Waiting"))
        table = (f'<div class="tablewrap"><table><thead><tr>{heads}</tr></thead><tbody>{rows}</tbody></table></div>' if rows else
                 f'<p class="muted">No {e(title.lower())} yet. Use New {e(noun)} to add the first.</p>')
        return self.layout(req, title, beside.above + table + beside.below, crumbs=[("/settings", "Settings"), (None, title)],
                           actions=f'{beside.actions}<a class="btn primary" href="{at}/new">New {e(noun)}</a>')

    def kind_listed(self, rtype: str) -> str | None:
        """The kind of definition whose list the list of ``rtype`` is, or None."""
        return "view" if rtype and rtype == self.hub.view_type() else self.hub.definition_types().get(rtype)

    # ------------------------------------------------------------------------------------------ what is beside the records
    def beside(self, me: dict, rtype: str, refused=None) -> Beside | None:
        """What the list of ``rtype`` has beside its records, or None: most have nothing. ``refused``: what was just sent from it and not taken."""
        if (kind := self.kind_listed(rtype)) is not None:
            return self.beside_list(me, kind) if kind != setup_flow.KIND else None
        if rtype == CONNECTOR_TYPE and self.hub.module_record_type(rtype) is not None:
            return self.beside_connectors(me, refused)
        return self.beside_modules(me, refused) if rtype == MODULE_TYPE and self.hub.module_record_type() is not None else None

    def beside_list(self, me: dict, kind: str) -> Beside:
        """What the list of a kind of definition has beside its records, for ``me``."""
        said = f"{ABOUT[kind]}. " if kind in ABOUT else ""
        change = "A change is in force once it is saved, and every version is kept." if kind == "view" else \
            "A change is proposed, and a policy owner who did not write it approves and signs it."
        more = {"type": self._beside_types, "gate": self._beside_gates, "workflow": self._beside_workflows, "block": self._beside_blocks,
                "action": self._beside_actions, "screen": self._beside_screens, "settings": self._beside_settings, "view": self._beside_views,
                "skill": lambda _: Beside(actions=self.skill_file_form())}.get(kind)
        x = more(me) if more else Beside()
        left = self.not_used_list(me, kind) if kind in ("workflow", "type", "view") else ""
        return Beside(f'{x.above}<p class="muted list-about">{e(said + change)}</p>', x.below + self._drafts_list(me, kind) + left, x.actions, x.columns)

    def _has(self, kind: str, says) -> Callable[[dict], str]:
        """A column that says something of the definition a record is of: read once for the whole list, when the first row asks."""
        rows: dict[str, dict] = {}

        def of(rec: dict) -> str:
            if not rows:
                rows.update({d["id"]: d for d in self.hub.definitions(kind)})
            d = rows.get(rec["id"])
            if d is None:
                return ""
            return says(d["definition"]) if d["definition"] is not None else f'no longer passes the checks: {e(d.get("problem") or "")}'
        return of

    def _beside_types(self, me) -> Beside:
        hub = self.hub
        hub.record_types()
        bad = getattr(hub, "broken_types", {})   # stored before a check that now refuses them: hidden from the work until a fixed version is approved
        broken = ('<div class="error" role="alert"><b>These record types no longer pass the checks, so Nova hides them until a fixed version is '
                  'proposed and approved:</b><ul>' + "".join(f'<li><a href="/define/types/{e(t)}"><code>{e(t)}</code></a>: {e(m)}</li>'
                                                             for t, m in sorted(bad.items())) + "</ul></div>") if bad else ""

        def has(rt) -> str:
            return e(", ".join([schema.counted(len(rt.fields), "field"),
                                *([schema.counted(len(rt.lifecycle["states"]), "status", "statuses")] if rt.lifecycle else []),
                                *([schema.counted(len(rt.signatures), "signature")] if rt.signatures else [])]))
        return Beside(broken + self.type_tabs(False), columns=(("What it has", self._has("type", has)),))

    @staticmethod
    def type_tabs(structure: bool) -> str:
        """The two ways to see the record types: as a list, and as what is part of what."""
        tab = lambda href, words, on: f'<a href="{href}"{" aria-current=page" if on else ""}>{words}</a>'  # noqa: E731
        return ('<nav class="tabs" aria-label="Record types">' + tab("/define/types", "List", not structure) + tab(STRUCTURE, "Structure", structure) + "</nav>")

    def _beside_settings(self, me) -> Beside:
        return Beside(columns=(("What it has", self._has("settings", lambda form: e(schema.counted(len(form.fields), "field")))),))

    def _beside_screens(self, me) -> Beside:
        def has(sc) -> str:
            used = self.hub.shown_as(sc.id)
            return e(f'{schema.counted(len(sc.fields), "field")}, {schema.counted(len(sc.tabs), "tab")}; ' + (
                "shown on " + ", ".join(rt.label for rt, _ in used) if used else "shown in some spaces" if self.hub.given_as(sc.id) else "no record type uses it yet"))
        return Beside(columns=(("What it has", self._has("screen", has)),))

    def _beside_gates(self, me) -> Beside:
        used = self.gates_used()
        novas = "".join(f'<tr><td><a href="/define/gates/{e(g.id)}">{e(g.title)}</a></td><td>{e(g.summary)}</td><td>{self.gate_used_html(g.id, used)}</td></tr>'
                        for g in gates.stock().values())
        return Beside(columns=(("Used on", lambda rec: self.gate_used_html(rec["id"], used)),),
                      below='<section class="section" id="novas" aria-labelledby="novas-h"><h2 id="novas-h">Nova\'s own</h2><p class="muted">They are always there, and '
                            'nobody changes one.</p><div class="tablewrap"><table><thead><tr><th scope="col">Gate</th><th scope="col">What it asks</th>'
                            f'<th scope="col">Used on</th></tr></thead><tbody>{novas}</tbody></table></div></section>')

    def _beside_workflows(self, me) -> Beside:
        def started(wf) -> str:
            by = e(self._role_words(self.hub.start_groups(wf.id)))
            return by + (f'<div class="muted">on {e(wf.event)}</div>' if wf.event else "")

        def steps(wf) -> str:
            agents = len(self._agent_work(wf))
            return e(schema.counted(len(wf.steps), "step") + (f", {agents} for an agent" if agents else ""))
        rows: dict = {}

        def of(says):
            def cell(rec: dict) -> str:
                if not rows:
                    rows.update({w["workflow"].id: w["workflow"] for w in self.hub.workflows()})
                return says(rows[rec["id"]]) if rec["id"] in rows else ""
            return cell
        return Beside(actions=self.bpmn_import_form(), columns=(("What it has", of(steps)), ("Started by", of(started))))

    def _beside_blocks(self, me) -> Beside:
        rows: dict = {}

        def runs(rec: dict) -> str:
            if not rows:
                rows.update({b["block"].id: b["block"] for b in self.hub.blocks()})
            b = rows.get(rec["id"])
            if b is None:
                return ""
            where = {"python": "in a sandbox", "prompt": f"by agents with {b.capability}"}.get(b.runtime) or f"on {b.engine}: {b.target}"
            return f'{self._rt(b.runtime)}<div class="muted">{e(where)}</div>'
        ready = "".join(f'<tr><td><b>{e(x.label)}</b></td><td>{"Ready" if x.configured() else "Not set up"}</td><td class="muted">{e(x.describe())}</td></tr>'
                        for x in engines())
        return Beside(actions="".join(f'<a class="btn secondary" href="/blocks/new?runtime={r}">New {e(words.lower())} block</a>'
                                      for i, (r, words) in enumerate(self.RUNTIME_LABEL.items()) if i),
                      columns=(("Runs", runs), ("Used by", lambda rec: e(", ".join(w.title for w in self.hub.block_users(rec["id"]))))),
                      below='<section class="section" id="engines" aria-labelledby="engines-h"><h2 id="engines-h">Engines</h2><p class="muted">What runs a block. '
                            'Whoever runs this Nova sets them up, in its environment.</p><div class="tablewrap"><table><thead><tr><th scope="col">Engine</th>'
                            f'<th scope="col">Status</th><th scope="col">What it is</th></tr></thead><tbody>{ready}</tbody></table></div></section>')

    def _beside_actions(self, me) -> Beside:
        rows: dict = {}

        def of(says):
            def cell(rec: dict) -> str:
                if not rows:
                    rows.update({a["row"]["action_id"]: a["action"] for old in (True, False) for a in self.hub.actions(retired=old)})
                a = rows.get(rec["id"])
                return says(a) if a is not None else '<span class="muted">Nova can no longer read its text</span>' if rec["id"] in rows else ""
            return cell
        return Beside(below=self.python_actions_table(me) + self.providers_table(me), columns=(("Name in a step", lambda rec: f'<code>{e(actions.key_of(rec["id"]))}</code>'),
                               ("Works on", of(lambda a: e(a.record))), ("Writes", of(lambda a: e(a.writes_in_words())))))

    def _beside_views(self, me) -> Beside:
        hub = self.hub

        def has(rec: dict) -> str:
            kinds = [w.get("kind") for w in rec.get("widgets") or [] if isinstance(w, dict)]
            return e(schema.counted(len(kinds), "widget") + ": " + ", ".join(sorted({viewmod.KINDS.get(k, {}).get("label", str(k)).lower() for k in kinds}))) if kinds else ""

        def where(rec: dict) -> str:
            space = schema.ref_of(rec.get("space"))
            if not space:
                return "The whole organization"
            there = self._seen(me, space) if hub._may_open_space(me, space) else None
            return f'<a href="{e(self.record_href(space))}">{e(hub.short_title(there))}</a>' if there else "A space"
        new = self.views_waiting_new()
        waits = "".join(f'<li><a href="/define/views/{e(v)}">{e(v)}</a></li>' for v in hub.view_ids_in_sight(me, new)) if new else ""
        return Beside(columns=(("Where", where), ("What it has", has)),
                      actions=self.view_file_form() if hub.view_change_refusal(me, None, "create") is None else "",
                      below=f'<div class="section"><h2>Not yet in force</h2><p class="muted">New views that waited for approval.</p><ul>{waits}</ul></div>' if waits else "")

    # ------------------------------------------------------------------------------------------ the modules
    def page_modules(self, req, error=None):
        """The older address of the list of modules, which is the list of their records. ``error``: why the module file just sent was not taken."""
        rt = self.hub.module_record_type()
        if rt is not None and self._may_read(req["me"], rt.id):
            if error is None:
                raise self._redirect(self._list_href(rt.id, req["query"]))
            return self.page_records({**req, "query": {}}, rt.id, refused=error)
        beside = self.beside_modules(req["me"], error)
        return self.layout(req, "Modules", beside.above + beside.below, crumbs=[("/settings", "Settings"), (None, "Modules")])

    @staticmethod
    def _not_installed(noun: str, ids: list[str], row, what: str) -> str:
        """The table of what comes with this Nova and nobody has put in."""
        rest = "".join(row(mid) for mid in ids)
        return ('<section class="section" id="available" aria-labelledby="available-h"><h2 id="available-h">Not installed yet</h2><p class="muted">This Nova comes with '
                f'them. {what}</p><div class="tablewrap"><table>'
                f'<thead><tr><th scope="col">{noun}</th><th scope="col">What it adds</th><th scope="col">Version</th><th scope="col">Builds on</th>'
                f'<th scope="col">How it stands</th></tr></thead><tbody>{rest}</tbody></table></div></section>') if rest else ""

    def beside_modules(self, me: dict, error=None, noun: str = "module") -> Beside:
        """What the list of the modules has beside their records: over it, what a policy owner has to know or decide; in it, what each builds on
        and how it stands; under it, those that nobody has put in yet, and the way to add one."""
        hub, may = self.hub, me["kind"] == "person" and self.hub.is_policy_owner(me)
        kept = {r["id"] for t in hub.module_record_types() for r in hub.db.records.find({"type": t}, fields=["id"])}
        reasons, installed = self.module_reasons(), hub.installed_modules()   # why each installed one is here: the pack, its overlay, another module
        found: dict[str, object] = {}

        def read(mid: str):
            """What a module says it is (an installed one as it is in force; its code is not run to list it), or why that can't be read."""
            if mid not in found:
                try:
                    found[mid] = hub.module_read(mid)
                except Exception as exc:  # noqa: BLE001 - a broken module on disk is shown, not fatal
                    found[mid] = exc
            return found[mid]

        def needs(mid: str) -> str:
            m = read(mid)
            return e(", ".join(packmod.needs_words(m))) if not isinstance(m, Exception) else ""

        def stands(mid: str) -> str:
            m, st, other = read(mid), hub.module_status(mid), hub.module_other_version(mid)
            broken = isinstance(m, Exception)
            go = lambda words, cls="": f' <a{cls} href="/modules/{e(mid)}">{e(words)}</a>' if may else ""  # noqa: E731
            if st["state"] == "running" and not broken:
                said = 'Running' + (go(f'{"Go back" if other.get("older") else "Upgrade"} to version {other["version"]}') if other and other["waits"] else "")
            elif st["installed"]:
                said = f'<span class="loz removed">installed, not running</span><br><span class="muted">{e(st["why"])}: {e(st["next"])}.</span>' + go("Review")
            elif broken:
                said = "" if isinstance(m, FileNotFoundError) else f'<span class="error">{e(str(m))}</span>'
            elif not may:
                said = '<span class="muted">A policy owner installs it</span>'
            elif missing := [r for r in m.requires if hub.module_status(r)["state"] != "running"]:
                said = f'<span class="muted">{e("; ".join(f"{r} is installed but not running" if r in installed else f"install {r} first" for r in missing))}</span>' + (
                    go("Review") if other else "")
            else:
                said = go("Review and install", ' class="btn"').strip()
            lines = [f'<span class="muted module-other">{e(other["words"][0].upper() + other["words"][1:])}.</span>'] if other else []
            if mid in reasons:
                lines.append(f'<span class="muted module-why">{e(reasons[mid][1][0].upper() + reasons[mid][1][1:])}.</span>')
            by, revs = hub.module_installed_by(mid) if mid in installed else None, [] if broken else hub.module_code_reviewers(mid, m)
            who = ([f"Installed by {e(self.member_name(by['by']))}, {e(str(by['at'])[:10])}"] if by and hub.db.members.get(by["by"]) else []) + (   # (what the organization began with, nobody installed)
                ["Reviewed by " + e(", ".join(self.member_name(r) for r in revs))] if revs else [])
            if who:
                lines.append(f'<span class="muted module-who">{". ".join(who)}.</span>')
            return "<br>".join(x for x in (said, *lines) if x)

        def row(mid: str) -> str:
            m = read(mid)
            name, about = (mid, "") if isinstance(m, Exception) else (m.organization.get("name", mid), m.organization.get("summary", ""))
            named = f'<a href="/modules/{e(mid)}">{e(name)}</a>' if may else f"<b>{e(name)}</b>"   # (its page is a policy owner's until it has a record)
            return (f'<tr><td>{named}</td><td>{e(about)}</td><td>{"" if isinstance(m, Exception) else e(str(m.version))}</td>'
                    f'<td>{needs(mid)}</td><td>{stands(mid)}</td></tr>')
        offered = self._not_installed(noun.title(), [m for m in sorted({*hub.modules_here(), *connectors.shipped()}) if m not in kept and hub.part_kind(m) == noun], row,
                                      "A module adds groups, record types, workflows and views, and may add fields to a type that another module has."
                                      if noun == "module" else "A connector may talk to the outside: its page says what it reaches before it is installed.")
        if noun == "connector":
            return Beside("", offered)
        above = f'<div class="flash error" role="alert">{self.refusal_html(error)}</div>' if error else ""
        if may:   # what an upgrade left out is said here too, where it ends
            above += (self._upgrade_failed_html() + self._what_waits_html(me) + self._pack_says_html()
                      + self._left_out_html(hub.shipped_waiting(), "Records that came with a module or the organization's files and could not be written yet"))
        return Beside(above, offered + (self.ADD_MODULE if may else ""),
                      columns=(("Builds on", lambda rec: needs(rec["id"])), ("How it stands", lambda rec: stands(rec["id"]))))

    # ------------------------------------------------------------------------------------------ the connectors
    ADD_CONNECTOR = (
        '<section class="card settings stack" id="add-connector" style="max-width:760px"><h2>Add a connector</h2>'
        '<p class="muted">A connector file (.nova-module) from a publisher this Nova trusts. Its code runs with Nova\'s own '
        'rights and may talk to the outside. Nothing of it runs until one policy owner has reviewed it and another installs it.</p>'
        '<form method="post" action="/modules/add" enctype="multipart/form-data" class="stack">'
        '<input type="hidden" name="from" value="connectors">'
        '<div class="field"><label>Connector file<input type="file" name="file" required accept=".nova-module" '
        f'data-max-bytes="{module_package.MAX_PACKAGE}"></label></div>'
        '<div class="filters"><button class="primary">Add the connector</button></div></form></section>')

    def page_connectors(self, req):
        rt = self.hub.module_record_type(CONNECTOR_TYPE)
        if rt is None:
            raise NotFound("there is no such page")
        raise self._redirect(self._list_href(rt.id, req["query"]))

    def beside_connectors(self, me: dict, error=None) -> Beside:
        """What the list of the connectors has beside their records: a refusal over it and, for a policy owner, the way to add one."""
        may = me["kind"] == "person" and self.hub.is_policy_owner(me)
        above = f'<div class="flash error" role="alert">{self.refusal_html(error)}</div>' if error else ""
        return Beside(above, self.beside_modules(me, noun="connector").below + (self.ADD_CONNECTOR if may else ""))

    def _pack_says_html(self) -> str:
        """What is wrong with the organization's own files, or lacks a name or a list of who may do what, for its policy owners."""
        hub = self.hub
        card = lambda what, said, more="": f'<div class="card error" role="alert"><b>{what}</b>: {e(said)}{more}</div>'  # noqa: E731
        out = card("The organization pack", hub.pack_problem) if hub.pack_problem else ""
        out += "".join(f'<div class="card" role="status"><b>The organization pack</b>: {e(w)}</div>' for w in getattr(hub, "pack_warnings", []))
        if missing := hub.names_not_given():
            out += card("Workflows", f"{hub.NAMES_NOT_GIVEN}.", "<ul>" + "".join(f"<li>{e(m)}</li>" for m in missing) + "</ul>")
        if types := hub.permissions_not_said():
            out += card("Permissions", f'{hub.PERMISSIONS_NOT_SAID}: {", ".join(types)}.')
        return out
