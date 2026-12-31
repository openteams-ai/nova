"""A field that says ``"search": false`` (core contract 1.224): no search by words finds a record by what it holds, whoever asks and whichever
way the search goes, and ``"show": false`` does not mean it. A view is found by its title and its summary (#554)."""
import json

import pytest

from conftest import M
from nova import importer, query, remarks, schema
from nova.workflows import DefinitionError
from test_listing import _in_force
from test_page_of_a_record_that_holds_others import _with, put_type
from test_package_folder import BINDER, binder, leaf, ref, yard  # noqa: F401 - yard is a fixture
from test_rules import _lockbox, _visit_with_a_reason
from test_table_rows_out_of_reach import NOTED, closed, rows  # noqa: F401 - closed is a fixture
from test_view_records import BOARD, LEADS, folder, lists, modules, reviewed  # noqa: F401 - fixtures
from test_view_records import hub as organization  # noqa: F401 - a fixture

SETTINGS = {"name": "settings", "label": "Settings", "type": "string", "search": False}
BUOY = {"id": "Buoy", "label": "Buoy", "plural": "Buoys", "scheme": "workshop-visits", "title": "{name}", "field": [
    {"name": "name", "label": "Name", "type": "string", "required": True}, SETTINGS,
    {"name": "note", "label": "Note", "type": "text", "show": False},
    {"name": "damage", "label": "Damage", "type": "string", "scheme": "workshop-service"}]}
NORTH = {"name": "North buoy", "settings": "flashcode", "note": "quietly", "damage": "rustline"}


def put(hub, doc: dict) -> None:
    _in_force(hub, json.dumps(doc), doc["id"])


def without(doc: dict, name: str, key: str) -> dict:
    return {**doc, "field": [{k: v for k, v in f.items() if f["name"] != name or k != key} for f in doc["field"]]}


def found(h, who: str, words: str, rtype=None) -> set[str]:
    """What a search for the words finds, and its count and a query's say the same of the type."""
    me = M(h, who)
    got = {f"{r['resourceType']}/{r['id']}" for r in h.search_records(me, rtype, text=words, limit=None)}
    for asked in [rtype] if rtype else []:
        assert h.count_records(me, asked, text=words, as_seen=True) == len(got)
        assert {r["id"] for r in query.run(h, me, f'type = {asked} AND text ~ "{words}"').rows} == {x.split("/")[1] for x in got}
    return got


# ---------------------------------------------------------------------- the option
def test_no_search_finds_a_record_by_such_a_field_and_every_other_field_is_searched(hub):
    put(hub, BUOY)
    north = ref(hub.create_record(M(hub, "amara"), "Buoy", NORTH))
    for rtype in ("Buoy", None):
        assert {(w, who): found(hub, who, w, rtype) & {north} for w in ("flashcode", "quietly", "rustline", "north") for who in ("amara", "jo")} == {
            ("flashcode", "amara"): set(), ("flashcode", "jo"): set(), ("quietly", "amara"): {north}, ("quietly", "jo"): {north},
            ("rustline", "amara"): {north}, ("rustline", "jo"): set(), ("north", "amara"): {north}, ("north", "jo"): {north}}
    assert found(hub, "amara", "north flashcode", "Buoy") == set()
    assert [r["id"] for r in query.run(hub, M(hub, "jo"), "type = Buoy AND settings = flashcode").rows] == [north.split("/")[1]]   # asked for by its name, it is there
    assert hub.read_record(M(hub, "jo"), north)["settings"] == "flashcode"
    put(hub, {**BUOY, "field": [*BUOY["field"], {"name": "layout", "label": "Layout", "type": "text", "search": False}]})
    with pytest.raises(query.QueryError, match="holds writing no search looks in"):
        query.run(hub, M(hub, "jo"), 'type = Buoy AND layout = "wide"')


def test_records_are_indexed_again_once_when_their_type_says_it_or_no_longer_does(hub, monkeypatch):
    put(hub, without(BUOY, "settings", "search"))
    north = ref(hub.create_record(M(hub, "amara"), "Buoy", NORTH))
    done, real = [], hub.records.reindex
    monkeypatch.setattr(hub.records, "reindex", lambda t, stamp: done.append((t, real(t, stamp))) or done[-1][1])
    assert found(hub, "jo", "flashcode", "Buoy") == {north}
    done.clear()
    put(hub, BUOY)
    assert found(hub, "jo", "flashcode", "Buoy") == set() == found(hub, "amara", "flashcode", "Buoy") and [d for d in done if d[1]] == [("Buoy", 1)]
    put(hub, without(BUOY, "settings", "search"))
    assert found(hub, "jo", "flashcode", "Buoy") == {north}


def test_a_type_that_does_not_say_it_has_the_stamp_it_had_so_its_records_are_not_indexed_again(hub):
    plain = {**BUOY, "id": "Plain", "field": [f for f in BUOY["field"] if f["name"] in ("name", "note")]}
    assert hub._search_stamp(schema.parse(json.dumps(plain))) == hub._search_stamp(None) == f"{hub.SEARCH_INDEX}:"
    assert hub._search_stamp(schema.parse(json.dumps({**plain, "field": [*plain["field"], SETTINGS]}))) != f"{hub.SEARCH_INDEX}:"


def test_a_row_the_reader_is_not_shown_does_not_find_a_record_whose_settings_have_its_words(yard, closed):  # noqa: F811
    """The index has the words by the row alone; what is asked of the record in hand leaves the settings out too."""
    h = yard
    put_type(h, _with(BINDER, NOTED + '[[field]]\nname = "settings"\nlabel = "Settings"\ntype = "string"\nsearch = false\n'), "Binder")
    b = binder(h, "Work list", settings="Named in words")
    a, shut = leaf(h, b, "Open leaf"), leaf(h, b, "Shut leaf")
    h.update_record({"id": "workflow:binder-flow", "kind": "automation", "name": "Work the binder"}, ref(b), {"work": rows(a, shut)})
    closed.append(ref(shut))
    assert found(h, "una", "named words", "Binder") == {ref(b)} and found(h, "finn", "named words", "Binder") == set()
    assert found(h, "finn", "sweep yard", "Binder") == {ref(b)}


def test_what_a_directive_withholds_does_not_find_a_record_whose_settings_have_its_words(hub):
    visit = remarks.raw(hub._active_row("type", "Visit")["source"])
    put(hub, {**visit, "field": [*visit["field"], SETTINGS]})
    v = _visit_with_a_reason(hub, "Quokkaburn")
    hub.update_record(M(hub, "amara"), ref(v), {"settings": "quokkaburn"})
    assert found(hub, "amara", "quokkaburn", "Visit") == {ref(v)}
    _lockbox(hub, v["subject"]["reference"], withhold_classes=["workshop-service"])
    seen = hub.read_record(M(hub, "amara"), ref(v))
    assert "reasonCode" not in seen and seen["settings"] == "quokkaburn"
    assert found(hub, "amara", "quokkaburn", "Visit") == set()


def test_an_import_finds_the_record_a_cell_names_by_such_a_field(hub):
    put(hub, BUOY)
    north = ref(hub.create_record(M(hub, "amara"), "Buoy", NORTH))
    put(hub, {"id": "Visitlog", "label": "Log", "plural": "Logs", "scheme": "workshop-visits", "title": "{what}", "field": [
        {"name": "what", "label": "What", "type": "string", "required": True},
        {"name": "buoy", "label": "Buoy", "type": "reference", "target": ["Buoy"]}]})
    spec = 'type = "Visitlog"\nformat = "csv"\n[columns]\nwhat = "What"\nbuoy = { column = "Lamp", by = "settings" }\n'
    got = importer.run(hub, M(hub, "amara"), spec, b"What,Lamp\nPainted,flashcode\n", dry_run=False)
    assert got["problems"] == [] and [schema.ref_of(r["buoy"]) for r in hub.records.search("Visitlog")] == [north]


@pytest.mark.parametrize("change, why", [
    (lambda d: d["field"][0].update(search=False), "field name: \"search\": false is not for a field its records are found by (its name)"),
    (lambda d: d.update(unique=["settings"]), "field settings: \"search\": false is not for a field its records are found by (a key in unique)"),
    (lambda d: d["field"][1].update(identifier=True), "field settings: \"search\": false is not for a field its records are found by (identifier)"),
    (lambda d: d["field"][1].update(match=True), "field settings: \"search\": false is not for a field its records are found by (match)"),
    (lambda d: d["field"][1].update(search="no"), "field settings: search is true or false, not 'no'"),
    (lambda d: d["field"].append({"name": "log", "label": "Log", "type": "table", "column": [{"name": "at", "label": "At", "type": "string", "search": False}]}),
     "field log, column at: search is said of the table, not of a column")],
    ids=["its title", "a unique key", "an identifier", "a match", "a word", "a column"])
def test_it_is_refused_of_a_field_that_records_are_found_by_and_of_a_column(change, why):
    doc = json.loads(json.dumps(BUOY))
    change(doc)
    with pytest.raises(DefinitionError) as no:
        schema.parse(json.dumps(doc))
    assert no.value.problems == [why]


def test_a_type_under_one_that_says_it_keeps_it_so():
    parent = schema.parse(json.dumps(BUOY))
    kid = lambda **f: json.dumps({"id": "Lightbuoy", "label": "Light buoy", "plural": "Light buoys", "extends": "Buoy", "field": [{"name": "settings", **f}]})  # noqa: E731
    assert [f["name"] for f in schema.parse(kid(label="Its settings"), parent=parent).unsearched] == ["settings"]
    with pytest.raises(DefinitionError, match="search is false at Buoy"):
        schema.parse(kid(search=True), parent=parent)
    note = {"name": "remark", "label": "Our remark", "type": "text"}   # a field of a core base, written out again
    views = {"id": "View", "label": "View", "plural": "Views", "extends": "SavedView", "scheme": "views", "title": "{name}"}
    assert "remark" in [f["name"] for f in schema.parse(json.dumps({**views, "field": [note]})).unsearched]
    with pytest.raises(DefinitionError, match="search is false at SavedView"):
        schema.parse(json.dumps({**views, "field": [{**note, "search": True}]}))


# ---------------------------------------------------------------------- views
pytestmark = [pytest.mark.usefixtures("at_a_page")   # who sets a limit does it on a page, pytest.mark.usefixtures("field_lists_of_old")]
PLANNED = {"id": "planned", "title": "Harbour walk", "summary": "What the crew does on a quiet morning", "remark": "Ask the tidekeeper", "roles": ["yard-lead"],
           "widget": [{"kind": "table", "title": "Unticked", "type": "Checklist", "columns": ["name", "note"], "sort": "name"}]}


def views_found(h, who: str, words: str, **how) -> set[str]:
    me = M(h, who)
    got = {r["id"] for r in h.search_records(me, "View", text=words, limit=None, **how)}
    assert {r["id"] for r in h.search_records(me, text=words, limit=None, **how) if r["resourceType"] == "View"} == got
    return got


def test_a_view_is_found_by_its_title_and_summary_and_by_nothing_it_is_made_of(organization):  # noqa: F811
    h = organization
    h.save_view(M(h, "lee"), json.dumps(PLANNED))
    links = [{"label": "Checklists", "href": "/records/Checklist"}]
    h.save_view(M(h, "lee"), json.dumps({"id": "beside", "title": "Beside one", "of": "Checklist", "widget": [{"kind": "links", "title": "Unticked", "links": links}]}))
    assert views_found(h, "lee", "harbour") == views_found(h, "lee", "quiet morning") == {"planned"} and views_found(h, "lee", "beside") == {"beside"}
    for words in ("table", "checklist", "note", "unticked", "tidekeeper", "yard-lead", "links"):
        assert not views_found(h, "lee", words) & {"planned", "beside"}, words
    assert BOARD in views_found(h, "lee", "checklists")   # (its title says so)


def test_views_indexed_by_everything_in_them_are_indexed_again_before_a_search(organization):  # noqa: F811
    h = organization
    h.save_view(M(h, "lee"), json.dumps(PLANNED))
    h.db.records.set("View/planned", {"words": ["harbour", "table"], "ix": f"{h.SEARCH_INDEX}:"})   # as they were before
    h._indexed_types.clear()   # a hub started since
    assert views_found(h, "lee", "table") == set() and views_found(h, "lee", "harbour") == {"planned"}
    assert "table" not in h.db.records.get("View/planned")["words"]


def test_a_view_being_revised_is_found_by_the_words_it_was_released_with_and_not_by_its_widgets(organization):  # noqa: F811
    h = organization
    lee, kai = M(h, "lee"), M(h, "kai")
    reviewed(h, lee, kai)
    ours = {**LEADS, "id": "ours", "roles": []}
    h.save_view(lee, json.dumps(ours))
    h.move_record(kai, "View/ours", "released")
    h.move_record(lee, "View/ours", "draft", comment="To name it better")
    h.save_view(lee, json.dumps({**ours, "title": "Better"}))
    lists(h, edit=[], move=["yard-hand"])
    assert "ours" in views_found(h, "ada", "leads", as_seen=True) and "ours" not in views_found(h, "ada", "better", as_seen=True)
    assert "ours" not in views_found(h, "ada", "table", as_seen=True)
