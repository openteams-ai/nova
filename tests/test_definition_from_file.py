"""**From a file** on the editors of a workflow, a record type, a screen, a skill and a view: the file's text is in the editor, checked
as it is when proposed, and nothing is saved or proposed by choosing it (``nova/web/from_file.py``)."""

import html
import json
import re

import pytest

from nova.hub import Invalid
from nova.web.action_pages import read_files
from nova.web.server import App

from test_agent_skills import LETTER, _approved, yard  # noqa: F401 - yard: a fixture

FIELD = {"name": "name", "label": "Name", "type": "string", "required": True}
TYPE = {"id": "Buoy", "label": "Buoy", "plural": "Buoys", "field": [FIELD]}
SCREEN = {"id": "berth-short", "title": "Berth: short", "for": "Berth", "tab": [{"label": "Main", "fields": ["name"]}]}
WORKFLOW = {"id": "buoy-check", "title": "Check a buoy", "state": [{"id": "open", "label": "Open"}, {"id": "done", "label": "Done", "terminal": True}],
            "edge": [{"id": "finish", "label": "Finish", "from": "open", "to": "done"}]}
VIEW = {"id": "quay", "title": "On the quay", "widget": [{"kind": "text", "title": "Said", "text": "Mind the ropes."}]}
SKILL = {**LETTER, "id": "tide-note", "title": "A note on the tide"}
MADE = {"types": TYPE, "screens": SCREEN, "workflows": WORKFLOW, "views": VIEW, "skills": SKILL}


def send(hub, kinds: str, data: bytes, name: str, who: str = "una", **fields):
    parts = [f'--xx\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
    parts.append(f'--xx\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: application/json\r\n\r\n'.encode() + data + b"\r\n")
    address = "/workflows/from-file" if kinds == "workflows" else f"/define/{kinds}/from-file"
    code, _, out = App(hub, dev=True).handle("POST", address, {
        "cookie": f"nova_as={who}", "sec-fetch-site": "same-origin", "content-type": "multipart/form-data; boundary=xx"},
        b"".join(parts) + b"--xx--\r\n")
    return code, out.decode() if isinstance(out, bytes) else out


def stored(hub) -> tuple:
    return (hub.db.definitions.count({}), hub.db.workflows.count({}), hub.db.records.count({}), hub.db.events.count({}))


def shown(page: str) -> str:
    """What the page holds, whichever editor draws it: a text box, or the data a canvas or a diagram starts from."""
    return html.unescape(page)


@pytest.mark.parametrize("kinds", MADE)
def test_a_file_chosen_on_the_editor_is_in_it_and_nothing_is_kept(yard, kinds):  # noqa: F811
    before = stored(yard)
    code, page = send(yard, kinds, json.dumps(MADE[kinds]).encode(), f"{MADE[kinds]['id']}.json")
    assert code == 200 and MADE[kinds]["title" if kinds != "types" else "plural"] in shown(page)
    assert "nothing is saved until you" in page and stored(yard) == before


@pytest.mark.parametrize("kinds, other, said", [
    ("screens", WORKFLOW, "The file buoy.json is a workflow, and here you make a screen"),
    ("workflows", SCREEN, "The file buoy.json is a screen, and here you make a workflow"),
    ("types", VIEW, "The file buoy.json is a view, and here you make a record type"),
    ("views", TYPE, "The file buoy.json is a record type, and here you make a view"),
    ("skills", TYPE, "The file buoy.json is a record type, and here you make a skill"),
])
def test_a_file_of_another_kind_is_refused_in_words(yard, kinds, other, said):  # noqa: F811
    code, page = send(yard, kinds, json.dumps(other).encode(), "buoy.json")
    assert code != 200 and said in shown(page)


@pytest.mark.parametrize("kinds", MADE)
def test_a_file_that_is_no_text_or_too_large_is_refused_in_words(yard, kinds):  # noqa: F811
    assert "The file bad.json is not a text file" in shown(send(yard, kinds, b"\x89PNG\x00\x01", "bad.json")[1])
    assert "The file bad.json is too large" in shown(send(yard, kinds, b" " * (256 * 1024 + 1), "bad.json")[1])


def test_the_file_of_one_definition_is_not_read_into_another(yard):  # noqa: F811
    _approved(yard, "skill", LETTER)
    code, page = send(yard, "skills", json.dumps(SKILL).encode(), "tide-note.json", did="berth-letter")
    assert code != 200 and "This is the skill berth-letter, and tide-note.json is tide-note: it keeps its id" in shown(page)
    code, page = send(yard, "skills", json.dumps({**LETTER, "title": "Another title"}).encode(), "berth-letter.json")
    assert code == 200 and re.search(r'name="did" value="berth-letter"', page)   # there is one: a change of it


@pytest.mark.parametrize("path", ["/define/types/new", "/define/types/new?as=json", "/define/screens/new", "/define/skills/new",
                                  "/define/views/new", "/workflows/new"])
def test_each_editor_offers_it(yard, path):  # noqa: F811
    code, _, out = App(yard, dev=True).handle("GET", path, {"cookie": "nova_as=una", "sec-fetch-site": "same-origin"}, b"")
    assert code == 200 and "<b>Is it written already?</b>" in out.decode() and 'class="card from-file"' in out.decode(), path


def test_an_actions_page_says_what_kind_a_wrong_file_is():
    with pytest.raises(Invalid) as no:
        read_files([("x.json", "application/json", json.dumps(WORKFLOW).encode())])
    assert "the file x.json is a workflow, and here you make an action" in str(no.value.problems)


def test_an_actions_file_may_say_that_it_refuses_and_what_it_stands_for():
    doc = {"id": "look", "title": "Look", "record": "Customer", "code": "def run(input):\n    return {}\n", "refuses": True, "agent_reads": "scan"}
    got = read_files([("look.json", "application/json", json.dumps(doc).encode())])
    assert got["refuses"] is True and got["agent_reads"] == "scan"
