"""Where a choice came from (#787, ``nova/origins.py``): a list says which module brought it, "changed here" where the organization says
something else now, and nothing for what the organization made and what is Nova's own. Here the words and the pages; the lists as a person
uses them are in tests/test_from_module_in_browser.py. On the workshop with document control installed."""
import html
import json
import re
from pathlib import Path

import pytest

from conftest import M, dms_org
from tasks_yard import a_yard
from nova import remarks, state_moves
from nova.web.picker import Choice, mark, option
from nova.web.server import App
from test_module_added_pages import _get
from test_permission_pages import at, draft

FROM = '<span class="from"><span class="visually-hidden">, from </span>{}</span>'


@pytest.fixture
def dms(hub):
    dms_org(hub)
    return hub


def change(hub, kind: str, did: str, **says) -> None:
    """The organization says something else of a definition: proposed by one policy owner, approved by another."""
    said = json.dumps({**remarks.raw(hub._active_row(kind, did)["source"]), **says})
    row = hub._propose_again(M(hub, "rana"), kind, said, "ours")
    if kind == "workflow":
        stored = hub.db.workflow_versions.get(f"{did}@{row['version']}")
        if state_moves.of_version(hub, did, hub.workflow_of(stored)[0]):   # records follow it: they are left as they are
            state_moves.say_for_version(hub, M(hub, "rana"), did, row["version"], False, {})
    approve = hub.approve_workflow if kind == "workflow" else lambda m, *a: hub.approve(m, kind, *a)
    approve(M(hub, "amara"), did, row["version"])


def page(hub, path: str, who: str = "rana") -> str:
    return App(hub, dev=False).handle("GET", path, _get.__globals__["_at"](hub, who), b"")[2].decode()


def test_the_words_are_the_modules_name_and_nothing_for_the_organizations_own(dms):
    assert dms.origin("type", "Document") == "Document control"
    assert dms.origin("workflow", "dms-document") == "Document control"
    assert dms.origin("skill", "dms-template-values") == "Document control"
    assert dms.origin("gate", "dms-has-file") == "Document control"
    assert dms.origin("view", "dms-training") == "Document control"
    assert dms.origin("type", "Visit") == ""                  # the organization's own
    assert dms.origin("type", "Page") == ""                   # Nova's own
    assert dms.origin("workflow", "no-such-workflow") == ""
    assert dms.origin("type", "Space") == "Spaces"


def test_what_the_organization_changed_says_so(dms):
    change(dms, "type", "Document", summary="Our own words.")
    change(dms, "workflow", "dms-document", title="Our documents")
    assert dms.origin("type", "Document") == "Document control, changed here"
    assert dms.origin("workflow", "dms-document") == "Document control, changed here"
    assert dms.origin("type", "Template") == "Document control"      # one change says nothing of another


def test_a_view_changed_here_says_so(dms):
    ref = dms.view_ref("dms-training")
    dms.update_record(M(dms, "rana"), ref, {"summary": "Who has read what"})
    with dms.definitions_read_once():
        assert dms.origin("view", "dms-training") == "Document control, changed here"
        assert dms.origin("view", "dms-documents") == "Document control"


def test_an_actions_module_is_its_label_and_none_of_its_name(dms):
    actions = {a["id"]: a for a in App(dms)._action_catalog()}
    brought = [a for a in actions.values() if a["from"] == "Document control"]
    assert brought and not [a for a in actions.values() if "module" in a]
    assert actions["message.send"]["from"] == ""


def test_a_long_list_reads_what_a_short_one_does(dms, monkeypatch):
    reads = []
    table = dms.db.type_versions
    monkeypatch.setattr(type(table), "find", (lambda real: lambda self, *a, **k: (reads.append(self), real(self, *a, **k))[1])(type(table).find))
    dms._defs_reset()
    dms.origin("type", "Document")
    first = len(reads)
    for tid in dms.record_types():
        dms.origin("type", tid)
    reads_of_types = len(reads)
    reads.clear()
    for _ in range(200):
        dms.origin("type", "Document")
    assert first >= 1 and not reads, (first, reads_of_types)


def test_without_the_script_a_choice_says_its_module_in_brackets():
    drawn = option(Choice("Document", "Document", origin="Documents"))
    assert drawn == '<option value="Document" data-from="Documents">Document (from Documents)</option>'
    assert option(Choice("Visit", "Visit")) == '<option value="Visit">Visit</option>'
    assert option(Choice("a", "A", off="already in", origin="Law & co")).endswith(">A (already in) (from Law &amp; co)</option>")
    assert mark("") == "" and mark("Documents") == FROM.format("Documents")


def test_the_types_a_record_specification_offers_say_their_modules(dms):
    said = page(dms, "/records/RecordSpecification/standard")
    assert f"<b>Controlled document</b>{FROM.format("Document control")}" in said
    assert "<span><b>Note</b></span></span>" in said   # the organization's own: nothing beside its name
    change(dms, "type", "Document", summary="Our own words.")
    assert f"<b>Controlled document</b>{FROM.format("Document control, changed here")}" in page(dms, "/records/RecordSpecification/standard")


def test_the_types_of_an_action_and_of_a_new_screen(dms):
    for path in ("/actions/new", "/define/screens/new?as=form"):
        said = page(dms, path)
        assert re.search(r'<option value="Document" [^>]*data-from="Document control">Controlled document \(from Document control\)</option>', said), path
        assert re.search(r'<option value="Visit"(?: data-line="[^"]*")?>Visit</option>', said), path


def test_the_list_in_setup_says_each_definitions_module(dms):
    said = page(dms, "/records/TypeDefinition")
    assert re.search(r'>Controlled document</a>' + re.escape(FROM.format("Document control")), said)
    assert re.search(r'>Visit</a>(?!<span class="from")', said)


def test_a_definitions_page_says_which_module_it_is_from_and_links_to_it(dms):
    said = page(dms, "/define/types/Document")
    assert re.search(r'<p class="muted came-from">From the <a href="/records/[A-Za-z]+/dms">Document control</a> module</p>', said)
    assert "came-from" not in page(dms, "/define/types/Visit")
    change(dms, "type", "Document", summary="Our own words.")
    said = page(dms, "/define/types/Document")
    assert 'Document control</a> module, <a href="#default">changed here</a></p>' in said and 'id="default"' in said
    # someone with no say over definitions is told it was changed, with no link to what they are not offered
    said = page(dms, "/define/types/Document", "liam")
    assert "module, changed here</p>" in html.unescape(said) or "came-from" not in said
    assert 'href="#default"' not in said


def test_every_list_of_the_workflow_editor_says_it_for_the_modules_the_changed_and_the_own(dms):
    app, me = App(dms, dev=False), M(dms, "rana")
    said = app._catalog(me, "dms-document")
    types = {t["id"]: t["from"] for t in app._workflow_types(me)}
    assert (types["Document"], types["Visit"]) == ("Document control", "")
    assert said["skills"]["dms-template-values"]["from"] == "Document control"
    assert {r["from"] for r in said["roles"]} == {""}   # the groups here are ones the organization made itself
    gates = {g["id"]: g["from"] for g in app.gate_catalog(me, "dms-document")["list"]}
    assert gates["dms-has-file"] == "Document control" and "" in gates.values()
    change(dms, "type", "Document", summary="Our own words.")
    assert {t["id"]: t["from"] for t in app._workflow_types(me)}["Document"] == "Document control, changed here"


def test_the_view_editors_lists_say_it(dms):
    said = App(dms, dev=False)._dashboard_catalog(M(dms, "rana"))
    types, flows = ({x["id"]: x.get("from", "") for x in said[k]} for k in ("types", "workflows"))
    assert (types["Document"], types["Visit"]) == ("Document control", "")
    assert flows["dms-document"] == "Document control" and "" in flows.values()
    assert {r["from"] for r in said["roles"]} == {""}


def test_a_record_and_a_permission_specification_say_it(dms):
    assert 'data-from="Document control"' in page(dms, "/records/RecordSpecification/new")
    said = page(dms, "/records/WorkflowSpecification/standard")
    assert f"<b>Control a document</b>{FROM.format('Document control')}" in said   # the workflow of a type
    said = page(dms, at(draft(dms)))
    rows = re.findall(r'data-pick-row="([^"]*)"[^>]*?( data-from="[^"]*")?><input', said)
    got = {name: by for name, by in rows}
    assert any(by == ' data-from="Document control"' for by in got.values()), got
    assert any(not by for by in got.values()), got


def test_a_new_one_says_it(dms):
    said = page(dms, "/start")
    assert f"<b>Controlled document</b>{FROM.format('Document control')}" in said
    assert re.search(r"<b>Note</b>(?!<span class=\"from\")", said)


def test_a_field_a_module_added_says_it_on_the_types_page(tmp_path_factory, monkeypatch):
    yard = a_yard(tmp_path_factory, monkeypatch)
    said = {f["name"]: yard.field_origin("Space", f["name"]) for f in yard.record_types()["Space"].fields}
    assert (said["code"], said["name"]) == ("Tasks", ""), said
    assert FROM.format("Tasks") in page(yard, "/define/types/Space", "una")


def test_no_core_or_module_file_names_a_module_to_say_it():
    core = Path(__file__).resolve().parents[1] / "nova"
    for path in [core / "origins.py", core / "web" / "picker.py"]:
        words = path.read_text()
        assert not [m for m in ("dms", "Document control", "tasks", "parties") if re.search(rf"\b{m}\b", words)], path


def test_a_group_that_came_with_a_module_says_it(tmp_path_factory, monkeypatch):
    yard = a_yard(tmp_path_factory, monkeypatch)
    yard.approve_module_code(M(yard, "finn"), "dms")
    yard.install_module(M(yard, "una"), "dms")
    said = {r["id"]: r["from"] for r in App(yard, dev=False)._dashboard_catalog(M(yard, "una"))["roles"]}
    assert (said["document-author"], said["document-controller"], said["yard-lead"]) == ("Document control", "Document control", "")
