"""The visual workflow editor edits a workflow as states and edges: the hub writes the text from the editor's model
(nova/web/workflow_editor.py), checks it, shows it as text, and proposes it. A workflow in the old form (a list
of steps) is never opened in the diagram, nor converted: the page says so and offers the text editor."""

import html
import json
import re

import pytest

from nova.web.assets import JS
from nova import remarks, schema
from nova.web.workflow_editor import condition_words, editor_text, is_old_form, source_of
from nova.workflows import DefinitionError, parse
from test_web import call, server, token  # noqa: F401
from three_states import three_states  # noqa: F401 - the fixture: a new workflow with states to work on

# what the editor holds after someone built a workflow in it: the controls' leftovers (blank text, empty lists,
# false checkboxes) included
MODEL = {
    "id": "built-in-editor", "title": "Built in the editor", "record": "Customer", "summary": "",
    "trigger": {"event": "", "schedule": ""},
    "input": [{"name": "reason", "type": "text", "required": True, "label": "Reason"}],
    "start": {"to": "checking", "label": "Filed", "do": []},
    "state": [
        {"id": "checking", "label": "Checking", "tone": "active", "work": [
            {"id": "wait-a-day", "title": "Wait a day", "kind": "wait", "for": "1d", "until": "", "when": ""}]},
        {"id": "sorting", "label": "To sort", "tone": "waiting", "help": "", "work": [
            {"id": "sort", "title": "Sort it", "kind": "task", "risk": "low",
             "persons_only": False, "not_by": [], "context": ["input"],
             "fields": [{"name": "urgent", "type": "boolean", "label": "Urgent", "required": False},
                        {"name": "note", "type": "text", "required": True}]}]},
        {"id": "deciding", "label": "To decide", "work": [
            {"id": "decide", "title": "Decide", "kind": "gate", "signer": "person",
             "meaning": "I approve this"}]},
        {"id": "closed", "label": "Closed", "tone": "done", "terminal": True, "work": []},
    ],
    "edge": [
        {"id": "checked", "label": "Checked", "from": "checking", "to": "sorting", "when": "", "do": []},
        {"id": "sorted", "label": "Sorted", "from": "sorting", "to": "deciding", "do": [
            {"id": "tell", "title": "Tell the manager", "action": "message.send",
             "params": {"channel": "internal", "to": "role:workshop-manager", "body": "Sorted: {{sort.note}}"},
             "when": "sort.urgent == true", "after": []},
            {"id": "straight-to-close", "title": "Close the trivial ones", "action": "message.send",
             "params": {"channel": "internal", "to": "role:workshop-front-desk", "body": "Closed"},
             "when": "sort.note == 'nothing'", "to": "closed", "on_fail": "deciding", "after": ["tell"]}]},
        {"id": "approve", "label": "Approve", "from": "deciding", "to": "closed", "when": "", "do": []},
        {"id": "send-back", "label": "Send it back", "from": "deciding", "to": "sorting",
         "when": "sort.urgent == false", "help": "", "do": []},
    ],
}


def test_the_editors_model_is_written_as_states_and_edges():
    source = editor_text(MODEL)
    assert remarks.is_json(source) and remarks.dumps(remarks.raw(source)) == source   # the one layout
    doc = remarks.raw(source)
    assert "steps" not in doc and "start" in doc and doc["state"][0]["work"] and doc["state"][1]["work"][0]["fields"]
    assert doc["edge"][1]["do"][0]["params"] and "do" in doc["edge"][1]
    wf = parse(source)
    assert wf.shape and [s["id"] for s in wf.shape["states"]] == ["checking", "sorting", "deciding", "closed"]
    assert wf.step("decide").kind == "gate" and wf.step("sort").fields[1]["required"]
    tell = wf.step("straight-to-close")
    assert tell.state == "closed" and "tell" in tell.after
    # what an empty control leaves is not written; what was said reads back the same
    back = remarks.raw(source)
    assert "summary" not in back and "trigger" not in back and "do" not in back["start"]
    assert "persons_only" not in back["state"][1]["work"][0] and "required" not in back["state"][1]["work"][0]["fields"][0]
    assert back["edge"][1]["do"][1] == {k: v for k, v in MODEL["edge"][1]["do"][1].items()}
    # the states, then the ways out of each in the order of the states
    assert [e["id"] for e in back["edge"]] == ["checked", "sorted", "approve", "send-back"]
    assert editor_text(back) == source  # written out again, it does not move


def test_the_form_sends_the_model_or_the_text():
    assert source_of({"source": "id = 'x'\n", "model": json.dumps(MODEL)}) == "id = 'x'\n"
    assert source_of({"source": "", "model": json.dumps(MODEL)}) == editor_text(MODEL)
    assert source_of({"source": "", "model": "not json"}) == ""
    assert not is_old_form(MODEL) and is_old_form({"id": "x", "steps": [{"id": "a"}]})
    assert condition_words(MODEL)["sort.urgent == true"] == "urgent"


def test_a_workflow_built_in_the_editor_is_proposed_in_states_form(hub, server):  # noqa: F811
    jo = token(hub, "jo")
    code, _ = call(server, "POST", "/workflows/propose", jo, form={"source": "", "model": json.dumps(MODEL),
                                                                     "note": "built in the editor"})
    assert code == 303
    v = hub.versions("built-in-editor")[0]
    assert v["status"] == "proposed" and "[[steps]]" not in v["source"]
    wf = parse(v["source"])  # an authored workflow: every rule applies
    assert wf.shape and wf.shape["start"]["to"] == "checking"


def test_the_check_writes_the_text_and_says_the_conditions(hub, server):  # noqa: F811
    code, page = call(server, "POST", "/api/workflows/check", token(hub, "jo"), body={"model": MODEL})
    res = json.loads(page)
    assert code == 200 and res["ok"], res["problems"]
    assert res["source"] == editor_text(MODEL) and res["data"]["state"][0]["id"] == "checking" and not res["old"]
    assert res["words"]["sort.note == 'nothing'"] == "note is nothing"
    broken = {**MODEL, "edge": [dict(MODEL["edge"][0], to="nowhere"), *MODEL["edge"][1:]]}
    res = json.loads(call(server, "POST", "/api/workflows/check", token(hub, "jo"), body={"model": broken})[1])
    assert not res["ok"] and any("nowhere" in p for p in res["problems"])


def _text(page: str) -> str:
    page = re.sub(r"<script.*?</script>|<style.*?</style>", "", page, flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", " ", page))


def test_the_editor_opens_a_workflow_as_states(hub, server):  # noqa: F811
    code, page = call(server, "GET", "/workflows/new", token(hub, "jo"))
    assert code == 200
    boot = json.loads(re.search(r'id="wf-boot">(.*?)</script>', page, re.S).group(1))
    assert boot["data"]["start"]["to"] and boot["data"]["state"] and not boot["old"]
    assert 'data-add-state' in page and "data-undo" in page and 'name="model"' in page and 'id="wf-old"' not in page
    assert "/static/vendor/nodegraph.js?v=" in page   # drawn by the node graph, as the workflow's own page is
    seen = _text(page)
    assert "input." not in seen and "==" not in seen
    # the editor's script edits states and edges, never a list of steps
    assert "wf.steps" not in JS and "modelIn.value = JSON.stringify(wf)" in JS and "function edgePanel" in JS


OLD = '''id = "old-form"
title = "Old form"
[trigger]
event = "visit.arrived"
[[steps]]
id = "do-it"
title = "Do it"
kind = "task"
'''


def test_the_old_form_is_never_opened_in_the_diagram(hub, server):  # noqa: F811
    code, page = call(server, "POST", "/workflows/propose", token(hub, "jo"), form={"source": OLD, "note": "x"})
    assert code == 200  # refused, and shown again to be fixed
    boot = json.loads(re.search(r'id="wf-boot">(.*?)</script>', page, re.S).group(1))
    assert boot["old"] and boot["data"] is None  # not converted
    assert 'id="wf-old"' in page and "written in the old form" in page and 'href="?plain=1"' in page
    assert html.escape('[[steps]]', quote=False) in page.split('id="wf-toml"', 1)[1]  # the text, as written
    assert '<div id="wf-visual" hidden>' in page
    res = json.loads(call(server, "POST", "/api/workflows/check", token(hub, "jo"), body={"source": OLD})[1])
    assert res["old"]


def _loop_model(order):
    """draft -> review -> draft (sent back), the states listed in ``order``."""
    work = {"draft": [{"id": "write", "title": "Write it", "kind": "task",
                       "fields": [{"name": "note", "type": "text", "required": True}]}],
            "review": [{"id": "check", "title": "Check it", "kind": "task",
                        "fields": [{"name": "ok", "type": "boolean", "required": True}]}]}
    return {"id": "loopy", "title": "Loopy", "record": "Customer", "start": {"to": "draft"},
            "state": [{"id": sid, "label": sid.capitalize(), "work": work[sid]} for sid in order],
            "edge": [{"id": "send", "label": "Send", "from": "draft", "to": "review"},
                     {"id": "back", "label": "Send it back", "from": "review", "to": "draft"}]}


def test_the_forward_order_comes_from_the_graph_not_the_list_order():
    """States listed in another order than the record walks them have no false loop: the way sent forward is not a
    loop, the way sent back is, whichever is written first."""
    ends = {}
    for order in (["draft", "review"], ["review", "draft"]):
        wf = parse(editor_text(_loop_model(order)))   # no problem: a state's way in is found
        ends[tuple(order)] = {e["id"]: e["ends_pass"] for e in wf.shape["edges"]}
    assert ends[("draft", "review")] == ends[("review", "draft")] == {"send": [], "back": ["draft"]}


def test_a_state_added_between_two_others_passes_check(hub, server):  # noqa: F811
    """"+ State" puts the new state at the end of the list, and the ways in and out of it join it between two: the check
    finds no loop and no state without a way in."""
    model = _loop_model(["draft", "review"])
    model["state"].append({"id": "state-1", "label": "New state", "work": [
        {"id": "look", "title": "Look it over", "kind": "task",
         "fields": [{"name": "seen", "type": "boolean", "required": True}]}]})
    model["edge"] = [{"id": "send", "label": "Send", "from": "draft", "to": "state-1"},
                     {"id": "onward", "label": "Onward", "from": "state-1", "to": "review"},
                     {"id": "back", "label": "Send it back", "from": "review", "to": "draft"},
                     {"id": "ready", "label": "It is ready", "from": "review", "to": "done"}]
    model["state"].append({"id": "done", "label": "Done", "terminal": True})
    res = json.loads(call(server, "POST", "/api/workflows/check", token(hub, "jo"), body={"model": model})[1])
    assert res["ok"], res["problems"]
    assert "function place(" in JS and "place(e);" in JS   # the editor moves it after the state its first way comes from


def test_a_state_without_a_way_in_says_what_to_do():
    model = _loop_model(["draft", "review"])
    model["state"].append({"id": "lost", "label": "Lost", "work": [
        {"id": "find", "title": "Find it", "kind": "task",
         "fields": [{"name": "found", "type": "boolean", "required": True}]}]})
    model["edge"].append({"id": "out", "label": "Out", "from": "lost", "to": "draft"})
    with pytest.raises(DefinitionError) as exc:
        parse(editor_text(model))
    said = " ".join(exc.value.problems)
    assert "no edge leads into it" in said and "add an edge whose to is 'lost'" in said


def test_the_diagram_editor_lists_every_type_a_person_may_read_and_keeps_the_one_a_workflow_has(hub, server):  # noqa: F811
    code, page = call(server, "GET", "/workflows/new", token(hub, "jo"))
    boot = json.loads(re.search(r'id="wf-boot">(.*?)</script>', page, re.S).group(1))
    types = [t["id"] for t in boot["catalog"]["types"]]
    assert boot["catalog"]["subject"] in types and len(types) > 1
    assert types[0] == boot["catalog"]["subject"]           # the main subject first
    assert "aboutOptions()" in JS and "wf.record && !types.some" in JS   # a type written as text stays in the list
    # the server writes each phrase, with the right article: the page never builds "a agency" or "a individual" itself
    assert [schema.a_an(schema.mid_sentence(w)) for w in ("Agency", "Individual", "HSE plan", "Person")] == [
        "an agency", "an individual", "an HSE plan", "a person"]
    assert all(t["about"] == schema.a_an(schema.mid_sentence(t["label"])) for t in boot["catalog"]["types"])
    assert boot["catalog"]["subject_about"] == schema.a_an(schema.mid_sentence(boot["catalog"]["subject_label"]))
    assert "`a ${" not in JS.split("function aboutOptions()")[1].split("function addState")[0]


def test_the_starters_for_a_new_workflow_and_new_blocks_are_json_that_opens_with_no_problems(hub, server):  # noqa: F811
    from nova import blocks as blockmod
    from nova.web.server import NEW_BLOCKS, App
    source = App(hub, dev=True)._new_workflow(hub.member("jo"))
    assert remarks.is_json(source) and remarks.dumps(remarks.raw(source)) == source
    hub.check_workflow(source)   # no problems
    code, page = call(server, "GET", "/workflows/new", token(hub, "jo"))
    boot = json.loads(re.search(r'id="wf-boot">(.*?)</script>', page, re.S).group(1))
    assert boot["data"] and not boot["problems"]
    for runtime, text in NEW_BLOCKS.items():
        assert remarks.is_json(text) and remarks.dumps(remarks.raw(text)) == text, runtime
        assert blockmod.parse(text, hub.pack).runtime == runtime


def _boot(hub, server, path="/workflows/new"):  # noqa: F811
    code, page = call(server, "GET", path, token(hub, "jo"))
    return json.loads(re.search(r'id="wf-boot">(.*?)</script>', page, re.S).group(1))


def test_the_catalog_lists_each_action_with_its_declared_parameters_and_each_type_with_its_fields(hub, server):  # noqa: F811
    from nova.engine import CORE_ACTION_PARAMS, CORE_ACTION_WORDS
    cat = _boot(hub, server)["catalog"]
    by_id = {a["id"]: a for a in cat["actions"]}
    assert [a["id"] for a in cat["actions"]] == sorted(by_id)               # sorted, each one once
    assert all(set(a) == {"id", "title", "from", "source", "params", "open"} for a in cat["actions"])
    update = by_id["record.update"]
    assert update["source"] == "core" and update["title"] == CORE_ACTION_WORDS["record.update"] and not update["open"]
    assert [p["name"] for p in update["params"]] == [p["name"] for p in CORE_ACTION_PARAMS["record.update"]]
    assert {"name", "label", "type"} <= set(update["params"][0]) and update["params"][1]["type"] == "object"
    assert by_id["context.set"]["open"] is True and by_id["context.set"]["params"] == []
    assert "notice.send" in by_id and "record.child" in by_id
    # an action of a module is a module's, and one that declares nothing has no parameters (the JSON box stays)
    hub.pack.actions["yard.odd"] = lambda *a: {}
    odd = {a["id"]: a for a in _boot(hub, server)["catalog"]["actions"]}["yard.odd"]
    assert odd["source"] == "module" and odd["params"] is None and odd["title"] == "yard.odd"
    # the fields of the record types a person may pick, for an object parameter such as set to take its names from
    main = cat["subject"]
    names = {f["name"] for f in cat["record_fields"][main]}
    assert names and names <= {f["path"] for f in hub.record_type(main).fields}
    assert set(cat["record_fields"]) == {t["id"] for t in cat["types"]}
    assert {"name", "label", "type"} == set(cat["record_fields"][main][0])
    # a field that holds a list says so: the form offers it for no date and no one person
    field = next(f for f in hub.record_type(main).fields if f["path"] == cat["record_fields"][main][0]["name"])
    field["list"] = True
    assert _boot(hub, server)["catalog"]["record_fields"][main][0]["list"] is True


def test_the_editor_offers_an_approved_own_action_with_its_declared_parameters_and_not_one_only_proposed(hub, server):  # noqa: F811
    import json as _json
    from conftest import M
    doc = {"id": "tidy-note", "title": "Tidy a note", "record": "Task", "writes": {"comment": True},
           "params": [{"name": "by", "type": "member", "required": True, "label": "Who comments"}],
           "code": "def run(input):\n    return {'comment': 'tidied'}\n"}
    version = hub.propose_action(M(hub, "jo"), _json.dumps(doc))["version"]
    assert "own.tidy-note" not in {a["id"] for a in _boot(hub, server)["catalog"]["actions"]}      # only proposed
    hub.approve_action(M(hub, "rana"), "tidy-note", version)
    by_id = {a["id"]: a for a in _boot(hub, server)["catalog"]["actions"]}
    own = by_id["own.tidy-note"]
    assert own["source"] == "own" and own["title"] == "Tidy a note" and own["open"] is False
    assert [(p["name"], p["type"]) for p in own["params"]] == [("by", "member")]
    assert [a["id"] for a in _boot(hub, server)["catalog"]["actions"]] == sorted(by_id)


def test_the_bar_with_problems_sits_in_the_page_and_does_not_cover_the_diagram():
    from nova.web.assets import CSS
    assert ".ed-bar{position:sticky;bottom:0" in CSS                                  # the bar stays in view when all is well
    assert ".ed-bar:has(.ed-problems){position:static}" in CSS                      # a list of problems is in the flow


def test_a_parameter_the_form_does_not_know_is_kept_on_the_way_through_and_the_check_names_it(hub, server):  # noqa: F811
    model = json.loads(json.dumps(MODEL))
    model["edge"][1]["do"][0]["params"]["future_key"] = {"kept": [1, 2]}
    assert remarks.raw(editor_text(model))["edge"][1]["do"][0]["params"]["future_key"] == {"kept": [1, 2]}
    res = json.loads(call(server, "POST", "/api/workflows/check", token(hub, "jo"), body={"model": model})[1])
    assert not res["ok"] and any("message.send has no parameter 'future_key'" in p for p in res["problems"])
    assert "(parameters: " in " ".join(res["problems"])
    del model["edge"][1]["do"][0]["params"]["future_key"]
    assert json.loads(call(server, "POST", "/api/workflows/check", token(hub, "jo"), body={"model": model})[1])["ok"]


def test_the_due_date_and_assignee_keys_are_read_as_written_and_a_bad_value_is_named(hub, server):  # noqa: F811
    given = {"due": "{{record.renewal + 2y}} - 1d", "priority": "urgent", "escalate_to": "workshop-manager",
             "people_role": "workshop-assistant"}
    named = {"due": "1d", "assign_to": "{{run.record.generalPractitioner}}"}   # MODEL's ways out list no group

    def check(sort):
        model = json.loads(json.dumps(MODEL))
        model["state"][1]["work"][0].update(sort)
        model["state"][2]["work"][0].update({"due": "4h", "default_to": "mover"})
        return json.loads(call(server, "POST", "/api/workflows/check", token(hub, "jo"), body={"model": model})[1])

    res = check(given)
    assert res["ok"], res["problems"]
    wf = parse(res["source"])
    assert {k: getattr(wf.step("sort"), k) for k in given} == given
    assert wf.step("decide").due == "4h" and wf.step("decide").default_to == ["mover"]
    res = check(named)
    assert res["ok"], res["problems"]
    assert parse(res["source"]).step("sort").assign_to == named["assign_to"]
    emptied = {k: "" for k in [*given, "assign_to"]} | {"default_to": []}          # what an emptied control leaves
    res = check(emptied)
    assert res["ok"], res["problems"]
    assert not set(emptied) & set(res["data"]["state"][1]["work"][0])
    for key, bad, said in (("due", "soon", "due is a duration"), ("priority", "high", "priority is normal or urgent"),
                           ("escalate_to", "nobody", "no group 'nobody'"), ("people_role", "nobody", "no group 'nobody'"),
                           ("default_to", ["gibberish"], "default_to is")):
        res = check({"due": "1d", key: bad})
        assert any(said in p for p in res["problems"]), (key, res["problems"])
    assert any("escalate_to needs a due time" in p for p in check({"escalate_to": "workshop-manager"})["problems"])


def test_a_blank_an_automation_writes_is_kept_so_it_still_clears_the_field(hub):
    model = json.loads(json.dumps(MODEL))
    params = {"ref": "{{run.record}}", "set": {"reason": "", "people": [], "required": False, "until": None}}
    model["edge"][1]["do"][0]["params"] = params
    model["edge"][1]["help"] = ""  # an emptied box of the form
    edge = remarks.raw(editor_text(model))["edge"][1]
    assert edge["do"][0]["params"] == params and "help" not in edge


def _params(flow):
    """What each step of a workflow's text is given: ``{(state or way out, step): params}``."""
    return {(o["id"], s["id"]): s.get("params") or {} for key, inner in (("state", "work"), ("edge", "do"))
            for o in flow.get(key, []) for s in o.get(inner, [])}


def test_every_installed_workflow_does_the_same_after_the_editor_writes_it_out(hub):
    flows = [remarks.raw(hub.workflow(w["workflow"].id)[1]["source"]) for w in hub.workflows()]
    blanks = 0
    for flow in flows:
        out = remarks.raw(editor_text(flow))
        assert _params(out) == _params(flow), flow["id"]
        blanks += json.dumps(list(_params(flow).values())).count('""')
    assert blanks  # the workshop's own workflows write some


def test_the_page_draws_the_typed_form_and_the_json_toggle():
    for word in ("function actionForm(", "function paramControl(", "function objectControl(", "Insert from the run",
                 "Edit as JSON", "data-params-toggle", "cat.record_fields"):
        assert word in JS, word
    assert "cat.actions.map((a) => [a, a])" not in JS   # the action list is objects now


def test_a_field_in_a_scheme_a_person_may_not_read_is_not_offered_to_them(hub):
    from nova.web.server import App
    app = App(hub, dev=True)
    people = [m for m in hub.members("person") if hub.may_read(m, "Visit")]
    reads = {m["id"]: [f["name"] for f in app._catalog(m)["record_fields"]["Visit"]] for m in people}
    hidden = {m: names for m, names in reads.items() if not hub.allowed(hub.member(m), "view", ("scheme", "workshop-service"))}
    seen = {m: names for m, names in reads.items() if m not in hidden}
    assert hidden and seen, reads.keys()      # someone on each side of the scheme
    paths = {f["path"] for f in hub.record_type("Visit").classed_fields}
    assert paths and all(paths <= set(names) for names in seen.values())
    assert all(not paths & set(names) and names for names in hidden.values()), hidden


def test_the_editors_group_list_offers_every_group_in_force_the_organizations_own_among_them(hub, server):  # noqa: F811
    assert "night-shift" not in [r["id"] for r in _boot(hub, server)["catalog"]["roles"]]
    one, other = [m for m in hub.members() if hub.is_policy_owner(m) and m["kind"] == "person" and m["status"] == "active"][:2]
    row = hub.propose_group(one, "Night shift")
    assert "night-shift" not in [r["id"] for r in _boot(hub, server)["catalog"]["roles"]]   # (not yet approved)
    hub.approve_policy(other, "group", row["key"], row["version"])
    cat = _boot(hub, server)["catalog"]
    assert {r["id"] for r in cat["roles"]} == {r["id"] for r in hub.roles()} and "night-shift" in [r["id"] for r in cat["roles"]]
    assert "night-shift" in cat["gates"]["groups"]


def test_a_key_whose_blank_says_something_is_written_as_it_is():
    model = {"id": "held", "title": "Held", "state": [{"id": "here", "label": "Here", "signatures": [], "work": []}],
             "edge": [{"id": "go", "from": "here", "to": "here", "out_of_use": {}, "drop_revision": {"clear": []}}]}
    doc = remarks.raw(editor_text(model))
    assert doc["state"][0]["signatures"] == [] and doc["edge"][0]["out_of_use"] == {} and doc["edge"][0]["drop_revision"] == {"clear": []}
