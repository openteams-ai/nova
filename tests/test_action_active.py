"""``nova.active``: whether whom a member field of the run's own record names can still take work. A yes or no and nothing else, of a field the
action reads and that whoever does the step may read."""
import json

import pytest

from builders.agent_writes import AGENT
from conftest import M
from nova import actions, asks, context_actions, sandbox
from test_context_action import SLIP, made, shown, started  # noqa: F401 - made: the fixture
from test_own_actions import approved

pytestmark = pytest.mark.usefixtures("field_lists_of_old")

ASKS = "def run(input, nova):\n    return {'sections': [{'title': 'keeper', 'text': str(nova.active('keeper'))}]}\n"

ANY = "def run(input, nova):\n    return {f: nova.active(f) for f in input['asked']}\n"   # its field worked out: any it reads


def declared(**over):
    return {"id": "show", "title": "Who keeps it", "record": "Slip", "reads": ["keeper", "helper", "secret", "note"], "code": ASKS, **over}


@pytest.fixture
def slip(made):  # noqa: F811
    hub, refs = made
    group = M(hub, "liam")["roles"][0]
    more = [{"name": "keeper", "label": "Keeper", "type": "member", "roles": [group]}, {"name": "helper", "type": "member"},
            {"name": "other", "type": "member"}, {"name": "secret", "type": "member", "scheme": "workshop-privacy"}]
    try:
        got = hub.propose("type", M(hub, "rana"), json.dumps({**SLIP, "field": [*SLIP["field"], *more]}), "Slip")
    except Exception as exc:
        raise AssertionError(exc.problems) from None
    hub.approve(M(hub, "amara"), "type", "Slip", got["version"])
    ref = refs["slip"]
    kind, _, ident = ref.partition("/")

    def names(**who):
        hub.records.place(kind, ident, {**hub.records.read(kind, ident), **who})
    names(keeper="liam", helper="liam", other="liam", secret="liam")

    def ask(field, who="amara", doer=None, **over):
        a = actions.parse(json.dumps(declared(**{"code": ANY, **over})))
        block = actions.OwnBlock(a, 1)
        block.follows, block.beyond = hub.reach(None).follows(ref), actions.beyond_schemes(hub, a)
        block.limits, block.given, block.given_limits = set(), [], set()
        return asks.Shows(hub, block, ref, M(hub, who), doer=M(hub, doer) if doer else None)("active", {"field": field})
    return hub, refs, names, ask


def test_it_says_yes_or_no_of_whom_the_record_names_to_a_person_and_an_agent_alike(slip):
    hub, _, names, ask = slip
    for who in ("amara", AGENT):
        assert ask("keeper", who) is True and ask("helper", who) is True
    names(keeper=None, helper="nobody-here")
    assert ask("keeper") is False and ask("helper") is False


def test_the_same_no_for_whoever_is_switched_off_or_in_none_of_the_field_s_groups(slip):
    hub, _, names, ask = slip
    outside = next(m["id"] for m in hub.db.members.find({"kind": "person", "status": "active"}) if M(hub, "liam")["roles"][0] not in hub.roles_of(m.get("_id") or m["id"]))
    names(keeper=outside, helper=outside)
    assert ask("keeper") is False and ask("helper") is True   # (a field that names no group asks only that they are switched on)
    names(keeper="liam", helper="liam")
    hub.db.members.set("liam", {"status": "disabled"})
    assert ask("keeper") is False and ask("keeper", AGENT) is False and ask("helper") is False


def test_a_field_that_names_people_alone_says_no_of_an_agent(slip):
    _, _, names, ask = slip
    names(helper=AGENT)
    assert ask("helper") is False


@pytest.mark.parametrize("field, over, says", [
    ("keeper", {"reads": ["note"]}, "does not name \\(reads\\)"),
    ("other", {}, "does not name \\(reads\\)"),
    ("note", {}, "no such field that names one member"),
    ("secret", {}, "may not read")])
def test_it_is_asked_only_of_a_member_field_it_reads_and_its_doer_may_read(slip, field, over, says):
    _, _, _, ask = slip
    with pytest.raises(sandbox.Refused, match=says):
        ask(field, AGENT if field == "secret" else "amara", **over)
    assert ask("secret", "amara") is True   # whoever may read the field is told


def test_as_the_workflow_it_is_asked_for_the_one_who_does_the_step(slip):
    _, _, _, ask = slip
    with pytest.raises(sandbox.Refused, match="may not read"):
        ask("secret", "amara", doer=AGENT)


@pytest.mark.parametrize("ask_it", ["n = nova\n    got = n.active('keeper')", "f = nova.active\n    got = f('keeper')",
                                    "nova.active('helper')\n    m = nova\n    got = m.active('keeper')"])
def test_a_field_asked_by_another_name_is_not_answered(slip, ask_it):
    _, _, _, ask = slip
    with pytest.raises(sandbox.Refused, match="approver was not told"):
        ask("keeper", code=f"def run(input, nova):\n    {ask_it}\n    return {{}}\n")


def test_a_field_worked_out_as_it_runs_may_be_any_it_reads(slip):
    _, _, _, ask = slip
    assert ask("keeper", code="def run(input, nova):\n    for f in ['keeper']:\n        nova.active(f)\n    return {}\n") is True


def test_a_step_is_shown_it_and_its_approver_reads_that_it_asks(slip):
    hub, refs, _, _ = slip
    approved(hub, json.dumps(declared()))
    a = context_actions.in_force(hub, "own.show")[0]
    assert a.active_in_words(hub) == "whether the keeper it names can still take work"
    run = started(hub, refs)
    assert shown(hub, run, "amara")["sections"] == [{"title": "keeper", "text": "True"}]
    with pytest.raises(actions.DefinitionError, match="which is not in reads"):
        actions.check_definition(hub, json.dumps(declared(reads=["note"])))
