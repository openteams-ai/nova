"""The editor of a Python block and what its page says of the record it takes (``nova/web/block_editor.py``, #597). What the
type checker would answer is written here; mypy's own judgement is in tests/test_typecheck_mypy.py."""
import html
import json
import re
import subprocess
from pathlib import Path

import pytest
from conftest import M
from test_action_pages import SHELF, call_json, cupboard, get, post
from test_block_takes_record import KEPT, block, boat, put_block, yard  # noqa: F401 - the boatyard with an Errand

from nova import protocols, remarks, typecheck
from nova.web.server import App

CODE = 'class Record(Protocol):\n    what: str\n    asked: date | None\n\ndef run(record: Record, input):\n    return {"message": record.what + 1}\n'
FORM = {"id": "due-line", "title": "Due line", "summary": "", "input": "[]", "output": '[{"name": "message", "type": "string"}]', "code": CODE,
        "base": "", "note": "first"}
SAID = "code: line 6: `+` can't take a text and a whole number"


@pytest.fixture(autouse=True)
def checker(monkeypatch):
    def answer(folder):
        lines = (Path(folder) / "block.py").read_text().split("\n")
        said = [f'block.py:{n}: error: Unsupported operand types for + ("str" and "int")  [operator]' for n, x in enumerate(lines, 1) if "what + 1" in x]
        return subprocess.CompletedProcess([], 1 if said else 0, "\n".join(said), "")
    monkeypatch.setattr(typecheck, "installed", lambda: True)
    monkeypatch.setattr(typecheck, "_run", answer)
    typecheck._asked.cache_clear()
    yield
    typecheck._asked.cache_clear()


def shown(page):
    """The form's fields as the page holds them."""
    areas = {n: html.unescape(v) for n, v in re.findall(r'<textarea name="(\w+)"[^>]*>(.*?)</textarea>', page, re.S)}
    return areas | {n: html.unescape(v) for n, v in re.findall(r'<input(?: type="hidden")? name="(\w+)" value="([^"]*)"', page)}


def test_check_names_the_line_and_a_refused_proposal_keeps_what_was_written(boat):  # noqa: F811
    app = App(boat, dev=True)
    got = call_json(app, boat, "una", "/api/blocks/check", FORM)[1]
    assert got == {"ok": False, "problems": [SAID], "marks": [{"line": 6, "message": SAID}], "note": ""}
    code, _, page = post(app, boat, "una", "/blocks/propose", FORM)
    assert code == 200 and "line 6: `+` can&#x27;t take" in page.decode() and shown(page.decode())["code"] == CODE
    assert not boat.block_versions("due-line")
    good = {**FORM, "code": CODE.replace(" + 1", "")}
    assert call_json(app, boat, "una", "/api/blocks/check", good)[1] == {"ok": True, "problems": [], "marks": [], "note": ""}
    assert post(app, boat, "una", "/blocks/propose", good)[1]["Location"] == "/blocks/due-line#v1"


def test_what_the_editor_shows_sent_back_unchanged_is_the_same_block(boat):  # noqa: F811
    first = json.loads(block(remark="kept", input=[{"name": "n", "type": "number", "remark": "why"}]))
    put_block(boat, json.dumps(first))
    app = App(boat, dev=True)
    form = shown(get(app, boat, "una", "/blocks/due-line/edit")[1])
    assert post(app, boat, "una", "/blocks/propose", {**form, "note": "again"})[0] in (302, 303)
    second = json.loads(boat.block_versions("due-line")[0]["source"])
    assert boat.block_versions("due-line")[0]["version"] == 2
    assert remarks.raw(json.dumps(second)) == remarks.raw(json.dumps(first))   # its remarks too


def test_a_block_with_no_code_is_still_written_as_json(boat):  # noqa: F811
    page = get(App(boat, dev=True), boat, "una", "/blocks/new?runtime=prompt")[1]
    assert 'id="bk-source"' in page and 'id="bk-code"' not in page


def test_the_page_lists_the_types_that_fit_and_what_the_others_lack(boat):  # noqa: F811
    put_block(boat, block())
    page = get(App(boat, dev=True), boat, "una", "/blocks/due-line")[1]
    fits = page.split("<p>Fits: ", 1)[1].split("</p>", 1)[0]
    assert {"Errand", "Yard job"} == set(re.findall(r">([^<]+)</a>", fits))
    lacks = page.split('class="bk-lacks">', 1)[1].split("</ul>", 1)[0]
    assert "Vessel</a></b>: a vessel has no field &#x27;what&#x27; that you may read; a vessel has no field &#x27;asked&#x27;" in lacks


@pytest.mark.usefixtures("field_lists_of_old")
def test_the_page_names_a_type_in_force_and_tells_nobody_of_a_field_they_may_not_read(hub):
    """jo may not read what a visit keeps apart, nor any Task or cupboard: a type is named to them by its definition, a field
    kept closer than it is not, and nothing of a record."""
    cupboard(hub)
    hub.create_record(M(hub, "amara"), "Cupboard", SHELF)
    for bid, asked in (("why-line", KEPT), ("shelf-line", "shelf_code")):
        put_block(hub, json.dumps({"id": bid, "title": "Why", "runtime": "prompt", "prompt": "Say it: {{record.%s}}" % asked,
                                   "record": [{"name": asked, "type": "string"}], "output": [{"name": "message", "type": "string"}]}), "jo", "amara")
    app = App(hub, dev=True)
    pages = {who: get(app, hub, who, "/blocks/why-line")[1] for who in ("amara", "jo")}
    assert not hub.may_read(M(hub, "jo"), "Task") and hub.may_read(M(hub, "amara"), "Task")
    assert "/define/types/Visit" in pages["amara"].split("<p>Fits: ", 1)[1].split("</p>", 1)[0]
    assert "<p>Fits: " not in pages["jo"] and f"a visit has no field &#x27;{KEPT}&#x27; that you may read" in pages["jo"]
    assert "/define/types/Task" in pages["amara"] and "/define/types/Task" in pages["jo"]
    shelf = {who: get(app, hub, who, "/blocks/shelf-line")[1] for who in ("amara", "jo")}
    assert "/define/types/Cupboard" in shelf["amara"].split("<p>Fits: ", 1)[1].split("</p>", 1)[0]
    assert "<p>Fits: " not in shelf["jo"] and "a cupboard has no field &#x27;shelf_code&#x27; that you may read" in shelf["jo"]
    assert not any(x in page for page in (pages["jo"], shelf["jo"]) for x in ("Zinnia", "Larkspur", "Shelf code"))


@pytest.mark.usefixtures("field_lists_of_old")
def test_the_fields_offered_are_those_the_person_may_name_and_code_may_be_given(hub):
    cupboard(hub)
    app, code = App(hub, dev=True), "def run(input):\n    return {}\n"
    fields = lambda who, rtype: call_json(app, hub, who, f"/api/blocks/fields?type={rtype}")   # noqa: E731
    lines = {f["name"]: f["line"] for f in fields("amara", "Visit")[1]["fields"]}
    assert lines and KEPT not in lines   # a scheme of its own: code is never given it, whoever writes it
    assert call_json(app, hub, "amara", "/api/blocks/class", {"type": "Visit", "field": KEPT, "code": code})[0] == 404
    before = fields("jo", "Cupboard")
    hub.create_record(M(hub, "amara"), "Cupboard", SHELF)
    assert fields("jo", "Cupboard") == before   # nothing of a record, and no count of them
    assert before[0] == 200 and [f["name"] for f in before[1]["fields"]] == ["what"]
    assert call_json(app, hub, "jo", "/api/blocks/class", {"type": "Cupboard", "field": "shelf_code", "code": code})[0] == 404
    assert call_json(app, hub, "jo", "/api/blocks/class", {"type": "Cupboard", "field": "what", "code": code})[0] == 200
    assert fields("jo", "Task") == fields("amara", "Task") and fields("jo", "Task")[0] == 200
    rt = hub.record_type("Visit")
    for name, line in lines.items():
        got = call_json(app, hub, "amara", "/api/blocks/class", {"type": "Visit", "field": name, "code": code})[1]
        protocol, problems = protocols.read(got["code"])
        assert problems == [] and protocol.fields[0].written == line and protocols.lacks(protocol, rt) == []


@pytest.mark.parametrize("stage", ["proposed", "retired"])
@pytest.mark.usefixtures("field_lists_of_old")
def test_a_type_not_in_force_is_offered_to_no_block(hub, stage):
    cupboard(hub, stage)
    app = App(hub, dev=True)
    assert call_json(app, hub, "jo", "/api/blocks/fields?type=Cupboard")[0] == 404
    assert call_json(app, hub, "jo", "/api/blocks/class", {"type": "Cupboard", "field": "what", "code": ""})[0] == 404
    assert 'value="Cupboard"' not in get(app, hub, "jo", "/blocks/new?runtime=python")[1]


def test_code_that_can_not_be_added_to_says_why(boat):  # noqa: F811
    ask = lambda code: call_json(App(boat, dev=True), boat, "una", "/api/blocks/class", {"type": "Job", "field": "what", "code": code})[1]  # noqa: E731
    assert ask("def run(input:\n") == {"ok": False, "problem": "the code does not parse: Check says where"}
    assert ask(CODE) == {"ok": False, "problem": "Record names 'what' already, on line 2"}
