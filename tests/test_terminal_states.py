"""A state says that the work on its record is finished there (``terminal``, issue #602): on a workflow's state, and in the lifecycle of a type
for the values its workflow has no state for. ``RecordType.is_terminal`` is the one answer. A new version is refused until it is said; a
version in force since before is read as if its states with no way out said so."""
import json
from pathlib import Path

import pytest

from nova import schema, workflows
from nova.catalog import lifecycle_fit
from nova.hub import Hub, Invalid
from nova.schema import DefinitionError as TypeProblems
from nova.states import terminal_states
from conftest import M, give_workflow_to, item_for, run_on
from test_core_is_neutral import yard  # noqa: F401  (the boatyard, built once)
from test_pending_checks import _problems, _yard_job
from test_subtasks import HEAD
from test_subtasks import TYPE as WRITEUP
from test_subtasks import edge, state, task

ROOT = Path(__file__).resolve().parents[1]
SHIPPED = sorted(ROOT.glob("modules/*/workflows/*.json"))


def _state(d, sid) -> dict:
    return next(s for s in d["state"] if s["id"] == sid)


def _unmark(*ids):
    """The boatyard's job workflow with the mark taken off these states (all, when none is named)."""
    def change(d):
        for s in d["state"]:
            if not ids or s["id"] in ids:
                s.pop("terminal", None)
    return _yard_job(change)


# ------------------------------------------------------------------------------------------------- a new version says it
def test_a_state_nothing_leads_out_of_says_that_the_work_is_finished_there(yard):  # noqa: F811
    hub, _ = yard
    with pytest.raises(workflows.DefinitionError) as refused:
        hub.check_workflow(_unmark("dropped"))
    said = [p for p in refused.value.problems if "nothing leads out of it" in p]
    assert len(said) == 1 == len(refused.value.problems) and "Dropped" in said[0] and '"terminal": true' in said[0]
    assert said[0].place == ("state", 4)                                        # which one, for the editor to show
    assert hub.check_workflow(_yard_job(lambda d: None)).id == "yard-job"


def test_it_may_be_given_a_way_out_in_place_of_the_mark():
    def reopened(d):
        s = _state(d, "dropped")
        del s["terminal"]
        s["work"] = [{"id": "ask-again", "title": "Ask again", "kind": "task", "fields": [{"name": "said", "type": "text"}]}]
        d["edge"].append({"id": "again", "label": "Estimate it again", "from": "dropped", "to": "estimating"})
    shape = workflows.parse(_yard_job(reopened)).shape
    assert terminal_states(shape) == ["done"] and "unmarked" not in shape


def test_a_workflow_with_states_marks_at_least_one(yard):  # noqa: F811
    hub, _ = yard

    def round_and_round(d):                                                      # no state is an end, and none is marked
        d["state"] = [s for s in d["state"] if s["id"] not in ("done", "dropped")]
        for x in d["edge"]:
            x["to"] = "estimating" if x["to"] in ("done", "dropped") else x["to"]
    said = _problems(hub, _yard_job(round_and_round))
    assert any("say of at least one state that the work on the record is finished there" in p for p in said), said


@pytest.mark.parametrize("work", [
    {"id": "tidy", "title": "Tidy up", "kind": "task", "fields": [{"name": "said", "type": "text"}]},
    {"id": "tidy", "title": "Sign it off", "kind": "gate", "signer": "person", "meaning": "I am done with it"},
    {"id": "tidy", "title": "Tell the office", "kind": "automation", "action": "notice.send", "params": {"to": ["bo"], "text": "Done"}},
], ids=["task", "decision", "automation"])
def test_a_finished_state_holds_no_work_for_anyone(yard, work):  # noqa: F811
    hub, _ = yard

    def busy(d):
        _state(d, "done")["work"] = [work]
        d["edge"].append({"id": "again", "from": "done", "to": "estimating"})
    said = _problems(hub, _yard_job(busy))
    assert any("Done" in p and "holds no work for anyone" in p for p in said), said


def test_a_wait_may_stand_in_a_finished_state_and_an_edge_may_leave_it():
    def recalled(d):
        _state(d, "done")["work"] = [{"id": "in-force", "title": "Until it is asked for again", "kind": "wait", "until": "record.asked_for == 'engine'"}]
        d["edge"].append({"id": "again", "from": "done", "to": "estimating"})
    shape = workflows.parse(_yard_job(recalled)).shape
    assert terminal_states(shape) == ["done", "dropped"] and "unmarked" not in shape


def test_the_mark_is_yes_or_no(yard):  # noqa: F811
    hub, _ = yard
    said = _problems(hub, _yard_job(lambda d: _state(d, "done").update(terminal="yes")))
    assert any("terminal is true or false" in p for p in said), said


def test_a_workflow_that_only_acts_marks_nothing(yard):  # noqa: F811
    hub, _ = yard
    tell = {"id": "tell", "title": "Tell the office", "action": "notice.send", "params": {"to": ["bo"], "text": "Good morning"}}
    source = json.dumps({"id": "yard-tell", "title": "Tell", "record": "Job", "summary": "It only tells the office.", "start": {"do": [tell]}})
    assert hub.check_workflow(source).id == "yard-tell"


# ------------------------------------------------------------------------------------------------------------- one from before
def test_a_version_from_before_the_mark_still_runs_and_its_states_with_no_way_out_count(yard):  # noqa: F811
    hub, _ = yard
    old = hub.check_workflow(_unmark(), legacy=True)                              # as it is read at a start, and when it is installed
    assert terminal_states(old.shape) == ["done", "dropped"]
    d = json.loads((ROOT / "tests/packs/neutral/types/Job.json").read_text())
    d["lifecycle"]["terminal"] = ["working"]                                       # what its type lists has nothing to disagree with
    assert lifecycle_fit(schema.parse(json.dumps(d)), old) == []


UNTIL = '[[state.work]]\nid = "stands"\ntitle = "Until it is written again"\nkind = "wait"\nuntil = "record.title == \'again\'"\n'
AGAIN = (HEAD + state("draft", task("piece", script=False)) + state("done", "terminal = true\n" + UNTIL)
         + edge("written", "draft", "done") + edge("again", "done", "draft"))


def test_a_record_begun_before_the_mark_is_finished_where_the_version_in_force_says_so(hub, monkeypatch):
    rana, amara = M(hub, "rana"), M(hub, "amara")
    kind = WRITEUP.replace("abandoned = {", 'abandoned = { "done" = "done",').replace(', "review" = "review"', "").replace('"draft", "review", "done"', '"draft", "done"')
    hub.approve(amara, "type", "Writeup", hub.propose("type", rana, kind, "one")["version"])
    check = Hub.check_workflow
    with monkeypatch.context() as before:                                          # approved when nobody asked for the mark
        before.setattr(Hub, "check_workflow", lambda self, source, **how: check(self, source, legacy=True))
        old = AGAIN.replace("terminal = true\n", "")
        hub.approve_workflow(amara, "pieces-flow", hub.propose_workflow(rana, old, "one")["version"])
    give_workflow_to(hub, "pieces-flow", "workshop-technician")
    ref = f"Writeup/{hub.create_record(amara, 'Writeup', {'title': 'Hoist report'})['id']}"
    run = run_on(hub, ref, "pieces-flow")
    hub.engine.complete(amara, item_for(hub, run, "piece"), {"note": "a"})

    def finished():
        rec = hub.records.read(*ref.split("/"))
        assert rec["status"] == "done" and hub.engine.run(run["id"])["status"] == "running"
        return hub.type_for(hub.record_type("Writeup"), rec).is_terminal("done")
    assert not finished()                                                          # it has a way out, and nothing says otherwise yet
    hub.approve_workflow(amara, "pieces-flow", hub.propose_workflow(rana, AGAIN, "it says where the work is finished")["version"])
    assert finished()


def test_the_colour_of_a_state_does_not_say_it_is_finished():
    def shape(tone):
        doc = json.loads((ROOT / "tests/packs/neutral/workflows/yard-job.json").read_text())
        _state(doc, "working")["tone"] = tone
        return workflows.parse(json.dumps(doc)).shape
    assert terminal_states(shape("done")) == terminal_states(shape("active")) == ["done", "dropped"]


# ------------------------------------------------------------------------------------------------------------------- a type
TYPE = {"id": "Errand", "label": "Errand", "scheme": "yardwork", "title": "{what}",
        "field": [{"name": "what", "type": "string", "required": True},
                  {"name": "status", "type": "choice", "choices": ["open", "done", "dropped"]}],
        "lifecycle": {"field": "status", "initial": "open", "terminal": ["done", "dropped"],
                      "transition": [{"from": ["open"], "to": "done"}, {"from": ["open"], "to": "dropped"}]}}


def _type(**lc) -> str:
    return json.dumps({**TYPE, "lifecycle": {k: v for k, v in {**TYPE["lifecycle"], **lc}.items() if v is not None}})


def test_a_type_without_a_workflow_lists_its_finished_states(yard):  # noqa: F811
    hub, _ = yard
    rt = hub.check_definition("type", _type())
    assert [st for st in rt.states() if rt.is_terminal(st)] == ["done", "dropped"] and not rt.is_terminal(None)
    with pytest.raises(TypeProblems) as refused:
        hub.check_definition("type", _type(terminal=["done"]))
    assert refused.value.problems == ["lifecycle.terminal: no move leaves 'dropped': list it here, for the work on a record is finished there, "
                                      "or give it a move out"]
    old = hub.check_definition("type", _type(terminal=None), legacy=True)         # in force since before
    assert old.is_terminal("done") and old.is_terminal("dropped") and not old.is_terminal("open")


@pytest.mark.parametrize("more", [{"abstract": True}, {"abandoned": {"open": "open"}}], ids=["abstract", "walked by a workflow"])
def test_a_type_is_not_asked_of_states_a_workflow_it_does_not_name_walks(yard, more):  # noqa: F811
    """The kinds of an abstract type have the workflows, and a type comes into force before the workflow that walks its records."""
    hub, _ = yard
    d = json.loads(_type(terminal=None, **{k: v for k, v in more.items() if k == "abandoned"}))
    assert hub.check_definition("type", json.dumps({**d, **{k: v for k, v in more.items() if k == "abstract"}})).is_terminal("done")


def test_a_value_no_record_comes_to_is_not_asked_about(yard):  # noqa: F811
    """A type under another has its parent's values, and its own workflow may have no state for one: nothing brings a record there."""
    hub, _ = yard
    d = json.loads(_type())
    d["field"][-1]["choices"] = ["open", "asked", "done", "dropped"]
    assert hub.check_definition("type", json.dumps(d)).id == TYPE["id"]
    d["lifecycle"]["starts"] = ["open", "asked"]                                   # a record may begin there
    with pytest.raises(TypeProblems, match="no move leaves 'asked'"):
        hub.check_definition("type", json.dumps(d))


def test_a_finished_state_of_a_type_may_have_a_move_out(yard):  # noqa: F811
    hub, _ = yard
    again = TYPE["lifecycle"]["transition"] + [{"from": ["done"], "to": "open", "label": "Open it again"}]
    rt = hub.check_definition("type", _type(transition=again))
    assert rt.is_terminal("done") and not rt.is_final("done")
    assert not hub.check_definition("type", _type(transition=again, terminal=["dropped"])).is_terminal("done")


@pytest.mark.parametrize("given, says", [("done", "a list of its states"), (["shut"], "'shut' is not one of its states")])
def test_what_a_type_lists_is_a_list_of_its_states(given, says):
    with pytest.raises(TypeProblems) as refused:
        schema.parse(_type(terminal=given))
    assert any(p.startswith("lifecycle.terminal: ") and says in p for p in refused.value.problems), refused.value.problems


def test_a_type_and_its_workflow_that_disagree_are_refused_in_words(yard):  # noqa: F811
    hub, _ = yard
    d = json.loads((ROOT / "tests/packs/neutral/types/Job.json").read_text())
    flow = hub.check_workflow(_yard_job(lambda x: None))
    d["lifecycle"]["terminal"] = ["done"]                                          # the workflow says so too
    assert lifecycle_fit(schema.parse(json.dumps(d)), flow) == []
    d["lifecycle"]["terminal"] = ["working"]
    [said] = lifecycle_fit(schema.parse(json.dumps(d)), flow)
    assert said.startswith("lifecycle.terminal: 'working' is a state of the yard-job workflow, which does not say that the work is finished there")
    mel = hub.member("mel") or next(m for m in hub.members() if hub.is_policy_owner(m))
    with pytest.raises(Invalid) as refused:
        hub.approve(mel, "type", "Job", hub.propose("type", mel, json.dumps(d), "It is finished while it is worked on")["version"])
    assert any(said in p for p in refused.value.problems), refused.value.problems


def test_a_record_s_type_has_the_marks_of_its_workflow(yard):  # noqa: F811
    hub, _ = yard
    rt = hub.record_type("Job")
    assert [st for st in rt.states() if rt.is_terminal(st)] == ["done", "dropped"]


# ------------------------------------------------------------------------------------------------------------- what ships
@pytest.mark.parametrize("path", SHIPPED, ids=lambda p: p.stem)
def test_every_shipped_workflow_says_where_its_work_is_finished(path):
    assert not (workflows.parse(path.read_text()).shape or {}).get("unmarked")


def test_a_submission_is_finished_in_the_four_ways_it_can_end_and_a_document_once_released():
    flow = {p.stem: workflows.parse(p.read_text()).shape for p in SHIPPED}
    assert terminal_states(flow["sbir-submission"]) == ["selected", "not-selected", "withdrawn-after", "withdrawn"]
    assert terminal_states(flow["dms-document"]) == ["released", "superseded", "discarded"]
