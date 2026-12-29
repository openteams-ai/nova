"""A page works each record type out once or twice, however much it draws (#577): the left panel beside it asks for every place it shows which
space that is in, and which types that space offers, so what costs a reading of all the types is kept. Counted, never timed: how often
each type is worked out from its text, its workflow and its lists while one page is drawn, and how often the owners of a tree are."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import M, tree_org
from dmstree import doc, ref
from nova.web.server import App
from specs import RECORDS, SKETCH, approve, draft, offers, space
from test_check_together import in_force, item
from test_module_added_pages import _at
from test_screens import put
from test_trial_apart import LONG, tried

MOST = 2   # of one type for one page: with every other, and by itself


@pytest.fixture
def kept(hub):
    """(the hub, a space with documents in it)."""
    tree_org(hub)
    home = space(hub, "Policies")
    for n in range(2):
        doc(hub, "sam", f"Instruction {n}", home, keeper="sam")
    return hub, home


def grown(hub, home: str) -> None:
    """More of all that a page could ask for again: documents, folders of them, spaces, and types a space offers, in an order of its own."""
    more = [{**SKETCH, "id": f"Sketch{n}", "label": f"Sketch {n}", "plural": f"Sketches {n}"} for n in "ABC"]
    in_force(hub, *(("type", t) for t in more))
    spec = approve(hub, draft(hub, RECORDS, types=offers("Document", "DocumentFolder", *(t["id"] for t in more))))
    for n in range(3):
        there = space(hub, f"Forms {n}", record_specification=spec)
        for at in (home, there):
            inside = ref(hub.create_record(M(hub, "sam"), "DocumentFolder", {"title": f"Folder {n}", "owned_by": {"reference": at}}))
            doc(hub, "sam", f"Form {n}", at, keeper="sam")
            doc(hub, "sam", f"Sheet {n}", inside, keeper="sam")


def pages(hub, home: str) -> dict[str, str]:
    document, customer = (hub.records.search(t, limit=1)[0] for t in ("Document", "Customer"))
    return {"a document": f"/records/{ref(document)}", "its space": f"/records/{home}", "the documents": "/records/Document", "your work": "/",
            "all spaces": "/records/Space",
            "a record in no space": f"/records/{ref(customer)}", "their list": "/records/Customer"}


def worked_out(hub, monkeypatch, path: str) -> tuple[Counter, int]:
    """How often each type was worked out while the page at ``path`` was drawn for amara, and how often the types that own a tree's pages
    were (``Hub.space_types`` asks that of each tree)."""
    types, trees, one, owners = Counter(), [], type(hub)._record_type_of, type(hub)._navigator_spaces

    def record_type_of(tid, version, *rest):
        if version is None:
            types[tid] += 1
        return one(hub, tid, version, *rest)
    with monkeypatch.context() as m:
        m.setattr(hub, "_record_type_of", record_type_of)
        m.setattr(hub, "_navigator_spaces", lambda *a: (trees.append(a), owners(hub, *a))[1])
        code, _, body = App(hub, dev=False).handle("GET", path, _at(hub, "amara"), b"")
    assert code == 200, body
    return types, len(trees)


def test_a_page_works_each_type_out_once_or_twice_however_much_it_draws(kept, monkeypatch):
    hub, home = kept
    hub.panel_fold(M(hub, "amara"), [home])   # what is in it is in the left panel of every page
    few = {name: worked_out(hub, monkeypatch, path) for name, path in pages(hub, home).items()}
    grown(hub, home)
    hub.panel_fold(M(hub, "amara"), [ref(r) for t in ("Space", "DocumentFolder") for r in hub.records.search(t, limit=None)])
    drawn = App(hub, dev=False).panel_html({"path": "/"}, M(hub, "amara"))
    assert all(title in drawn for title in ("Folder 2", "Form 2", "Sheet 2"))   # all of it is, on every page
    many = {name: worked_out(hub, monkeypatch, path) for name, path in pages(hub, home).items()}
    assert "SketchA" in many["a document"][0] and "SketchA" not in few["a document"][0]
    for drawn in (few, many):
        assert {name: max(types.values()) for name, (types, _) in drawn.items() if max(types.values()) > MOST} == {}
    assert {name: trees for name, (_, trees) in many.items()} == {name: trees for name, (_, trees) in few.items()}


def test_a_record_that_is_there_is_found_without_asking_what_is_under_its_type(kept, monkeypatch):
    """Asked of the owner of every row a tree draws."""
    hub, _ = kept
    (one, two), asked, family = hub.records.search("Document", limit=2), [], hub.family
    monkeypatch.setattr(hub, "family", lambda t: (asked.append(t), family(t))[1])
    assert hub.resolve_record(ref(one)) == (ref(one), hub.records.read("Document", one["id"])) and asked == []
    assert hub.resolve_record(f"Page/{two['id']}")[0] == ref(two) and hub.resolve_record("Page/none") == (None, None)
    assert asked == ["Page", "Page"]


# ------------------------------------------------------------------------------------------------ what is kept goes with the definitions
SHED = {"id": "Shed", "label": "Shed", "plural": "Sheds", "scheme": "workshop-service", "title": "{name}", "space": True,
        "field": [{"name": "name", "label": "Name", "required": True}]}
TOOL = {**SKETCH, "id": "Tool", "label": "Tool", "plural": "Tools", "owner": ["Shed"], "screens": {"sign-off": "tool-back"}}
BACK = {"id": "tool-back", "title": "Taken back", "tab": [{"fields": ["words"]}]}
UNKNOWN, KNOWN = [False] * 4, [True] * 4


def kept_of(hub) -> list[bool]:
    """Whether a new kind of space, and what it holds, is in each thing that is kept with the definitions: asked of memory alone."""
    return ["Shed" in hub.space_types(), "Tool" in hub.kept_in_spaces(), "sign-off" in {c["value"] for c in hub.kept_screen_names()},
            "Tool" in hub.outline_kinds("Shed") if "Shed" in hub.space_types() else False]


def read(hub) -> list[bool]:
    """The same of the types as a request reads them: all together, one by one, and a list of one that is worked out from the rest."""
    listed = hub.record_types()["RecordSpecification"].field("types")["columns"][0]["choices"]
    return [{"Shed", "Tool"} <= set(hub.record_types()), hub.record_type("Tool") is not None, "Tool" in listed, "Tool" in hub.family("Record")]


@pytest.fixture
def other():
    with ThreadPoolExecutor(1) as pool:
        yield pool


def test_what_a_request_tries_or_approves_is_in_its_next_reading_of_the_types(hub, other, monkeypatch):
    """One request reads the types, tries new ones, reads them again, approves them and reads them once more. Another thread is told of
    them from the commit on, not before."""
    put(hub, "screen", BACK)
    new = [item("type", SHED), item("type", TOOL)]
    together = hub.propose_together(M(hub, "rana"), new)["together"]
    elsewhere = lambda: other.submit(kept_of, hub).result(LONG)   # noqa: E731
    assert elsewhere() == UNKNOWN
    seen = []
    monkeypatch.setattr(hub, "_scopes_given", lambda before, did, given=hub._scopes_given: (
        given(before, did), seen.append((did, elsewhere(), kept_of(hub), read(hub))))[0])
    with hub.definitions_read_once():
        assert (kept_of(hub), read(hub)) == (UNKNOWN, UNKNOWN)
        with hub._as_if_in_force(tried(*new)):
            assert (kept_of(hub), read(hub), elsewhere()) == (KNOWN, KNOWN, UNKNOWN)
        assert (kept_of(hub), read(hub), elsewhere()) == (UNKNOWN, UNKNOWN, UNKNOWN)
        hub.approve_together(M(hub, "amara"), together)
        assert (kept_of(hub), read(hub), elsewhere()) == (KNOWN, KNOWN, KNOWN)
    assert seen[-1][1:] == (UNKNOWN, KNOWN, KNOWN), "until it is committed it is so for the one who approves alone"
    assert (kept_of(hub), read(hub), elsewhere()) == (KNOWN, KNOWN, KNOWN)
