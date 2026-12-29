"""The forms of a small overlay: the start dialog of a workflow, a step's form and a record's own form, and the API that makes
a record. The start dialog is a page of its own (``/start?workflow=<id>``), and an input that names a record
is drawn with the record picker. An input that says ``same`` offers only the records that share a field's value with the
record the work is about (a rental boat's mooring at its own harbour), and a name typed in the picker becomes the record
it names before the work starts. A list field is a box with a value a line, and a step's list of choices sends every one ticked. Walked on a small overlay made in a temporary directory from the test-only sailing school
(tests/packs/sailing-school): a Rental boat that is about to be moored, a Mooring at a harbour, and a Sailor."""

import shutil
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

import defs
from nova.hub import Hub
from nova.web.server import App, make_handler
from test_web import call, token

SRC = Path(__file__).parent / "packs" / "sailing-school"


def _type(root: Path, tid: str, label: str, *fields) -> None:
    defs.write(root / "types" / tid, {
        "id": tid, "label": label, "plural": label + "s", "scheme": "sailors", "title": "{name}",
        "field": [{"name": "name", "label": "Name", "type": "string", "required": True}, *fields]})


@pytest.fixture
def school(tmp_path, monkeypatch):
    """Ruth, who leads the school, a Rental boat, and moorings at two harbours."""
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    root = tmp_path / "saltmarsh"
    shutil.copytree(SRC, root)
    _type(root, "Rental", "Rental boat", {"name": "harbour", "label": "Harbour", "type": "string"},
          {"name": "nicknames", "label": "Nicknames", "type": "string", "list": True},
          {"name": "lengths", "label": "Lengths", "type": "decimal", "scale": 2, "list": True})
    _type(root, "Mooring", "Mooring", {"name": "harbour", "label": "Harbour", "type": "string"})
    defs.write(root / "workflows" / "sail-moor", {
        "id": "sail-moor", "title": "Moor a boat", "record": "Rental", "summary": "A boat is moored at a mooring of its harbour.",
        "input": [
            {"name": "mooring", "label": "Mooring", "type": "reference", "target": "Mooring", "same": "harbour", "of_record": False,
             "required": True},
            {"name": "helper", "label": "Helper", "type": "reference", "target": ["Sailor"], "of_record": False}],
        "start": {"to": "mooring"},
        "state": [{"id": "mooring", "label": "Mooring", "tone": "attention", "work": [{
            "id": "tie", "title": "Tie it up", "kind": "task", "persons_only": True,
            "fields": [{"name": "knots", "label": "Knots", "type": "list", "choices": ["bowline", "cleat", "hitch"]}]}]}, {"id": "moored", "label": "Moored", "terminal": True}],
        "edge": [{"id": "tied", "label": "Tied up", "from": "mooring", "to": "moored"}]})
    def lists(d):   # the scheme names its two new types, and the workflow its Start list and who takes its one exit
        d["schemes"][0]["record_types"].extend(["Rental", "Mooring"])
        d["access"]["workflows"]["sail-moor"] = {"start": ["sail-lead"], "exits": {"tied": ["sail-coach"]}}
    defs.edit(root / "pack", lists)
    h = Hub(None, pack=str(root))
    h.install(str(root))
    ruth = h.member("ruth")
    h.moor = {"Bay": h.create_record(ruth, "Mooring", {"name": "Bay mooring 1", "harbour": "Bay"})["id"],
              "Cove": h.create_record(ruth, "Mooring", {"name": "Cove mooring 1", "harbour": "Cove"})["id"]}
    h.boat = f"Rental/{h.create_record(ruth, 'Rental', {'name': 'Gull', 'harbour': 'Bay'})['id']}"
    h.sailor = f"Sailor/{h.create_record(ruth, 'Sailor', {'name': 'Ann Bell', 'number': '1'})['id']}"
    return h


@pytest.fixture
def web(school):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(App(school, dev=False)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()


def _options(page: str, name: str) -> list[str]:
    """The values of the options of the picker called ``name`` in a page."""
    import re
    picker = page.split(f'name="{name}"', 1)[1].split("</select>", 1)[0]
    return re.findall(r'<option value="([^"]+)"', picker)


def test_the_form_of_one_workflow_is_a_page_of_its_own_when_the_start_page_is_asked_for_it(school, web):
    ruth = token(school, "ruth")
    code, page = call(web, "GET", "/start?workflow=sail-moor", ruth)
    assert code == 200 and "A boat is moored at a mooring of its harbour." in page and 'name="_workflow" value="sail-moor"' in page
    assert "Create a record" not in page and "Or start a workflow" not in page          # not the list of what may be started
    # work about a record that is already there is started on that record's page, so the Start list does not carry it
    code, page = call(web, "GET", "/start", ruth)
    assert code == 200 and 'href="/start/sail-moor"' not in page and 'name="_workflow"' not in page
    code, page = call(web, "GET", f"/records/{school.boat}", ruth)
    assert code == 200 and 'href="/start/sail-moor?record=Rental%2F' in page and 'name="_workflow"' not in page


def test_a_picker_that_says_same_offers_only_the_records_of_the_work_s_own_scope(school, web):
    ruth = token(school, "ruth")
    code, page = call(web, "GET", f"/start/sail-moor?record={school.boat}", ruth)
    assert code == 200
    assert _options(page, "mooring") == [f"Mooring/{school.moor['Bay']}"]               # the Bay boat's moorings, none of the Cove's
    assert _options(page, "helper") == [school.sailor]                                  # no ``same``: every sailor
    # a boat with no harbour yet is offered all of them
    school.update_record(school.member("ruth"), school.boat, {"harbour": ""})
    code, page = call(web, "GET", f"/start/sail-moor?record={school.boat}", ruth)
    assert sorted(_options(page, "mooring")) == sorted(f"Mooring/{i}" for i in school.moor.values())


def test_a_mooring_of_another_harbour_is_refused_in_words_and_what_was_picked_stays_in_the_form(school, web):
    ruth = token(school, "ruth")
    form = {"_workflow": "sail-moor", "_record": school.boat, "_fixed": "1", "helper": school.sailor}
    code, page = call(web, "POST", "/start", ruth, form={**form, "mooring": f"Mooring/{school.moor['Cove']}"})
    said = page.split('role="alert"', 1)[1].split("</div>", 1)[0]
    assert code == 422 and ("Mooring: Cove mooring 1 is not of the same harbour as this rental boat: "
                            "choose a mooring of its own harbour") in said
    assert not school.engine.runs(record=school.boat)                                    # nothing was started
    picked = page.split('name="helper"', 1)[1].split("</select>", 1)[0]
    assert f'<option value="{school.sailor}" selected>' in picked                         # what was typed is kept
    assert f'<option value="Mooring/{school.moor["Cove"]}" selected>' in page.split('name="mooring"', 1)[1]   # the pick stays


def test_a_name_typed_in_a_picker_is_the_record_it_names_when_the_work_starts(school, web):
    ruth = token(school, "ruth")
    form = {"_workflow": "sail-moor", "_record": school.boat, "_fixed": "1", "mooring": "Bay mooring 1", "helper": "Ann Bell"}
    code, page = call(web, "POST", "/start", ruth, form=form)
    assert code == 303, page[page.find("data-modal-body"):][:600]
    (run,) = school.engine.runs(record=school.boat)
    assert run["workflow_id"] == "sail-moor"
    inputs = school.db.runs.get(run["id"])["ctx"]["input"]
    assert inputs["mooring"] == f"Mooring/{school.moor['Bay']}" and inputs["helper"] == school.sailor


def test_a_list_field_is_a_box_with_a_value_a_line_and_is_saved_as_the_list_of_its_lines(school, web):
    ruth = token(school, "ruth")
    code, page = call(web, "GET", "/records/Rental/new", ruth)
    assert code == 200 and 'name="nicknames"' in page and 'placeholder="one per line"' in page and "One per line." in page
    code, _ = call(web, "POST", "/records/Rental", ruth, form={"name": "Petrel", "nicknames": "Pet\n\nBirdie\n", "lengths": "4.5\n6"})
    assert code == 303
    made = next(r for r in school.records.search("Rental", limit=None) if r["name"] == "Petrel")
    assert made["nicknames"] == ["Pet", "Birdie"] and [str(x) for x in made["lengths"]] == ["4.50", "6.00"]
    code, page = call(web, "GET", f"/records/Rental/{made['id']}?edit=1", ruth)
    assert '>Pet\nBirdie</textarea>' in page and '>4.50\n6.00</textarea>' in page         # a value a line, a decimal as written


def test_the_api_makes_a_record_of_the_type_for_whoever_may_write_it_and_refuses_the_rest(school, web):
    code, text = call(web, "POST", "/api/records/Mooring", token(school, "ruth"), body={"name": "Bay mooring 2", "harbour": "Bay"})
    assert code in (200, 201), text
    assert any(r["name"] == "Bay mooring 2" for r in school.records.search("Mooring", limit=None))
    code, _ = call(web, "POST", "/api/records/Mooring", token(school, "gus"), body={"name": "Not made", "harbour": "Bay"})
    assert code == 403 and not any(r["name"] == "Not made" for r in school.records.search("Mooring", limit=None))


def test_a_step_s_list_of_choices_is_saved_with_every_one_ticked_not_the_last(school, web):
    gus = token(school, "gus")
    run = school.engine.start(school.member("ruth"), "sail-moor", record=school.boat,
                              inputs={"mooring": f"Mooring/{school.moor['Bay']}"})
    (item,) = school.db.items.find({"run_id": run["id"], "step_id": "tie", "status": "open"})
    assert call(web, "POST", f"/items/{item['id']}/claim", gus, form={})[0] == 303
    code, _ = call(web, "POST", f"/items/{item['id']}/complete", gus,
                   form=[("knots", "bowline"), ("knots", ""), ("knots", "cleat")])
    assert code == 303
    assert school.db.runs.get(run["id"])["ctx"]["tie"]["knots"] == ["bowline", "cleat"]
