"""An action carries what one record says into another only where everybody who may open the target may read the source (``nova/flows.py``),
asked of the permission specifications at its approval and of the records at every write (#770)."""
import itertools
import json

import pytest

import specs
from conftest import M
from nova import actions, asks, flows, permission_lines as lines
from nova import workflows as wfmod
from specs import approve, space
from test_own_actions import approved as approved_action

# who may read, as clauses: everyone, one group, two groups, a named person, a list with a limit, a record's own list of people
READERS = {
    "everyone": frozenset(),
    "one": frozenset({frozenset({"g:a"})}),
    "two": frozenset({frozenset({"g:a", "g:b"})}),
    "person": frozenset({frozenset({"p:x"})}),
    "limited": frozenset({frozenset({"g:a", "g:b"}), frozenset({"g:a"})}),     # the list, and a limit to one of its groups
    "own": frozenset({frozenset({"g:a"}), frozenset({"p:x", "p:y"})}),          # the list, and the record's own people
    "nobody": frozenset({frozenset()}),
}
# the targets whose readers are all readers of the source, by source; every other cell is refused
HOLDS = {
    "everyone": set(READERS),
    "one": {"one", "limited", "own", "nobody"},
    "two": {"one", "two", "limited", "own", "nobody"},
    "person": {"person", "nobody"},
    "limited": {"one", "limited", "own", "nobody"},
    "own": {"own", "nobody"},
    "nobody": {"nobody"},
}


@pytest.mark.parametrize("source, target", itertools.product(READERS, READERS))
def test_every_reader_of_the_target_reads_the_source(source, target):
    assert flows.within(READERS[target], READERS[source]) is (target in HOLDS[source])


def test_what_cannot_be_told_carries_nothing():
    assert not flows.within(None, READERS["everyone"]) and not flows.within(READERS["nobody"], None)


# ------------------------------------------------------------------------------------------------ with records, spaces and specifications
NOTE_IT = {"id": "note-it", "title": "Note the sketch", "record": "EquipmentLoan", "reads": ["item"], "asks": {"Sketch": ["words"]}, "writes": {"comment": True},
           "params": [{"name": "by", "type": "member"}],
           "output": [], "code": "def run(input, nova):\n    return {}\n"}
CLOCK = {"id": "clock", "kind": "automation", "name": "Nova", "status": "active"}
ALL = {a: ["everyone"] for a in ("view", "create", "edit", "move", "delete")}
FEW = {a: ["workshop-technician"] for a in ("view", "create", "edit", "move", "delete")}


@pytest.fixture
def yard(hub):
    """Loans and sketches in the yard, under Standard, and in the shed, under a specification of its own: everybody may read a sketch there,
    and only the technicians a loan."""
    specs.lending(hub)
    approved_action(hub, json.dumps(NOTE_IT))
    spec = f"{lines.TYPE}/{hub.create_record(M(hub, 'rana'), lines.TYPE, {'name': 'Shed work', lines.LINK: {'reference': lines.STANDARD_RECORDS}, 'lines': [{'types': ['EquipmentLoan'], 'comment': 'view', **FEW}, {'types': ['Sketch'], **ALL}, {'types': ['Space'], 'view': ['everyone']}]})['id']}"
    approve(hub, spec, by="rana")
    shed, home = space(hub, "Shed", permission_specification=spec), space(hub)
    refs = {"spec": spec}
    for name, at in (("shed", shed), ("yard", home)):
        refs[f"loan_{name}"] = f"EquipmentLoan/{hub.create_record(CLOCK, 'EquipmentLoan', {'item': 'Drill', 'owned_by': {'reference': at}})['id']}"
        refs[f"sketch_{name}"] = f"Sketch/{hub.create_record(CLOCK, 'Sketch', {'words': 'Quiet gate', 'owned_by': {'reference': at}})['id']}"
    return hub, refs


def asker(hub, refs, on: str):
    a = actions.parse(json.dumps(NOTE_IT))
    block = actions.OwnBlock(a, 1)
    block.follows, block.beyond = hub.reach(None).follows(refs[on]), actions.beyond_schemes(hub, a)
    step = wfmod.Step(id="note", title="Note", kind="automation", action="own.note-it", reads=["Sketch"])
    block.asks = asks.Asks(hub, block, step, refs[on], CLOCK, None)
    return block.asks, block


@pytest.mark.parametrize("on, source, kept", [("loan_shed", "sketch_yard", True), ("loan_shed", "sketch_shed", True), ("loan_yard", "sketch_yard", True),
                                             ("loan_yard", "sketch_shed", True)])
def test_what_everybody_may_read_goes_where_fewer_read(yard, on, source, kept):
    hub, refs = yard
    ask, block = asker(hub, refs, on)
    ask("records.one", {"ref": refs[source]})
    assert ask.kept() is kept
    hub.engine._own_writes_kept({"record": refs[on]}, block, set(), False)


def test_what_only_some_may_read_goes_no_further(yard):
    """A loan in the shed, which fewer may open, may not be said on a loan that others open, by any way of writing."""
    hub, refs = yard
    ask, block = asker(hub, refs, "loan_yard")
    ask.a.asks["EquipmentLoan"] = ["item"]
    block.asks.block.action.asks["EquipmentLoan"] = ["item"]
    step = wfmod.Step(id="note", title="Note", kind="automation", action="own.note-it", reads=["Sketch", "EquipmentLoan"])
    ask.step = step
    ask("records.one", {"ref": refs["loan_shed"]})
    assert not ask.kept()
    run = {"record": refs["loan_yard"]}
    with pytest.raises(actions.KeptApart, match="another permission specification"):
        hub.engine._own_writes_kept(run, block, set(), False)
    with pytest.raises(actions.KeptApart, match="another permission specification"):
        hub.engine._own_change_kept(run, block, refs["loan_yard"], set())
    made = hub.create_record(CLOCK, "Sketch", {"words": "Loud gate", "owned_by": {"reference": hub.records.read(*refs["sketch_yard"].split("/"))["owned_by"]["reference"]}})
    with pytest.raises(actions.KeptApart, match="another permission specification"):
        hub.engine._own_scope_kept(run, block, {"type": "Sketch", "data": {"words": "Loud gate"}}, f"Sketch/{made['id']}")


def test_whoever_approves_a_change_that_stops_an_action_is_told_once(yard):
    hub, refs = yard
    told = lambda: [i["says"] for i in hub.db.items.find({"kind": "notice", "assignee": "amara"})   # noqa: E731 - the notice that waits for no approval
                    if i["output"] == {"where": "/actions/note-it"}]
    assert not told()
    specs.change(hub, refs["spec"], by="rana", lines=[{"types": ["EquipmentLoan"], "comment": "view", **FEW}, {"types": ["Sketch"], **FEW},
                                                      {"types": ["Space"], "view": ["everyone"]}])
    approve(hub, refs["spec"], by="rana")
    assert len(told()) == 1 and "Note the sketch" in json.dumps(told()[0]) and "What was written stays." in json.dumps(told()[0])


def test_with_no_record_yet_what_was_given_is_kept_from_everybody_it_might_be_kept_from(yard, monkeypatch):
    hub, refs = yard
    ask, block = asker(hub, refs, "loan_yard")
    ask.ref = ""
    block.beyond = False
    assert ask.kept()
    block.beyond = True
    assert not ask.kept()
    block.beyond, block.given_limits = False, {refs["loan_yard"]}
    assert not ask.kept()
    block.given_limits, ask.given = set(), [refs["sketch_yard"]]
    assert ask.kept()
    monkeypatch.setattr(flows.limits, "holding", lambda hub, *refs: set(refs))   # a limit on what it was given
    assert not ask.kept()
