"""The round of changes after a score as an organization's own (#770): ``modules/sbir/own/pick-changes``, ``check-score`` and ``check-improve``
with document control's ``dms-scoring``, ``dms-changes``, ``dms.save-changes`` and ``dms.leave-suggestions``, held to the module.
The submission of ``tests/test_sbir_scores.py``; everything is invented."""
import json

import pytest

from conftest import set_access
from dmslib import filecomments
from nova import context_actions
from nova.fields import ONCE
from nova.hub import Invalid, ProviderMissing
from test_dms_scores import NOVA
from test_sbir import AGENT, NOON, WF, firm, package_docs, read, web  # noqa: F401
from test_sbir_dossier import team  # noqa: F401
from test_sbir_scores import REVIEWER, CLAIM, abstract, begin, cover, dms, filled, held, lib  # noqa: F401 - filled is a fixture
from test_sbir_setup_own import own_action

WID = "changes-of-our-own"


@pytest.fixture
def scored(filled):  # noqa: F811
    """The fill done, and one round open on the submission: a criterion and a check."""
    h = filled
    begin(h)
    h.run = next(r for r in h.engine.runs(record=h.ref, limit=20) if r["workflow_id"] == WF)
    for name in ("check-score", "check-improve", "pick-changes"):
        own_action(h, name)
    return h


def round_of(h, criteria=True):
    got = lib(h).assessment_of(read(h, h.ref))
    if got["rounds"] and not got["rounds"][-1].get("closed"):
        lib(h).close_round(h, NOVA, h.ref)
    lib(h).start_round(h, NOVA, h.ref, title="A score", criteria=[{"name": "The team", "asks": "Can they?", "weight": 1}] if criteria else [],
                       checks=[{"id": "agree", "title": "Things agree", "asks": "Do they?"}])


def given(h, provider, who):
    step = h.workflow(WF)[0].step("score" if provider == "dms-scoring" else "improve")
    return {f"provider:{provider}": h.pack.providers[provider](h.engine, h.run, step, h.member(who))}


def own_check(h, aid, values, inputs, who):
    return h.answer_refusal(aid, by={"id": who, "kind": h.member(who)["kind"]}, answer=values, inputs=inputs)


def module_check(h, skill, values, who):
    return h.pack.guards[skill](values, {"run": {"record": h.ref}, "by": {"id": who, "kind": h.member(who)["kind"]}, "step": "x"}, h)


def held_to(h, aid, skill, values, inputs, who):
    """The own check says of an answer what the module's guard says: nothing when it says nothing, each problem, and whether it says it once."""
    theirs, ours = module_check(h, skill, values, who), own_check(h, aid, values, inputs, who)
    assert bool(theirs) == bool(ours), (values, theirs, ours)
    if ours:
        assert ours.startswith(ONCE) == all(p.startswith(ONCE) for p in theirs), (values, theirs, ours)
        for problem in theirs:
            assert problem.removeprefix(ONCE) in ours, (values, problem, ours)
    return theirs


def test_the_check_of_a_score_says_what_the_module_s_guard_says(scored):
    h = scored
    round_of(h)
    inputs = given(h, "dms-scoring", REVIEWER)
    k = cover(h)
    text = next(line for d in lib(h).read_package(h, h.ref) if d["key"] == k for s in d["sections"] for line in s["text"].splitlines() if len(line) >= 30)
    good = {"score": 3, "why": "No numbers.", "passages": [f"{k} | | {text}"], "suggestions": [f"{k} | abstract | better | some | agent | Add a number."]}
    assert held_to(h, "check-score", "sbir-reviewer", good, inputs, REVIEWER) == []
    for bad in ({"score": 7}, {"score": 2.5}, {"score": None}, {"passages": [f"{k} | | We have won forty awards already"]}, {"passages": ["a line"]},
                {"passages": [f"DOC-999 | | {text}"]}, {"passages": [f"{k} | | The"]}, {"passages": good["passages"] * 5},
                {"suggestions": [f"{k} | The Budget | better | some | agent | x y z"]}, {"suggestions": [f"{k} | abstract | worse | some | agent | x"]},
                {"suggestions": ["a | line"]}, {"suggestions": [good["suggestions"][0]] * 9}, {"why": " "}, {"passages": []},
                {"score": 9, "why": ""}):
        assert held_to(h, "check-score", "sbir-reviewer", {**good, **bad}, inputs, REVIEWER), bad
    assert held_to(h, "check-score", "sbir-reviewer", {"score": 9}, inputs, "ethan") == []
    round_of(h, criteria=False)
    inputs = given(h, "dms-scoring", REVIEWER)
    assert "check" in inputs["provider:dms-scoring"]
    assert held_to(h, "check-score", "sbir-reviewer", {"why": "Nothing differs."}, inputs, REVIEWER) == []
    assert held_to(h, "check-score", "sbir-reviewer", {"why": ""}, inputs, REVIEWER)


def suggest(h, *lines):
    """A full review that ended with ``lines`` as its suggestions."""
    round_of(h, criteria=False)
    lib(h).save_answer(h, NOVA, h.ref, why="Checked.", suggestions=list(lines), by="SBIR reviewer agent")
    lib(h).close_round(h, NOVA, h.ref)


def test_what_the_analyst_may_change_and_the_check_of_its_answer_are_the_module_s(scored):
    h = scored
    k = cover(h)
    suggest(h, f"{k} | abstract | wrong | level | agent | Take out the six years.", f"{k} | topic_title | better | some | agent | Shorten it.",
            f"{k} | pi_name | better | some | person | Name the lead.")
    inputs = given(h, "dms-changes", AGENT)
    shown = inputs["provider:dms-changes"]
    theirs, _ = h._lib.changes.offered(h, h.ref)
    assert [(s["n"], s["document"], s["fields"]) for s in shown["suggestions"]] == [(s["n"], s["document"], s["fields"]) for s in theirs]
    n = shown["suggestions"][0]["n"]
    good = {"changes": [f"{k} | abstract | Shorter."], "done": [f"{n} | done | Cut it."]}
    assert held_to(h, "check-improve", "sbir-improve", good, inputs, AGENT) == []
    for bad in ({"changes": [f"{k} | pi_name | Somebody"], "done": [f"{n} | left | No."]}, {"done": []}, {"changes": []}, {"changes": good["changes"] * 2},
                {"changes": [f"{k} | abstract | TBD"]}, {"changes": ["words"], "done": [f"{n} | left | No."]}, {"done": [f"{n} | left | No."]},
                {"done": ["a line"]}, {"changes": [f"{k} | abstract | See https://x.example"]}, {"changes": [f"{k} | abstract | " + "x" * 4001]}):
        assert held_to(h, "check-improve", "sbir-improve", {**good, **bad}, inputs, AGENT), bad
    assert held_to(h, "check-improve", "sbir-improve", {"done": []}, inputs, "ethan") == []


def picked(h, **params):
    """``own.pick-changes`` run on the submission as it is, and the module's ``sbir.pick-changes``."""
    step = h.workflow_of(h.run)[0].step("pick-changes")
    theirs = h.pack.actions["sbir.pick-changes"](h.engine, h.run, step, params, h.engine.automation_actor(h.run))
    fields = {"assessment": lib(h).assessment_of(read(h, h.ref))}
    code = {}
    exec((__import__("pathlib").Path(__file__).parents[1] / "modules" / "sbir" / "own" / "pick-changes.py").read_text(), code)  # noqa: S102

    class Nova:
        def agent_for(self, work):
            assert work == "improve"
            return {"agent": bool(h.engine.agents_that_could(h.workflow_of(h.run)[0].step(work)))}
    ours = code["run"]({"record": {"fields": fields}, "params": params}, Nova())["output"]
    return theirs, ours


def test_whether_the_analyst_has_something_to_change_is_said_as_the_module_says_it(scored):
    h = scored
    k = cover(h)
    suggest(h, f"{k} | abstract | wrong | level | agent | Take out the six years.")
    got = lib(h).assessment_of(read(h, h.ref))
    got["rounds"] = got["rounds"][-1:]
    h.records.update("SbirPackage", h.ref.split("/", 1)[1], {**read(h, h.ref), "assessment": got})
    for params in ({}, {"asked_again": "score-again"}, {"asked_again": True}):
        theirs, ours = picked(h, **params)
        assert theirs == ours, params
    assert picked(h)[1]["improve"] is True
    profile = h.member(AGENT)["profile"]
    h.db.members.set(AGENT, {"profile": {**profile, "skills": ["sbir-fill"]}})            # no agent has the step's skill
    theirs, ours = picked(h)
    assert theirs == ours and ours["summary"].startswith("No agent here can make the changes")
    h.db.members.set(AGENT, {"profile": profile})
    lib(h).set_done(h, NOVA, h.ref, {got["suggestions"][0]["n"]: (False, "No.")})
    theirs, ours = picked(h)
    assert theirs == ours and ours["summary"] == "The round of changes was made already."
    suggest(h, f"{k} | pi_name | better | some | person | Name the lead.")
    got = lib(h).assessment_of(read(h, h.ref))
    h.records.update("SbirPackage", h.ref.split("/", 1)[1], {**read(h, h.ref), "assessment": {**got, "rounds": got["rounds"][-1:]}})
    theirs, ours = picked(h)
    assert theirs == ours and ours["improve"] is False


# ------------------------------------------------------------------------------------------------ together, in a workflow of our own
def flow(first=False):
    improve = {"id": "improve", "title": "Make the changes", "kind": "task", "skill": "sbir-improve", "risk": "low", "context": ["provider:dms-changes"],
               "when": "pick.improve == true",
               "fields": [{"name": "changes", "label": "Changes", "type": "list", "required": False},
                          {"name": "done", "label": "Done", "type": "list", "required": False}],
               "save": {"id": "save-improve", "title": "Write them", "action": "dms.save-changes", "unread": True,
                        "params": {"changes": "{{improve.changes}}", "done": "{{improve.done}}", "agent": "{{improve.by_name}}",
                                   "by_kind": "{{improve.by_kind}}", "outside": "{{improve.outside}}"}}}
    if first:   # (who takes a step is said before a version about an agent that reads outside words is proposed)
        del improve["context"], improve["save"]["unread"]
    person = lambda step: {"id": step, "title": step.title(), "kind": "task", "persons_only": True,   # noqa: E731
                           "fields": [{"name": "ok", "label": "Ok", "type": "string", "required": False}]}
    return json.dumps({"id": WID, "title": "Changes of our own", "record": "SbirPackage", "trigger": {}, "start": {"to": "ready"}, "state": [
        {"id": "ready", "label": "Ready", "work": [person("send")]},
        {"id": "changing", "label": "Changing", "within": "ready", "in_order": True, "work": [
            {"id": "pick", "title": "See what may change", "kind": "automation", "action": "own.pick-changes", "params": {}},
            improve, {"id": "leave", "title": "Leave the rest", "kind": "automation", "action": "dms.leave-suggestions", "params": {}}]},
        {"id": "looking", "label": "Looking", "within": "ready", "work": [{**person("read"), "context": ["improve"]}]},
        {"id": "done", "label": "Done", "terminal": True}],
        "edge": [{"id": "go", "from": "ready", "to": "changing"}, {"id": "to-read", "from": "changing", "to": "looking"},
                 {"id": "finish", "from": "looking", "to": "done"}]})


def approve(h, source):
    try:
        got = h.propose_workflow(h.member("ethan"), source, "x")
    except Invalid as e:
        raise AssertionError(e.problems) from None
    h.approve_workflow(h.member("sophie"), WID, got["version"])


def test_the_round_of_changes_runs_in_a_workflow_of_our_own(scored):
    h = scored
    k = cover(h)
    suggest(h, f"{k} | abstract | wrong | level | agent | Take out the six years.", f"{k} | abstract | better | some | person | Name a second lead.")
    got = lib(h).assessment_of(read(h, h.ref))
    h.records.update("SbirPackage", h.ref.split("/", 1)[1], {**read(h, h.ref), "assessment": {**got, "rounds": got["rounds"][-1:]}})
    approve(h, flow(first=True))
    h._create_member(h.member("priya"), {"id": "olivia", "kind": "person", "name": "Olivia Brown", "roles": ["director"]})
    people = h.member("ethan")["roles"]
    set_access(h, WID, start=people, exits={"go": people, "improve": h.member(AGENT)["roles"], "to-read": people, "finish": people}, by="sophie",
               approved_by="olivia")
    approve(h, flow())
    run = h.engine.start(h.member("ethan"), WID, record=h.ref)
    item = lambda step: next(i for i in h.db.items.find({"run_id": run["id"], "step_id": step}) if i["status"] in ("open", "claimed"))["_id"]   # noqa: E731
    h.engine.complete(h.member("ethan"), item("send"), {})
    assert h.engine.run(run["id"])["steps"]["pick"]["state"] == "done", h.engine.run(run["id"])["steps"]
    iid = item("improve")
    h.engine.claim(h.member(AGENT), iid)
    n = next(s["n"] for s in held(h)["suggestions"] if s["who"] == "agent")
    h.engine.complete(h.member(AGENT), iid, {"changes": [f"{k} | abstract | We ran the workflow engine for twelve months."], "done": [f"{n} | done | Cut."]})
    got = h.engine.run(run["id"])
    assert got["steps"]["leave"]["state"] == "done", got["steps"]
    assert abstract(h) == "We ran the workflow engine for twelve months." != CLAIM
    at = package_docs(h, h.ref)["Cover sheet"]
    assert read(h, at)["meta"]["unread"]["by"] == h.member(AGENT)["name"]
    said = [c["text"] for c in filecomments.comments_in(h.db.get_file(read(h, at)["file"]["blob"])[0], "docx")]
    assert sum("Name a second lead." in t for t in said) == 1
    assert [s["state"] for s in held(h)["suggestions"]] == ["done", "open"]


def solicitation_given(h, who):
    step = h.workflow(WF)[0].step("score")
    return context_actions.shown(h.engine, h.run, step, h.member(who), "action:own.scoring-solicitation")


def test_what_the_solicitation_asks_is_given_to_a_criterion_as_the_module_gives_it(scored):
    h = scored
    own_action(h, "scoring-solicitation")
    round_of(h)
    rules, cut = h._lib.scores.rules_of(h, read(h, h.ref))
    assert not cut and "Say what each month delivers." in rules
    got = solicitation_given(h, "ethan")["sections"]
    assert [s["text"] for s in got] == [rules]
    assert h.action("scoring-solicitation")[0].outside                                      # an agent is given it framed, as words from outside
    with pytest.raises(ProviderMissing):                                                    # an agent that may not open profiles waits
        solicitation_given(h, REVIEWER)
    lib(h).save_answer(h, NOVA, h.ref, score=3, why="Fine.", by="SBIR reviewer agent")      # the criterion is scored: a check is next
    assert solicitation_given(h, "ethan")["sections"] == []
