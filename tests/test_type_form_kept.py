"""The record type form says where the type's records are kept and which fields name one: what a new type starts with, that a type
left as it is shown keeps its text, and that a type made so has records at once in a space."""

import pytest

from nova import remarks
from nova.web import definitions_kept
from nova.web.definitions_pages import _many, _one

from conftest import M, tree_org
from specs import approve, picking
from test_permission_spec_link import written
from test_web import _BuilderForm, _textarea, call, server, token  # noqa: F401 (server: a fixture)

FIELDS = [{"name": "size", "type": "number"}, {"name": "customer"}, {"name": "site"}]
BOTH = {"id": "Callout", "label": "Callout", "plural": "Callouts", "key": "CALL", "owner": ["Space", "DocumentFolder"], "title": "{customer}, {site}",
        "field": FIELDS}


class kept:
    name_new = staticmethod(definitions_kept.name_new)

    @staticmethod
    def read_kept(form, doc, parent, spaces):
        definitions_kept.read_kept(form, doc, parent, spaces, _one, _many)


def test_a_control_left_as_shown_changes_nothing_and_a_changed_one_is_written():
    shown = {"t.kept": ["record"], "t.kept_was": ["record"], "t.owner": ["Space", "DocumentFolder"], "t.title_shown": ["1"],
             "t.title": ["customer", "site"], "t.kept_for": [""]}
    doc = dict(BOTH)
    kept.read_kept(shown, doc, None, ["Space"])
    assert doc == BOTH
    kept.read_kept({**shown, "t.kept": ["space"], "t.title": ["site"]}, doc, None, ["Space"])
    assert doc["owner"] == "Space" and doc["title"] == "{site}"
    kept.read_kept({**shown, "t.kept": ["none"], "t.title": []}, doc, None, ["Space"])
    assert "owner" not in doc and "title" not in doc
    kept.read_kept({**shown, "t.kept": ["record"], "t.owner": []}, doc, None, ["Space"])
    assert doc["owner"] == []   # none picked yet: the type's check asks for one
    worded = {**BOTH, "title": "{customer}: {site}"}
    kept.read_kept({"t.kept": ["record"], "t.owner": ["Space", "DocumentFolder"]}, worded, None, ["Space"])   # no control for this title
    assert worded["title"] == "{customer}: {site}"


def test_a_type_kept_in_one_kind_of_space_reads_as_a_space_and_stays_as_written():
    doc = {"owner": "Space"}
    kept.read_kept({"t.kept": ["space"], "t.kept_was": ["space"], "t.kept_for": [""]}, doc, None, ["Space", "Notebook"])
    assert doc == {"owner": "Space"}


def test_a_new_type_is_named_by_its_first_text_field():
    doc = {"label": "Deal", "field": FIELDS}
    kept.name_new(doc, None)
    assert doc["title"] == "{customer}" and doc["key"] == "DEAL"
    under = {"label": "Deal", "extends": "Page", "field": FIELDS}
    kept.name_new(under, None)
    assert "title" not in under


@pytest.mark.parametrize("label, more, taken, key", [
    ("Deal", {}, (), "DEAL"), ("Engagement", {}, (), None), ("Site note", {}, (), None), ("Deal", {"key": "SALE"}, (), "SALE"), ("Deal", {}, ("DEAL",), None)])
def test_a_new_type_with_a_short_name_is_keyed_by_the_whole_of_it(label, more, taken, key):
    doc = {"label": label, "field": FIELDS, **more}
    definitions_kept.name_new(doc, None, taken)
    assert doc.get("key") == key


def _post(server, who, form, op):
    return call(server, "POST", "/define/types/build", who, form=form + [("op", op)])[1]


def _source(page):
    return remarks.loads(_textarea(page, "source"))


def _filled(page, **values):
    pairs = _BuilderForm(page).pairs
    return [(k, v) for k, v in pairs if k not in values] + [(k, x) for k, v in values.items() for x in ([v] if isinstance(v, str) else v)]


def test_a_type_made_on_the_form_without_touching_either_has_records_in_a_space(hub, server):
    tree_org(hub)
    rana = token(hub, "rana")
    page = call(server, "GET", "/define/types/new", rana)[1]
    for words in ("Kept in", "A space", "Another record", "No place: it is part of Setup", "Named by",
                  "Left alone, a record is called by its first text field."):
        assert words in page, words
    page = _post(server, rana, _filled(page, **{"t.label": "Deal"}), "add-field")
    out = _source(_post(server, rana, _filled(page, **{"f.0.name": "customer"}), "json"))
    assert out["owner"] == ["Space", "Notebook"] and out["title"] == "{customer}"
    proposed = hub.propose("type", M(hub, "rana"), remarks.dumps(out), "")
    hub.approve(M(hub, "amara"), "type", "Deal", proposed["version"])
    assert "Deal" in hub.kept_in_spaces()   # a space offers it
    # who may make one is a permission specification's line, as for any type that names no scheme
    everyone = {a: ["everyone"] for a in ("view", "create", "edit", "move", "delete")}
    spec = written(hub, rows=[{"types": ["Deal"], "comment": "view", **everyone}])
    approve(hub, spec, by="rana")
    room = hub.create_record(M(hub, "rana"), "Space", {"name": "Sales", **picking(hub, {"permission_specification": {"reference": spec}})})
    rec = hub.create_record(M(hub, "rana"), "Deal", {"customer": "Sarah Martin", "owned_by": {"reference": f"Space/{room['id']}"}})
    assert hub.title(rec) == "Sarah Martin"


def test_the_form_reads_a_type_kept_in_both_and_sends_it_back_as_written(hub, server):
    tree_org(hub)
    rana = token(hub, "rana")
    proposed = hub.propose("type", M(hub, "rana"), remarks.dumps(BOTH), "")
    hub.approve(M(hub, "amara"), "type", "Callout", proposed["version"])
    page = call(server, "GET", "/define/types/Callout/edit", rana)[1]
    form = _BuilderForm(page).pairs
    assert ("t.kept", "record") in form and [v for k, v in form if k == "t.owner"] == BOTH["owner"]
    assert [v for k, v in form if k == "t.title"] == ["customer", "site"]
    assert "A callout is called by its customer and its site." in page
    out = _source(_post(server, rana, form, "json"))
    assert out["owner"] == BOTH["owner"] and out["title"] == BOTH["title"]
    assert "choose which records, under Kept in" in _post(server, rana, _filled(page, **{"t.owner": []}), "check")
    other = _textarea(_post(server, rana, form, "json"), "source").replace("{customer}, {site}", "{customer} at {site}")
    worded = call(server, "POST", "/define/types/build", rana, form=[("source", other), ("did", "Callout"), ("op", "form")])[1]
    assert "other words in it" in worded and 'name="t.title"' not in worded
    assert _source(_post(server, rana, _BuilderForm(worded).pairs, "json"))["title"] == "{customer} at {site}"


def test_a_type_based_on_another_shows_what_it_takes_from_it(hub, server):
    tree_org(hub)
    rana = token(hub, "rana")
    proposed = hub.propose("type", M(hub, "rana"), remarks.dumps(BOTH), "")
    hub.approve(M(hub, "amara"), "type", "Callout", proposed["version"])
    page = call(server, "GET", "/define/types/new", rana)[1]
    page = _post(server, rana, _filled(page, **{"t.label": "Site visit", "t.extends": "Callout"}), "check")
    out = _source(_post(server, rana, _BuilderForm(page).pairs, "json"))
    assert "owner" not in out and "title" not in out
    assert "As Callout has it: in Space or Document folder" in page and "As Callout has it: a site visit is called by" in page
