"""Who may limit a record is a list like the others (#682): a column of a permission specification, and the Limit list of an access scheme, on a
type's Access tab and in Standard. It starts empty, but for spaces: whoever may edit one limits it. It gives nothing else, and it is a person's who
may edit the record too. Rana and Amara are policy owners, Sam and an agent write quotes, Jo is at the front desk (all invented)."""
import re

import pytest

from conftest import M
from dmstree import ref
from nova import acting
from nova import permission_lines as lines
from nova import specifications
from nova.access_edit import ACTIONS, LISTS
from nova.hub import Denied, Hub, Invalid
from nova.limits import SEE
from nova.web.server import App
from test_by_space import DESK, joins, quote, space, two  # noqa: F401 - two is a fixture
from test_kept_in_a_place import places  # noqa: F401 - places is a fixture
from test_module_added_pages import _get
from test_permission_pages import approve, at, draft, give, line_of, post, says

BILLING = ["workshop-billing"]   # Sam's group, and the billing agent's
CONTROL = ["document-controller"]   # Rana's and Amara's: they make and edit spaces
BY_EDIT = "whoever may edit it"


def row(page: str, name: str) -> list[str]:
    """The cells of the row of a table that is about ``name``, alone or among others."""
    for found in re.findall(r"<tr>(?:(?!</tr>).)*</tr>", page, re.S):
        cells = [" ".join(re.sub(r"<[^>]+>", " ", c.partition("<div")[0]).split()) for c in re.findall(r"<t[hd][ >].*?</t[hd]>", found, re.S)]
        if cells and name in cells[0].split(", "):
            return cells
    raise AssertionError(f"no row {name}")


def may_do(page: str, name: str) -> dict[str, str]:
    """Who a specification's page says may do each thing with ``name``: the line that names it, alone or among others."""
    for found in re.findall(r'<li class="spec-may"[^>]*>.*?</dl>', page, re.S):   # (the line's own lists: its fields follow)
        words = lambda x: " ".join(re.sub(r"<[^>]+>", " ", x).split())   # noqa: E731
        if name in words(re.search(r"<h3>(.*?)</h3>", found, re.S).group(1)).split(", "):
            return {words(k): words(v.partition('<span class="spec-mark"')[0]) for k, v in re.findall(r"<div><dt>(.*?)</dt><dd>(.*?)</dd></div>", found, re.S)}
    raise AssertionError(f"no line {name}")


def limits_it(h, who: str, r: str) -> bool:
    return bool(h.may(M(h, who), "limit", r))


def limit_list(h, sid: str, groups: list[str]) -> None:
    asked = h.propose_access(M(h, "rana"), ("scheme", sid), {"limit": groups})
    h.approve_policy(M(h, "amara"), "access", asked["key"], asked["version"])


# ------------------------------------------------------------------------------------------------ the column of a specification
def test_the_page_says_who_may_limit_each_type_and_a_line_says_it_in_a_list(two):  # noqa: F811
    h = two[0]
    spec = draft(h)
    page = _get(h, "rana", f"/records/{spec}")
    assert list(may_do(page, "Quote")) == list(may_do(page, "Space")) == ["View", "Create", "Edit", "Move", "Comment", "Delete", "Limit"]
    assert may_do(page, "Space")["Limit"] == BY_EDIT and may_do(page, "Quote")["Limit"] == "nobody"
    give(h, spec, "Quote", view=DESK, create=DESK, edit=DESK, limit=DESK)
    assert says(h, spec)[line_of(h, spec, "Quote")]["limit"] == DESK
    assert may_do(_get(h, "rana", f"/records/{spec}"), "Quote")["Limit"] == h.group_name(DESK[0])
    shop = space(h, "The shop", approve(h, spec))
    here, there = quote(h, "jo", shop, "In the shop"), quote(h, "sam", two[1], "In the yard")
    assert limits_it(h, "jo", here) and not limits_it(h, "rana", here) and not limits_it(h, "sam", there)
    with acting.at_a_page(M(h, "jo")):
        h.set_limit(M(h, "jo"), here, SEE, people=["jo"])
    assert h.kept_from(M(h, "rana"), here)


def test_whoever_may_edit_a_space_limits_it_until_its_line_says_otherwise(two):  # noqa: F811
    h = two[0]
    spec = draft(h)
    n = line_of(h, spec, "Space")
    form = _get(h, "rana", f"{at(spec)}?n={n}")
    assert 'name="limit_by_edit" value="1" checked' in form and 'name="limit" value="everyone"' in form
    said = says(h, spec)[n]
    asked = {a: said[a] for a in ACTIONS}
    assert post(h, "rana", at(spec), n=str(n), types=said["types"], comment_by_view="1", limit_by_edit="1", **asked)[0] == 303
    assert says(h, spec)[n]["limit"] == "edit"
    assert post(h, "rana", at(spec), n=str(n), types=said["types"], comment_by_view="1", **asked)[0] == 303   # the box, not ticked: nobody
    assert says(h, spec)[n]["limit"] == [] and may_do(_get(h, "rana", f"/records/{spec}"), "Space")["Limit"] == "nobody"
    shop = space(h, "The shop", approve(h, spec))
    assert h.may(M(h, "rana"), "edit", shop) and not limits_it(h, "rana", shop) and limits_it(h, "rana", two[1])


def test_a_line_that_says_nothing_of_limits_goes_on_saying_nothing(two):  # noqa: F811
    h = two[0]
    spec = draft(h)
    give(h, spec, "Space", view=["everyone"], create=CONTROL, edit=CONTROL)
    n = line_of(h, spec, "Space")
    assert "limit" not in says(h, spec)[n] and may_do(_get(h, "rana", f"/records/{spec}"), "Space")["Limit"] == BY_EDIT
    both = {"types": ["Quote", "Space"], "view": ["everyone"], "edit": CONTROL, "comment_by_view": "1"}
    assert post(h, "rana", at(spec), n="", **both)[0] == 303
    n = line_of(h, spec, "Space")
    assert may_do(_get(h, "rana", f"/records/{spec}"), "Quote")["Limit"] == f"{BY_EDIT}, of a space"
    assert post(h, "rana", at(spec), n=str(n), **both)[0] == 303   # saved as its form showed it
    assert "limit" not in says(h, spec)[n]
    shop = space(h, "The shop", approve(h, spec))
    here = quote(h, "sam", two[1], "In the yard")
    assert limits_it(h, "rana", shop) and not limits_it(h, "rana", here)


def test_who_gains_and_loses_the_say_over_limits_is_a_person_who_may_edit(two):  # noqa: F811
    h = two[0]
    joins(h, "liam", DESK)
    quotes = {"types": ["Quote"], "view": ["everyone"], "edit": BILLING, "comment": "view"}
    said = lambda was, now: {(a, m, gains) for a, more, less, _ in lines.compare(h, was, now) for gains, ms in ((True, more), (False, less)) for m in ms}   # noqa: E731
    assert said([quotes], [{**quotes, "limit": [*BILLING, *DESK]}]) == {("limit", "sam", True)}   # not the agent, nor Jo and Liam, who edit none
    assert said([{**quotes, "limit": BILLING}], [{**quotes, "edit": DESK, "limit": BILLING}]) >= {("limit", "sam", False), ("edit", "sam", False)}
    spaces = {**quotes, "types": ["Space"], "edit": CONTROL}
    assert said([spaces], [{**spaces, "limit": "edit"}]) == set()   # as it was
    assert said([spaces], [{**spaces, "limit": []}]) == {("limit", "rana", False), ("limit", "amara", False)}
    spec = draft(h)
    give(h, spec, "Quote", view=["everyone"], edit=BILLING, limit=BILLING)
    said = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", _get(h, "rana", f"/records/{spec}")))
    assert f"Limit quotes: {M(h, 'sam')['name']} may from then on." in said


def test_being_on_the_limit_list_lets_nobody_read(two):  # noqa: F811
    h = two[0]
    assert lines.reads({"view": BILLING, "limit": DESK}) == set(BILLING) == lines.on({"view": BILLING, "limit": DESK}, "comment")
    limit_list(h, "workshop-billing", DESK)
    assert DESK[0] not in h.scheme_viewers("workshop-billing") and h.scheme_lists("workshop-billing")["limit"] == DESK
    there = quote(h, "sam", two[1], "In the yard")
    assert not h.may(M(h, "jo"), "view", there) and not limits_it(h, "jo", there)


# ------------------------------------------------------------------------------------------------ the Limit list of a scheme
def test_the_limit_list_starts_empty_is_proposed_on_the_access_tab_and_counts_once_approved(two):  # noqa: F811
    h, yard = two[0], two[1]
    tab, there = "/define/types/Quote/access", quote(h, "sam", yard, "In the yard")
    page = _get(h, "rana", tab)
    assert "<legend>Limit</legend>" in page and "limit list names no group" not in page   # (nobody is on it, and that is no warning)
    now = h.scheme_lists("workshop-billing")
    assert now["limit"] == [] and list(now) == list(LISTS)
    assert post(h, "rana", tab, **{**now, "limit": BILLING})[0] == 200
    waits, = h.policy_waiting("access")
    assert waits["payload"]["lists"] == {"limit": BILLING} and h.scheme_lists("workshop-billing") == now and not limits_it(h, "sam", there)
    name = h._class_label("workshop-billing")
    assert f"Who may limit {name} records, if they may edit them too: {h.group_name(BILLING[0])} (now nobody)" in _get(h, "amara", tab)
    with pytest.raises(Denied):
        h.approve_policy(M(h, "rana"), "access", waits["key"], waits["version"])
    assert not limits_it(h, "sam", there)
    h.approve_policy(M(h, "amara"), "access", waits["key"], waits["version"])
    assert limits_it(h, "sam", there) and not limits_it(h, "rana", there) and not limits_it(h, "billing-agent", there)
    assert says(h, lines.STANDARD)[line_of(h, lines.STANDARD, "Quote")]["limit"] == BILLING
    assert may_do(_get(h, "rana", f"/records/{lines.STANDARD}"), "Quote")["Limit"] == h.group_name(BILLING[0])
    asked = h.propose_access(M(h, "rana"), ("scheme", "workshop-billing"), {"limit": []})   # and it is taken away as it came
    assert h.policy_words(asked)["lines"] == [f"Who may limit {name} records, if they may edit them too: nobody (now {h.group_name(BILLING[0])})"]
    h.approve_policy(M(h, "amara"), "access", asked["key"], asked["version"])
    assert not limits_it(h, "sam", there)


def test_a_limit_list_changed_here_is_kept(two):  # noqa: F811
    h = two[0]
    limit_list(h, "workshop-billing", BILLING)
    held = ("scheme:workshop-billing", "limiter", f"group:{BILLING[0]}#member")
    assert h.access_local()["schemes"]["workshop-billing"]["limit"] == BILLING == h.pack.access["schemes"]["workshop-billing"]["limit"]
    h.authz.delete([held])   # as an upgrade of the organization writes its lists again
    assert h.keep_access_lists() and held in h.authz.read(obj=held[0], relation="limiter")
    h.authz.write([(held[0], held[1], f"group:{DESK[0]}#member")])
    assert h.keep_access_lists() and h.scheme_lists("workshop-billing")["limit"] == BILLING


def test_a_space_has_no_limit_list_and_a_change_beside_it_leaves_the_one_it_shares(two):  # noqa: F811
    h = two[0]
    assert h.record_type("Space").data_class == h.record_type("SpacePicture").data_class == "spaces"
    limit_list(h, "spaces", CONTROL)   # of the pictures
    tab = "/define/types/Space/access"
    page = _get(h, "rana", tab)
    assert "Whoever may edit it." in page and 'name="limit"' not in page and 'name="limit"' in _get(h, "rana", "/define/types/SpacePicture/access")
    now = h.scheme_lists("spaces")
    assert post(h, "rana", tab, **{**{a: now[a] for a in ACTIONS}, "create": [*CONTROL, *DESK]})[0] == 200
    waits, = h.policy_waiting("access")
    assert waits["payload"]["lists"] == {"create": sorted([*CONTROL, *DESK])}
    h.approve_policy(M(h, "amara"), "access", waits["key"], waits["version"])
    assert h.scheme_lists("spaces")["limit"] == CONTROL


def test_a_list_that_would_say_nothing_is_not_proposed(two, monkeypatch):  # noqa: F811
    h = two[0]
    of_setup = h.setup_type()
    said = lines.limit_said(h, [of_setup.id])
    assert said.startswith("Nobody: Nova keeps") and lines.limit_said(h, ["Quote"]) == "" == lines.limit_said(h, ["Space", "Quote"])
    assert lines.limit_said(h, ["Space"]) == "Whoever may edit it."
    tab = _get(h, "rana", f"/define/types/{of_setup.id}/access")
    assert said in tab and 'name="limit"' not in tab
    with pytest.raises(Invalid, match="is not a list. Nobody: Nova keeps"):
        h.propose_access(M(h, "rana"), ("scheme", of_setup.data_class), {"limit": BILLING})
    limit_list(h, "spaces", CONTROL)
    asked = h.propose_access(M(h, "rana"), ("scheme", "spaces"), {"limit": DESK})
    monkeypatch.setattr(h, "types_of_scheme", lambda sid: ["Space"])   # since then, only spaces go by it
    with pytest.raises(Invalid, match="is not a list. Whoever may edit it"):
        h.approve_policy(M(h, "amara"), "access", asked["key"], asked["version"])
    assert h.scheme_lists("spaces")["limit"] == CONTROL


def test_standards_own_page_changes_the_limit_list_too(two):  # noqa: F811
    h = two[0]
    form = _get(h, "rana", f"{at(lines.STANDARD)}?lists=workshop-billing")
    assert "<legend>Limit</legend>" in form
    now = h.scheme_lists("workshop-billing")
    assert post(h, "rana", at(lines.STANDARD), lists="workshop-billing", **{**now, "limit": BILLING})[0] == 303
    waits, = h.policy_waiting("access")
    assert waits["payload"]["lists"] == {"limit": BILLING}


def test_an_earlier_version_of_standard_gives_its_limit_list_back_in_one_proposal(two):  # noqa: F811
    h, back = two[0], at(lines.STANDARD).replace("/line", "/earlier")
    first = h.record_version(lines.STANDARD)
    limit_list(h, "spaces", CONTROL)
    second = h.record_version(lines.STANDARD)
    assert len([x for x in says(h, lines.STANDARD) if x["lists"] == "spaces"]) == 2   # the spaces', and the pictures'
    limit_list(h, "spaces", DESK)
    for version, then in ((second, CONTROL), (first, [])):
        assert post(h, "rana", back, version=str(version))[0] == 303
        waits, = h.policy_waiting("access")
        assert waits["payload"]["lists"] == {"limit": then}
        h.approve_policy(M(h, "amara"), "access", waits["key"], waits["version"])
        assert h.scheme_lists("spaces")["limit"] == then
    before = [{k: v for k, v in x.items() if k != "limit"} for x in says(h, lines.STANDARD)]   # approved before there were limits
    limit_list(h, "spaces", DESK)
    asked, = h.propose_lists_back(M(h, "rana"), before, 1)
    assert asked["payload"]["lists"] == {"limit": []}


def test_a_types_own_copy_of_its_lists_has_the_limit_list(two):  # noqa: F811
    h = two[0]
    limit_list(h, "spaces", CONTROL)
    row_ = h.propose_own_access(M(h, "rana"), "SpacePicture")
    assert f"Who may limit them: {h.group_name(CONTROL[0])}" in h.policy_words(row_)["lines"]
    h.approve_policy(M(h, "amara"), "own_access", "SpacePicture", row_["version"])
    own = h.record_type("SpacePicture").data_class
    assert own != "spaces" and h.scheme_lists(own) == h.scheme_lists("spaces") and h.access_local()["schemes"][own]["limit"] == CONTROL
    changed = h.db.events.find_one({"action": "access.changed", "subject": "policy:own_access:SpacePicture"})
    assert changed["data"]["after"][f"scheme:{own}#limiter"] == CONTROL


def test_who_may_do_what_says_who_may_limit(two):  # noqa: F811
    h = two[0]
    limit_list(h, "workshop-billing", [*BILLING, *DESK])
    can = lambda got, t: next(x["can"] for x in got["types"] if x["id"] == t)["limit"]   # noqa: E731
    for who, quotes, spaces in (("sam", True, False), ("jo", False, False), ("billing-agent", False, False), ("rana", False, True)):
        got = h.access_of_member(M(h, who))
        assert (can(got, "Quote"), can(got, "Space")) == (quotes, spaces), who
    assert not h.may(M(h, "jo"), "limit", "Quote")   # on Limit by Standard and on Edit in the shed: nowhere on both
    for group, quotes, spaces in ((BILLING, True, False), (DESK, False, False), (CONTROL, False, True)):   # (the front desk edits no quote)
        got = h.access_of_group(group[0])
        assert (can(got, "Quote"), can(got, "Space"), can(got, h.setup_type().id)) == (quotes, spaces, False), group
    page = _get(h, "rana", "/settings/access?by=person&id=sam")
    assert row(page, "Record type")[-1] == "Limit" and row(page, "Quote")[-1] == "Yes" and row(page, "Space")[-1] == "—"


def test_what_a_group_was_given_is_said_in_words(two):  # noqa: F811
    h = two[0]
    line = App(h, dev=False)._grant_line(["scheme:workshop-billing", "limiter", f"group:{BILLING[0]}#member"])
    assert line == f"{h.role_name(BILLING[0]).capitalize()} may limit {h._class_label('workshop-billing')} records"


def test_a_hub_that_opens_again_has_the_list(two):  # noqa: F811
    h = two[0]
    there = quote(h, "sam", two[1], "In the yard")
    limit_list(h, "workshop-billing", BILLING)
    again = Hub(None, database=h.db)
    assert again.scheme_lists("workshop-billing")["limit"] == BILLING and limits_it(again, "sam", there)
    assert specifications.says(again, lines.STANDARD)["lines"] == says(h, lines.STANDARD)
