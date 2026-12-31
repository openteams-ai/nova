"""No change to who may do what locks the policy owners out of Setup, and what a permission specification said before can be put back (#682). Rana and
Amara are policy owners; Sam and Jo are not (all invented)."""
import pytest

from conftest import M, kept_by_schemes, say_access
from nova import approved, specifications
from nova import permission_lines as lines
from nova.access_edit import EVERYONE, LISTS
from nova.hub import Denied, Invalid
from nova.setup_space import SETUP_REF
from nova.space_choice import ORGANIZATION
from test_by_space import DESK, two  # noqa: F401 - two is a fixture
from test_kept_in_a_place import places  # noqa: F401 - places is a fixture
from test_module_added_pages import _get
from test_permission_pages import approve, at, draft, give, line_of, post, says, section


def standard(h, said: list) -> dict:
    """Standard with these lines, naming the record specification it is written for as the stored one does."""
    stored = h.records.read(*lines.STANDARD.split("/"))
    return {"id": "standard", "record_specification": stored["record_specification"], "lines": said}


def lists_are(h, sid: str, lists: dict) -> None:
    """``say_access``, refused as the page of Standard refuses it."""
    said = specifications.says(h, lines.STANDARD)["lines"]
    if lines.written(h) and (bad := lines.problems(h, standard(h, [{**x, **lists} if x.get("from") == sid else x for x in said]))):
        raise Invalid("; ".join(bad), bad)
    say_access(h, sid, lists)


def owners_in(h) -> None:
    """The policy owners open Setup and all it holds a list of, and can change who may do what."""
    for who in ("rana", "amara"):
        me = M(h, who)
        assert h.may(me, "view", SETUP_REF) and "Setup" in _get(h, who, f"/records/{SETUP_REF}")
        assert h.may(me, "view", lines.STANDARD) and "Who may do what" in _get(h, who, f"/records/{lines.STANDARD}")
        assert h.may_create(me, lines.TYPE) and all(h.may(me, "view", t) for t in h.definition_types())


def test_whatever_is_taken_from_them_the_policy_owners_are_not_locked_out_of_setup(two):  # noqa: F811
    h = two[0]
    for sid in sorted(h.data_class_ids() - {lines.SCHEME}):   # each list that can be emptied is
        want = {a: [] for a in LISTS}
        if h.scheme_lists(sid) == want:
            continue
        try:
            lists_are(h, sid, want)
        except Invalid as no:
            assert "everyone views" in str(no), sid
    owners_in(h)
    spec = draft(h, name="Only spaces")   # and by one that says nothing of what Setup holds, for all that is in no space
    give(h, spec, "Space", view=DESK)   # (one by which nobody opens a space is not taken)
    approve(h, spec)
    h.approve_policy(M(h, "amara"), "space_permissions", ORGANIZATION, h.propose_space_permissions(M(h, "rana"), ORGANIZATION, spec)["version"])
    assert lines.usual(h) == spec
    owners_in(h)


def test_the_lists_of_setup_keep_everyone_on_view_and_may_have_more(two, monkeypatch):  # noqa: F811
    h, scheme = two[0], two[0].setup_type().data_class
    said = specifications.says(h, lines.STANDARD)["lines"]
    shut = [{**x, "view": DESK} if x.get("from") == scheme else x for x in said]
    assert any(why.casefold().startswith("everyone views setup") for why in lines.problems(h, standard(h, shut)))   # Standard's page
    kept_by_schemes(h, monkeypatch)   # and the list of the scheme itself, where Standard is not written
    for view in ([], DESK):
        with pytest.raises(Invalid, match="everyone views Setup"):
            h.propose_access(M(h, "rana"), ("scheme", scheme), {"view": view})
    lists_are(h, scheme, {"view": [EVERYONE, *DESK]})
    assert h.scheme_lists(scheme)["view"] == sorted([EVERYONE, *DESK])
    row = h.propose_access(M(h, "rana"), ("scheme", scheme), {"view": [EVERYONE]})   # one proposed before this was asked
    kept = h.db.policy_changes.find_one({"kind": "access", "key": f"scheme:{scheme}", "status": "proposed"})
    h.db.policy_changes.set(kept["_id"], {"payload": {**kept["payload"], "lists": {"view": DESK}}})
    with pytest.raises(Invalid):
        h.approve_policy(M(h, "amara"), "access", f"scheme:{scheme}", row["version"])
    assert EVERYONE in h.scheme_lists(scheme)["view"]


def test_record_specifications_stay_viewed_by_everyone_where_they_are(two, monkeypatch):  # noqa: F811
    h, scheme = two[0], two[0].record_type("RecordSpecification").data_class
    said = specifications.says(h, lines.STANDARD)["lines"]
    few = {a: DESK for a in ("view", "create", "edit", "delete", "move")}
    shut = [{**x, **few} if "RecordSpecification" in x["types"] else x for x in said]
    assert any(why.startswith("everyone views record specifications") for why in lines.problems(h, standard(h, shut)))
    kept_by_schemes(h, monkeypatch)
    with pytest.raises(Invalid, match="everyone views record specifications"):
        h.propose_access(M(h, "rana"), ("scheme", scheme), few)


def test_the_form_of_a_new_space_takes_the_one_pick_and_names_no_other_specification(two):  # noqa: F811
    form = _get(two[0], "rana", "/records/Space/new")
    assert 'name="space_specification"' in form and 'value="SpaceSpecification/standard"' in form
    assert not [f for f in ("record", "workflow", "screen", "permission") if f'name="{f}_specification"' in form]


# ------------------------------------------------------------------------------------------------ an earlier version
def test_an_earlier_version_is_put_back_into_a_draft_and_counts_once_it_is_approved(two):  # noqa: F811
    h = two[0]
    spec = draft(h)
    give(h, spec, "Quote", view=DESK, create=DESK)
    approve(h, spec)
    first, n = says(h, spec), h.record_version(spec)
    assert "Put an earlier version back" not in _get(h, "rana", f"/records/{spec}")   # there is none, and it is no draft
    h.move_record(M(h, "rana"), spec, approved.DRAFT)
    assert "Put an earlier version back" not in _get(h, "rana", f"/records/{spec}")   # it says what it said
    give(h, spec, "Quote", view=["workshop-billing"])
    approve(h, spec)
    assert "Put an earlier version back" not in _get(h, "rana", f"/records/{spec}")   # in force it is not written in: it is changed in a draft
    h.move_record(M(h, "rana"), spec, approved.DRAFT)
    page = _get(h, "rana", f"/records/{spec}")
    assert "Put an earlier version back" in section(page, "who-may") and f'<option value="{n}">' in page
    back = at(spec).replace("/line", "/earlier")
    assert post(h, "sam", back, version=str(n))[0] == 403 and post(h, "rana", back, version="99")[0] == 422
    code, to, _ = post(h, "rana", back, version=str(n))
    assert code == 303 and to.startswith(f"/records/{spec}") and says(h, spec) == first
    assert specifications.says(h, spec)["lines"] != first   # what holds is the last one approved
    approve(h, spec)
    assert specifications.says(h, spec)["lines"] == first


def test_an_earlier_version_of_standard_is_put_back_as_any_other_s(two):  # noqa: F811
    h, back = two[0], at(lines.STANDARD).replace("/line", "/earlier")
    first, n = says(h, lines.STANDARD), h.record_version(lines.STANDARD)
    lists_are(h, "workshop-billing", {"edit": DESK, "view": DESK})
    h.move_record(M(h, "rana"), lines.STANDARD, approved.DRAFT)
    assert post(h, "sam", back, version=str(n))[0] == 403
    assert post(h, "rana", back, version=str(n))[0] == 303 and says(h, lines.STANDARD) == first
    approve(h, lines.STANDARD)
    assert specifications.says(h, lines.STANDARD)["lines"] == first
