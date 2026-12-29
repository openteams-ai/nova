"""Where a record is kept is one question on its form (#564): a type whose owner and parent are one place (a task in a space or
under a task) is asked one Location, each place by its path, without the record itself or what is under it; what the record is
called comes before it. A type of two different things keeps both questions, and neither offers what is under the record."""
import re

import pytest

from conftest import M, tree_org
from dmstree import ERRAND, errand, in_force, link, read, ref, space, target
from test_dms_place import options
from test_web import call, server, token  # noqa: F401 - server is a fixture

CASE = {"id": "Casefile", "key": "CSF", "label": "Case file", "plural": "Case files", "scheme": "documents", "title": "{name}",
        "field": [{"name": "name", "required": True}]}
# a job is in a case file or under a job, with fields of its own; no side tree draws it, so its edit form asks its place too
JOB = {**ERRAND, "id": "Subjob", "owner": ["Casefile", "Subjob"], "key": "SJB", "label": "Job", "plural": "Jobs",
       "field": [{**ERRAND["field"][0], "target": ["Subjob"]}, ERRAND["field"][1], {"name": "due", "type": "date"}, {"name": "size", "type": "number"}]}


@pytest.fixture
def tree(hub):
    """``(hub, {name: ref})``: errands four deep in a space, and another space."""
    tree_org(hub)
    in_force(hub, ERRAND)
    at = {"Yard": ref(space(hub, "Yard")), "Office": ref(space(hub, "Office"))}
    for title, up in (("Paint", "Yard"), ("Doors", "Paint"), ("Blue door", "Doors"), ("Handles", "Blue door"), ("Post", "Office")):
        at[title] = ref(errand(hub, title, at[up]))
    return hub, at


def form(srv, h, path: str, who: str = "rana") -> str:
    code, page = call(srv, "GET", path, token(h, who))
    assert code == 200
    return page


def asked(page: str) -> list[str]:
    """The fields a form asks for, in the order it asks them (its hidden inputs left out)."""
    return list(dict.fromkeys(re.findall(r'<(?:select|textarea|input(?! type="hidden")[^>]*?) ?(?:[^>]*? )?name="([a-z]\w*)"', page.split('id="new"', 1)[-1])))


def test_a_new_record_is_asked_for_one_location_and_each_place_is_named_by_its_path(tree, server):
    h, at = tree
    page = form(server, h, "/records/Errand/new")
    assert '<select name="owned_by"' in page and 'name="parent"' not in page
    got = options(page, "owned_by")
    assert set(got) == {*at.values(), *(ref(s) for s in h.records.search("Space", limit=None))}
    assert got[at["Blue door"]] == f'Blue door ({h.key_of(at["Blue door"])}), in Yard › Paint › Doors'
    names = {r: n for n, r in at.items()}
    assert [names[r] for r in got if r in names] == ["Office", "Post", "Yard", "Paint", "Doors", "Blue door", "Handles"]   # from its root down


def test_the_one_location_sets_the_owner_and_the_parent(tree, server):
    h, at = tree
    for up, parent in ((at["Doors"], at["Doors"]), (at["Yard"], None)):
        code, _ = call(server, "POST", "/records/Errand", token(h, "rana"), form={"title": "Hinges", "owned_by": up})
        made = max(h.records.search("Errand", limit=None), key=lambda r: r["meta"]["key"].rsplit("-", 1)[1].zfill(6))
        assert code == 303 and made["title"] == "Hinges"
        assert (target(made["owned_by"]), target(made.get("parent"))) == (up, parent)


def test_what_a_record_is_called_comes_first_and_where_it_is_kept_next(tree, server):
    h, _ = tree
    in_force(h, CASE, JOB)
    assert asked(form(server, h, "/records/Subjob/new"))[:3] == ["title", "owned_by", "due"]


def test_a_new_record_made_from_a_place_is_offered_that_place_and_what_is_in_it(tree, server):
    h, at = tree
    page = form(server, h, f"/records/Errand/new?owned_by={at['Doors']}")
    assert set(options(page, "owned_by")) == {at["Doors"], at["Blue door"], at["Handles"]}
    assert re.search(rf'<option value="{at["Doors"]}" selected', page)


def test_an_edit_form_that_asks_the_place_leaves_out_the_record_and_what_is_under_it(hub, server):
    h = hub
    tree_org(h)
    in_force(h, CASE, JOB)
    rana = M(h, "rana")
    make = lambda t, up: ref(h.create_record(rana, "Subjob", {"title": t, "owned_by": link(up)}))  # noqa: E731
    shed, barn = (ref(h.create_record(rana, "Casefile", {"name": n})) for n in ("Shed", "Barn"))
    walls = make("Walls", shed)
    north = make("North", walls)
    plaster = make("Plaster", north)
    roof = make("Roof", shed)
    page = form(server, h, f"/records/{north}?edit=1")
    assert set(options(page, "owned_by")) == {shed, barn, walls, roof} and 'name="parent"' not in page
    form_ = {"_version": str(read(h, north)["meta"]["versionId"]), "title": "North", "owned_by": roof}
    code, _ = call(server, "POST", f"/records/{north}/edit", token(h, "rana"), form=form_)
    assert code == 303 and target(read(h, north)["owned_by"]) == target(read(h, north)["parent"]) == roof
    assert h.owner_chain(read(h, plaster)) == [north, roof, shed]


def test_a_type_whose_parent_is_not_its_owner_keeps_both_questions_and_neither_offers_what_is_under_it(hub, server):
    h = hub
    tree_org(h)
    in_force(h, CASE, {**JOB, "owner": ["Casefile"]})
    rana = M(h, "rana")
    shed = ref(h.create_record(rana, "Casefile", {"name": "Shed"}))
    make = lambda t, **up: ref(h.create_record(rana, "Subjob", {"title": t, "owned_by": link(shed), **up}))  # noqa: E731
    walls = make("Walls")
    north = make("North", parent=link(walls))
    plaster = make("Plaster", parent=link(north))
    roof = make("Roof")
    page = form(server, h, f"/records/{north}?edit=1")
    assert set(options(page, "parent")) == {walls, roof} and set(options(page, "owned_by")) == {shed}
    assert plaster not in page.split('<select name="parent"', 1)[1].split("</select>", 1)[0]


def test_a_place_typed_by_its_path_is_found_when_there_are_too_many_to_list(tree, server, monkeypatch):
    from nova.web import records_pages
    h, at = tree
    monkeypatch.setattr(records_pages, "PICK", 3)
    page = form(server, h, "/records/Errand/new")
    assert re.search(r'<input name="owned_by"[^>]* list="', page)
    typed = f'Yard › Paint › Doors ({h.key_of(at["Doors"])})'
    code, _ = call(server, "POST", "/records/Errand", token(h, "rana"), form={"title": "Hinges", "owned_by": typed})
    made = next(r for r in h.records.search("Errand", limit=None) if r["title"] == "Hinges")
    assert code == 303 and target(made["owned_by"]) == at["Doors"]


def test_a_place_the_person_may_not_read_is_neither_offered_nor_named(tree, server):
    h, at = tree
    shut = ref(h.create_record(M(h, "rana"), "Space", {**h.space_defaults("Space"), "name": "Vault", "private": True, "people": ["rana"]}))
    inside = ref(errand(h, "Count the silver", shut))
    page = form(server, h, "/records/Errand/new", "sam")
    got = options(page, "owned_by")
    assert at["Doors"] in got and shut not in got and inside not in got and "Vault" not in page and "silver" not in page
