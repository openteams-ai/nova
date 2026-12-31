"""An action's files, as a module ships them (``<name>.json`` with ``<name>.py``), fill the form for a new action and for a new
version of one. Nothing is saved until the person proposes what they see there."""
import html
import json
import re

import pytest
from conftest import M

from nova import remarks
from nova.web.server import App
from test_action_pages import _as, get, post

CODE = "def run(input, nova):\n    nova.records.find(\"Task\", {})\n    return {\"set\": {\"priority\": \"high\"}}\n"
DOC = {"id": "add-up-open", "title": "Add up open tasks", "record": "Task", "summary": "Counts them.", "reads": ["what"],
       "writes": {"set": ["priority"], "remark": "only the one field"}, "asks": {"Task": ["what"]}, "within": "own-space",
       "goes_on": True, "remark": ["Written for the Friday report.", "Kept short."]}


@pytest.fixture
def app(hub):
    return App(hub, dev=True)


def choose(app, hub, files, who="amara", aid=""):
    """The files chosen together and sent, as the page's form sends them; ``(status, page)``."""
    parts = [f'--b\r\nContent-Disposition: form-data; name="aid"\r\n\r\n{aid}\r\n'.encode()] if aid else []
    for name, text in files:
        data = text if isinstance(text, bytes) else (text if isinstance(text, str) else json.dumps(text)).encode()
        parts.append(f'--b\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\n\r\n'.encode() + data + b"\r\n")
    headers = {**_as(hub, who), "content-type": "multipart/form-data; boundary=b"}
    code, _, body = app.handle("POST", "/actions/from-file", headers, b"".join(parts) + b"--b--\r\n")
    return code, body.decode()


def sent(page: str) -> dict:
    """What the page's form sends as it stands."""
    form = page.split('id="ac-form">', 1)[1].split("</form>", 1)[0]
    out = {}
    for tag in re.findall(r"<input[^>]*>", form):
        name = re.search(r'name="(\w+)"', tag)
        if name and ('type="checkbox"' not in tag or " checked" in tag):
            value = re.search(r'value="([^"]*)"', tag)
            out[name[1]] = html.unescape(value[1]) if value else "on"
    for name, text in re.findall(r'<textarea name="(\w+)"[^>]*>(.*?)</textarea>', form, re.S):
        out[name] = html.unescape(text)
    return out


def problems(page: str) -> str:
    return html.unescape(" ".join(re.findall(r"<div class='error'>.*?</div>", page, re.S)))


def test_two_files_fill_the_form_and_proposing_it_keeps_what_they_say(hub, app):
    code, page = choose(app, hub, [("add-up-open.json", DOC), ("add-up-open.py", CODE)])
    assert code == 200 and "Nothing is saved yet" in page and not problems(page), problems(page)
    assert hub.action_versions("add-up-open") == []
    filled = sent(page)
    assert filled["title"] == "Add up open tasks" and filled["set"] == "priority" and filled["code"] == CODE
    assert filled["within"] == "on" and filled["goes_on"] == "on" and filled["remark"] == "Written for the Friday report.\nKept short."
    assert "<details open>" in page   # what few actions say is shown when a file says it
    post(app, hub, "amara", "/actions/propose", {**filled, "note": "from its files"})
    [v] = hub.action_versions("add-up-open")
    assert v["status"] == "proposed" and v["author"] == M(hub, "amara")["id"]
    kept = remarks.raw(v["source"])
    assert kept["within"] == "own-space" and kept["goes_on"] is True and kept["code"] == CODE
    assert kept["writes"]["remark"] == "only the one field" and remarks.loads(v["source"])["asks"] == {"Task": ["what"]}
    assert "Written for the Friday report." in v["source"]


def test_one_file_that_holds_its_code_does_as_well_and_the_person_may_change_what_it_says(hub, app):
    _, page = choose(app, hub, [("x.json", {**DOC, "code": CODE})])
    filled = sent(page)
    del filled["goes_on"]   # unticked
    filled["remark"], filled["title"] = "", "Another title"
    post(app, hub, "amara", "/actions/propose", {**filled, "note": "changed"})
    [v] = hub.action_versions("add-up-open")
    kept = remarks.raw(v["source"])
    assert kept["title"] == "Another title" and "goes_on" not in kept and "remark" not in kept


@pytest.mark.parametrize("files, says", [
    ([("a.json", DOC)], "choose its code too"),
    ([("a.py", CODE)], "choose the action's definition too"),
    ([("a.json", DOC), ("b.json", DOC)], "two .json files"),
    ([("a.json", DOC), ("notes.txt", "x")], "notes.txt is not part of an action"),
    ([("a.json", "{not json"), ("a.py", CODE)], "a.json is not valid JSON"),
    ([("a.json", "[1]"), ("a.py", CODE)], "not a JSON object"),
    ([("a.json", {**DOC, "approved_by": "me", "version": 7}), ("a.py", CODE)], "approved_by, version"),
    ([("a.json", {**DOC, "code": CODE}), ("a.py", CODE)], "choose one of them"),
    ([("a.json", {"id": "x", "record": "Task"}), ("a.py", CODE)], "give the action a title"),
    ([("a.json", DOC), ("a.py", "#" * (64 * 1024 + 1))], "a.py is too large"),
    ([("a.json", DOC), ("a.py", b"\xff\xfe\x00")], "a.py is not a text file"),
    ([("a.json", {**DOC, "record": "Nothing"}), ("a.py", CODE)], "no record type 'Nothing'"),
    ([("a.json", {**DOC, "id": "tasks.other"}), ("a.py", CODE)], "a module's action"),
])
def test_a_file_that_is_not_an_action_is_refused_in_words(hub, app, files, says):
    code, page = choose(app, hub, files)
    assert code == 200 and says in problems(page), problems(page)
    assert 'id="ac-form"' not in page and hub.action_versions("add-up-open") == []


def test_what_is_wrong_with_the_code_is_said_on_the_filled_form(hub, app):
    _, page = choose(app, hub, [("a.json", {**DOC, "asks": {}, "within": "", "goes_on": False}),
                                ("a.py", "def run(input):\n    return eval('1')\n")])
    assert 'id="ac-form"' in page and "eval" in problems(page)


def test_a_new_version_is_filled_from_files_and_keeps_its_id(hub, app):
    post(app, hub, "amara", "/actions/propose", {**sent(choose(app, hub, [("a.json", DOC), ("a.py", CODE)])[1]), "note": "first"})
    code, page = get(app, hub, "amara", "/actions/add-up-open/edit")
    assert 'action="/actions/from-file"' in page and 'name="aid" value="add-up-open"' in page
    _, page = choose(app, hub, [("a.json", DOC), ("a.py", CODE)])
    assert "already an action add-up-open" in problems(page)
    _, page = choose(app, hub, [("a.json", {**DOC, "id": "other"}), ("a.py", CODE)], aid="add-up-open")
    assert "keeps its id" in problems(page) and sent(page)["id"] == "add-up-open"
    second = {k: x for k, x in DOC.items() if k not in ("goes_on", "remark")}
    _, page = choose(app, hub, [("a.json", {**second, "title": "Second"}), ("a.py", CODE)], aid="add-up-open")
    filled = sent(page)
    assert filled["title"] == "Second" and "goes_on" not in filled and filled["remark"] == ""
    post(app, hub, "amara", "/actions/propose", {**filled, "note": "second"})
    last = hub.action_versions("add-up-open")
    assert any(remarks.raw(v["source"])["title"] == "Second" and "goes_on" not in remarks.raw(v["source"]) for v in last)


def test_the_approver_is_told_of_the_space_limit_on_what_it_changes(hub, app):
    doc = {**DOC, "asks": {}, "writes": {"change": {"Task": ["priority"]}}, "goes_on": False}
    _, page = choose(app, hub, [("a.json", doc), ("a.py", "def run(input, nova):\n    return {}\n")])
    post(app, hub, "amara", "/actions/propose", {**sent(page), "note": "n"})
    _, shown = get(app, hub, "rana", "/actions/add-up-open")
    assert "only records of the space the work is in" in shown


def test_what_the_form_carries_says_no_more_than_a_file_may(hub, app):
    filled = sent(choose(app, hub, [("a.json", DOC), ("a.py", CODE)])[1])
    carried = {**json.loads(filled["from_file"]), "approved_by": "me"}
    _, _, body = post(app, hub, "amara", "/actions/propose", {**filled, "from_file": json.dumps(carried), "note": "n"})
    assert "approved_by" in problems(body.decode()) and hub.action_versions("add-up-open") == []
