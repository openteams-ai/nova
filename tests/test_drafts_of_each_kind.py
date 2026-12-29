"""Drafts of record types, screens, skills and gates (nova/definition_drafts.py, nova/web/draft_pages.py, issue #623): each is written,
sent and approved as a workflow's is (tests/test_definition_drafts.py), and a record type also in its form."""
import json

import pytest

from conftest import M
from nova import definitions, gates, remarks, schema
from nova.definition_drafts import DRAFTED
from nova.definition_records import type_of
from nova.groups import HUB
from nova.hub import Denied, Hub, Invalid
from test_core_is_neutral import yard  # noqa: F401  (the boatyard: una and finn own policy; bo and mel do not)
from test_definition_drafts import pages  # noqa: F401
from test_definition_records import says
from test_web import _BuilderForm

# one of each kind, and what is changed in it
NEW = {
    "type": ({"id": "Mooring", "label": "Mooring", "scheme": "yardwork", "title": "{name}", "field": [{"name": "name", "type": "string", "required": True}]},
             {"label": "Buoy"}),
    "screen": ({"id": "job-desk", "title": "Job desk", "tab": [{"label": "Job", "fields": ["what"]}]}, {"title": "Job card"}),
    "skill": ({"id": "tide-note", "title": "Write a tide note", "instructions": "Say when it is high water.",
               "output": [{"name": "note", "type": "text", "required": True}]}, {"title": "Write the tide note"}),
    "gate": ({"id": "says-what", "title": "It says what to do", "about": "record", "types": ["Job"], "must": "record.what != null",
              "message": "Say what to do first."}, {"title": "It says what is to be done"}),
}
AT = {kind: f"/define/{Hub.PAGES[kind][0]}" for kind in NEW}


def approved(hub, kind, doc):
    n = hub.propose(kind, M(hub, "una"), json.dumps(doc))["version"]
    hub.approve(M(hub, "finn"), kind, doc["id"], n)


def called(d) -> str:
    return getattr(d, "label", None) or d.title


def row(hub, kind, did, n):
    return hub.db[hub.KINDS[kind][0]].get(f"{did}@{n}")


def moored(hub):
    return hub.db.type_versions.find_one({"type_id": "Mooring", "status": "active"})


def test_drafts_are_kept_of_every_kind_written_on_these_pages():
    assert set(DRAFTED) == {"workflow", *NEW}


@pytest.mark.parametrize("kind", NEW)
def test_one_of_each_kind_changes_nothing_until_it_is_sent_and_approved(yard, kind):  # noqa: F811
    hub, _ = yard
    (doc, change), bo = NEW[kind], M(hub, "bo")
    approved(hub, kind, doc)
    ref, was = f"{type_of(kind)}/{doc['id']}", called(hub._def_get(kind, doc["id"]))
    n = hub.keep_draft(bo, kind, json.dumps({**doc, **change}), "clearer")["version"]
    assert n == 2 and called(hub._def_get(kind, doc["id"])) == was and says(hub, ref)[:3] == ("in-force", 1, None)
    with pytest.raises(Invalid, match="only a proposed version can be approved"):
        hub.approve(M(hub, "una"), kind, doc["id"], n)
    hub.send_draft(bo, kind, doc["id"], n)
    assert says(hub, ref)[:3] == ("review", 1, n)
    hub.approve(M(hub, "una"), kind, doc["id"], n)
    assert called(hub._def_get(kind, doc["id"])) == next(iter(change.values())) and says(hub, ref)[:3] == ("in-force", n, None)


@pytest.mark.parametrize("kind", NEW)
def test_what_is_wrong_with_one_stops_it_being_sent(yard, kind):  # noqa: F811
    hub, _ = yard
    bo, bad = M(hub, "bo"), {"id": NEW[kind][0]["id"], "nonsense": [{"x": 1}]}
    n = hub.keep_draft(bo, kind, json.dumps(bad))["version"]
    with pytest.raises(Invalid, match="has problems") as e:
        hub.send_draft(bo, kind, bad["id"], n)
    assert e.value.problems and row(hub, kind, bad["id"], n)["status"] == "draft"


def test_a_shape_nobody_thought_of_is_said_in_words(yard, monkeypatch):  # noqa: F811
    hub, _ = yard
    n = hub.keep_draft(M(hub, "bo"), "screen", json.dumps(NEW["screen"][0]))["version"]

    def odd(*a, **k):
        raise KeyError("tab")
    monkeypatch.setattr(hub, "check_definition", odd)
    with pytest.raises(Invalid, match="the screen has problems") as e:
        hub.send_draft(M(hub, "bo"), "screen", "job-desk", n)
    assert "not shaped as expected" in e.value.problems[0]


def test_a_type_is_not_sent_under_a_name_another_one_had(yard, monkeypatch):  # noqa: F811
    hub, _ = yard
    n = hub.keep_draft(M(hub, "bo"), "type", json.dumps(NEW["type"][0]))["version"]
    monkeypatch.setattr(hub, "type_renames", lambda: {"Mooring": "Job"})
    with pytest.raises(Invalid, match="under a name another one had"):
        hub.send_draft(M(hub, "bo"), "type", "Mooring", n)


def test_none_is_kept_under_an_id_of_novas_own(yard):  # noqa: F811
    hub, _ = yard
    for kind, did in (("type", "WorkflowDefinition"), ("type", "New"), ("type", "Two words"), ("gate", next(iter(gates.stock()))), ("skill", "Tides")):
        with pytest.raises(Invalid, match="a draft is kept once it has an id"):
            hub.keep_draft(M(hub, "bo"), kind, json.dumps({"id": did}))
    agent = {"id": "desk-agent", "kind": "agent", "name": "Desk agent", "status": "active", "profile": {"skills": ["tide-note"]}}
    with pytest.raises(Denied, match="does not propose a change to it"):   # nor of what the writer may not write at all
        hub.keep_draft(agent, "skill", json.dumps(NEW["skill"][0]))


# ------------------------------------------------------------------------------------------ what a module added to a type
def test_what_a_module_added_is_put_back_when_it_is_sent(yard):  # noqa: F811
    hub, _ = yard
    approved(hub, "type", NEW["type"][0])
    whole = definitions.extend(moored(hub)["source"], "quay", {"field": [{"name": "depth", "type": "string"}]})
    with hub._definitions_change():
        hub._put_version(HUB, "type", "Mooring", whole, "Added to by a module", "", None, "type.extended")
    own, bo = remarks.raw(schema.own_text(moored(hub)["source"])), M(hub, "bo")
    n = hub.keep_draft(bo, "type", json.dumps({**own, "label": "Buoy"}))["version"]
    assert "depth" not in row(hub, "type", "Mooring", n)["source"]   # it is the organization's text that is written
    hub.send_draft(bo, "type", "Mooring", n)
    hub.approve(M(hub, "una"), "type", "Mooring", n)
    assert hub.record_type("Mooring").label == "Buoy" and "depth" in [f["name"] for f in hub.record_type("Mooring").fields]
    theirs = remarks.raw(moored(hub)["source"])
    for f in theirs["field"]:
        if f["name"] == "depth":
            f["label"] = "Ours"
    n = hub.keep_draft(bo, "type", json.dumps(theirs))["version"]
    with pytest.raises(Invalid, match="would change what a module added"):
        hub.send_draft(bo, "type", "Mooring", n)


# ------------------------------------------------------------------------------------------ on the pages
@pytest.mark.parametrize("kind", NEW)
def test_the_editor_keeps_it_and_its_page_sends_it(yard, pages, kind):  # noqa: F811
    hub, _ = yard
    (doc, change), at = NEW[kind], AT[kind]
    approved(hub, kind, doc)
    page, plain = f"{at}/{doc['id']}", "?as=json" if kind == "type" else ""
    assert 'name="keep"' in pages("bo", f"{page}/edit{plain}")[2]
    assert pages("bo", f"{at}/propose", source=json.dumps({**doc, **change}), keep="1", note="")[:2] == (303, f"{page}#v2")
    said = next(iter(change.values()))
    mine, theirs, other = (pages(who, f"{page}/edit{plain}")[2] for who in ("bo", "una", "mel"))
    assert "This is your draft, version 2" in mine and said in mine and "your draft" not in theirs and said not in theirs + other
    mine, theirs, other = (pages(who, page)[2] for who in ("bo", "una", "mel"))
    assert f"{page}/2/send" in mine and f"{page}/2/drop" in theirs and "/2/send" not in theirs and "/2/" not in other
    assert 'id="drafts"' in pages("mel", at)[2]
    assert pages("bo", f"{page}/2/send", note="A clearer name")[0] == 303
    assert "Approve and sign" in pages("una", page)[2] and 'id="drafts"' not in pages("mel", at)[2]


@pytest.mark.parametrize("kind", NEW)
def test_where_a_draft_is_all_there_is_whoever_opens_it_begins_from_it(yard, pages, kind):  # noqa: F811
    hub, _ = yard
    (doc, change), at = NEW[kind], AT[kind]
    hub.keep_draft(M(hub, "una"), kind, json.dumps({**doc, **change}))
    editor = pages("finn", f"{at}/{doc['id']}/edit{'?as=json' if kind == 'type' else ''}")[2]
    assert 'name="begun_from" value="1"' in editor and next(iter(change.values())) in editor
    assert pages("finn", f"{at}/propose", source=json.dumps(doc), note="x", begun_from="1")[0] == 303
    with pytest.raises(Denied, match="you proposed a change this one builds on"):
        hub.approve(M(hub, "una"), kind, doc["id"], 2)


def test_a_draft_begun_from_somebody_elses_says_so_through_every_page_of_the_type(yard, pages):  # noqa: F811
    hub, _ = yard
    doc = NEW["type"][0]
    approved(hub, "type", doc)
    hub.keep_draft(M(hub, "finn"), "type", json.dumps({**doc, "label": "Buoy"}))
    form = pages("una", "/define/types/Mooring/edit?draft=2")[2]
    assert "Buoy" in form and "neither of you is the second person" in form
    sent = [(k, v) for k, v in _BuilderForm(form).pairs if k != "op"] + [("begun_from", "2")]
    assert 'name="begun_from" value="2" form="type-builder"' in form   # outside the form, so said again above
    preview = pages.post("una", "/define/types/build", [*sent, ("op", "preview")])[2]
    assert 'name="begun_from" value="2"' in preview.split('id="type-draft"')[1].split("</form>")[0] and "Keep as a draft" in preview
    text = pages.post("una", "/define/types/build", [*sent, ("op", "json")])[2]
    assert 'name="begun_from" value="2"' in text
    code, where, _ = pages.post("una", "/define/types/build", [*sent, ("op", "propose"), ("note", "x")])
    assert (code, where) == (303, "/define/types/Mooring#v3") and row(hub, "type", "Mooring", 3)["based_on"] == 2
    with pytest.raises(Denied, match="you proposed a change this one builds on"):
        hub.approve(M(hub, "finn"), "type", "Mooring", 3)


def test_the_form_of_a_type_keeps_what_is_not_finished(yard, pages):  # noqa: F811
    hub, _ = yard
    approved(hub, "type", NEW["type"][0])
    form = _BuilderForm(pages("bo", "/define/types/Mooring/edit")[2]).pairs
    half = [(k, "" if k == "t.title" else "Buoy" if k == "t.label" else v) for k, v in form if k != "op"]
    assert pages.post("bo", "/define/types/build", [*half, ("op", "keep")])[:2] == (303, "/define/types/Mooring#v2")
    again = pages("bo", "/define/types/Mooring/edit")[2]
    assert "This is your draft, version 2" in again and dict(_BuilderForm(again).pairs)["t.label"] == "Buoy"
    assert hub.record_type("Mooring").label == "Mooring"


def test_the_form_of_a_gate_keeps_and_opens_a_draft(yard, pages):  # noqa: F811
    hub, _ = yard
    doc, page = NEW["gate"][0], "/define/gates/says-what"
    approved(hub, "gate", doc)
    controls = {"did": doc["id"], "title": "It says what is to be done", "about": "record", "types": "Job", "must": "", "message": doc["message"]}
    assert pages("bo", "/define/gates/propose", **controls, keep="1", note="")[:2] == (303, f"{page}#v2")   # without what has to hold
    form = pages("bo", f"{page}/edit")[2]
    assert "This is your draft, version 2" in form and 'value="It says what is to be done"' in form and doc["must"] not in form
    assert pages("bo", "/define/gates/propose", **{**controls, "must": doc["must"]}, note="Clearer")[0] == 303
    assert row(hub, "gate", "says-what", 2)["status"] == "proposed" and row(hub, "gate", "says-what", 3) is None
    hub.keep_draft(M(hub, "finn"), "gate", json.dumps({**doc, "title": "Say what to do"}))
    theirs = pages("una", f"{page}/edit?draft=3")[2]
    assert 'name="begun_from" value="3"' in theirs and "Say what to do" in theirs and "?as=json&amp;draft=3" in theirs


def test_a_draft_names_a_type_only_when_nothing_else_does(yard, pages):  # noqa: F811
    hub, _ = yard
    hub.propose("type", M(hub, "una"), json.dumps(NEW["type"][0]))
    hub.keep_draft(M(hub, "bo"), "type", json.dumps({**NEW["type"][0], "label": "Buoy"}))
    assert "<h1>Mooring" in pages("mel", "/define/types/Mooring")[2]
    editor = pages("mel", "/define/types/Mooring/edit?as=json")[2]
    assert "Buoy" not in editor and "Mooring" in editor
