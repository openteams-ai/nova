"""A step names an action of the organization's own where it named only a module's provider (#770): in ``warn``, and for the
form and the lines of an answer. It is asked as whoever does the step."""
import pytest

from builders.agent_writes import AGENT
from conftest import M
from nova import context_actions, limits
from nova.hub import Invalid
from test_advance import CHORE_FLOW, CLOSER, _chore, _go, _run, _said, _status, chores  # noqa: F401
from test_context_action import a_problem, approved, item, looking, made, refused, showing, started, view, web  # noqa: F401

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

LINES = """def run(input, nova):
    return {'lines': sorted(r['fields']['title'] for r in nova.records.find('Slip'))}
"""
FORM = """def run(input, nova):
    return {'lines': ['door', 'gate'], 'form': [{'name': 'colour', 'label': 'Colour of ' + input['record']['fields']['note'],
                                              'type': 'string', 'required': True}]}
"""


def slips(code, **over):
    return showing(code=code, asks={"Slip": ["title"]}, reads=["note"], **over)


def warnings(hub, run, who):
    wf = hub.workflow_of(run)[0]
    return hub.engine.warnings(M(hub, who), run, wf.step("look"))


def test_warn_says_the_lines_the_action_gives_whoever_does_the_step(made):
    hub, refs = made
    closer = f"Slip/{hub.create_record(M(hub, 'amara'), 'Slip', {'title': 'Closer'})['id']}"
    hub.write_limit(limits.NOVA, closer, limits.SEE, [M(hub, "amara")["id"]], [])
    approved(hub, slips(LINES))
    run = started(hub, refs, looking(context=[], warn="action:own.show"))
    assert warnings(hub, run, "amara") == ["Closer", "Slip"]
    assert warnings(hub, run, "liam") == ["Slip"]   # read as whoever does it


def test_warn_says_what_could_not_be_checked_when_the_action_fails(made):
    hub, refs = made
    approved(hub, slips("def run(input, nova):\n    raise ValueError('wages: Thirty')\n"))
    run = started(hub, refs, looking(context=[], warn=["action:own.show"]))
    assert warnings(hub, run, "amara") == ["This could not be checked: “What is open” could not be worked out."]


def test_whoever_approves_the_workflow_reads_the_action_that_warns(made):
    hub, refs = made
    approved(hub, slips(LINES))
    started(hub, refs, looking(context=[], warn="action:own.show"))
    said = context_actions.said_to_approver(hub, hub.workflow("look")[0])
    assert any(s.startswith("the step “Look” warns whoever does it with what the action “What is open” works out") for s in said), said
    assert [t for t, _, _ in context_actions.asking(hub, "show")] == ["Look"]


def test_a_warn_that_names_no_action_in_force_is_refused(made):
    hub, _ = made
    a_problem(refused(hub, looking(context=[], warn="action:own.nothing")), "there is no action")


def test_the_form_an_action_works_out_is_asked_and_holds_the_answer(made):
    hub, refs = made
    approved(hub, slips(FORM))
    run = started(hub, refs, looking(fields=[], fields_from="action:own.show.form"))
    step, member = hub.workflow_of(run)[0].step("look"), M(hub, "amara")
    fields = hub.engine.fields_for(step, run, member)
    assert [(f["name"], f["label"], f["required"]) for f in fields] == [("colour", "Colour of Fix the gate", True)]
    work = item(hub, run, "look")["_id"]
    with pytest.raises(Invalid):
        hub.engine.complete(member, work, {})
    hub.engine.complete(member, work, {"colour": "red"})
    assert hub.engine.run(run["id"])["ctx"]["look"]["colour"] == "red"


def test_lines_for_takes_the_lines_of_an_action_in_the_context(made):
    hub, refs = made
    approved(hub, slips(FORM))
    asked = [{"name": "each", "label": "Each", "type": "list", "lines_for": "action:own.show.lines"}]
    run = started(hub, refs, looking(fields=asked))
    wf = hub.workflow_of(run)[0]
    got = hub.engine._step_view(M(hub, "amara"), item(hub, run, "look"), run, wf, wf.step("look"))
    assert got["lines_for"] == {"each": ["door", "gate"]}


@pytest.mark.parametrize("over, action, words", [
    (dict(context=[], fields_from="action:own.show.form"), {}, "that the step's context names"),
    (dict(fields_from="action:own.show.lines"), {}, "that the step's context names"),
    (dict(fields_from="action:own.show.form"), {"outside": "words a supplier sent"}, "pass on unmarked"),
])
def test_a_form_is_asked_only_of_an_action_in_the_context_that_says_nothing_from_outside(made, over, action, words):
    hub, _ = made
    approved(hub, slips(FORM, **action))
    a_problem(refused(hub, looking(fields=[], **over)), words)


def test_lines_of_words_from_outside_reach_an_agent_marked(web):
    hub, refs = web
    run = started(hub, refs, looking(then_a_person=True))
    approved(hub, slips(LINES, outside="words a supplier sent"))
    got = view(hub, run, AGENT)["action:own.show"]
    assert "Slip" in got["lines"][0] and got["lines"][0] != "Slip"


@pytest.mark.parametrize("answer", [
    "{}", "{'lines': 'one'}", "{'lines': [1]}", "{'form': [{'label': 'No name'}]}",
    "{'form': [{'name': 'a', 'type': 'string'}, {'name': 'a', 'type': 'string'}]}", "{'sections': [], 'more': 1}",
])
def test_an_answer_that_is_not_lines_or_a_form_is_not_shown(made, answer):
    hub, refs = made
    approved(hub, slips(f"def run(input, nova):\n    return {answer}\n"))
    run = started(hub, refs)
    assert "could not be worked out" in view(hub, run, "amara")["action:own.show"]["not_shown"]


def test_record_advance_does_not_answer_a_task_whose_form_an_action_works_out(chores):
    hub = chores
    approved(hub, showing(record="Chore", reads=["title"], asks={}, code=FORM.replace("['note']", "['title']")))
    asked = '[[state.work.fields]]\nname = "note"\ntype = "text"\nrequired = true\n'
    assert CHORE_FLOW.count(asked) == 1
    flow = CHORE_FLOW.replace(asked, 'context = ["action:own.show"]\nfields_from = "action:own.show.form"\n')
    hub.approve_workflow(M(hub, "amara"), "chore-flow", hub.propose_workflow(M(hub, "rana"), flow, "form")["version"])
    words = "the form of “Do it” is worked out for whoever does it, so a person or an agent does this step, not an automation"
    src = CLOSER.replace("{wid}", "close").replace("{to}", "checking").replace("{rtype}", "Chore")
    for ref in ("{{run.record}}", "{{record.id}}"):   # this run's record: told when it is proposed
        a_problem(refused(hub, src.replace("{{input.target}}", ref)), words)
    ref = _chore(hub)
    walked = _run(hub, ref)
    assert _said(hub, _go(hub, ref, "working"))["advanced"] is True   # a task with its own fields, as ever
    said = _said(hub, _go(hub, ref, "checking"))   # which record, only the run says
    assert said["state"] != "done" and words in str(said), said
    assert _status(hub, ref) == "working" and hub.engine.run(walked["id"])["steps"]["do"]["state"] == "active"
