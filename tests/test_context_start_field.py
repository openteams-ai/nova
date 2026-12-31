"""What a piece of work reads of the start form (``context: ["input.<name>"]``) is a field the start form has: else whoever does
the work is shown an empty line for it. The check says so wherever a workflow is written or loaded, and the editor takes the
entry away with the field (#570)."""
import json

import pytest
from conftest import M
from test_exit_takers import a_yard
from test_instead_of import BYLAW, BYLAW_CHANGED, problems_of, town, write  # noqa: F401
from test_module_workflows import install
from test_workflow_editor_in_browser import READY, done, editing, model, pick
from test_workflow_problem_places import at, check, doing, placed, start_from

from nova.hub import Invalid
from three_states import three_states  # noqa: F401 - the fixture: a new workflow with states to work on

SAYS = "step do-it: context 'input.reason': the start form has no field 'reason'"


def without_reason(hub, *left):
    return {**start_from(hub), "input": list(left)}


# --------------------------------------------------------------------------------------------------------- what is checked
def test_work_that_reads_a_start_field_there_is_none_of_is_a_problem_at_that_work(hub):
    reply = check(hub, "jo", model=without_reason(hub))
    assert reply["problems"] == [SAYS + " (it asks nothing)"]
    assert placed(reply, SAYS) == at("work", 0, 0, field="context")
    other = without_reason(hub, {"name": "why", "type": "string"})
    assert check(hub, "jo", model=other)["problems"] == [SAYS + " (it has why)"]
    with pytest.raises(Invalid) as refused:   # a proposal is refused as the live check says
        hub.propose_workflow(M(hub, "jo"), json.dumps(other), "x")
    assert refused.value.problems == [SAYS + " (it has why)"]


@pytest.mark.parametrize("entry", ["input.reason", "input", "input.reason.part"])
def test_a_field_the_start_form_has_a_part_of_it_and_the_whole_form_are_read_as_before(hub, entry):
    doc = start_from(hub)
    doing(doc)["context"] = [entry]
    assert check(hub, "jo", model=doc)["problems"] == []


def test_a_start_field_with_a_problem_of_its_own_is_not_said_to_be_missing_too(hub):
    doc = start_from(hub)
    doc["input"][0]["type"] = "nope"
    problems = check(hub, "jo", model=doc)["problems"]
    assert problems and not [p for p in problems if "has no field" in p], problems


def test_one_in_force_since_before_runs_on(hub, monkeypatch):
    doc = without_reason(hub)
    with monkeypatch.context() as before:
        real = type(hub.pack).check_workflow
        before.setattr(type(hub.pack), "check_workflow", lambda self, wf: [p for p in real(self, wf) if SAYS not in p])
        hub.approve_workflow(M(hub, "rana"), doc["id"], hub.propose_workflow(M(hub, "jo"), json.dumps(doc), "x")["version"])
    assert doc["id"] in {w["workflow"].id for w in hub.workflows()}
    customer = next(r for r in hub.records.search("Customer"))
    run = hub.engine.start(M(hub, "rana"), doc["id"], record=f"Customer/{customer['id']}", inputs={}, via_automation=True)
    assert hub.engine.run(run["id"])["status"] == "running"


# ------------------------------------------------------------------------------------------------- where it is loaded from
def test_a_module_that_brings_such_a_workflow_is_refused(town):  # noqa: F811
    doc = json.loads(json.dumps(BYLAW_CHANGED))
    doc["state"][0]["work"][0]["context"].append("input.reason")
    write(town.root, "bylaw", [BYLAW], [doc], requires=["notice"])
    assert "context 'input.reason': the start form has no field 'reason'" in problems_of(lambda: install(town, "bylaw"))


def test_an_organization_with_such_a_workflow_is_not_set_up(tmp_path, monkeypatch):
    def gone(path):
        file = path / "workflows" / "yard-job.json"
        doc = json.loads(file.read_text())
        doing(doc).setdefault("context", []).append("input.reason")
        file.write_text(json.dumps(doc))
    words = problems_of(lambda: a_yard(tmp_path, monkeypatch, lambda doc: None, gone))
    assert "the workflow yard-job in" in words and "the start form has no field 'reason' (it has job)" in words


# --------------------------------------------------------------------------------------------------------------- the editor
@pytest.mark.integration   # a browser
def test_removing_a_start_field_takes_it_from_what_every_work_reads(hub):
    with editing(hub) as page:
        page.until(READY)
        before = model(page)
        kept = [c for c in doing(before)["context"] if c != "input.reason"]
        assert kept and "input.reason" in doing(before)["context"]
        page.click(pick("start"))
        page.click("#wf-panel .ed-fields [aria-label='remove field']")
        done(page)
        after = model(page)
        assert not after.get("input") and doing(after)["context"] == kept
        assert check(hub, "jo", model=after)["problems"] == []
        page.click(pick("work:doing:do-it"))
        assert page.run("[...document.querySelectorAll('#wf-panel input')].every((i) => !i.value.includes('input.reason'))")
        done(page)
        page.click("[data-undo]")                                                  # one step: the field and what reads it
        back = model(page)
        assert back["input"] == before["input"] and doing(back)["context"] == doing(before)["context"]
