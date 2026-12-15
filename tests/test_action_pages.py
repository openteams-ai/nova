"""The own-action pages (#28, Phase C2): the list, the create form and its skeleton, the editor with its words and its
Check, and the review page. The code editor itself is CodeMirror (nova/web/vendor); its browser test is
tests/test_action_editor_in_browser.py."""
import json
import urllib.parse

import pytest
from conftest import M

from nova import actions
from nova.web.server import App

FORM = {"content-type": "application/x-www-form-urlencoded"}


def _as(hub, who):
    return {"cookie": f"nova_as={M(hub, who)['id']}", "sec-fetch-site": "same-origin"}


def get(app, hub, who, path):
    code, headers, body = app.handle("GET", path, _as(hub, who), b"")
    return code, body.decode() if isinstance(body, bytes) else body


def post(app, hub, who, path, pairs):
    return app.handle("POST", path, {**_as(hub, who), **FORM}, urllib.parse.urlencode(pairs).encode())


def call_json(app, hub, who, path, body=None):
    headers = {**_as(hub, who), "content-type": "application/json"}
    code, _, out = app.handle("POST" if body is not None else "GET", path, headers,
                              json.dumps(body).encode() if body is not None else b"")
    return code, json.loads(out)


FIELDS = {"id": "tidy-note", "title": "Tidy a note", "record": "Task", "summary": "", "params": "[]", "reads": "what",
          "set": "note_text", "create": "", "note": "first"}


@pytest.fixture
def app(hub):
    return App(hub, dev=True)


def test_the_create_form_opens_a_skeleton_that_names_the_types_fields_and_passes_check_unchanged(hub, app):
    code, page = get(app, hub, "amara", "/actions/new")
    assert code == 200 and 'name="record"' in page and 'name="id"' in page
    code, page = get(app, hub, "amara", "/actions/new?id=tidy-note&title=Tidy+a+note&record=Task")
    assert code == 200 and "def run(input):" in page and "Fields of" in page and "note_text" in page
    code_text = page.split('id="ac-code"', 1)[1].split(">", 1)[1].split("</textarea>")[0]
    import html
    skeleton = html.unescape(code_text)
    assert '{"set": {}, "comment": None}' in skeleton
    source = json.dumps({"id": "tidy-note", "title": "Tidy", "record": "Task", "code": skeleton})
    assert call_json(app, hub, "amara", "/api/actions/check", {"source": source})[1] == {"ok": True, "problems": [], "marks": []}


def test_the_create_form_refuses_a_bad_id_a_taken_one_and_an_unknown_type(hub, app):
    assert "lower-case" in get(app, hub, "amara", "/actions/new?id=Bad+Id&title=x&record=Task")[1]
    assert "no record type" in get(app, hub, "amara", "/actions/new?id=ok&title=x&record=Nothing")[1]
    post(app, hub, "amara", "/actions/propose", {**FIELDS, "code": "def run(input):\n    return {'set': {}}\n"})
    assert "already an action" in get(app, hub, "amara", "/actions/new?id=tidy-note&title=x&record=Task")[1]


def test_check_marks_the_lines_it_refuses_and_runs_nothing(hub, app):
    bad = {**FIELDS, "code": "def run(input):\n    x = eval('1')\n    return {}\n"}
    code, out = call_json(app, hub, "amara", "/api/actions/check", bad)
    assert code == 200 and out["ok"] is False
    assert [m["line"] for m in out["marks"]] == [2] and "eval" in out["marks"][0]["message"]
    code, out = call_json(app, hub, "amara", "/api/actions/check", {**FIELDS, "code": "def run(input:\n"})
    assert out["ok"] is False and out["marks"] and out["marks"][0]["line"] >= 1
    code, out = call_json(app, hub, "amara", "/api/actions/check", {**FIELDS, "writes": "x", "set": "nope",
                                                                  "code": "def run(input):\n    return {}\n"})
    assert out["ok"] is False and any("nope" in p for p in out["problems"]) and out["marks"] == []


def test_the_words_are_the_inputs_the_types_fields_and_the_write_keys(hub, app):
    code, out = call_json(app, hub, "amara", "/api/actions/words?type=Task&params=by,limit")
    assert code == 200
    labels = {w["label"] for w in out["words"]}
    assert {"input", "by", "limit", "set", "create", "comment", "output", "what", "note_text"} <= labels
    assert call_json(app, hub, "amara", "/api/actions/words?type=Nothing")[1]["fields"] == []


def test_the_words_leave_out_a_field_kept_in_a_scheme_the_person_may_not_view(hub, app):
    visit = hub.record_type("Visit")
    kept = next(f for f in visit.fields if f["name"] == "reason_text")
    people = [m for m in hub.members("person") if hub.may_read(m, "Visit")]
    sees = [m for m in people if hub.allowed(m, "view", ("scheme", visit.field_class(kept)))]
    blind = [m for m in people if m not in sees]
    assert sees and blind

    def labels(m):
        return {w["label"] for w in app.api_action_words({"me": m, "query": {"type": "Visit"}})["words"]}
    assert "reason_text" in labels(sees[0]) and "reason_text" not in labels(blind[0])


def test_a_person_proposes_from_the_editor_and_a_second_owner_approves_on_the_review_page(hub, app):
    code, headers, _ = post(app, hub, "amara", "/actions/propose", {**FIELDS, "code": "def run(input):\n    return {'set': {}}\n"})
    assert code in (302, 303) and headers["Location"] == "/actions/tidy-note#v1"
    code, page = get(app, hub, "amara", "/actions")
    assert "tidy-note" in page and "1 proposed" in page
    code, page = get(app, hub, "rana", "/actions/tidy-note")
    assert code == 200 and "def run(input)" in page and "sets note_text" in page.lower() and "Approve and sign" in page
    assert "Approve and sign" not in get(app, hub, "amara", "/actions/tidy-note")[1]   # the author does not approve
    code, headers, _ = post(app, hub, "rana", "/actions/tidy-note/1/approve", [])
    assert code in (302, 303) and hub.action("tidy-note")[1]["approved_by"] == M(hub, "rana")["id"]
    assert "tidy-note" in get(app, hub, "amara", "/actions/tidy-note/edit")[1]


def test_a_refused_proposal_shows_the_problems_in_the_editor_with_the_code_kept(hub, app):
    code, headers, body = post(app, hub, "amara", "/actions/propose",
                               {**FIELDS, "set": "nope", "code": "def run(input):\n    return {'x': 1}\n"})
    page = body.decode()
    assert code == 200 and "nope" in page and "return {&#x27;x&#x27;: 1}" in page and "ac-code" in page


def test_only_the_action_pages_load_the_editor_script(hub, app):
    assert "/static/vendor/codemirror.js" in get(app, hub, "amara", "/actions/new?id=a-b&title=x&record=Task")[1]
    post(app, hub, "amara", "/actions/propose", {**FIELDS, "code": "def run(input):\n    return {'set': {}}\n"})
    assert "/static/vendor/codemirror.js" in get(app, hub, "amara", "/actions/tidy-note/edit")[1]
    for path in ("/actions", "/actions/new", "/actions/tidy-note", "/board", "/blocks", "/blocks/new", "/team", "/workflows"):
        code, page = get(app, hub, "jo", path)
        assert code == 200 and "/static/vendor/" not in page, path


def test_saving_from_the_editor_keeps_the_declared_outputs_and_parameters(hub, app):
    """What the editor shows for an action, sent back unchanged, is the same action."""
    import html
    import re
    sent = {**FIELDS, "params": '[{"name": "limit", "type": "number"}]', "output": '[{"name": "flagged", "type": "boolean"}]',
            "code": "def run(input):\n    return {'output': {'flagged': True}}\n"}
    assert post(app, hub, "amara", "/actions/propose", sent)[0] in (302, 303)
    page = get(app, hub, "amara", "/actions/tidy-note/edit")[1]
    shown = {name: html.unescape(re.search(rf'<textarea name="{name}"[^>]*>(.*?)</textarea>', page, re.S).group(1))
             for name in ("params", "output", "code")}
    assert post(app, hub, "amara", "/actions/propose", {**FIELDS, **shown, "note": "again"})[0] in (302, 303)
    second, first = (actions.parse(v["source"]) for v in hub.action_versions("tidy-note")[:2])
    assert (second.params, second.output, second.code) == (first.params, first.output, first.code)
    assert first.output and first.params
