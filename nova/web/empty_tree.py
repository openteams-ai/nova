"""What the page of a tree says while it holds nothing for the reader (#561): that there is none yet, what one is for (its
type's own summary), and then either the button that makes the first one or, for someone who may not, who may and whom to ask.

It is worded from the type, the reader and the access lists alone, never from what was read of the records: with spaces that
are private to others the page is the same, to the letter, as with none at all."""

from __future__ import annotations

from html import escape as e

from .. import schema
from ..access_edit import EVERYONE

NAMED = 5   # how many of the people who manage members are named, as on the Team page


def empty_tree(pages, me: dict, types: list[str]) -> str:
    """The words for each of ``types``, the types whose records are the tops of the tree (its spaces, or its own pages)."""
    return "".join(_one(pages, me, pages.hub.record_type(t)) for t in types)


def _one(pages, me: dict, rt) -> str:
    said = f'<p>No {e(pages._lower(rt.plural))} yet.</p>' + (f'<p class="muted">{e(rt.summary)}</p>' if rt.summary else "")
    if rt.part_of or pages.is_subject_type(rt.id):   # made on the record it is part of, or on a page of its own
        return said
    if why := schema.made_only_by_workflow(rt):
        return f"{said}<p>{e(schema.sentence(why).rstrip('.'))}.</p>"
    if pages._may_create(me, rt.id):
        return said + f'<p><a class="btn primary" href="/records/{e(rt.id)}/new" data-modal>New {e(pages._lower(rt.label))}</a></p>'
    return said + _who_may(pages, me, rt)


def _who_may(pages, me: dict, rt) -> str:
    """Who may make the first one, by the names of the groups on the type's Create list, and how the reader gets there."""
    hub = pages.hub
    gone = hub.undefined_role_ids()   # a group no definition offers any more gives nothing (``Hub.can``)
    groups = [g for g in dict.fromkeys(g for x in hub.lists_anywhere(rt.id) for g in hub.scheme_lists(x.partition(":")[2])["create"]) if g not in gone]
    one = e(schema.a_an(pages._lower(rt.label)))
    spec = (f'<a href="/records/PermissionSpecification">permission specification</a>' if pages._may_review_access(me)
            else "permission specification")
    if not groups:
        return (f"<p>Nobody may make {one} yet: no group is on the list of who may. A policy owner says who may in a "
                f"{spec}.</p>")
    if EVERYONE in groups or hub.allowed(me, "create", ("type", rt.id)):   # an agent: it is not the list that keeps it from one
        return ""
    said = f"<p>Only the {e(hub.role_name(groups))} may make {one}."
    if all(hub.role_agents_only(g) for g in groups):   # no person is ever in one of those
        return said + "</p>"
    into = "the group" if len(groups) == 1 else "one of the groups"
    admins = [m for m in hub.member_admins() if m["id"] != me["id"]]
    if admins or not hub.can(me, "member_admin", "organization:main"):
        names = [f'<a href="{e(pages.member_href(m))}">{e(m["name"])}</a>' for m in admins[:NAMED]] or ["a member admin"]
        ask = " or ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names)
        return f"{said} To be put in {into}, ask {ask}.</p>"
    # the reader is the only one who could put them there, and nobody changes their own groups
    return (f'{said} Nobody changes their own groups, and nobody else here manages members: on the <a href="/team">Team page</a>, '
            f"put someone else in a group that does, and they can put you in {into}. Or a policy owner changes who may make one, "
            f"in a {spec}.</p>")
