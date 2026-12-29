"""Permission specifications in the browser (#682): a policy owner writes one as a table, another approves it, and it counts for the spaces that
follow it. The pages are asked for over the site's own handler, with no browser. The yard follows Standard; Rana and Amara are policy owners,
Sam and Jo are not (all invented)."""
import re
import threading
from http.server import ThreadingHTTPServer
from urllib.parse import urlencode

import pytest

from chrome_helper import chrome_tab
from conftest import M, private
from dmstree import ref
from nova import acting, approved, specifications
from nova import permission_lines as lines
from nova.access_edit import ACTIONS, EVERYONE
from nova.hub import Denied, Invalid
from nova.live import live_of
from nova.space_choice import ORGANIZATION
from nova.web.server import App, make_handler
from test_by_space import DESK, quote, space, two  # noqa: F401 - two is a fixture
from test_kept_in_a_place import places  # noqa: F401 - places is a fixture
from test_module_added_pages import _at, _get

ALL = [*lines.ACTS]


def post(hub, who: str, path: str, **fields) -> tuple[int, str, str]:
    """The answer to a form, a list sent as its ticked boxes are: ``(status, where it leads, the page)``."""
    code, head, said = App(hub, dev=False).handle("POST", path, _at(hub, who, **{"content-type": "application/x-www-form-urlencoded"}),
                                                  urlencode(fields, doseq=True).encode())
    return code, {k.lower(): v for k, v in dict(head).items()}.get("location", ""), said.decode()


def draft(hub, who: str = "rana", name: str = "Shed work", **more) -> str:
    code, to, said = post(hub, who, "/settings/permissions", name=name, like=lines.STANDARD, **more)
    assert code == 303, said[:400]
    return to.removeprefix("/records/")


def at(spec: str) -> str:
    return f"/settings/permissions/{spec.partition('/')[2]}/line"


def says(hub, spec: str) -> list[dict]:
    return hub.records.read(*spec.split("/"))["lines"]


def line_of(hub, spec: str, t: str) -> int:
    return next(n for n, x in enumerate(says(hub, spec)) if t in x["types"])


def give(hub, spec: str, t: str, who: str = "rana", **lists) -> None:
    """A line of its own for the type: as the form sends it."""
    code, _, said = post(hub, who, at(spec), n="", types=[t], comment_by_view="1", **lists)
    assert code == 303, re.sub(r"<[^>]+>", " ", said[said.find('role="alert"'):][:500])


def approve(hub, spec: str, writes: str = "rana", signs: str = "amara") -> str:
    hub.move_record(M(hub, writes), spec, approved.REVIEW)
    hub.approve_record(M(hub, signs), spec, approved.IN_FORCE)
    return spec


def section(page: str, name: str) -> str:
    """The words of a section or a card, by its class."""
    found = re.search(rf'<section class="[^"]*\b{name}\b.*?</section>', page, re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", found.group(0))) if found else ""


# ------------------------------------------------------------------------------------------------ who may
def test_policy_owners_write_one_in_person_and_whoever_manages_members_reads_it(places):  # noqa: F811
    h, spec = places[0], draft(places[0])
    for who, reads, writes in (("rana", True, True), ("amara", True, True), ("sam", False, False), ("jo", False, False), ("intake-agent", False, False)):
        me = M(h, who)
        assert bool(h.may(me, "view", spec)) == reads and bool(h.may(me, "edit", spec)) == h.may_create(me, lines.TYPE) == writes, who
        if not writes:
            assert post(h, who, "/settings/permissions", name="Mine", like=lines.STANDARD)[0] == 403 if who in ("sam", "jo") else True
            with pytest.raises(Denied):
                h.create_record(me, lines.TYPE, {"name": "Mine", "lines": []})
    h.authz.write([("organization:main", "member_admin", "member:sam"), (f"scheme:{lines.SCHEME}", "editor", "group:workshop-front-desk#member")])
    assert h.may(M(h, "sam"), "view", spec) and not h.may(M(h, "sam"), "edit", spec)
    assert App(h, dev=False).handle("GET", f"{at(lines.STANDARD)}?lists=workshop-billing", _at(h, "sam"), b"")[0] == 403
    h.authz.write([("organization:main", "policy_owner", "member:intake-agent")])   # an agent may be given what a policy owner has
    agent = M(h, "intake-agent")
    agent["profile"] = {**(agent.get("profile") or {}), "direct_writes": True}   # and to write by hand
    assert h.is_policy_owner(agent) and h.may(agent, "view", spec) and not h.may(agent, "edit", spec)
    assert "Who may do what" in _get(h, "sam", f"/records/{spec}") and "Add types" not in _get(h, "sam", f"/records/{spec}")
    assert not h.may(M(h, "jo"), "view", spec)   # a group on the type's own list changes nothing
    with pytest.raises(Invalid, match="not changed here"):   # and nobody proposes one
        h.propose_access(M(h, "rana"), ("scheme", lines.SCHEME), {"edit": DESK})
    assert "Propose" not in (tab := _get(h, "rana", f"/define/types/{lines.TYPE}/access")) and "in person" in tab
    with acting.acting_for(h, M(h, "rana"), "a chat"):
        assert not h.may(M(h, "rana"), "edit", spec) and not h.may(M(h, "rana"), "create", lines.TYPE)
        with pytest.raises(Denied):
            h.update_record(M(h, "rana"), spec, {"name": "From a chat"})
    with pytest.raises(Denied, match="nothing that is automated writes permission specifications"):
        h.create_record({"id": "hub", "kind": "automation", "name": "Nova"}, lines.TYPE, {"name": "By a rule", "lines": []})
    said = {who: specifications.problems(h, h.record_type(lines.TYPE), {"name": "Mine", "lines": []}, member=M(h, who)) for who in ("sam", "rana")}
    assert said["sam"] == ["only a policy owner says who may do what, in person"] != said["rana"]   # and whichever way a write comes, it is looked at once more


def test_standard_s_page_and_a_type_s_access_tab_are_two_ways_to_the_same_lists(places):  # noqa: F811
    h = places[0]
    page = _get(h, "rana", f"/records/{lines.STANDARD}")
    said = section(page, "who-may")
    assert "a change made here is made there too" in said and "Quote" in said and "whoever may view" in said and "Add types" not in said
    assert "Policy owners and whoever manages members" in said and "is what Create says there, and no other list is asked" in said
    tab = _get(h, "rana", "/define/types/Quote/access")
    assert f'href="/records/{lines.STANDARD}"' in tab and "a change made here is made there too" in tab
    form = _get(h, "rana", f"{at(lines.STANDARD)}?lists=workshop-billing")
    assert "This list alone says who may" in form and "This list alone says who may" in tab
    assert "Quote" in form and 'name="edit" value="workshop-billing" checked' in form and 'name="comment"' not in form
    assert "To say which groups comment, write a permission specification of your own" in said and "that isn't changed here" in form   # the way out
    assert at(lines.STANDARD) + "?lists=workshop-billing" in page and f"lists={lines.SCHEME}" not in page
    now, desk = h.scheme_lists("workshop-billing"), ["workshop-billing", *DESK]
    code, to, _ = post(h, "rana", at(lines.STANDARD), lists="workshop-billing", note="Jo writes them now", **{**now, "edit": desk})
    assert code == 303 and to.startswith(f"/records/{lines.STANDARD}") and h.scheme_lists("workshop-billing") == now   # it waits
    for who, where in (("amara", f"/records/{lines.STANDARD}"), ("amara", "/define/types/Quote/access")):   # and is read, and approved, on either
        assert "Jo writes them now" in (seen := _get(h, who, where)) and "Approve and sign" in seen, where
    row = h.policy_pending("access", "scheme:workshop-billing")
    h.approve_policy(M(h, "amara"), "access", "scheme:workshop-billing", row["version"])
    assert says(h, lines.STANDARD)[line_of(h, lines.STANDARD, "Quote")]["edit"] == sorted(desk) == h.scheme_lists("workshop-billing")["edit"]
    assert post(h, "amara", at(lines.STANDARD), lists="workshop-billing", **{**now, "edit": desk})[0] == 422   # nothing to propose
    assert post(h, "sam", at(lines.STANDARD), lists="workshop-billing", **now)[0] == 403
    with pytest.raises((Denied, Invalid)):
        h.update_record(M(h, "rana"), lines.STANDARD, {"lines": []})
    assert says(h, lines.STANDARD) == lines.standard(h)
    assert not any(h.may(M(h, "rana"), a, x) for a in ("edit", "move", "delete") for x in (lines.STANDARD, h.records.read(*lines.STANDARD.split("/"))))
    assert not h.those(M(h, "rana"), "move", [h.records.read(*lines.STANDARD.split("/"))]) and h.may(M(h, "rana"), "move", draft(h))
    moves = lambda p: re.findall(r"<(?:button|a)\b[^>]*>\s*(Change it)\s*<", p)   # noqa: E731
    assert not moves(page) and "is not edited" not in page   # Nova keeps it: no move leads anywhere
    assert moves(_get(h, "rana", f"/records/{approve(h, draft(h, name='Our own'))}"))


def test_who_writes_them_is_said_as_it_is_and_not_as_a_list_of_groups(places, monkeypatch):  # noqa: F811
    """What a group's page says of the specifications themselves is what the people in it may do, by the powers the group holds."""
    h, spec = places[0], draft(places[0])
    h.authz.write([("organization:main", "member_admin", "group:document-author#member")])
    can = lambda said: next(t["can"] for t in said["types"] if t["id"] == lines.TYPE)   # noqa: E731
    owners = next(g for g in h.organization_lists()["policy_owner"] if g in M(h, "rana")["roles"])
    everything, nothing = {**dict.fromkeys(ACTIONS, True), "limit": False}, dict.fromkeys((*ACTIONS, "limit"), False)   # (nobody limits what is in Setup)
    for who, group, expected in (("rana", owners, everything), ("sam", "document-author", {**nothing, "view": True}), ("jo", EVERYONE, nothing)):
        assert can(h.access_of_member(M(h, who))) == can(h.access_of_group(group)) == expected, who
    page = _get(h, "rana", f"/settings/access?by=group&id={owners}")
    row = re.search(r'<tr><th scope="row"><a href="/define/types/PermissionSpecification/access">.*?</tr>', page, re.S).group(0)
    assert 'aria-label="may create Permission specification">Yes<' in row
    with pytest.raises(Denied, match="moving a permission specification is for .*, in person"):
        h.move_record(M(h, "sam"), spec, approved.REVIEW)
    monkeypatch.setattr(h, "role_agents_only", lambda gid: True)   # a group of agents: only a person writes one
    assert can(h.access_of_group(owners)) == {**nothing, "view": True}


def test_an_organization_with_no_spaces_is_offered_no_choice_for_records_in_no_space(hub, monkeypatch):
    monkeypatch.setattr(hub, "space_types", lambda: [])
    at_, page = f"/settings/permissions/of/{ORGANIZATION}", _get(hub, "rana", f"/records/{lines.STANDARD}")
    assert "Who may do what" in page and at_ not in page
    with pytest.raises(Invalid, match="nothing is kept in a space here"):
        hub.propose_space_permissions(M(hub, "rana"), ORGANIZATION, draft(hub))


# ------------------------------------------------------------------------------------------------ writing one
def test_one_starts_as_a_copy_is_changed_line_by_line_and_says_what_is_closed(places):  # noqa: F811
    h, spec = places[0], draft(places[0], about="Quotes for the front desk")
    named = {t for x in says(h, spec) for t in x["types"]}
    assert "Quote" in named and "Space" in named and named <= set(lines.nameable(h)) and not any("lists" in x for x in says(h, spec))
    before = says(h, spec)
    form = _get(h, "rana", f"{at(spec)}?n={line_of(h, spec, 'Quote')}")
    assert 'name="types" value="Quote" checked' in form and 'name="edit" value="workshop-billing" checked' in form
    give(h, spec, "Quote", view=DESK, create=DESK)   # taken out of the line it shared, or alone was
    now = says(h, spec)[line_of(h, spec, "Quote")]
    assert now["types"] == ["Quote"] and now["view"] == DESK == now["create"] and now["edit"] == [] and now["comment"] == "view"
    assert sum("Quote" in x["types"] for x in says(h, spec)) == 1 and {t for x in says(h, spec) for t in x["types"]} == named
    assert [x for x in before if "Space" in x["types"]] == [x for x in says(h, spec) if "Space" in x["types"]]   # nothing else moved
    assert post(h, "rana", at(spec), n=str(line_of(h, spec, "Quote")), remove="1")[0] == 303
    page = _get(h, "rana", f"/records/{spec}")
    assert "Closed to everybody, because no line is about them: Quote." in section(page, "who-may")
    assert "View quotes: " in section(page, "gains") and "no longer may" in section(page, "gains")


@pytest.mark.parametrize("fields, why", [
    ({"types": [], "view": DESK}, "choose the types"), ({"types": ["Quote"], "view": ["nobody-knows"]}, "there is no group nobody-knows"),
    ({"types": ["UserGroup"], "view": DESK}, "not a type of record that is kept in a space")])
def test_a_line_that_says_nothing_or_too_much_is_refused_and_what_was_ticked_is_kept(places, fields, why):  # noqa: F811
    h, spec = places[0], draft(places[0])
    before = says(h, spec)
    code, _, said = post(h, "rana", at(spec), n="", **fields)
    assert code == 422 and why in said and 'name="view" value="workshop-front-desk" checked' in said or fields["view"] != DESK, said[:300]
    assert says(h, spec) == before


def test_two_who_change_one_at_once_do_not_undo_each_other(places):  # noqa: F811
    h, spec = places[0], draft(places[0])
    seen = re.search(r'name="_version" value="(\d+)"', _get(h, "rana", at(spec))).group(1)
    give(h, spec, "Quote", who="amara", view=DESK)
    code, _, said = post(h, "rana", at(spec), n="", types=["Quote"], view=["workshop-billing"], comment_by_view="1", _version=seen)
    assert code != 303 and says(h, spec)[line_of(h, spec, "Quote")]["view"] == DESK, said[:300]


# ------------------------------------------------------------------------------------------------ approving one
def may_now(h, records: list[str]) -> set[tuple]:
    def listed(m, a, r) -> bool:   # (who limits a record is a person who may edit it)
        x = h.lists_for(t := r.partition("/")[0], r)
        return h.can(m, lines.relation_in(h, a, x, t), x) and (a != "limit" or m["kind"] == "person" and listed(m, "edit", r))
    return {(m["id"], a, r.partition("/")[0]) for m in h.members() if m["status"] == "active" and m["kind"] != "automation"
            for a in ALL for r in records if listed(m, a, r)}


def test_who_gains_and_who_loses_is_what_then_holds_and_nothing_does_before(two):  # noqa: F811
    h, yard, _ = two
    spec = draft(h)
    give(h, spec, "Quote", view=DESK, create=DESK, edit=DESK, move=DESK, delete=DESK, limit=DESK)
    approve(h, spec)
    shop = space(h, "The shop", spec)
    here, there = quote(h, "jo", shop, "In the shop"), quote(h, "sam", yard, "In the yard")
    records, was, others = [here, shop], may_now(h, [here, shop]), may_now(h, [there, yard])
    h.move_record(M(h, "amara"), spec, approved.DRAFT)
    give(h, spec, "Quote", who="amara", view=["everyone"], create=["workshop-billing"], edit=[*DESK, "workshop-billing"], delete=[], limit=["workshop-billing"])
    said = lines.compare(h, specifications.says(h, spec)["lines"], says(h, spec))
    assert said and may_now(h, records) == was   # a draft gives nobody anything
    h.move_record(M(h, "amara"), spec, approved.REVIEW)
    assert may_now(h, records) == was
    with pytest.raises(Denied):
        h.approve_record(M(h, "amara"), spec, approved.IN_FORCE)   # nor does one that its writer would approve
    assert may_now(h, records) == was
    over = _get(h, "rana", f"/records/{spec}/move?to={approved.IN_FORCE}")
    assert "Who gains and who loses" in over and "Create quotes:" in over and "It sets up 1 space." in over and f'href="/records/{shop}"' in over
    h.approve_record(M(h, "rana"), spec, approved.IN_FORCE)
    now = may_now(h, records)
    gains = {(m, a, rt.id) for a, more, _, rts in said for m in more for rt in rts if rt.id in ("Quote", "Space")}
    loses = {(m, a, rt.id) for a, _, less, rts in said for m in less for rt in rts if rt.id in ("Quote", "Space")}
    assert (now - was, was - now) == (gains, loses) and ("sam", "limit", "Quote") in gains and ("jo", "limit", "Quote") in loses
    assert may_now(h, [there, yard]) == others   # Standard's spaces are as they were


def test_an_agent_that_only_answers_is_not_said_to_gain_what_it_may_not_do(two, monkeypatch):  # noqa: F811
    h, agent = two[0], "intake-agent"
    group = next(g for g in h.group_names() if g != "everyone" and agent in [m["id"] for m in h.group_members(g)])
    said = lambda: {a for a, more, _, rts in lines.compare(h, [], [{"types": ["Quote"], "view": [group], "edit": [group], "comment": "view"}]) if agent in more}   # noqa: E731
    assert said() == {"view", "edit", "comment"}
    monkeypatch.setattr(h, "is_answer_only", lambda m: m["id"] == agent)
    assert said() == {"view", "comment"}


def test_a_refused_change_leaves_all_as_it_was(two):  # noqa: F811
    h, yard, _ = two
    spec = draft(h)
    give(h, spec, "Quote", view=DESK)
    h.move_record(M(h, "rana"), spec, approved.REVIEW)
    h.move_record(M(h, "amara"), spec, approved.DRAFT, comment="Not yet")
    assert spec not in specifications.in_force_of(h, lines.TYPE) and not h.authz.read(obj=f"scheme:{spec}/0")
    with pytest.raises(Invalid) as no:
        space(h, "Early", spec)
    assert "not in force" in "; ".join(no.value.problems)


def test_one_that_would_close_its_spaces_to_everybody_is_not_sent_nor_given(places):  # noqa: F811
    h, spec = places[0], draft(places[0])
    while any(set(h.space_types()) & set(x["types"]) for x in says(h, spec)):
        n = next(i for i, x in enumerate(says(h, spec)) if set(h.space_types()) & set(x["types"]))
        assert post(h, "rana", at(spec), n=str(n), remove="1")[0] == 303
    with pytest.raises(Invalid) as no:
        h.move_record(M(h, "rana"), spec, approved.REVIEW)
    assert "nobody could open one that follows it" in "; ".join(no.value.problems)


def test_who_comments_may_be_said_apart(two):  # noqa: F811
    h, yard, _ = two
    assert h.may(M(h, "sam"), "comment", quote(h, "sam", yard, "In the yard"))   # by Standard, whoever may view
    spec = draft(h)
    code, _, said = post(h, "rana", at(spec), n="", types=["Quote"], view=["everyone"], create=DESK, edit=DESK, comment=DESK)
    assert code == 303 and says(h, spec)[line_of(h, spec, "Quote")]["comment"] == DESK, said[:300]
    approve(h, spec)
    r = quote(h, "jo", space(h, "The shop", spec), "In the shop")
    assert h.may(M(h, "jo"), "comment", r) and h.may(M(h, "sam"), "view", r) and not h.may(M(h, "sam"), "comment", r)
    with pytest.raises(Denied):
        live_of(h).comment(M(h, "sam"), r, "May I?")
    cid = live_of(h).comment(M(h, "jo"), r, "It is ready")["id"]
    with pytest.raises(Denied):
        live_of(h).reply(M(h, "sam"), r, cid, "Is it?")
    theirs, hers = (_get(h, who, f"/records/{r}") for who in ("sam", "jo"))
    assert "It is ready" in theirs and "c-reply" not in theirs and "/comments\"" not in theirs and "c-reply" in hers and "/comments\"" in hers


# ------------------------------------------------------------------------------------------------ the spaces
def test_whoever_makes_a_space_picks_one_in_force_by_its_name_and_the_space_says_it(two):  # noqa: F811
    h = two[0]
    spec, other = approve(h, draft(h)), draft(h, name="Not approved")
    h.authz.write([("group:document-controller", "member", "member:sam")])   # who makes spaces here
    assert not h.may(M(h, "sam"), "view", spec)
    form = _get(h, "sam", "/records/Space/new")
    chosen = form[form.find('name="permission_specification"'):][:900]
    assert "Shed work" in chosen and spec in chosen and other not in chosen and "Not approved" not in chosen
    shop = ref(h.create_record(M(h, "sam"), "Space", {**h.space_defaults("Space"), "name": "The shop", "permission_specification": {"reference": spec}}))
    page = _get(h, "sam", f"/records/{shop}")
    assert "Shed work" in section(page, "specifications") and spec not in page
    assert f'href="/records/{spec}"' in _get(h, "rana", f"/records/{shop}")


def test_a_private_space_its_approver_may_not_see_is_neither_counted_nor_named(two):  # noqa: F811
    h = two[0]
    spec = approve(h, draft(h))
    shop = space(h, "Hidden shop", spec)
    private(h, shop, ["rana"])
    h.move_record(M(h, "rana"), spec, approved.DRAFT)
    give(h, spec, "Quote", view=DESK)
    h.move_record(M(h, "rana"), spec, approved.REVIEW)
    for page in (_get(h, "amara", f"/records/{spec}"), _get(h, "amara", f"/records/{spec}/move?to={approved.IN_FORCE}")):
        assert "No space uses it yet." in page and "you may not open" not in page and "Hidden shop" not in page and shop not in page
    assert "It sets up 1 space." in _get(h, "rana", f"/records/{spec}")


def test_an_upgrade_of_the_organization_takes_none_of_its_lists(two):  # noqa: F811
    h = two[0]
    approve(h, spec := draft(h))
    held = {t for t in h.authz.read() if t[0].startswith(f"scheme:{spec}/")}
    assert held and not any(h._is_grant_tuple(t) for t in held)


def test_one_that_no_space_follows_is_retired_and_no_longer_offered(two):  # noqa: F811
    h = two[0]
    spec = approve(h, draft(h))
    shop = space(h, "The shop", spec)
    with pytest.raises(Invalid) as no:
        h.move_record(M(h, "rana"), spec, approved.RETIRED, comment="Done with it")
    assert "1 space" in "; ".join([str(no.value), *(no.value.problems or [])])
    unused = approve(h, draft(h, name="Unused"))
    assert h.authz.read(obj=f"scheme:{unused}/0")
    h.move_record(M(h, "rana"), unused, approved.RETIRED, comment="Done with it")
    assert unused not in specifications.in_force_of(h, lines.TYPE) and not h.authz.read(obj=f"scheme:{unused}/0")
    assert h.may(M(h, "sam"), "view", shop)


@pytest.mark.integration   # a browser
def test_its_pages_fit_a_phone(two):  # noqa: F811
    h, yard, _ = two
    spec = draft(h)
    give(h, spec, "Quote", view=DESK, create=DESK)
    other = approve(h, draft(h, name="Shop work"))
    h.propose_space_permissions(M(h, "amara"), yard, other)
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(h, dev=True)))   # (dev: the cookie says who)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        for path in (f"/records/{spec}", f"{at(spec)}?n={line_of(h, spec, 'Quote')}", f"/records/{other}", f"/records/{lines.STANDARD}",
                     f"{at(lines.STANDARD)}?lists=workshop-billing", f"/settings/permissions/of/{yard}"):
            with chrome_tab(f"http://127.0.0.1:{httpd.server_port}{path}", cookie=("nova_as", "rana"), window=(390, 800)) as (_, _, run):
                assert run("document.querySelector('.who-may, form.stack') !== null && document.documentElement.scrollWidth <= window.innerWidth"), path
    finally:
        httpd.shutdown()
        httpd.server_close()
