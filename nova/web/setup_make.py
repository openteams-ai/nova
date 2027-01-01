"""What a person makes in Setup, and the frame its pages have (#753).

Setup is a space, so what it holds is made there as in any other: from the page's "Add", from the "+" beside it in the sidebar, from
"Start work", and at the row of each kind. A space comes first, then the records kept there (the specifications spaces go by), then each kind of
definition, then a group and a view, which belong to the whole organization. Each is offered to whoever may make one, asked of what
decides it: the Create lists, ``view_change_refusal``, who owns policy, who manages members. A definition is written in its own editor, on a page;
the rest are dialogs. A person, an agent, a service and a group are added in the Team's own forms: where people come from the sign-in service,
nobody adds one.

A page of anything found there (a record, a definition, its editor, a person, a group, the list of one kind of them) is drawn beside the work, with
Setup lit and Setup first in its path, and so are the page of the whole team (``/team``) and those of what the organization did
(:meth:`SetupMake.setup_pages`), each for whoever may read it. What is under which heading is said once, in ``nova/space_panel.py``: Setup's
page, the panel and the search read it there (:meth:`SetupMake.setup_sections`)."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass

from .. import permission_lines, query, schema, setup_flow, space_panel, specifications
from ..definition_records import type_of
from ..groups import GROUP_TYPE
from ..module_records import CONNECTOR_TYPE, module_types
from ..people import MEMBER_BASE, MEMBER_KINDS, MEMBER_TYPE, kind_of_type
from ..setup_space import SETUP_REF, SETUP_TYPE
from .definitions_pages import KINDS, OWN_PAGES
from .limit_pages import STUCK
from .record_held import to_add
from .settings_pages import Held
from .setup_lists import ABOUT

e = html.escape
HOME = f"/records/{SETUP_REF}"
# the pages of what is found in Setup and of what was done here, by the start of their address, beside those of its records. A view is of a space or of the
# whole organization, and is looked at among the work: only the list of them all is Setup's.
PLACES = re.compile(r"/(?:define(?!/views)|workflows|blocks|actions|modules|track|access|outbox|settings/(?:access|analytics|deleted|limits|search))(?:/|$)")
TEAM = re.compile(r"/(?:team|settings/groups/new)(?:/|$)")   # everyone together, the forms that add one, and the older address of a person's page
OF_ONE = re.compile(r"/records/(\w+)/([\w.-]+)(?:/|$)")   # one record, or one of its pages
GONE = ("retired", "not-installed")   # the states whose records the list beside one leaves out
BESIDE = 300   # the most names in the list beside one of them
PLUS = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>'


@dataclass(frozen=True)
class Line:
    """One thing that Setup lists: a kind of what is kept there, or a page of Nova's own."""
    label: str
    href: str
    about: str = ""
    type: str = ""   # of a kind: the type of its records
    icon: str = ""


class SetupMake:
    # ------------------------------------------------------------------------------------------ what there is to make
    def setup_makes(self, me) -> list[dict]:
        """What the member may make in Setup, in the order of a start: ``{"name", "href", "of", "summary", "page"}``, ``of`` the type its
        record is of and ``page`` whether the address is an editor's page and not a dialog's."""
        hub = self.hub
        if not me or me["kind"] != "person" or hub.setup_type() is None or not self._may_read(me, SETUP_TYPE):
            return []
        kept, kinds = hub.types_ruled_by_setup(), hub.definition_types()
        by_hand = [t for t in hub.space_types() if t not in kept] + sorted((t for t in kept if t not in kinds), key=lambda t: (kept[t].order, t))
        out = [{"name": self._lower(rt.label), "href": f"/records/{t}/new", "of": t, "summary": rt.summary, "page": False}
               for t in by_hand if self._may_create(me, t) and (rt := hub.record_type(t))]
        for at, (kind, _, noun) in KINDS.items():
            t = type_of(kind)
            if t in kinds and t in kept and kind != "setup" and self._may_read(me, t) and (kind != "settings" or self._owner(me)):   # (of Setup's own workflow there is one)
                out.append({"name": noun, "href": f"{OWN_PAGES.get(at) or f'/define/{at}'}/new", "of": t, "summary": f"{ABOUT[kind]}.", "page": True})
        types = hub.member_kind_types()
        out += [{"name": k, "href": f"/team/new?kind={k}", "of": types.get(k, ""), "summary": words, "page": False} for k, words in self.member_kinds_added(me)]
        if self._owner(me):
            out.append({"name": "group", "href": "/settings/groups/new", "of": GROUP_TYPE, "summary": "Who works together, and so who may do what.", "page": False})
        if self._owner(me) and (modules := hub.module_record_type()) is not None:
            out.append({"name": "module", "href": f"/records/{modules.id}#add-module", "of": modules.id, "page": True,
                        "summary": "What the organization works with, such as tasks or documents: one this Nova comes with, or a file."})
        if self._owner(me) and (connectors := hub.module_record_type(CONNECTOR_TYPE)) is not None:
            out.append({"name": "connector", "href": f"/records/{connectors.id}#add-connector", "of": connectors.id, "page": True,
                        "summary": "What connects Nova to something outside it: a signed file."})
        if any(x["of"] and x["page"] for x in out):   # (whoever may make a definition may bring several in as files)
            out.append({"name": "files", "href": "/define/files", "of": "", "verb": "Bring in", "page": True,
                        "summary": "Definitions you have as files, all at once."})
        if hub.view_change_refusal(me, None, "create") is None:
            out.append({"name": "view", "href": "/define/views/new", "of": hub.view_type() or "", "summary": f"{ABOUT['view']}.", "page": True})
        return out

    def setup_adds(self, me) -> list[dict]:
        """The same, as the "Add" of Setup's page takes it."""
        return [{**to_add(x["name"], x["href"], verb=x.get("verb", "Add")), "page": x["page"]} for x in self.setup_makes(me)]

    def setup_new(self, me, rtype: str, cls: str = "") -> str:
        """The link that makes one of a kind found in Setup (``of``, as ``setup_makes`` has it), or nothing."""
        x = next((x for x in self.setup_makes(me) if x["of"] == rtype), None)
        return (f'<a{f" class={chr(34)}{cls}{chr(34)}" if cls else ""} href="{e(x["href"])}"{"" if x["page"] else " data-modal"} '
                f'aria-label="New {e(x["name"])}">New{f" {e(x["name"])}" if cls else ""}</a>') if x else ""

    def setup_team(self, me) -> str:
        """Who works here, as Setup's page has it above the definitions: the people, the agents, the services and the groups that ``me`` may
        read, each with how many there are, the way to them and, for whoever may, the way to add one."""
        rows = ""
        for x in self.hub.who_works_here(me):
            off = f' <span class="muted">({x.off} {"switched off" if x.kind else "no longer defined"})</span>' if x.off else ""
            rows += (f'<tr><th scope="row"><a href="/records/{e(x.type)}">{e(x.words)}</a></th><td class="num">{x.n}{off}</td>'
                     f'<td>{self.setup_new(me, x.type)}</td></tr>')
        return ('<section class="children contents setup-team" id="team" aria-labelledby="team-h"><h2 id="team-h">Who works here</h2>'
                '<div class="tablewrap"><table><thead><tr><th scope="col">Kind</th><th scope="col" class="num">How many</th>'
                '<th scope="col"><span class="visually-hidden">Add one</span></th></tr></thead>'
                f'<tbody>{rows}</tbody></table></div><p class="muted">Who is in which group, and who answers for each agent and service, is on the page of the '
                'whole <a href="/team">team</a>.</p></section>') if rows else ""

    def setup_records(self, me) -> str:
        """The records that no space holds, as Setup's page has them: each type ``me`` may read, with how many of its records their lists have and,
        for whoever may make one, the way to."""
        hub = self.hub
        lines = next((lines for heading, lines in self.setup_sections(me) if heading == "Records"), [])
        under = {x.type: [t for t in hub.family(x.type) if t == x.type or self._may_read(me, t)] for x in lines}
        n = hub.how_many_of(me, sorted({t for ts in under.values() for t in ts}))
        rows = ""
        for x in lines:
            rt = hub.record_type(x.type)
            may = not rt.part_of and not self.is_subject_type(x.type) and self._may_create(me, x.type)
            new = f'<a href="/records/{e(x.type)}/new" data-modal aria-label="New {e(self._lower(rt.label))}">New</a>' if may else ""
            rows += (f'<tr><th scope="row"><a href="{e(x.href)}">{e(x.label)}</a></th><td class="num">{sum(n.get(t, 0) for t in under[x.type])}</td>'
                     f'<td>{new}</td></tr>')
        return ('<section class="children contents setup-records" id="records" aria-labelledby="records-h"><h2 id="records-h">Records</h2>'
                '<div class="tablewrap"><table><thead><tr><th scope="col">Kind</th><th scope="col" class="num">How many</th>'
                f'<th scope="col"><span class="visually-hidden">Add one</span></th></tr></thead><tbody>{rows}</tbody></table></div>'
                f'<p class="muted">{self._no_space_goes_by(me, [x.type for x in lines])}</p></section>') if rows else ""

    def _no_space_goes_by(self, me, types: list[str]) -> str:
        """Which permission specification holds for the records kept in no space, linked for whoever may read it; and Standard for the kinds
        that no space can hold, whatever the organization chose (``permission_lines.usual_for``)."""
        hub = self.hub

        def said(ref: str) -> str:
            if not permission_lines.holds(hub, me, "viewer"):
                return "Standard" if ref == permission_lines.STANDARD else "the permission specification the organization chose"
            name = str((specifications.says(hub, ref) or {}).get("name") or ref.partition("/")[2])
            return f'<a href="/records/{e(ref)}">{e(name)}</a>'
        usual = permission_lines.usual(hub)
        out = f"Who may do what with records kept in no space is said by {said(usual)}."
        if usual != permission_lines.STANDARD and (apart := [hub.record_type(t).plural for t in types if t not in permission_lines.held(hub)]):
            out += f" For {e(', '.join(apart))}, which no space can hold, it is always {said(permission_lines.STANDARD)}."
        return out

    def setup_pick(self, me, *, spaces: bool) -> str:
        """What there is to make in Setup, to choose from in a dialog, with or without ``spaces``: Start work offers those among the records."""
        rows = [x for x in self.setup_makes(me) if spaces or x["of"] not in self.hub.space_types()]
        return '<ul class="pick">' + "".join(
            f'<li><a href="{e(x["href"])}"{"" if x["page"] else " data-modal"}><b>{e(schema.sentence(" ".join(filter(None, [x.get("verb"), x["name"]]))))}</b>'
            f'<span class="muted">{e(x["summary"] or "")}</span></a></li>' for x in rows) + "</ul>" if rows else ""

    def setup_plus_row(self, me) -> str:
        """The "+" beside Setup in the left panel."""
        return (f'<span class="ot-add"><a class="ot-plus" href="/start?in=setup" data-modal title="New in Setup" aria-label="New in Setup">{PLUS}</a></span>'
                if self.setup_makes(me) else "")

    def then_approved(self, me, before: str = "the organization uses it") -> str:
        """What happens with a definition once it is saved, in words: who approves it, the writer alone too where they may."""
        two, may = self.hub.use_again_rule()
        alone = f", or you alone, {self.hub.alone_as(me)}, with a reason," if two and may and self.hub.may_approve_alone(me, "you wrote it") else ""
        return f"Saving is a proposal: {self.hub.who_approves_words()} approves and signs it{e(alone)} before {before}."

    # ------------------------------------------------------------------------------------------ what it lists
    def setup_pages(self, me) -> dict[str, dict]:
        """The pages of what the organization did, by the word a row of Setup's structure calls each by (``space_panel.PAGE``): ``{"label", "href",
        "icon", "about"}``. Only those that ``me`` may read, each asked as its own page asks it."""
        hub = self.hub
        if not me:
            return {}
        owner = bool(hub.is_policy_owner(me))
        pages = (("track", "/track", "Track", "everything that happened, signed and chained", owner),
                 ("access", "/access", "Access report", "who opened, changed or exported a file, and when", owner),
                 ("rights", "/settings/access", "Who may do what", "what each person and group may do, by person and by group", self._may_review_access(me)),
                 ("analytics", "/settings/analytics", "Process analytics", "where time goes in each workflow", owner),
                 ("deleted", "/settings/deleted", "Deleted", "what was deleted, by whom and why, to restore it", hub.may_restore(me)),
                 ("limits", "/settings/limits", STUCK, "limited records that nobody who can sign in is let into", hub._may_open_limits(me)),
                 ("outbox", "/outbox", "Outbox", "messages waiting to go and those sent", owner or hub.reads_class(me, hub.message_class, under=permission_lines.STANDARD)))
        icons = {"analytics": "chart", "limits": "locked"}
        return {key: {"label": label, "href": href, "icon": icons.get(key, key), "about": about} for key, href, label, about, may in pages if may}

    def setup_sections(self, me) -> list[tuple[str, list[Line]]]:
        """What Setup lists for ``me``, under its headings and in the order ``space_panel.SETUP`` gives: each kind they may read, and each page
        that is theirs. A heading with nothing under it isn't there."""
        hub, pages, out = self.hub, self.setup_pages(me), []
        apart = hub.types_in_no_space() & hub.types_found_in_setup().keys()
        named = {t for x in space_panel.every(space_panel.entries(space_panel.SETUP)) if x.shows == space_panel.KIND for t in self._types_named(x.type)}
        old = specifications.replaced(hub)
        rest = sorted((t for t, rt in hub.types_found_in_setup().items() if t not in named and t not in apart and t not in old and not rt.abstract and hub.definition_types().get(t) != setup_flow.KIND),
                      key=lambda t: hub.record_type(t).plural.lower())   # (Setup's own workflow is how it works, not one of a kind)
        for heading in space_panel.entries(space_panel.SETUP):
            lines: list[Line] = []
            for x in heading.under:
                if x.shows == space_panel.PAGE:
                    lines += [Line(p["label"], p["href"], p["about"], icon=p["icon"]) for p in [pages.get(x.page)] if p]
                elif x.shows == space_panel.RECORDS:
                    lines += [Line(rt.plural, self.type_href(t), rt.summary, type=t) for t in hub.topmost_readable(me, apart) for rt in [hub.record_type(t)]]
                elif x.type == MEMBER_BASE:
                    lines += [Line(w.words, f"/records/{w.type}", type=w.type) for w in hub.who_works_here(me) if w.kind]
                else:
                    lines += [Line(rt.plural, f"/records/{t}", ABOUT.get(self.kind_listed(t), rt.summary), type=t) for t in (rest if x.shows == space_panel.KINDS else self._types_named(x.type))
                              if self._may_read(me, t) for rt in [hub.record_type(t)]]
            if lines:
                out.append((heading.text, lines))
        return out

    def _types_named(self, named: str) -> list[str]:
        """The types a row of Setup's structure names: a type here, or those under a base of the core. None for one the organization hasn't, or has as its own."""
        hub = self.hub
        kept = {*hub.types_found_in_setup(), *([hub.view_type()] if hub.view_type() else [])}
        return [t for t in hub.concrete([named]) if t in kept and t not in specifications.replaced(hub)]

    # ------------------------------------------------------------------------------------------ the frame
    def of_setup(self, me, path: str) -> bool:
        """Whether a page is of what is found in Setup, or of what was done here: drawn beside the work, in Setup."""
        hub = self.hub
        return bool(me and (self._in_setup(path) or PLACES.match(path) or path == f"/records/{hub.view_type()}"
                            or TEAM.match(path) and hub.found_in_setup(f"{MEMBER_TYPE}/"))
                    and hub.setup_type() is not None and self._may_read(me, SETUP_TYPE))

    def setup_column(self, req, me) -> tuple[str, str]:
        """The second column of a page of one thing found in Setup: the others of its kind that ``me`` may read, by name, with the open one lit. The
        first :data:`BESIDE` where there are more, with the way to all of them. None beside a record that no space holds, whose type need not have
        a name to list it by: its page is as any record's."""
        path = req.get("path") or "/"
        if not self.of_setup(me, path):
            return "", ""
        path = re.sub(r"^/team/(?!new(?:/|$))([\w-]+)", lambda m: self.member_href(m.group(1)), path)   # one page, two addresses
        if (mid := re.match(r"/modules/([\w-]+)", path)) and (ref := self.hub.module_ref(mid[1])):
            path = f"/records/{ref}"
        if (at := OF_ONE.match(path)) is None:
            return self.settings_column(path, me)
        t, rid = at.groups()
        if (kind := self.hub.definition_types().get(t)) is not None:
            return self.settings_column(self._page_of(kind, rid), me)
        named = self.hub.types_found_in_setup().keys() - self.hub.types_in_no_space()
        here = self._seen(me, f"{t}/{rid}") if t in named and t != SETUP_TYPE and self._may_read(me, t) else None
        if here is None:
            return "", ""
        kind = kind_of_type(self.hub.record_type(t))
        words = MEMBER_KINDS.get(kind) or self.hub.record_type(t).plural
        got = query.run(self.hub, me, f"type = {t} ORDER BY name", limit=BESIDE, most=BESIDE)
        rows = {r["id"]: r for r in [here, *got.rows] if r["id"] == rid or not (r.get("retired") or r.get("status") in GONE)}
        held = self._by_name([Held(self.hub.title(r), f"/records/{t}/{i}", waits=n, off=r.get("status") == "disabled")
                              for (i, r), n in zip(rows.items(), self._changes_waiting(me, t, list(rows.values())), strict=True)])
        everyone = f'<p class="set-all"><a href="/records/{e(t)}">All {got.total or ""} {e(self._lower(words))}</a></p>'
        return self.column_of(held, f"setup/{kind or t}", self._lower(words), path, everyone if len(got.rows) == BESIDE else "")

    def _changes_waiting(self, me, t: str, rows: list[dict]) -> list[int]:
        """How many changes of each of these records wait for approval. That somebody asked to remove a module is told to the policy owners alone."""
        if t in self.hub.types_of_members():
            waits = self.changes_of_members()
            return [waits.get(r["id"], 0) for r in rows]
        if t in module_types():
            owner = self._owner(me)
            return [bool(r.get("waiting")) + bool(owner and self.hub.module_removal_request(r["id"]))
                    + bool(owner and self.hub.connector_values_asked(r["id"])) for r in rows]
        between = self.hub.setup_flow().between if self.hub.ruled_by_setup(f"{t}/") else ()
        return [int(r.get("status") in between) for r in rows]

    def setup_crumbs(self, crumbs) -> list:
        """A page's path, begun at Setup: the list of its kind there, by its one address."""
        lists = {OWN_PAGES.get(at) or f"/define/{at}": t for at, (kind, _, _) in KINDS.items() if (t := self.list_type(kind))}
        if (modules := self.hub.module_record_type()) is not None:
            lists["/modules"] = modules.id
        if (connectors := self.hub.module_record_type(CONNECTOR_TYPE)) is not None:
            lists["/connectors"] = connectors.id
        first, rest = crumbs[0], list(crumbs[1:])
        if first[0] in lists:
            return [(HOME, "Setup"), (f"/records/{lists[first[0]]}", first[1]), *rest]
        if first[0] in {f"/{s['path']}" for s in self.subjects}:   # the list of a type that has an address of its own
            return [(HOME, "Setup"), *crumbs]
        return [(HOME, "Setup"), *rest] if first[0] in ("/records", "/settings", "/team") else list(crumbs)
