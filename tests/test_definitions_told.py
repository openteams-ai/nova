"""Who is told of a definition by its record (nova/definition_records.py). What a definition says is no secret: its page answers everyone who
signs in, and so does its record. Whatever finds the records people work with says no more than it did before there were such records: a type
the reader may not read is to them no type, though the records of its definition and of those that name it say what it is called."""
import json
from urllib.parse import quote

import pytest

from conftest import M
from nova import mcp, query, query_help, remarks, specifications
from nova.setup_space import SETUP_REF
from nova.web.server import App
from panel_lines import lines, said as panel_says
from test_listing import chores  # noqa: F401 - a fixture
from test_mcp import call as asked

SCREEN = {"id": "dossier-desk", "title": "Dossier desk", "tab": [{"label": "Dossier", "fields": ["title"]}]}
VIEW = {"id": "in-hand", "title": "All in hand", "widget": [{"kind": "table", "type": "Dossier"}]}
FLOW = {"id": "dossier-work", "title": "Work on a dossier", "record": "Dossier", "trigger": {}, "start": {"to": "open"},
        "state": [{"id": "open", "label": "Open", "tone": "active", "work": [
                      {"id": "read-it", "title": "Read it", "kind": "task", "fields": [{"name": "note", "type": "text"}]}]},
                  {"id": "shut", "label": "Shut", "tone": "done", "terminal": True}],
        "edge": [{"id": "shutting", "from": "open", "to": "shut"}]}
NAMED = {"type": "Dossier", "workflow": "dossier-work", "screen": "dossier-desk", "view": "in-hand"}
AT = {"type": "/define/types/", "workflow": "/workflows/", "screen": "/define/screens/", "view": "/define/views/"}

pytestmark = pytest.mark.usefixtures("field_lists_of_old")   # its types keep a field in a list of its own, as ones approved before may



@pytest.fixture
def sealed(chores):  # noqa: F811
    """A type that jo has no Read on and amara has, one record of it, and a workflow, a screen and a view that name the type."""
    h, amara, rana = chores, M(chores, "amara"), M(chores, "rana")
    h.approve(amara, "screen", SCREEN["id"], h.propose("screen", rana, json.dumps(SCREEN))["version"])
    now = {**remarks.raw(h._active_row("type", "Dossier")["source"]), "title": "{title}", "screens": {"view": SCREEN["id"]}}
    h.approve(amara, "type", "Dossier", h.propose("type", rana, json.dumps(now))["version"])
    h.approve_workflow(amara, FLOW["id"], h.propose_workflow(rana, json.dumps(FLOW))["version"])
    h.save_view(amara, json.dumps(VIEW))
    h.case = f'Dossier/{h.create_record(amara, "Dossier", {"title": "Harbour wall"})["id"]}'
    assert h.key_of(h.case) == "DOS-1" and h.may_read(amara, "Dossier") and not h.may_read(M(h, "jo"), "Dossier")
    return h


@pytest.fixture
def get(sealed):
    app = App(sealed, dev=True)

    def got(who, path):
        code, _, body = app.handle("GET", path, {"cookie": f"nova_as={who}", "sec-fetch-site": "same-origin"}, b"")
        return code, body.decode()
    return got


def written(q):
    return f"key = {q}" if "-" in q else f'text ~ "{q}"'


FINDS = {   # every way in that looks among the records people work with, for some words: what it answers
    "the search page": lambda h, get, who, q: get(who, f"/search?q={quote(q)}"),
    "the search box": lambda h, get, who, q: get(who, f"/search/suggest?q={quote(q)}"),
    "all records": lambda h, get, who, q: get(who, f"/records?q={quote(q)}"),
    "a link": lambda h, get, who, q: get(who, f"/api/links/suggest?q={quote(q)}"),
    "a field's picker": lambda h, get, who, q: get(who, f"/api/choices?q={quote(q)}"),
    "a source": lambda h, get, who, q: get(who, f"/api/sources/suggest?q={quote(q)}"),
    "a query": lambda h, get, who, q: get(who, "/search/advanced?q=" + quote(written(q))),
    "the help with a query": lambda h, get, who, q: get(who, "/search/advanced/suggest?q=" + quote(f"key = {q}")),
    "the help with a type": lambda h, get, who, q: get(who, "/search/advanced/suggest?q=" + quote(f"type = {q}")),
    "a key, from a chat": lambda h, get, who, q: asked(h, "core", who, "find_by_key", {"key": q}),
    "a query, from a chat": lambda h, get, who, q: asked(h, "core", who, "query_records", {"query": written(q)}),
}


@pytest.mark.parametrize("way", FINDS)
def test_what_finds_records_answers_for_a_type_as_for_a_word_that_nothing_is_called(sealed, get, way):
    h, find = sealed, FINDS[way]
    told = lambda who, q: str(find(h, get, who, q)).lower().replace(q.lower(), "?")  # noqa: E731
    for said, invented in (("dossier", "doxxier"), ("Dos", "Dox"), ("DOS-1", "DOX-1")):
        assert told("jo", said) == told("jo", invented), said
    assert any(told("amara", said) != told("amara", invented) for said, invented in (("Dos", "Dox"), ("DOS-1", "DOX-1")))   # there is one to find


def test_a_specification_is_found_by_a_type_only_by_who_may_read_it(sealed):
    """Its lines name the types. Whoever may open the specification sees them on its page, and finds it by what is in the other lines."""
    h, kept = sealed, ("WorkflowSpecification", "PermissionSpecification")
    told = lambda who, k, q: (h.count_records(M(h, who), k, text=q), [r["id"] for r in h.search_records(M(h, who), k, text=q)])  # noqa: E731
    for k in kept:
        assert told("amara", k, "dossier") == (1, ["standard"])
    for who, k in (("jo", kept[0]), ("rana", kept[0]), ("rana", kept[1])):   # (rana approves permissions and reads no dossier)
        assert told(who, k, "dossier") == told(who, k, "doxxier") == (0, [])
        assert h.may_read(M(h, who), "Customer") and told(who, k, "customer") == (1, ["standard"])


@pytest.mark.parametrize("kind", specifications.KINDS)
def test_a_line_about_a_type_is_no_part_of_what_a_search_looks_in(sealed, kind):
    """Of every kind of specification, whatever table the line is in; a permission line about several types keeps the others."""
    said = {"resourceType": kind, "id": "x", "name": "Yard", "workflows": [{"type": "Dossier", "workflow": "dossier-work"}],
            "panel": [{"shows": "type", "type": "Dossier"}, {"shows": "heading", "text": "Yard"}],
            "lines": [{"types": ["Dossier"], "view": ["a"]}, {"types": ["Customer", "Dossier"], "view": ["b"], "fields": {"Dossier": ["title"]}}]}
    of = lambda who: specifications.without_unread(sealed, M(sealed, who), said)  # noqa: E731
    assert of("amara") == said
    assert of("jo") == {"resourceType": kind, "id": "x", "name": "Yard", "workflows": [], "panel": [{"shows": "heading", "text": "Yard"}],
                        "lines": [{"types": ["Customer"], "view": ["b"]}]}
    other = {**said, "resourceType": "Chore"}
    assert specifications.without_unread(sealed, M(sealed, "jo"), other) == other


def test_a_list_or_a_query_of_everything_has_no_definition_in_it(sealed, get):
    h, jo = sealed, M(sealed, "jo")
    novas = set(h.definition_types())
    everything = query.run(h, jo, "updated >= 2020-01-01", limit=500).rows
    assert everything and not {r["resourceType"] for r in [*everything, *h.search_records(jo, None, limit=None)]} & {*novas, "Dossier"}
    assert not {i.put.strip() for i in query_help.suggest(h, jo, "key = D", 7).items if i.put.strip().startswith("DEF")}
    page = get("jo", "/records")[1]
    main = page.split("<main", 1)[1]
    assert "Chores" in main and "ossier" not in page and not [t for t in novas if f"/records/{t}" in main]   # the counts by name, too
    beside = lines(h, jo)   # in the left panel Nova's own kinds are lines of Setup and of nothing else, and no line at any depth says there are dossiers
    assert {beside[x] for x in beside if x.rpartition("#")[2] in novas} == {SETUP_REF} and "ossier" not in panel_says(h, jo, SETUP_REF)
    assert not [r["uri"] for r in mcp.resources(h, mcp.ORGANIZATION, jo) if r["uri"].rpartition("/")[2] in {*novas, "Dossier"}]


@pytest.mark.parametrize("kind", NAMED)
def test_its_page_says_what_it_did_to_everyone_and_nothing_of_the_records(sealed, get, kind):
    """Whoever may not read dossiers may read what a dossier is: a policy owner approves types whose records are not theirs to read."""
    h, did = sealed, NAMED[kind]
    ref = h.definition_ref(kind, did)
    pages = [get("jo", at) for at in (AT[kind] + did, *([f"/records/{ref}"] if ref else []))]
    for code, page in pages:
        assert code == 200 and "Versions</h2>" in page
        assert not [w for w in ("Harbour wall", "DOS-1", h.case, 'href="/records/Dossier"') if w in page]
    assert (ref is None) == (kind == "view")   # (a view has no record of its definition)
    assert [get("jo", at)[0] for at in ("/records/Dossier", f"/records/{h.case}")] == [403, 403]
    if ref:
        assert h.read_record(M(h, "jo"), ref) == h.read_record(M(h, "amara"), ref)


def test_setup_counts_for_a_reader_what_its_lists_show_them(sealed, get):
    h, jo = sealed, M(sealed, "jo")
    counts = {rt.id: sum(n.values()) for rt, n in h.setup_counts(jo)}
    assert counts["TypeDefinition"] and all(n == len(h.search_records(jo, t, limit=None)) for t, n in counts.items())
    code, page = get("jo", "/records/Setup/setup")
    assert code == 200 and "Harbour wall" not in page and "DOS-1" not in page
