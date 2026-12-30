"""Small things a person setting up an organization reads: an approval leads back to the page it was made on, an empty list says how the
first is made, and a workflow says what it is about by that type's name."""
import dataclasses
import re

from conftest import kept_by_schemes, M
from test_access_tabs import _app, _get, _post
from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)


def test_lists_several_types_share_are_approved_back_onto_the_type_they_were_read_on(yard, monkeypatch):  # noqa: F811
    kept_by_schemes(yard[0], monkeypatch)
    hub, _ = yard
    app, tab = _app(hub), "/define/types/Vessel/access"
    hub.propose_access(M(hub, "una"), ("scheme", "berths"), {"edit": ["yard-lead"]})
    row = next(r for r in hub.policy_waiting("access"))
    assert not hub.policy_href(row).startswith(tab)   # the change is of the lists, which another type is read by
    form = next(f for f in re.findall(r"<form.*?</form>", _get(app, "finn", tab)[2].decode(), re.S) if "/settings/policy/approve" in f)
    sent = re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)"', form)
    code, headers, _ = _post(app, "finn", "/settings/policy/approve", sent)
    assert code == 303 and headers["Location"] == tab + "?done=approved"
    assert "It is in force now." in _get(app, "finn", tab + "?done=approved")[2].decode()


def test_an_empty_list_of_definitions_says_how_the_first_is_made(yard):  # noqa: F811
    app = _app(yard[0])
    page = _get(app, "una", "/records/ScreenDefinition")[2].decode().split("<main", 1)[1]
    assert "No screens yet. Use New screen to add the first." in page and "<table" not in page
    page = _get(app, "una", "/records/TypeDefinition")[2].decode().split("<main", 1)[1]
    assert "yet. Use New record type" not in page and "<table" in page


def test_a_workflow_is_about_a_type_by_its_name(yard):  # noqa: F811
    hub, _ = yard
    wf = hub.workflow("yard-job")[0]
    label = hub.record_type(wf.record).label
    assert label != wf.record
    page = _get(_app(hub), "una", f"/workflows/{wf.id}")[2].decode()
    assert f"<dt>About</dt><dd>{label}</dd>" in page


def test_the_workflow_editor_names_the_type_a_workflow_is_about_when_it_stands_for_the_kinds_under_it(yard, monkeypatch):  # noqa: F811
    hub, _ = yard
    types, una = hub.record_types(), M(hub, "una")
    assert _app(hub)._catalog(una, "yard-job")["said"] == {}   # the list of types has it
    kinds = {**types, "Job": dataclasses.replace(types["Job"], abstract=True)}
    monkeypatch.setattr(hub, "record_types", lambda: kinds)
    assert _app(hub)._catalog(una, "yard-job")["said"] == {"Job": "a yard job"}
