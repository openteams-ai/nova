"""What a person makes in Setup, and the frame its pages have (#753).

Setup is a space, so what it holds is made there as in any other: from the page's "Add", from the "+" beside it in the sidebar, from
"Start work", and at the row of each kind. A space comes first, then the records kept there (the specifications spaces go by), then each kind of
definition, then a group and a view, which belong to the whole organization. Each is offered to whoever may make one, asked of what
decides it: the Create lists, ``view_change_refusal``, who owns policy. A definition is written in its own editor, on a page; the rest are
dialogs.

A page of one thing kept there (a record, a definition, its editor) is drawn beside the work, with Setup lit and Setup first in its path.
The lists of Settings (``/workflows``, ``/define/types``) stay among the settings."""

from __future__ import annotations

import html
import re

from .. import schema
from ..definition_records import type_of
from ..setup_space import SETUP_REF, SETUP_TYPE
from .definitions_pages import KINDS, OWN_PAGES
from .record_held import to_add

e = html.escape
HOME = f"/records/{SETUP_REF}"
OF_ONE = re.compile(rf"/(?:define/)?(?:{'|'.join(k for k in KINDS if k != 'views')})/[\w-]+(?:/|$)")   # a definition, one of its pages, or a new one
PLUS = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>'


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
            if t in kinds and t in kept and kind != "setup" and self._may_read(me, t):   # (of Setup's own workflow there is one)
                out.append({"name": noun, "href": f"{OWN_PAGES.get(at) or f'/define/{at}'}/new", "of": t, "summary": hub.record_type(t).summary, "page": True})
        if self._owner(me):
            out.append({"name": "group", "href": "/settings/groups/new", "of": "", "summary": "Who works together, and so who may do what.", "page": False})
        if hub.view_change_refusal(me, None, "create") is None:
            out.append({"name": "view", "href": "/define/views/new", "of": "", "summary": "A board, a table or numbers of what the organization keeps.", "page": True})
        return out

    def setup_adds(self, me) -> list[dict]:
        """The same, as the "Add" of Setup's page takes it."""
        return [{**to_add(x["name"], x["href"]), "page": x["page"]} for x in self.setup_makes(me)]

    def setup_new(self, me, rtype: str, cls: str = "") -> str:
        """The link that makes one of a kind kept in Setup, or nothing."""
        x = next((x for x in self.setup_makes(me) if x["of"] == rtype), None)
        return (f'<a{f" class={chr(34)}{cls}{chr(34)}" if cls else ""} href="{e(x["href"])}"{"" if x["page"] else " data-modal"} '
                f'aria-label="New {e(x["name"])}">New{f" {e(x["name"])}" if cls else ""}</a>') if x else ""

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
        return bool(me and (self._in_setup(path) or OF_ONE.match(path)) and self.hub.setup_type() is not None and self._may_read(me, SETUP_TYPE))

    def setup_crumbs(self, crumbs) -> list:
        """A page's path, begun at Setup: the list of its kind there, in place of the settings' list of them."""
        lists = {OWN_PAGES.get(at) or f"/define/{at}": t for at, (kind, _, _) in KINDS.items() if (t := type_of(kind)) in self.hub.definition_types()}
        first, rest = crumbs[0], list(crumbs[1:])
        if first[0] in lists:
            return [(HOME, "Setup"), (f"/records/{lists[first[0]]}", first[1]), *rest]
        return [(HOME, "Setup"), *rest] if first[0] in ("/records", "/settings") else list(crumbs)
