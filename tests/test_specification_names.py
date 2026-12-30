"""A specification is named only to who may open it (#577). What is wrong with a change is said of "a workflow specification", and given its
name where a member is told: a person on a page, an agent through the API, a chat through its tools. What is kept names none."""
import json

import pytest

import specs
from conftest import M
from nova import specifications
from nova.hub import Invalid
from nova.web.server import App
from specs import SCREENS, WORKFLOWS, approve, change, draft, follows
from test_carried_workflow import POST, POSTED
from test_mcp import call, enable
from test_module_added_pages import _at, _get, _post
from test_screens import put, refused
from test_space_screens import SHORT
from test_web import token

NAMED = "the workflow Lend by post, which the workflow specification By post gives it: "
UNNAMED = "the workflow Lend by post, which a workflow specification gives it: "
READERS = ["workshop-manager", "workshop-intake-coordinator"]   # Rana, Jo and Jo's intake agent
TOLD = [("rana", True), ("intake-agent", True), ("amara", False), ("scribe-agent", False)]


def close(hub) -> None:
    """Who may open a specification is kept to its readers."""
    lists = {"view": READERS, **{k: READERS[:1] for k in ("create", "edit", "delete", "move")}}
    row = hub.propose_access(M(hub, "rana"), ("scheme", specifications.SCHEME), lists)
    hub.approve_policy(M(hub, "amara"), "access", f"scheme:{specifications.SCHEME}", row["version"])


@pytest.fixture
def opened(hub):
    """(the hub, the specification By post: approved, and a draft of it goes by another name)."""
    specs.lending(hub)
    flows = approve(hub, draft(hub, WORKFLOWS, name="By post", workflows=follows(EquipmentLoan=POST)))
    change(hub, flows, name="By courier")
    return hub, flows


@pytest.fixture
def lent(opened):
    close(opened[0])
    return opened


def unposted(hub) -> dict:
    """The loan naming the state for the post itself, which the workflow the specification gives it says."""
    loan = json.loads(hub.record_type("EquipmentLoan").source)
    loan["lifecycle"]["labels"] = {"posted": "In the post"}
    return loan


def only_for(told: bool, said: str) -> None:
    """``said`` names the specification, by its approved name, to who may open it, and to nobody else."""
    assert (NAMED in said, UNNAMED in said) == (told, not told), said
    assert "By courier" not in said and ("By post" in said) == told, said


@pytest.mark.parametrize("who, told", TOLD)
def test_a_person_and_an_agent_are_told_its_name_only_if_they_may_open_it(lent, who, told):
    hub, _ = lent
    ask = {"authorization": f"Bearer {token(hub, who)}"}
    code, _, said = App(hub, dev=False).handle("POST", "/api/define/types/check", ask, json.dumps({"source": json.dumps(unposted(hub))}).encode())
    assert code == 200
    only_for(told, "\n".join(json.loads(said)["problems"]))


@pytest.mark.parametrize("who, told", [("jo", True), ("liam", False)])
def test_a_chat_is_told_its_name_only_if_its_person_may_open_it(lent, who, told):
    hub, _ = lent
    enable(hub, "setup")
    asked = {"kind": "type", "id": "EquipmentLoan", "text": json.dumps(unposted(hub)), "note": "No more by post"}
    only_for(told, "\n".join(call(hub, "setup", who, "check_change", {k: v for k, v in asked.items() if k != "note"})["structuredContent"]["problems"]))
    no = call(hub, "setup", who, "propose_change", asked)
    assert no["isError"]
    only_for(told, "\n".join(no["structuredContent"]["problems"]))
    only_for(told, no["content"][0]["text"])


@pytest.mark.parametrize("who, told", [("rana", True), ("amara", False)])
def test_the_pages_name_it_and_lead_to_it_only_for_who_may_open_it(lent, who, told):
    hub, flows = lent
    code, _, said = _post(hub, who, "/define/types/propose", source=json.dumps(unposted(hub)), did="EquipmentLoan", note="No more by post")
    assert code == 200
    only_for(told, said)
    app = App(hub, dev=False)
    app._local.me = M(hub, who)   # the same in the form a type is built in
    why = specifications.reason("the workflow Lend by post, which ", specifications.Of(flows), " gives it: no")
    only_for(told, app._builder_form("EquipmentLoan", unposted(hub), problems=[why])[0])
    page = _get(hub, who, f"/workflows/{POST}")
    assert ("the workflow specification By post names it: change that first" in page, f'href="/records/{flows}"' in page) == (told, told)
    assert ("a workflow specification names it: change that first" in page) != told
    code, _, said = _post(hub, who, f"/define/workflows/{POST}/retire", reason="Not needed")   # and asked for all the same
    assert code == 422 and ("the workflow specification By post names it" in said) == ("By post" in said) == told


@pytest.mark.parametrize("who, told", [("rana", True), ("amara", False)])
def test_the_editor_of_a_workflow_names_it_only_for_who_may_open_it(lent, who, told):
    hub, flows = lent
    unfit = {**POSTED, "start": {"to": "posted"}, "edge": [*POSTED["edge"], {"id": "again", "from": "posted", "to": "asked"}]}
    stray, app = json.dumps(unfit), App(hub, dev=False)
    _, _, checked = app.handle("POST", "/api/workflows/check", _at(hub, who, **{"content-type": "application/json"}), json.dumps({"source": stray}).encode())
    app._local.me = M(hub, who)   # with the type it is for, whose problems are listed after its own
    both = app._own_problems([specifications.reason(f"workflow {POST}: ", specifications.Of(flows), " gives it to Equipment loan: no")],
                             [{"id": "EquipmentLoan"}, {"id": POST}])
    for said in (checked.decode(), _post(hub, who, "/workflows/propose", source=stray, note="Lent out")[2], *both):
        assert [f"{x} gives it to Equipment loan" in said for x in ("the workflow specification By post", "a workflow specification")] == [told, not told], said


def test_what_is_wrong_names_none_until_it_is_told_to_somebody(lent):
    hub, _ = lent
    problems = refused(hub, "type", unposted(hub))
    assert any(UNNAMED in p for p in problems) and "By post" not in "\n".join(problems)
    with pytest.raises(Invalid) as no:
        hub.retire(M(hub, "rana"), "workflow", POST, "Not needed")
    assert "a workflow specification names it" in str(no.value)
    assert specifications.told(hub, problems, None) == list(dict.fromkeys(problems))


def test_one_a_module_brings_is_used_while_a_specification_gives_it(lent, monkeypatch):
    hub, _ = lent
    monkeypatch.setattr(hub, "module_of", lambda kind, did: "kits")   # as if a module had brought the workflow
    why = hub.leave_out_refusal([("workflow", POST)], "leave")
    assert why == f"{POST} is still in use here: a workflow specification names it: change that first"
    assert [("By post" in specifications.told(hub, [why], M(hub, who))[0]) for who in ("rana", "amara")] == [True, False]


def test_two_that_read_the_same_are_two(opened):
    """A check that goes by what was wrong before (``Hub._fit_beside``) does not take one for the other."""
    hub, flows = opened
    other = approve(hub, draft(hub, WORKFLOWS, name="By van", workflows=follows(EquipmentLoan=POST)))
    close(hub)
    said = [p for p in refused(hub, "type", unposted(hub)) if UNNAMED in p]
    one, two = [next(p for p in said if specifications.Of(ref) in p.parts) for ref in (flows, other)]
    assert str(one) == str(two) and one != two and two not in [one] and one == str(one)
    assert len(specifications.told(hub, [one, two], M(hub, "rana"))) == 2
    assert specifications.told(hub, [one, two], M(hub, "amara")) == [str(one)]


def test_a_change_with_others_keeps_what_each_reason_speaks_of(lent):
    """What is wrong with one of several definitions is put together again for the whole change."""
    hub, _ = lent
    loan, sketch = unposted(hub), {**specs.SKETCH, "label": "Drawing"}
    with pytest.raises(Invalid) as no:
        hub.propose_together(M(hub, "rana"), [{"kind": "type", "id": d["id"], "source": json.dumps(d)} for d in (loan, sketch)], "Tidy up")
    assert "By post" not in str(no.value) + "".join(no.value.problems)
    only_for(True, "\n".join(specifications.told(hub, no.value.problems, M(hub, "rana"))))
    only_for(False, "\n".join(specifications.told(hub, no.value.problems, M(hub, "amara"))))


@pytest.mark.parametrize("who, told", [("rana", True), ("amara", False)])
def test_what_a_changed_screen_reaches_is_said_to_who_approves_it(opened, who, told):
    hub, _ = opened
    put(hub, "screen", SHORT)
    approve(hub, draft(hub, SCREENS, name="Short", screens=[{"type": "EquipmentLoan", "action": "view", "screen": "loan-short"}]))
    hub.propose("screen", M(hub, "rana"), json.dumps({**SHORT, "title": "Lent"}))
    close(hub)
    page = _get(hub, who, "/define/screens/loan-short")
    assert ("what the screen specification Short gives it to" in page, "what a screen specification gives it to" in page) == (told, not told)
