"""A chat reads what Nova's and the installed modules' actions take and answer, to write a step that names one (#790)."""
import json

import pytest

from conftest import M, dms_org
from nova import engine, fields, mcp_shapes, workflows
from test_mcp import call, enable

ASK = "setup"


@pytest.fixture
def docs(hub):
    dms_org(hub)
    enable(hub, ASK)
    return hub


def ask(hub, tool: str, **args) -> dict:
    return call(hub, ASK, "rana", tool, args)["structuredContent"]


def test_the_actions_a_step_may_name_are_listed_with_whose_they_are(docs):
    listed = {d["id"]: d for d in ask(docs, "list_definitions", kind="action")["definitions"]}
    assert set(listed) == set(mcp_shapes.step_actions(docs)) | docs.own_action_keys()
    assert listed["record.create"]["from"] == "Nova" and listed["record.create"]["label"] == "Create a record"
    assert listed["dms.fill-template"]["from"] != "Nova" and "ill the released template" in listed["dms.fill-template"]["label"]
    assert all(d["label"] and len(d["label"]) <= 160 for d in listed.values())


def test_reading_one_says_what_it_takes_and_answers_from_the_form_s_own_parameters(docs):
    got = ask(docs, "read_definition", kind="action", id="dms.fill-template")
    specs = docs.pack.action_param_specs("dms.fill-template")[0]
    assert [(p["name"], p.get("required"), p.get("help")) for p in got["params"]] == [(s["name"], s.get("required"), s.get("help")) for s in specs]
    assert [c["name"] for p in got["params"] if p["name"] == "values" for c in p["columns"]] == ["field", "words"]
    assert {"{{<the step's id>.reference}}", "{{<the step's id>.id}}"} <= set(got["answers"])
    assert "new draft Document" in got["does"] and "``" not in got["does"]
    assert set(got["example"]["params"]) == {s["name"] for s in specs if s.get("required")} | {"values"}
    assert got["example"]["params"]["values"] == {"<field>": "<Words, if any>"}
    assert "a whole one may be passed on" in got["using_answers"]
    assert ask(docs, "read_definition", kind="action", id="record.create")["answers"] == ["{{<the step's id>.id}}", "{{<the step's id>.reference}}"]


def test_every_shipped_action_can_be_read_and_what_is_not_installed_cannot(docs):
    for aid in mcp_shapes.step_actions(docs):
        got = ask(docs, "read_definition", kind="action", id=aid)
        assert got["does"] and got["example"]["action"] == aid, aid
    said = call(docs, ASK, "rana", "read_definition", {"kind": "action", "id": "elsewhere.write-draft"})
    assert said["isError"] and "there is no action" in json.dumps(said)


def test_every_action_of_nova_says_what_it_writes():
    assert set(engine.CORE_ACTION_DOES) == set(engine.CORE_ACTIONS)


def test_the_words_on_a_workflow_say_where_to_look(docs):
    assert "list_definitions kind action" in " ".join(ask(docs, "read_definition", kind="workflow")["writing"])


def test_a_refused_table_says_how_it_is_written(docs):
    dms_pack = next(m for m in docs.pack.modules if m.id == "dms").module
    spec = next(s for s in dms_pack.ACTION_PARAMS["dms.fill-template"] if s["name"] == "figures")
    said = fields.param_literal_problem(spec, [1])
    assert "written as an object such as" in said and all(x in said for x in ("after the field", "dot|chart|svg", "What it is drawn from", "Caption"))
    values = next(s for s in dms_pack.ACTION_PARAMS["dms.fill-template"] if s["name"] == "values")
    assert fields.rows_shape(values) == {"<field>": "<Words, if any>"}
    assert fields.param_literal_problem(values, {"site": "North"}) is None


def test_a_step_passes_a_whole_table_of_an_own_answer_on(docs):
    """What ``using_answers`` says: an own action's text field given an object holds its JSON, which the fill reads as values."""
    held = fields.coerce([{"name": "week", "type": "text", "label": "Week"}], {"week": {"site": "North", "count": 3}})["week"]
    given = workflows.render("{{sum.week}}", {"sum": {"week": held}})
    templates = next(m for m in docs.pack.modules if m.id == "dms").module.lib.templates
    assert templates.parse_values(given, ["site", "count"]) == ({"site": "North", "count": "3"}, [])
