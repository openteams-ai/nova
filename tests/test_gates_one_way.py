"""One way to say who may do something (#603, phase 3): the older words, ``not_by`` and ``persons_only`` on a piece of work and
``only_by`` on a move, are read as gates and act as they did, and the shipped workflows are written with gates and let the
same people do the same."""
import dataclasses
import json
from pathlib import Path

import pytest
from conftest import M
from gates_yard import FIELDS, a_yard, job_flow, job_type
from test_gates_asked import do, facts, stored, use
from test_gates_asked import a_job as job_of
from test_gates_stock import Asks

from nova import workflows
from nova.hub import Denied, Hub
from nova.web.server import App

ROOT = Path(__file__).resolve().parent.parent
# who each piece of work of a shipped workflow was kept from, and whether it was for people only, before they were written with gates
AS_IT_WAS = {
    "dms-document/approve": (["record.editors", "record.revised_by", "revise"], False), "dms-document/retire": (["record.proposed_by"], False),
    "dms-package/approve": (["record.editors"], False), "dms-template/approve": (["record.editors"], False)}
SINCE = {"tasks-review/review": (["do"], False)}   # and of those that were written with gates from the start


def _tables(at):
    """Every table of a definition, at any depth."""
    if isinstance(at, dict):
        yield at
    for x in at.values() if isinstance(at, dict) else at if isinstance(at, list) else ():
        yield from _tables(x)


def kept_off(module: str) -> dict:
    """Who each piece of work of the module's workflows is kept from, and whether it is for people only: these two are all the engine asks
    of who may take a work, besides its groups."""
    said = {}
    for p in sorted(ROOT.glob(f"modules/{module}/workflows/*.json")):
        text = p.read_text()
        older = [d for d in _tables(json.loads(text)) if "persons_only" in d or "not_by" in d and "meaning" not in d]   # (a signature says its own)
        assert older == [], p.name
        said.update({f"{p.stem}/{s.id}": (s.not_by, s.persons_only) for s in workflows.parse(text).steps if s.not_by or s.persons_only})
    return said


def test_the_shipped_workflows_are_written_with_gates_and_keep_the_same_people_off_the_same_work():
    """Every module's but those that say theirs in a ``test_<module>_gates.py`` of their own."""
    modules = [d.name for d in ROOT.glob("modules/*") if not (ROOT / "tests" / f"test_{d.name}_gates.py").exists()]
    assert "dms" in modules and {k: v for m in modules for k, v in kept_off(m).items()} == {**AS_IT_WAS, **SINCE}


def a_flow(**check) -> dict:
    flow = job_flow()
    flow["state"][1]["work"][0].update(check)
    return flow


BOTH_WAYS = [
    ({"persons_only": True}, [{"gate": "a-person"}]),
    ({"not_by": ["ask-for"]}, [{"gate": "not-earlier", "work": ["ask-for"]}]),
    ({"not_by": ["run", "record.editors", "record.keeper", "record.holder.editors", "ask-for"]},
     [{"gate": "not-earlier", "started": True, "wrote": True, "fields": ["keeper"], "wrote_in": ["holder"], "work": ["ask-for"]}]),
    ({"persons_only": True, "not_by": ["record.helpers"]}, [{"gate": "a-person"}, {"gate": "not-earlier", "fields": ["helpers"]}])]


@pytest.mark.parametrize("older, gates_", BOTH_WAYS)
def test_the_older_words_and_gates_come_to_the_same_work(older, gates_):
    then, now = (next(s for s in workflows.parse(json.dumps(a_flow(**x))).steps if s.id == "check") for x in (older, {"gates": gates_}))
    assert dataclasses.replace(now, own_gates=[]) == then and then.gates == gates_ and now.own_gates == gates_
    assert (then.not_by, then.persons_only) == (older.get("not_by", []), older.get("persons_only", False))


@pytest.mark.parametrize("work, word", [
    ({"gates": [{"gate": "in-group", "groups": ["yard-lead"]}]}, "work lists a-person and not-earlier, which say who may take it; put in-group on its ways out"),
    ({"gates": [{"any": [{"gate": "a-person"}]}]}, "put any and all on its ways out"),
    ({"gates": {"gate": "a-person"}}, "a list of gates"),
    ({"kind": "wait", "for": "1d", "gates": [{"gate": "a-person"}]}, "nobody takes this one: Nova does it")])
def test_work_lists_only_the_gates_that_say_who_may_take_it(work, word):
    with pytest.raises(workflows.DefinitionError) as e:
        workflows.parse(json.dumps(a_flow(**work)))
    assert any("work Check it: gates" in p and word in p for p in e.value.problems), e.value.problems


@pytest.mark.parametrize("by, lets, keeps", [
    ({"fields": ["keeper"], "roles": ["yard-lead"]}, ("bo", "una"), "yard-agent"), ({"fields": ["helpers"], "roles": []}, ("mel",), "una"),
    ({"fields": [], "roles": ["yard-lead"]}, ("una",), "bo"), ({"fields": [], "roles": [], "escalation": True}, ("una",), "bo")])
def test_a_moves_only_by_is_read_as_gates(by, lets, keeps):
    hub = Asks()
    hub.organization, hub.group_words = {"escalation_role": "yard-lead"}, lambda r: hub.names[r]
    rec = {"resourceType": "Job", "id": "1", "keeper": "bo", "helpers": ["mel"]}
    said = lambda who: Hub.who_only(hub, {"id": who, "kind": "person"}, hub.job, by, rec)  # noqa: E731
    assert [said(w) for w in lets] == [None] * len(lets)
    words = [f for f in ("keeper", "helpers") if f in by["fields"]] + (["Yard lead group"] if by["roles"] or by.get("escalation") else [])
    assert said(keeps) == " or the ".join(words)   # in the words it always said


# ----------------------------------------------------------------------------------------------------- asked of the yard
@pytest.fixture
def hub(tmp_path_factory, monkeypatch):
    return a_yard(tmp_path_factory.getbasetemp() / "one-way", monkeypatch, key="gates-one-way", job=job_type(field=FIELDS))


def the_check(hub, ref):
    return hub.db.items.find_one({"run_id": hub.db.runs.find_one({"record": ref, "workflow_id": "yard-job"})["id"], "step_id": "check"})


@pytest.mark.parametrize("older, gates_", BOTH_WAYS)
def test_the_same_people_may_take_it_said_either_way(hub, older, gates_):
    answers = []
    for said in (older, {"gates": gates_}):
        use(hub, a_flow(**said))
        ref = job_of(hub, keeper="mel", helpers=["finn"])   # mel makes it, bo does the first work
        do(hub, "bo", ref)
        item = the_check(hub, ref)
        answers.append({w: (hub.engine.eligibility(M(hub, w), item), hub.engine.bars(M(hub, w), item)) for w in ("una", "bo", "mel", "finn", "yard-agent")})
    assert answers[0] == answers[1]
    assert {w for w, (ok, _) in answers[0].items() if not ok[0]} == {
        "persons_only": {"yard-agent"}, "ask-for": {"bo", "yard-agent"}, "run": {"bo", "mel", "yard-agent"},
        "record.helpers": {"finn", "yard-agent"}}[next(iter(older.get("not_by", ["persons_only"])))]


@pytest.mark.parametrize("asks, kept, word, let", [
    ({"wrote": True}, "mel", "whoever wrote or changed this record does not also approve it", "una"),
    ({"started": True}, "mel", "whoever started this does not also make this move", "finn"),
    ({"fields": ["keeper", "helpers"]}, "mel", "whoever is its keeper does not also do this", "una"),
    ({"wrote_in": ["holder"]}, "mel", "whoever wrote or changed ", "finn")])
def test_what_someone_did_before_keeps_them_off_a_way_out(hub, asks, kept, word, let):
    use(hub, job_flow([{"gate": "not-earlier", **asks}]))
    ref = job_of(hub, keeper="mel", helpers=["bo"] if "fields" in asks else [])
    do(hub, "bo", ref)
    before = facts(hub, ref)
    with pytest.raises(Denied) as e:
        do(hub, kept, ref, "pass")
    assert "may not take 'Pass': " in str(e.value) and word in str(e.value), str(e.value)
    assert facts(hub, ref) == before
    do(hub, let, ref, "pass")
    assert stored(hub, ref)["stage"] == "working"


@pytest.mark.parametrize("gate, word", [
    ({"gate": "not-earlier"}, "work: say what they may not have done"), ({"gate": "not-earlier", "fields": ["due"]}, "due holds date, and this asks for a person"),
    ({"gate": "not-earlier", "wrote_in": ["keeper"]}, "keeper holds a person"), ({"gate": "not-earlier", "fields": ["keepr"]}, 'did you mean "keeper"?'),
    ({"gate": "not-earlier", "work": ["check"]}, "check is this work itself"), ({"gate": "a-person", "why": "x"}, "it has no setting 'why'")])
def test_the_gates_of_a_work_are_checked_when_it_is_proposed(hub, gate, word):
    with pytest.raises(workflows.DefinitionError) as e:
        hub.check_workflow(json.dumps(a_flow(gates=[gate])))
    assert len(e.value.problems) == 1 and e.value.problems[0].startswith(f"step check: gate {gate['gate']}: ") and word in e.value.problems[0], e.value.problems


def test_a_workflow_page_says_a_works_gates_in_the_words_it_always_had(hub):
    older, gates_ = BOTH_WAYS[3]
    then, now = (App(hub, dev=False).flow_details(workflows.parse(json.dumps(a_flow(**x)))) for x in (older, {"gates": gates_}))
    assert then == now and "an agent never does it" in json.dumps(now) and "Not by" in json.dumps(now)
