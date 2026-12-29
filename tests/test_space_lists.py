"""Another space lists a record too (``nova/space_lists.py``, part of #510): where a record is listed is no part of it, and gives nobody
anything. In the boatyard with the module ``tasks`` (``tests/tasks_yard.py``)."""
import json
import re
from datetime import date

import pytest

from conftest import M
from nova import approved, mcp, specifications
from nova import views as viewmod
from nova.hub import Denied, Invalid, NotFound
from nova.workflows import DefinitionError
from tasks_yard import a_yard, go, space, stored, task
from test_module_added_pages import _get, _post


@pytest.fixture
def yard(tmp_path_factory, monkeypatch):
    hub = a_yard(tmp_path_factory, monkeypatch)
    home = space(hub, "Website")
    return hub, home, space(hub, "Winter storage"), task(hub, home, "Paint the sign", due="2027-03-04")


def names(hub, who, ref) -> list[str]:
    return [hub.title(x["space"]) for x in hub.spaces_listing(M(hub, who), ref)[0]]


def held(hub, who, at) -> tuple[list[str], bool]:
    rows, hidden = hub.listed_by_space(M(hub, who), at)
    return [f"{x['record']['resourceType']}/{x['record']['id']}" for x in rows], hidden


def words(page) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", page).split())


def test_a_space_lists_a_record_of_another_and_the_record_is_as_it_was(yard):
    hub, home, other, sign = yard
    before, versions, links = stored(hub, sign), hub.db.record_versions.count({}), hub.db.links.count({})
    hub.add_to_space(M(hub, "mel"), sign, other, needed_by="2027-02-01")
    assert held(hub, "bo", other) == ([sign], False) and names(hub, "bo", sign) == ["Winter storage"]
    assert stored(hub, sign) == before and hub.db.record_versions.count({}) == versions and hub.db.links.count({}) == links
    assert hub.key_of(sign) == "WEB-1" and hub.direct_owner(stored(hub, sign)) == home and not hub.records_under(other)
    hub.take_out_of_space(M(hub, "mel"), sign, other)
    assert held(hub, "bo", other) == ([], False) and names(hub, "bo", sign) == [] and stored(hub, sign) == before
    with pytest.raises(NotFound, match="Winter storage does not list it"):
        hub.take_out_of_space(M(hub, "mel"), sign, other)


def test_listing_a_record_opens_it_to_nobody(yard):
    hub, home, other, _ = yard
    shut = space(hub, "Refit", private=True, people=["mel", "bo"])
    keel = task(hub, shut, "Survey the keel")
    fasten = task(hub, keel, "Draw the fastenings")
    hub.add_to_space(M(hub, "bo"), keel, other)
    assert held(hub, "mel", other) == ([keel], False) and held(hub, "finn", other) == ([], True)   # there is one, and no more is said
    for ref in (keel, fasten):
        with pytest.raises((Denied, NotFound)):
            hub.read_record(M(hub, "finn"), ref)
    with pytest.raises((Denied, NotFound)):
        hub.add_to_space(M(hub, "finn"), keel, home)
    assert names(hub, "bo", keel) == ["Winter storage"]


def test_the_page_names_a_private_space_only_to_those_in_it(yard):
    hub, _, other, sign = yard
    shut = space(hub, "Refit", private=True, people=["mel"])
    hub.add_to_space(M(hub, "mel"), sign, shut, needed_by="2027-02-01")
    page = lambda who: words(_get(hub, who, f"/records/{sign}?tab=details") + _get(hub, who, f"/records/{sign}?tab=history"))  # noqa: E731
    assert "Refit · needed by 2027-02-01" in page("mel") and re.search(r"Also in\W+Refit, needed by 2027-02-01", page("mel"))
    said = page("bo")
    assert "In a space you may not open" in said and re.search(r"Also in\W+a space you may not open", said)
    assert "Refit" not in said and "2027-02-01" not in said
    told = lambda who: [x["text"] for x in hub.record_timeline(M(hub, who), sign)]                      # noqa: E731
    assert "Added to Refit, which needs it by 2027-02-01" in told("mel") and "Added to a space you may not open" in told("bo")
    assert hub.spaces_listing(M(hub, "bo"), sign) == ([], True)
    for path in (f"/records/{sign}/spaces/{shut}", f"/records/{sign}/spaces"):
        try:
            assert "Refit" not in _get(hub, "bo", path)
        except AssertionError as no:   # (not opened at all)
            assert "404" in str(no) or "403" in str(no)


def test_what_a_space_lists_is_said_by_whoever_may_edit_it(tmp_path_factory, monkeypatch):
    def edit(doc):
        doc["access"]["schemes"]["spaces"]["edit"] = ["yard-lead"]
    hub = a_yard(tmp_path_factory, monkeypatch, edit=edit, key="tasks-led")   # its spaces are changed by the yard's leads alone
    home, other = space(hub, "Website", who="una"), space(hub, "Winter storage", who="una")
    sign = task(hub, home, "Paint the sign")
    with pytest.raises(Denied, match="You cannot change what Winter storage lists: .* may not write"):
        hub.add_to_space(M(hub, "bo"), sign, other)
    assert not hub.spaces_to_list(M(hub, "bo"), sign) and "Add to space" not in _get(hub, "bo", f"/records/{sign}?tab=details")
    hub.add_to_space(M(hub, "una"), sign, other)
    with pytest.raises(Denied):
        hub.take_out_of_space(M(hub, "bo"), sign, other)
    page = _get(hub, "bo", f"/records/{sign}?tab=details")
    assert "Winter storage" in page and f"/records/{sign}/spaces/{other}" not in page
    assert _post(hub, "bo", f"/records/{sign}/spaces", space=other)[0] == 403


@pytest.mark.parametrize("what, words_", [
    ("home", "is kept in Website: it is in its list already"), ("space", "A space lists no spaces"), ("day", "is not a date"),
    ("section", "no section of this space"), ("type", "does not offer tasks")])
def test_one_that_cannot_be_listed_is_refused_in_words(yard, what, words_):
    hub, home, other, sign = yard
    more, ref, at = {}, sign, other
    if what == "home":
        ref, at = task(hub, sign, "Mix the paint"), home   # kept in it at any depth
    elif what == "space":
        ref = home
    elif what == "day":
        more = {"needed_by": "next week"}
    elif what == "section":
        section = hub.create_record(M(hub, "mel"), "Section", {"name": "Outside", "owned_by": {"reference": home}})
        more = {"section": f"Section/{section['id']}"}
    else:
        note = {"id": "Note", "label": "Note", "key": "NOTE", "scheme": "yardwork", "title": "{name}", "owner": ["Space"], "field": [{"name": "name"}]}
        hub.approve(M(hub, "finn"), "type", "Note", hub.propose("type", M(hub, "una"), json.dumps(note), "spaces hold notes too")["version"])
        kind = specifications.RECORDS
        spec = f"{kind}/{hub.create_record(M(hub, 'finn'), kind, {'name': 'Notes only', 'offers': specifications.LISTED, 'types': [{'type': 'Note'}]})['id']}"
        hub.move_record(M(hub, "finn"), spec, approved.REVIEW)
        hub.approve_record(M(hub, "una"), spec, approved.IN_FORCE)
        at = space(hub, "Notebook", record_specification={"reference": spec})
        assert hub.title(stored(hub, at)) not in [hub.title(s) for s in hub.spaces_to_list(M(hub, "mel"), sign)]
    seq = hub.db.events.count({})
    with pytest.raises(Invalid, match=words_):
        hub.add_to_space(M(hub, "mel"), ref, at, **more)
    assert hub.db.events.count({}) == seq and not hub.db.space_lists.count({})


def test_they_are_in_the_order_they_were_added_and_one_that_was_deleted_is_not_listed(yard):
    hub, home, other, sign = yard
    refs = [*reversed([task(hub, home, t) for t in ("Zinc", "Anchor", "Mast")]), sign]   # (not in the order they were made)
    for r in refs:
        hub.add_to_space(M(hub, "mel"), r, other)
    assert held(hub, "bo", other)[0] == refs
    go(hub, "bo", refs[1], "drop")                                       # (one with work open on it is not deleted)
    hub.delete_record(M(hub, "bo"), refs[1], "Not wanted")
    assert held(hub, "bo", other) == ([refs[0], *refs[2:]], False)
    hub.restore_record(M(hub, "una"), refs[1])
    assert held(hub, "bo", other)[0] == refs


def test_a_space_that_was_deleted_is_not_named(yard):
    hub, _, other, sign = yard
    hub.add_to_space(M(hub, "mel"), sign, other)
    hub.delete_record(M(hub, "mel"), other, "No longer used")
    assert hub.spaces_listing(M(hub, "bo"), sign) == ([], False)


def test_from_its_page_a_record_is_added_changed_and_taken_out(yard):
    hub, home, other, sign = yard
    outside = f"Section/{hub.create_record(M(hub, 'mel'), 'Section', {'name': 'Outside', 'owned_by': {'reference': other}})['id']}"
    dialog = _get(hub, "mel", f"/records/{sign}/spaces")
    assert re.findall(r'<option value="([^"]+)"', dialog) == [other]   # not its own
    code, head, _ = _post(hub, "mel", f"/records/{sign}/spaces", space=other)
    assert code == 303 and dict(head)["Location"].startswith(f"/records/{sign}")
    assert "There is no other space you may add" in _get(hub, "mel", f"/records/{sign}/spaces")
    one = f"/records/{sign}/spaces/{other}"
    assert one in _get(hub, "mel", f"/records/{sign}?tab=details") and "Outside" in _get(hub, "mel", one)
    code, _, said = _post(hub, "mel", one, do="save", section=outside, needed_by="soon")
    assert code == 422 and "soon is not a date" in said and re.search(rf'value="{outside}" selected', said)   # what was chosen is kept
    assert _post(hub, "mel", one, do="save", section=outside, needed_by="2027-02-01")[0] == 303
    assert "Winter storage · Outside · needed by 2027-02-01" in words(_get(hub, "mel", f"/records/{sign}?tab=details"))
    assert hub.listed_by_space(M(hub, "bo"), other)[0][0]["section"] == outside
    assert _post(hub, "mel", one, do="out")[0] == 303 and names(hub, "mel", sign) == []
    told = [x["text"] for x in hub.record_timeline(M(hub, "mel"), sign)]
    want = ["Added to Winter storage", "Listed otherwise in Winter storage, which needs it by 2027-02-01", "Taken out of Winter storage"]
    assert [t for t in told if t in want] in (want, want[::-1])


def part(page: str) -> str:
    """What the page of a space says of the records it only lists."""
    return page.split("id='listed'", 1)[1].split("</section>", 1)[0] if "id='listed'" in page else ""


def test_the_page_of_a_space_shows_what_it_lists_beside_what_is_kept_in_it(yard):
    hub, home, other, sign = yard
    own = task(hub, other, "Haul her out")
    assert not part(_get(hub, "mel", f"/records/{other}"))
    outside = f"Section/{hub.create_record(M(hub, 'mel'), 'Section', {'name': 'Outside', 'owned_by': {'reference': other}})['id']}"
    hub.add_to_space(M(hub, "mel"), sign, other, section=outside, needed_by="2027-02-01")
    page = _get(hub, "mel", f"/records/{other}")
    said = words(part(page))
    assert re.findall(r"<th [^>]*>(?:<span[^>]*>)?([^<]*)", part(page)) == ["Name", "Kept in", "Section", "Status", "Assignee", "Due", "Needed by", "Change"]
    assert all(x in said for x in ("WEB-1 Paint the sign", "Website", "Outside", "To do", hub.member("bo")["name"], "2027-03-04", "2027-02-01"))
    assert "Haul her out" not in said and "Haul her out" in page and f"/records/{sign}/moves" in part(page)   # its state opens its moves here too
    assert hub.under(M(hub, "mel"), other).refs == {own}                                      # and it is no part of how far this space is
    assert not part(_get(hub, "mel", f"/records/{home}")) and not part(_get(hub, "mel", f"/records/{sign}"))


def test_the_page_says_of_one_that_is_shut_only_that_there_is_one(yard):
    hub, _, other, sign = yard
    shut = space(hub, "Refit", private=True, people=["mel", "bo"])
    keel = task(hub, shut, "Survey the keel")
    hub.add_to_space(M(hub, "bo"), keel, other)
    seen, not_seen = (part(_get(hub, who, f"/records/{other}")) for who in ("mel", "finn"))
    assert "Survey the keel" in seen and "may not open" not in seen
    assert words(not_seen).endswith("It lists records that you may not open.") and "<table" not in not_seen
    assert not [x for x in ("Survey", "Refit", hub.key_of(keel), keel) if x in not_seen]
    hub.add_to_space(M(hub, "bo"), sign, other)
    not_seen = part(_get(hub, "finn", f"/records/{other}"))
    assert "Paint the sign" in not_seen and "It lists others that you may not open." in not_seen and "Survey" not in not_seen


def tab(hub, who, at, layout) -> dict:
    """One of the tabs every space has, as it is worked out for a reader (a calendar in March 2027)."""
    return viewmod.compute(hub, M(hub, who), hub.view(f"base-space-{layout}-{at.partition('/')[2]}"), months={1: date(2027, 3, 1)})[0]


def in_list(hub, who, at) -> tuple[list[str], int]:
    got = tab(hub, who, at, "list")
    return sorted(hub.title(r) for r in got["rows"]), got["total"]


def test_its_list_its_board_and_its_calendar_have_what_it_lists_too(yard):
    hub, home, other, sign = yard
    task(hub, other, "Haul her out")
    assert in_list(hub, "bo", other) == (["Haul her out"], 1)
    hub.add_to_space(M(hub, "mel"), sign, other)
    assert in_list(hub, "bo", other) == (["Haul her out", "Paint the sign"], 2)
    board = tab(hub, "bo", other, "board")
    assert sorted(hub.title(r) for r in board["groups"]["todo"]) == ["Haul her out", "Paint the sign"] and board["counts"]["todo"] == 2
    days = lambda at: {d: [hub.title(r) for r in rs] for d, rs in tab(hub, "bo", at, "calendar")["days"].items()}   # noqa: E731
    assert days(other) == {"2027-03-04": ["Paint the sign"]}
    assert in_list(hub, "bo", home) == (["Paint the sign"], 1)                                # where it is kept, it is there once
    assert in_list(hub, "bo", space(hub, "Sail loft")) == ([], 0)                             # and what one space lists is in no other's
    hub.take_out_of_space(M(hub, "mel"), sign, other)
    assert in_list(hub, "bo", other) == (["Haul her out"], 1) and days(other) == {}


def test_a_tab_neither_shows_nor_counts_one_that_is_shut(yard):
    hub, _, other, sign = yard
    keel = task(hub, space(hub, "Refit", private=True, people=["mel", "bo"]), "Survey the keel")
    for ref in (keel, sign):
        hub.add_to_space(M(hub, "bo"), ref, other)
    assert in_list(hub, "mel", other) == (["Paint the sign", "Survey the keel"], 2)
    assert in_list(hub, "finn", other) == (["Paint the sign"], 1) and tab(hub, "finn", other, "board")["counts"]["todo"] == 1


def test_a_view_of_its_own_narrows_that_and_one_of_a_type_is_of_what_is_kept_there(yard):
    hub, _, other, sign = yard
    task(hub, other, "Haul her out", due="2026-12-01")
    hub.add_to_space(M(hub, "mel"), sign, other)
    own = {"id": "ours", "title": "Ours", "widget": [
        {"kind": "table", "type": "Record", "columns": ["title"], "where": "record.due >= '2027-01-01'"}, {"kind": "table", "type": "Task", "columns": ["title"]}]}
    hub.save_view(M(hub, "mel"), json.dumps(own), "", space=other)
    late, tasks = viewmod.compute(hub, M(hub, "bo"), hub.view("ours"))
    assert [hub.title(r) for r in late["rows"]] == ["Paint the sign"] and [hub.title(r) for r in tasks["rows"]] == ["Haul her out"]
    assert "listed" not in hub.view("ours").source                                            # the view doesn't say so: it is copied as it is


@pytest.mark.parametrize("where", ["record.listed == 'WEB-1'", "record.listed != of", "record.listed in ['WEB-1']"])
def test_listed_is_asked_only_of_the_space_a_view_is_of(yard, where):
    hub = yard[0]
    v = {"id": "odd", "title": "Odd", "of": "Space", "widget": [{"kind": "table", "type": "Record", "columns": ["title"], "where": f"record.place under of and {where}"}]}
    with pytest.raises(DefinitionError, match="say record.listed == of"):
        viewmod.parse(json.dumps(v), hub)


def test_from_the_page_of_the_space_it_is_changed_and_taken_out_and_comes_back_there(yard):
    hub, _, other, sign = yard
    hub.add_to_space(M(hub, "mel"), sign, other)
    (change,) = re.findall(rf'href="(/records/{sign}/spaces/[^"]+)"', part(_get(hub, "mel", f"/records/{other}")))
    back = f"/records/{other}#listed"
    assert f'name="_back" value="{back}"' in _get(hub, "mel", change)
    one = f"/records/{sign}/spaces/{other}"
    code, _, said = _post(hub, "mel", one, do="save", needed_by="soon", _back=back)
    assert code == 422 and f'name="_back" value="{back}"' in said
    code, head, _ = _post(hub, "mel", one, do="out", _back=back)
    assert code == 303 and dict(head)["Location"] == back and not part(_get(hub, "mel", f"/records/{other}"))
    assert dict(_post(hub, "mel", f"/records/{sign}/spaces", space=other)[1])["Location"].startswith(f"/records/{sign}")
    assert dict(_post(hub, "mel", one, do="out", _back="https://elsewhere.example/")[1])["Location"].startswith(f"/records/{sign}")


def test_a_type_that_no_space_lists_has_no_such_line(yard):
    hub, home, *_ = yard
    assert "Also in" not in _get(hub, "mel", f"/records/{home}?tab=details")


METHOD = {"id": "Method", "key": "MTD", "label": "Method", "scheme": "berths", "title": "{name}", "owner": ["Space"],
          "field": [{"name": "name", "required": True}, {"name": "owned_by", "label": "Kept in"},
                    {"name": "state", "type": "choice", "choices": ["draft", "issued"]}],
          "lifecycle": {"field": "state", "initial": "draft", "in_use": "issued", "transition": [
              {"from": ["draft"], "to": "issued", "label": "Issue"}, {"from": ["issued"], "to": "draft", "label": "Revise"}]}}


def test_a_record_being_revised_is_listed_as_its_version_in_force_to_who_is_not_shown_the_draft(yard):
    """Bo reads methods and writes none, though every space is Bo's to edit. Undo: ``redact`` in place of ``face_of`` in ``listed_by_space`` (the
    page) or in ``mcp._run`` (the answer of the two tools)."""
    hub, home, other, _ = yard
    hub.approve(M(hub, "finn"), "type", "Method", hub.propose("type", M(hub, "una"), json.dumps(METHOD), "methods are kept in spaces")["version"])
    splice = f"Method/{hub.create_record(M(hub, 'una'), 'Method', {'name': 'Splice a rope', 'owned_by': {'reference': home}})['id']}"
    hub.move_record(M(hub, "una"), splice, "issued")
    hub.add_to_space(M(hub, "bo"), splice, other)
    was = part(_get(hub, "bo", f"/records/{other}"))
    assert "Splice a rope" in was and "Issued" in was
    hub.move_record(M(hub, "una"), splice, "draft")
    hub.update_record(M(hub, "una"), splice, {"name": "Whip a rope"})
    assert "Whip a rope" in part(_get(hub, "una", f"/records/{other}"))   # who writes them is shown the draft
    assert part(_get(hub, "bo", f"/records/{other}")) == was

    def answers(who: str) -> list[str]:
        tools = mcp.tools(hub, mcp.CORE, M(hub, who))
        return [json.dumps(mcp.call_tool(hub, mcp.CORE, M(hub, who), name, {"record": splice, "space": other}, ts=tools))
                for name in ("add_to_space", "take_out_of_space")]
    assert all("Splice a rope" in x and '"state": "issued"' in x and "Whip" not in x for x in answers("bo"))
    assert all("Whip a rope" in x and '"state": "draft"' in x for x in answers("una"))
