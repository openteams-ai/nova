"""Whoever approves a workflow reads where it puts a limited field where more people read; one that copies the field
itself there is refused, unless the version in force does already."""
from __future__ import annotations

import json

import pytest
from conftest import M
from gates_yard import a_yard
from test_carried_values import HOURS, WITH_THE_AGENT, estimate, flow, limit, noted, said
from test_gates_asked import use

from nova import agent_writes, field_lines
from nova.hub import Invalid


@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    def edit(doc):
        doc["access"]["workflows"]["yard-watch"] = {"start": ["yard-lead"]}
    return a_yard(tmp_path_factory.getbasetemp() / "proposed", monkeypatch, key="carried-proposed", edit=edit)


def told(hub, doc) -> list[str]:
    return agent_writes.told(hub, hub.check_workflow(json.dumps(doc)))


@pytest.mark.parametrize("write, place", [(said("{{record.hours}}"), "What to do"), (noted("{{record.hours}}"), "a comment")])
def test_a_plain_copy_to_where_more_people_read_is_refused(hub, write, place):
    limit(hub)
    with pytest.raises(Invalid) as e:
        use(hub, flow(write))
    assert any(f"it copies the hours of yard jobs into {place}, which more people read" in p for p in e.value.problems), e.value.problems


def test_one_the_organization_runs_already_is_only_said(hub):
    use(hub, flow(said("{{record.hours}}")))
    limit(hub)
    use(hub, flow(said("{{record.hours}}"), title="Watch the yard again"))
    assert "“Say” copies the hours of yard jobs into What to do, which more people read: the run stops there, and nothing is written." \
        in told(hub, flow(said("{{record.hours}}")))


def test_what_is_carried_there_is_said_and_not_refused(hub):
    limit(hub)
    doc = flow(HOURS, said("{{keep.hours}}"))
    use(hub, doc)
    assert "“Say” writes what came from the hours of yard jobs into What to do, which more people read: the run stops there, and " \
        "nothing is written." in told(hub, doc)


def walk():
    return {"id": "yard-watch", "title": "Watch the yard", "record": "Job", "start": {"to": "guessing"},
            "state": [{"id": "guessing", "label": "Guessing", "work": [{**estimate("yard-agent"), "context": ["record:yardwork"],
                                                                        "fields": [{"name": "note", "type": "text"}]}]},
                      {"id": "done", "label": "Done", "terminal": True}],
            "edge": [{"id": "out", "from": "guessing", "to": "done", "do": [said("{{guess.note}}")]}]}


def test_an_agent_shown_a_field_whose_answer_goes_on_is_said(hub):
    limit(hub, WITH_THE_AGENT)
    lines = told(hub, walk())
    assert any(x.startswith("An agent doing “Guess” is shown the hours of yard jobs, which only ") and "“Say” writes what is answered "
               "there into What to do, which more people read. The run stops there when an agent answered." in x for x in lines), lines
    use(hub, walk())


def test_nothing_is_said_where_nothing_is_limited(hub):
    assert not [x for x in told(hub, flow(HOURS, said("{{keep.hours}}"))) if "more people" in x]


def test_whoever_approves_a_limit_is_told_of_a_workflow_that_carries_the_field(hub):
    use(hub, flow(HOURS, said("{{keep.hours}}")))
    lines = [{"types": ["Job"], "fields": {"Job": {"hours": {"view": ["yard-lead"]}}}}]
    assert [who for _, who in field_lines.copies(hub, [], lines)] == [[f"the workflow {hub.workflow('yard-watch')[0].title}"]]


def test_a_plain_copy_is_refused_of_a_workflow_that_comes_with_others(hub):
    limit(hub)
    skill = {"id": "yard-letter", "title": "Write a yard letter", "instructions": "Write a short letter.",
             "output": [{"name": "letter", "type": "text"}]}
    items = [{"kind": "workflow", "id": "yard-watch", "source": json.dumps(flow(said("{{record.hours}}")))},
             {"kind": "skill", "id": "yard-letter", "source": json.dumps(skill)}]
    with pytest.raises(Invalid) as e:
        hub.propose_together(M(hub, "una"), items)
    assert any("it copies the hours of yard jobs into What to do, which more people read" in p for p in e.value.problems), e.value.problems
