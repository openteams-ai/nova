"""What a person makes in Setup, and the frame its pages have (#753).

Setup is a space, so what it holds is made there as in any other: from the page's "Add", from the "+" beside it in the sidebar, from
"Start work", and at the row of each kind. A space comes first, then the records kept there (the specifications spaces go by), then each kind of
definition, then a group and a view, which belong to the whole organization. Each is offered to whoever may make one, asked of what
decides it: the Create lists, ``view_change_refusal``, who owns policy, who manages members. A definition is written in its own editor, on a page;
the rest are dialogs. A person, an agent, a service and a group are added in the Team's own forms: where people come from the sign-in service,
nobody adds one.

A page of one thing found there (a record, a definition, its editor, a person, a group) is drawn beside the work, with Setup lit and Setup first
in its path, and so is the page of the whole team (``/team``). The lists of Settings (``/workflows``, ``/define/types``) stay among the settings, and
lead to the same pages."""

from __future__ import annotations

import html
import re

from .. import query, schema
from ..definition_records import type_of
from ..groups import GROUP_TYPE
from ..people import MEMBER_KINDS, MEMBER_TYPE
from ..setup_space import SETUP_REF, SETUP_TYPE
from .definitions_pages import KINDS, OWN_PAGES
from .record_held import to_add
from .settings_pages import Held

e = html.escape
HOME = f"/records/{SETUP_REF}"
OF_ONE = re.compile(rf"/(?:define/)?(?:{'|'.join(k for k in KINDS if k != 'views')})/[\w-]+(?:/|$)")   # a definition, one of its pages, or a new one
OF_WHO = re.compile(rf"/records/({MEMBER_TYPE}|{GROUP_TYPE})/([\w-]+)(?:/|$)")   # a person, an agent, a service or a group, or one of its pages
OF_TEAM = re.compile(r"/(?:team|settings/groups/new)(?:/|$)")   # everyone together, the forms that add one, and the older address of a person's page
BESIDE = 300   # the most names in the list beside one of them
PLUS = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>'


class SetupMake:
    # ------------------------------------------------------------------------------------------ what there is to make
    def setup_makes(self, me) -> list[dict]:
        """What the member may make in Setup, in the order of a start: ``{"name", "href", "of", "summary", "page"}``, ``of`` the type its
        record is of (a member's with the kind after it: ``Member:agent``) and ``page`` whether the address is an editor's page and not a dialog's."""
        hub = self.hub
        if not me or me["kind"] != "person" or hub.setup_type() is None or not self._may_read(me, SETUP_TYPE):
            return []
        kept, kinds = hub.types_ruled_by_setup(), hub.definition_types()
        by_hand = [t for t in hub.space_types() if t not in kept] + sorted((t for t in kept if t not in kinds), key=lambda t: (kept[t].order, t))
        out = [{"name": self._lower(rt.label), "href": f"/records/{t}/new", "of": t, "summary": rt.summary, "page": False}
               for t in by_hand if self._may_create(me, t) and (rt := hub.record_type(t))]
        for at, (kind, _, noun) in KINDS.items():
            t = type_of(kind)
            if t in kinds and t in kept and kind != "setup" and self._may_read(me, t):   # (of Setup's own workflow there is one)
                out.append({"name": noun, "href": f"{OWN_PAGES.get(at) or f'/define/{at}'}/new", "of": t, "summary": hub.record_type(t).summary, "page": True})
        out += [{"name": k, "href": f"/team/new?kind={k}", "of": f"{MEMBER_TYPE}:{k}", "summary": words, "page": False} for k, words in self.member_kinds_added(me)]
        if self._owner(me):
            out.append({"name": "group", "href": "/settings/groups/new", "of": GROUP_TYPE, "summary": "Who works together, and so who may do what.", "page": False})
        if hub.view_change_refusal(me, None, "create") is None:
            out.append({"name": "view", "href": "/define/views/new", "of": "", "summary": "A board, a table or numbers of what the organization keeps.", "page": True})
        return out

    def setup_adds(self, me) -> list[dict]:
        """The same, as the "Add" of Setup's page takes it."""
        return [{**to_add(x["name"], x["href"]), "page": x["page"]} for x in self.setup_makes(me)]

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
            href = self._list_href(x.type, {"f.kind": x.kind} if x.kind else {})
            off = f' <span class="muted">({x.off} {"switched off" if x.kind else "no longer defined"})</span>' if x.off else ""
            rows += (f'<tr><th scope="row"><a href="{e(href)}">{e(x.words)}</a></th><td class="num">{x.n}{off}</td>'
                     f'<td>{self.setup_new(me, f"{x.type}:{x.kind}" if x.kind else x.type)}</td></tr>')
        return ('<section class="children contents setup-team" id="team" aria-labelledby="team-h"><h2 id="team-h">Who works here</h2>'
                '<div class="tablewrap"><table><thead><tr><th scope="col">Kind</th><th scope="col" class="num">How many</th>'
                '<th scope="col"><span class="visually-hidden">Add one</span></th></tr></thead>'
                f'<tbody>{rows}</tbody></table></div><p class="muted">Who is in which group, and who answers for each agent and service, is on the page of the '
                'whole <a href="/team">team</a>.</p></section>') if rows else ""

    def setup_pick(self, me, *, spaces: bool) -> str:
        """What there is to make in Setup, to choose from in a dialog, with or without ``spaces``: Start work offers those among the records."""
        rows = [x for x in self.setup_makes(me) if spaces or x["of"] not in self.hub.space_types()]
        return '<ul class="pick">' + "".join(
            f'<li><a href="{e(x["href"])}"{"" if x["page"] else " data-modal"}><b>{e(schema.sentence(x["name"]))}</b>'
            f'<span class="muted">{e(x["summary"] or "")}</span></a></li>' for x in rows) + "</ul>" if rows else ""

    def setup_plus(self, me) -> str:
        """The "+" beside Setup in the sidebar."""
        return (f'<a class="nav-plus" href="/start?in=setup" data-modal title="New in Setup" aria-label="New in Setup">{PLUS}</a>'
                if self.setup_makes(me) else "")

    def then_approved(self, me, before: str = "the organization uses it") -> str:
        """What happens with a definition once it is saved, in words: who approves it, the writer alone too where they may."""
        alone = f", or you alone, {self.hub.alone_as(me)}, with a reason," if self.hub.may_approve_alone(me, "you wrote it") else ""
        return f"Saving is a proposal: a policy owner who did not write it approves and signs it{e(alone)} before {before}."

    # ------------------------------------------------------------------------------------------ the frame
    def of_setup(self, me, path: str) -> bool:
        """Whether a page is of one thing kept in Setup, or the list of one kind of them there: drawn beside the work, in Setup."""
        return bool(me and (self._in_setup(path) or OF_ONE.match(path) or OF_TEAM.match(path) and self.hub.found_in_setup(f"{MEMBER_TYPE}/"))
                    and self.hub.setup_type() is not None and self._may_read(me, SETUP_TYPE))

    def setup_column(self, req, me) -> tuple[str, str]:
        """The second column of a page in Setup, as ``settings_column`` has it: beside a definition the others of its kind, and beside a person,
        an agent, a service or a group the others of theirs, by name, each that ``me`` may read. The first :data:`BESIDE` where there are more,
        with the way to all of them."""
        path = req.get("path") or "/"
        if not self.of_setup(me, path):
            return "", ""
        path = re.sub(r"^/team/(?!new(?:/|$))", f"/records/{MEMBER_TYPE}/", path)   # one page, two addresses
        if (at := OF_WHO.match(path)) is None:
            return self.settings_column(req, me)
        t, rid = at.groups()
        here = self._seen(me, f"{t}/{rid}") if self.hub.found_in_setup(f"{t}/") and self._may_read(me, t) else None
        if here is None:
            return "", ""
        kind = here.get("kind") if t == MEMBER_TYPE else ""
        words = MEMBER_KINDS.get(kind) or self.hub.record_type(t).plural
        got = query.run(self.hub, me, f"type = {t}{f' AND kind = {kind}' if kind else ''} ORDER BY name", limit=BESIDE, most=BESIDE)
        rows, waits = {r["id"]: r for r in [here, *got.rows] if r["id"] == rid or not r.get("retired")}, self.changes_of_members() if kind else {}
        held = self._by_name([Held(self.hub.title(r), f"/records/{t}/{i}", waits=waits.get(i, 0), off=r.get("status") == "disabled") for i, r in rows.items()])
        everyone = f'<p class="set-all"><a href="{e(self._list_href(t, {"f.kind": kind} if kind else {}))}">All {got.total or ""} {e(self._lower(words))}</a></p>'
        return self.column_of(held, f"setup/{kind or t}", self._lower(words), path, everyone if len(got.rows) == BESIDE else "")

    def setup_crumbs(self, crumbs) -> list:
        """A page's path, begun at Setup: the list of its kind there, in place of the settings' list of them."""
        lists = {OWN_PAGES.get(at) or f"/define/{at}": t for at, (kind, _, _) in KINDS.items() if (t := type_of(kind)) in self.hub.definition_types()}
        first, rest = crumbs[0], list(crumbs[1:])
        if first[0] in lists:
            return [(HOME, "Setup"), (f"/records/{lists[first[0]]}", first[1]), *rest]
        return [(HOME, "Setup"), *rest] if first[0] in ("/records", "/settings", "/team") else list(crumbs)
