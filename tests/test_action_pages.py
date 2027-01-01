"""The own-action pages (#28, Phase C2): the list, the create form and its skeleton, the editor with its words and its
Check, and the review page. The code editor itself is CodeMirror (nova/web/vendor); its browser test is
tests/test_action_editor_in_browser.py."""
import dataclasses
import html
import json
import re
import urllib.parse

import pytest
from conftest import M
from dmstree import in_force as type_in_force

from nova import actions
from nova.web.server import App
from test_file_in_a_steps_context import DOSSIER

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
          "set": "priority", "create": "", "note": "first"}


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


def test_the_skeleton_wraps_a_long_list_of_fields_into_comment_lines_that_fit_the_editor(hub):
    from nova.web import action_pages
    names = [f"a_field_with_a_name_{i}" for i in range(30)]
    code = action_pages.skeleton("Tidy", hub.record_type("Task"), names)
    comment = code.split("def run(input):")[0].splitlines()
    assert all(line.startswith("# ") and len(line) <= 96 for line in comment), comment
    assert " ".join(line.lstrip("# ") for line in comment).endswith(", ".join(names))
    assert code.splitlines()[len(comment)] == "def run(input):"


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
    assert {"params", "record", "today", "now", "ref", "state", "fields"} <= labels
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
    code, page = get(app, hub, "amara", "/records/ActionDefinition")
    assert "tidy-note" in page and re.search(r'<tr><td><a href="/records/ActionDefinition/tidy-note">Tidy a note</a>.*?In review', page, re.S)
    code, page = get(app, hub, "rana", "/actions/tidy-note")
    assert code == 200 and "def run(input)" in page and "sets priority" in page.lower() and "Approve and sign" in page
    assert "Approve and sign" not in get(app, hub, "amara", "/actions/tidy-note")[1]   # the author does not approve
    code, headers, _ = post(app, hub, "rana", "/actions/tidy-note/1/approve", [])
    assert code in (302, 303) and hub.action("tidy-note")[1]["approved_by"] == M(hub, "rana")["id"]
    assert "tidy-note" in get(app, hub, "amara", "/actions/tidy-note/edit")[1]


def test_a_refused_proposal_shows_the_problems_in_the_editor_with_the_code_kept(hub, app):
    code, headers, body = post(app, hub, "amara", "/actions/propose",
                               {**FIELDS, "set": "nope", "code": "def run(input):\n    return {'x': 1}\n"})
    page = body.decode()
    assert code == 200 and "nope" in page and "return {&#x27;x&#x27;: 1}" in page and "ac-code" in page


def test_only_a_page_that_edits_code_loads_the_editor_script(hub, app):
    assert "/static/vendor/codemirror.js" in get(app, hub, "amara", "/blocks/new")[1]
    assert "/static/vendor/codemirror.js" in get(app, hub, "amara", "/actions/new?id=a-b&title=x&record=Task")[1]
    post(app, hub, "amara", "/actions/propose", {**FIELDS, "code": "def run(input):\n    return {'set': {}}\n"})
    assert "/static/vendor/codemirror.js" in get(app, hub, "amara", "/actions/tidy-note/edit")[1]
    for path in ("/records/ActionDefinition", "/actions/new", "/actions/tidy-note", "/board", "/records/BlockDefinition", "/blocks/new?runtime=prompt", "/team", "/records/WorkflowDefinition"):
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


# ------------------------------------------------------------------------------------------ the review page and guards
PLAIN = "def run(input):\n    return {'set': {}}\n"


def propose(app, hub, who="amara", **over):
    assert post(app, hub, who, "/actions/propose", {**FIELDS, "code": PLAIN, **over})[0] in (302, 303)
    return hub.action_versions(over.get("id", FIELDS["id"]))[0]


def card(page, version):
    """The "Before you approve" card of one version on the review page."""
    return page.split(f'<tr id="v{version}">', 1)[1].split("Changes to the text", 1)[0]


def sha(row):
    return actions.parse(row["source"]).code_sha256


def test_a_proposal_over_a_version_in_force_shows_its_own_code_hash_writes_and_flows(hub, app):
    first = propose(app, hub)
    hub.approve_action(M(hub, "rana"), "tidy-note", 1)
    second = propose(app, hub, create="Task", code="def run(input):\n    marker = 2\n    return {'set': {}}\n")
    page = get(app, hub, "rana", "/actions/tidy-note")[1]
    top, shown = page.split("<h2>Versions</h2>")[0], card(page, 2)
    assert "In force (v1)" in top and f"SHA-256 {sha(first)}" in top and sha(second) not in top
    assert f"SHA-256 {sha(second)}" in shown and sha(first) not in shown
    assert "creates Task" in shown and "marker = 2" in shown and "It moves no data to other readers." in shown
    post(app, hub, "rana", "/actions/tidy-note/2/approve", [])
    event = [e for e in hub.track.list(limit=5000) if e["action"] == "action.approved"
             and e["data"].get("code_sha256") == sha(second)]
    assert event


def test_a_proposed_version_lists_a_new_flow_between_schemes(hub, app):
    post(app, hub, "amara", "/actions/propose", {**FIELDS, "id": "keep", "record": "Visit", "reads": "priority",
                                                 "set": "priority", "code": PLAIN})
    hub.approve_action(M(hub, "rana"), "keep", 1)
    post(app, hub, "amara", "/actions/propose", {**FIELDS, "id": "keep", "record": "Visit", "reads": "priority",
                                                 "set": "urgency_reason", "code": PLAIN})
    page = get(app, hub, "rana", "/actions/keep")[1]
    assert "reads priority" in card(page, 2) and "set urgency_reason" in card(page, 2)
    assert "reads priority" not in page.split("<h2>Versions</h2>")[0]


def test_only_a_policy_owner_is_offered_approve(hub, app):
    propose(app, hub)
    assert "Approve and sign" in get(app, hub, "rana", "/actions/tidy-note")[1]
    code, page = get(app, hub, "jo", "/actions/tidy-note")
    assert code == 200 and "Approve and sign" not in page


def test_a_stale_proposal_says_so_and_is_not_offered_for_approval(hub, app):
    propose(app, hub)
    propose(app, hub, title="Another")
    hub.approve_action(M(hub, "rana"), "tidy-note", 2)
    page = get(app, hub, "rana", "/actions/tidy-note")[1]
    old = page.split('<tr id="v1">', 1)[1]
    assert app._stale_note(2) in old and "Approve and sign" not in old


# a type jo may not read the records of, with a field kept closer than the type: in a list jo is on, so only that rule leaves it out
CUPBOARD = {"id": "Cupboard", "label": "Cupboard", "plural": "Cupboards", "scheme": "workshop-service", "title": "{what}",
            "field": [{"name": "what", "label": "What it holds", "type": "string", "required": True},
                      {"name": "shelf_code", "label": "Shelf code", "type": "string", "scheme": "workshop-visits"}]}
SHELF = {"what": "Zinnia seeds", "shelf_code": "Larkspur-4417"}


def cupboard(hub, stage: str = "in force") -> None:
    """The cupboard type, ``proposed``, ``in force`` (with one record) or ``retired``."""
    if stage == "proposed":
        hub.propose("type", M(hub, "rana"), json.dumps(CUPBOARD))
        return
    type_in_force(hub, CUPBOARD)
    if stage == "retired":
        hub.retire(M(hub, "rana"), "type", "Cupboard")
        hub.approve_retirement(M(hub, "amara"), "type", "Cupboard")


def offered_types(app, hub, who) -> str:
    page = get(app, hub, who, "/actions/new?id=ok&title=x&record=Customer")[1]
    return page.split('<template id="ac-types">', 1)[1].split("</template>", 1)[0]


@pytest.mark.usefixtures("field_lists_of_old")
def test_a_type_the_person_may_not_read_is_named_without_a_closer_field_and_without_a_record(hub, app):
    cupboard(hub)
    assert not hub.may_read(M(hub, "jo"), "Cupboard") and hub.may_read(M(hub, "amara"), "Cupboard")
    words = "/api/actions/words?type=Cupboard"
    before = call_json(app, hub, "jo", words)[1]
    hub.create_record(M(hub, "amara"), "Cupboard", SHELF)
    out = call_json(app, hub, "jo", words)[1]
    assert out == before   # nothing of a record, and no count of them
    assert out["fields"] == ["what"] and out["asked"] == [["what", "What it holds"]] and "Shelf code" not in json.dumps(out)
    page = get(app, hub, "jo", "/actions/new?id=ok&title=x&record=Cupboard")[1]
    assert "def run(input)" in page and "what" in page.split("Fields of", 1)[1].split("</textarea>", 1)[0]
    assert not any(x in page for x in ("shelf_code", "Shelf code", "Zinnia", "Larkspur"))
    assert "shelf_code" in call_json(app, hub, "amara", words)[1]["fields"]


@pytest.mark.parametrize("stage", ["proposed", "retired"])
@pytest.mark.usefixtures("field_lists_of_old")
def test_a_type_not_in_force_gives_no_fields_and_no_editor(hub, app, stage):
    cupboard(hub, stage)
    assert hub.record_type("Cupboard") is None
    out = call_json(app, hub, "jo", "/api/actions/words?type=Cupboard")[1]
    assert out["fields"] == [] and "asked" not in out and "What it holds" not in json.dumps(out)
    page = get(app, hub, "jo", "/actions/new?id=ok&title=x&record=Cupboard")[1]
    assert "def run(input)" not in page and "What it holds" not in page and "no record type" in page
    assert 'value="Cupboard"' not in offered_types(app, hub, "jo")


def test_what_a_person_wrote_is_escaped_on_every_page(hub, app):
    bad = "<script>x()</script>"
    propose(app, hub, title=f"T {bad}", summary=f"S {bad}", note=f"N {bad}", code=f"# C {bad}\n{PLAIN}")
    pages = [("amara", "/records/ActionDefinition"), ("rana", "/actions/tidy-note"), ("amara", "/actions/tidy-note/edit")]
    for who, path in pages:
        page = get(app, hub, who, path)[1]
        assert bad not in page and "&lt;script&gt;x()" in page, path
    assert "# C &lt;script&gt;" in get(app, hub, "rana", "/actions/tidy-note")[1]
    hub.approve_action(M(hub, "rana"), "tidy-note", 1)
    for who, path in pages:
        assert bad not in get(app, hub, who, path)[1], path


# ------------------------------------------------------------------------------------------ what cannot be read
@pytest.mark.parametrize("over", [{"params": "5"}, {"params": '"ab"'}, {"params": "[1]"}, {"output": '{"a": 1}'},
                                  {"params": '[{"name": ["x"], "type": []}]'}, {"params": "[" * 100000},
                                  {"code": "def run(input):\n    return " + "-" * 60000 + "1\n"}])
def test_a_text_that_cannot_be_read_is_a_problem_not_an_error(hub, app, over):
    sent = {**FIELDS, "code": PLAIN, **over}
    code, out = call_json(app, hub, "amara", "/api/actions/check", sent)
    assert code == 200 and out["ok"] is False and out["problems"]
    status, _, body = post(app, hub, "amara", "/actions/propose", sent)
    assert status == 200 and b"class='error'" in body and not hub.action_versions("tidy-note")


def test_a_text_that_is_too_long_is_refused_before_it_is_read(hub, app, monkeypatch):
    long_code = PLAIN + "# " + "x" * actions.MAX_CODE + "\n"
    monkeypatch.setattr(actions, "check_code", lambda *a: pytest.fail("the code was read"))
    out = call_json(app, hub, "amara", "/api/actions/check", {**FIELDS, "code": long_code})[1]
    assert out["ok"] is False and any("at most 64 KiB" in p for p in out["problems"])
    huge = {**FIELDS, "code": PLAIN, "summary": "x" * actions.MAX_SOURCE}
    out = call_json(app, hub, "amara", "/api/actions/check", huge)[1]
    assert any("too long" in p for p in out["problems"])


def test_saving_from_the_editor_keeps_the_keys_the_form_does_not_carry(hub, app):
    import html
    import re
    source = json.dumps({"id": "tidy-note", "title": "T", "record": "Task", "remark": "keep me", "reads": ["what"],
                         "params": [{"name": "limit", "type": "number", "remark": "why"}],
                         "writes": {"set": ["priority"], "remark": "narrow"}, "code": PLAIN})
    hub.propose_action(M(hub, "amara"), source)
    page = get(app, hub, "amara", "/actions/tidy-note/edit")[1]
    hidden = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', page))
    params = html.unescape(re.search(r'<textarea name="params"[^>]*>(.*?)</textarea>', page, re.S).group(1))
    propose(app, hub, base=hidden["base"], params=params)
    doc = json.loads(hub.action_versions("tidy-note")[0]["source"])
    assert doc["remark"] == "keep me" and doc["writes"]["remark"] == "narrow" and doc["params"][0]["remark"] == "why"


def test_the_skeletons_words_are_what_the_code_is_really_given(hub):
    """The keys the editor offers are the keys ``actions.sandbox_input`` hands the code."""
    from nova.web import action_pages
    given = actions.sandbox_input(hub, actions.parse(json.dumps({"id": "a", "title": "A", "record": "Task", "code": PLAIN})),
                                  "Task/x", {}, {}, "2026-01-01", "2026-01-01T00:00:00Z")
    assert set(given) == set(action_pages.INPUT_KEYS) and set(given["record"]) == set(action_pages.RECORD_KEYS)


# ------------------------------------------------------------------------------------------ retiring and going back
BACK, STOP = "Propose going back to this", "Propose stopping it"


def in_force(app, hub, **over):
    """An action proposed by amara on the page and approved by rana."""
    row = propose(app, hub, **over)
    hub.approve_action(M(hub, "rana"), row["action_id"], row["version"])


def retired(app, hub):
    in_force(app, hub)
    hub.retire(M(hub, "amara"), "action", "tidy-note", "not wanted")
    hub.approve_retirement(M(hub, "rana"), "action", "tidy-note")


def version_row(page, version):
    return page.split(f'<tr id="v{version}">', 1)[1].split("</tr>", 1)[0]


def test_a_policy_owner_proposes_going_back_from_the_page_and_another_approves_it(hub, app):
    in_force(app, hub)
    in_force(app, hub, title="Another")
    propose(app, hub, title="A third")
    page = get(app, hub, "amara", "/actions/tidy-note")[1]
    assert [BACK in version_row(page, v) for v in (1, 2, 3)] == [True, False, False]   # not in force, not proposed
    assert BACK not in get(app, hub, "jo", "/actions/tidy-note")[1]                     # jo is no policy owner
    code, headers, _ = post(app, hub, "amara", "/actions/tidy-note/1/rollback", [])
    assert code in (302, 303) and headers["Location"] == "/actions/tidy-note#v4"
    new, first = hub.action_versions("tidy-note")[0], hub.action_versions("tidy-note")[-1]
    assert (new["status"], new["source"]) == ("proposed", first["source"])
    assert "/actions/tidy-note/4/approve" not in get(app, hub, "amara", "/actions/tidy-note")[1]
    assert "/actions/tidy-note/4/approve" in get(app, hub, "rana", "/actions/tidy-note")[1]
    post(app, hub, "rana", "/actions/tidy-note/4/approve", [])
    assert hub.action("tidy-note")[1]["version"] == 4


def test_going_back_to_a_version_that_no_longer_passes_says_why_on_the_page(hub, app, monkeypatch):
    from test_own_actions import without_priority
    in_force(app, hub)
    in_force(app, hub, title="Another")
    without_priority(hub, monkeypatch)
    code, _, body = post(app, hub, "amara", "/actions/tidy-note/1/rollback", [])
    assert code == 422 and "has no field &#x27;priority&#x27;" in body.decode()
    assert len(hub.action_versions("tidy-note")) == 2


def test_an_action_is_retired_from_its_page_by_two_people_and_the_list_says_so(hub, app):
    in_force(app, hub)
    assert "Retired" not in get(app, hub, "amara", "/records/ActionDefinition")[1]
    page = get(app, hub, "amara", "/actions/tidy-note")[1]
    assert STOP in page and "No workflow can use it after that" in page and "Records of a retired type" not in page
    assert "This action was retired" not in page
    assert STOP not in get(app, hub, "jo", "/actions/tidy-note")[1]                     # jo is no policy owner
    code, headers, _ = post(app, hub, "amara", "/define/actions/tidy-note/retire", {"reason": "not wanted"})
    assert code in (302, 303) and headers["Location"] == "/actions/tidy-note"
    page = get(app, hub, "amara", "/actions/tidy-note")[1]
    assert "Withdraw the proposal" in page and "Approve and retire" not in page          # who proposed it does not approve
    assert "Approve and retire" in get(app, hub, "rana", "/actions/tidy-note")[1]
    code, headers, _ = post(app, hub, "rana", "/define/actions/tidy-note/approve-retire", [])
    assert code in (302, 303) and headers["Location"] == "/actions"
    row = re.search(r'<tr><td><a href="/records/ActionDefinition/tidy-note">.*?</tr>', get(app, hub, "amara", "/records/ActionDefinition")[1], re.S)[0]
    assert "Tidy a note" in row and "Retired" in row and "In force" not in row and "own.tidy-note" in row
    assert "own.tidy-note" not in {a["id"] for a in app._action_catalog()}               # no workflow is offered it
    page = get(app, hub, "amara", "/actions/tidy-note")[1]
    assert "This action was retired" in page and STOP not in page and BACK in version_row(page, 1)


def test_a_proposal_to_retire_is_withdrawn_from_the_page(hub, app):
    in_force(app, hub)
    post(app, hub, "amara", "/define/actions/tidy-note/retire", {"reason": "not wanted"})
    code, headers, _ = post(app, hub, "amara", "/define/actions/tidy-note/withdraw-retire", [])
    assert code in (302, 303) and headers["Location"] == "/actions/tidy-note"
    assert hub.retire_request("action", "tidy-note") is None and hub.action("tidy-note")[1]["version"] == 1
    assert STOP in get(app, hub, "amara", "/actions/tidy-note")[1]


def test_an_action_a_workflow_uses_shows_that_workflow_and_no_way_to_retire_it(hub, app):
    from test_own_actions import approved, customer_action, workflow
    approved(hub, customer_action())
    out = hub.propose_workflow(M(hub, "jo"), workflow(), "own")
    assert STOP in get(app, hub, "amara", "/actions/tidy")[1]                            # only proposed: it keeps nothing
    hub.approve_workflow(M(hub, "rana"), "own-run", out["version"])
    page = get(app, hub, "amara", "/actions/tidy")[1]
    part = page.split('id="retire"', 1)[1]
    assert "It cannot be retired while it is in use" in part and '<a href="/workflows/own-run">Run an own action</a>' in part
    assert STOP not in page
    code, _, body = post(app, hub, "amara", "/define/actions/tidy/retire", {"reason": "not wanted"})
    assert code == 422 and "Run an own action" in body.decode() and hub.retire_request("action", "tidy") is None


def test_a_retired_action_whose_text_can_no_longer_be_read_is_listed_and_opens(hub, app, monkeypatch):
    retired(app, hub)
    monkeypatch.setattr(actions, "check_code", lambda code, what: ["code: line 1: not allowed any more"])   # a later Nova
    code, page = get(app, hub, "amara", "/records/ActionDefinition")
    assert code == 200 and "Retired" in re.search(r'<tr><td><a href="/records/ActionDefinition/tidy-note">.*?</tr>', page, re.S)[0]
    code, page = get(app, hub, "amara", "/actions/tidy-note")
    assert code == 200 and "This action was retired" in page
    code, _, body = post(app, hub, "amara", "/actions/tidy-note/1/rollback", [])
    assert code == 422 and "not allowed any more" in body.decode()


@pytest.mark.usefixtures("field_lists_of_old")
def test_the_record_types_and_fields_offered_to_ask_for_are_those_the_person_may_name(hub, app):
    cupboard(hub)
    hub.create_record(M(hub, "amara"), "Cupboard", SHELF)
    assert not hub.may_read(M(hub, "jo"), "Task") and not hub.may_read(M(hub, "jo"), "Cupboard")
    offered = offered_types(app, hub, "jo")
    assert all(f'value="{name}"' in offered for name in ("Customer", "Task", "Cupboard"))
    assert not any(x in offered for x in ("Zinnia", "Larkspur", "Shelf code"))
    assert ["what", "What to do"] in call_json(app, hub, "jo", "/api/actions/words?type=Task")[1]["asked"]
    assert call_json(app, hub, "jo", "/api/actions/words?type=Cupboard")[1]["asked"] == [["what", "What it holds"]]
    assert ["shelf_code", "Shelf code"] in call_json(app, hub, "amara", "/api/actions/words?type=Cupboard")[1]["asked"]


# ------------------------------------------------------------- what a file could say and the form could not (refuses, agent_reads, creates)
REFUSES = "def run(input):\n    return {'refuse': 'not now'}\n"
ONLY_ANSWERS = "def run(input):\n    return {'sheets': None}\n"
PARTS = (  # the definition as a file says it, and what is typed and ticked on the New action page to say the same
    ({"id": "list-up", "title": "List up", "record": "Task", "writes": {"create": ["Task"], "creates": 60}, "refuses": True, "code": REFUSES},
     {"create": "Task", "creates": "60", "refuses": "on"}),
    ({"id": "no-paint", "title": "No paint for agents", "record": "Dossier", "reads": ["title"], "agent_reads": "file", "code": ONLY_ANSWERS},
     {"reads": "title", "agent_reads": "file"}),
)


def with_dossiers(hub):
    hub.approve(M(hub, "amara"), "type", "Dossier", hub.propose("type", M(hub, "rana"), DOSSIER, "dossiers")["version"])


def on_the_form(app, hub, doc, typed, base=None):
    form = {"id": doc["id"], "title": doc["title"], "record": doc["record"], "summary": "", "params": "[]", "output": "[]", "reads": "",
            "set": "", "create": "", "more": "1", "code": doc["code"], "note": "by hand", **typed, **({"base": base} if base else {})}
    return post(app, hub, "amara", "/actions/propose", form)


def says(source):
    """What a definition says, whatever its layout."""
    return dataclasses.replace(actions.parse(source), source="")


def as_shown(page):
    """What the three controls of the editor hold, as the form would send them."""
    got = {m.group(1): html.unescape(m.group(2)) for m in re.finditer(r'<input name="(creates|agent_reads)" value="([^"]*)">', page)}
    ticked = re.search(r'<input type="checkbox" name="refuses" checked>', page)
    return {**got, **({"refuses": "on"} if ticked else {})}


@pytest.mark.parametrize("doc, typed", PARTS, ids=["refuses and creates", "agent reads"])
def test_an_action_made_on_the_form_says_what_its_file_says(hub, app, doc, typed):
    """Undo: leave ``refuses``, ``agent_reads`` or ``writes.creates`` out where ``_source_of`` reads the form."""
    with_dossiers(hub)
    code, _, body = on_the_form(app, hub, doc, typed)
    assert code == 303, body.decode()[-2000:]
    made = hub.action_versions(doc["id"])[0]["source"]
    assert says(made) == says(json.dumps(doc))


@pytest.mark.parametrize("doc, typed", PARTS, ids=["refuses and creates", "agent reads"])
def test_an_edit_shows_and_keeps_them(hub, app, doc, typed):
    """Undo: leave them out of ``_values_more``."""
    with_dossiers(hub)
    hub.propose_action(M(hub, "amara"), json.dumps(doc))
    page = get(app, hub, "amara", f"/actions/{doc['id']}/edit")[1]
    assert as_shown(page) == {"creates": "", "agent_reads": "", **{k: v for k, v in typed.items() if k in ("creates", "agent_reads", "refuses")}}
    base = re.search(r'<input type="hidden" name="base" value="([^"]*)">', page).group(1)
    kept = {k: v for k, v in typed.items() if k in ("create", "reads")}
    code, _, body = on_the_form(app, hub, {**doc, "title": "Renamed"}, {**kept, **as_shown(page)}, base=base)
    assert code == 303, body.decode()[-2000:]
    assert says(hub.action_versions(doc["id"])[0]["source"]) == says(json.dumps({**doc, "title": "Renamed"}))


@pytest.mark.parametrize("at, bad, said", [(0, {"creates": "many"}, "writes.creates"), (0, {"creates": "201"}, "writes.creates"),
                                           (1, {"agent_reads": "nothing"}, "no file field")])
def test_a_bad_one_is_refused_and_kept_as_typed(hub, app, at, bad, said):
    """Undo: turn what is no number into none, or drop ``agent_reads``, where ``_source_of`` reads the form."""
    with_dossiers(hub)
    doc, typed = PARTS[at]
    code, _, body = on_the_form(app, hub, doc, {**typed, **bad})
    page = body.decode()
    assert code == 200 and said in page and f'value="{next(iter(bad.values()))}"' in page
    assert not hub.action_versions(doc["id"])
