"""A list field that says which names each take one of its lines (``lines_for``, core contract 1.112, issue #419). A small local model
that writes a list of lines often stops after the first, so an agent on one is given a box for each name instead, which it cannot leave out,
and the lines are made of the boxes. What is shown here: the workflow check, the names in the step's view, the schema a local model is
held to and what comes back, and that nothing changes for a step without one, or for a hosted model."""

import json

import pytest

from nova import bpmn, fields, models, workflows as wfmod


def flow(field: dict, kind: str = "task") -> str:
    return json.dumps({"id": "rooms", "title": "Rooms", "summary": "x", "record": "Thing", "start": {"to": "open"},
                       "state": [{"id": "open", "label": "Open", "work": [{
                                     "id": "look", "title": "Look", "kind": kind, "skill": "s", "context": ["provider:rooms", "input.list"],
                                     "fields": [{"name": "lines", "type": "list", **field}, {"name": "why", "type": "text"}]}]},
                                 {"id": "closed", "label": "Closed", "terminal": True}],
                       "edge": [{"id": "done", "from": "open", "to": "closed"}]})


@pytest.mark.parametrize("over", ["provider:rooms.names", "input.list"])
def test_a_list_names_the_list_whose_names_each_take_a_line_and_keeps_it_through_bpmn(over):
    wf = wfmod.parse(flow({"lines_for": over}))
    assert wf.step("look").fields[0]["lines_for"] == over and "lines_for" not in wf.step("look").fields[1]
    assert wfmod.parse(bpmn.import_bpmn(bpmn.export_bpmn(wf)).source).step("look").fields == wf.step("look").fields


@pytest.mark.parametrize("field, says", [
    ({"lines_for": "provider:doors.names"}, "not one of the context entries of its task"),
    ({"lines_for": "provider:rooms.names.first"}, "not one of the context entries of its task"),
    ({"lines_for": ""}, "lines_for is for a list without choices"),
    ({"lines_for": ["a"]}, "lines_for is for a list without choices"),
    ({"lines_for": "input.list", "choices": ["a"]}, "lines_for is for a list without choices"),
    ({"lines_for": "input.list", "type": "text"}, "lines_for is for a list without choices"),
])
def test_the_workflow_check_refuses_a_bad_one_in_words(field, says):
    with pytest.raises(wfmod.DefinitionError) as exc:
        wfmod.parse(flow(field))
    assert says in " ".join(exc.value.problems)


@pytest.mark.parametrize("data, names", [
    ({"provider:rooms": {"names": ["hall", "attic", "hall"]}}, ["hall", "attic"]),     # each once, in order
    ({"provider:rooms": {"names": []}}, []), ({"provider:rooms": {}}, []), ({}, []),   # nothing to give a line for
    ({"provider:rooms": {"names": ["hall", 3]}}, []), ({"provider:rooms": {"names": ["hall", " "]}}, []),
    ({"provider:rooms": {"names": "hall"}}, [])])
def test_the_names_are_those_the_step_reads_now(data, names):
    assert wfmod.names_for(data, "provider:rooms.names") == names


# ------------------------------------------------------------------------------------------------ what a local model is held to
SPEC = [fields.normalize({"name": "lines", "type": "list", "lines_for": "provider:rooms.names", "help": "TAG | value"}),
        fields.normalize({"name": "notes", "type": "list"}), fields.normalize({"name": "why", "type": "text", "required": True})]


def asked(monkeypatch, given: dict, ctx: dict) -> tuple[dict, dict]:
    """What Ollama was sent for the step's schema, and what the call gave back for ``given``."""
    sent = {}

    def stream(url, body, headers, timeout):
        sent.update(json.loads(json.dumps(body)))
        yield {"message": {"content": json.dumps(given)}, "done": True, "done_reason": "stop"}
    monkeypatch.setattr(models, "_stream", stream)
    out = models.Ollama(url="http://ollama.invalid")("gemma", "sys", "prompt", models.envelope(fields.json_schema(SPEC)), ctx)
    return sent["format"]["properties"]["answer"], out


def test_a_local_model_is_given_a_required_box_for_each_name_and_its_boxes_come_back_as_lines(monkeypatch):
    answer = {"answer": {"lines": {"hall": "  Two doors,\n one | window ", "attic": "", "a.b-c": None}, "notes": ["n"], "why": "seen"},
              "escalate": False, "reason": "r"}
    asks, out = asked(monkeypatch, answer, {"lines_for": {"lines": ["hall", "attic", "a.b-c"]}})
    box = asks["properties"]["lines"]
    assert box["type"] == "object" and box["required"] == ["hall", "attic", "a.b-c"] == list(box["properties"]) and box["additionalProperties"] is False
    assert all(p == {"type": "string", "maxLength": models.MOST_IN_A_BOX} for p in box["properties"].values())
    assert "lines" in asks["required"] and asks["properties"]["notes"]["items"] == {"type": "string"}      # the other fields as they were
    assert out == {"answer": {"lines": ["hall | Two doors, one | window", "attic |", "a.b-c |"], "notes": ["n"], "why": "seen"},
                   "escalate": False, "reason": "r"}


@pytest.mark.parametrize("ctx", [{}, {"lines_for": {}}, {"lines_for": {"gone": ["hall"]}}])
def test_a_step_that_says_no_names_is_asked_as_before(monkeypatch, ctx):
    answer = {"answer": {"lines": ["hall | Two"], "notes": None, "why": "seen"}, "escalate": True, "reason": "r"}
    asks, out = asked(monkeypatch, answer, ctx)
    assert asks == models.envelope(fields.json_schema(SPEC))["properties"]["answer"] and out == answer


def test_the_schema_and_an_answer_with_no_boxes_are_left_as_they_were():
    schema = models.envelope(fields.json_schema(SPEC))
    was = json.dumps(schema)
    assert models.boxed(schema, {"lines": ["hall"]}) != schema and json.dumps(schema) == was       # one step's names never stay for the next
    for lines in (["hall | Two"], None):    # a server that did not hold the model to the boxes
        out = {"answer": {"lines": lines, "why": "x"}, "escalate": False, "reason": ""}
        assert models.lined(out, {"lines": ["hall"]}) == out
