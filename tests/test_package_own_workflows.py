"""A package may say in which of its editable states what it holds follows its own workflows (``package.own_workflows``, #76): each
leaf in a binder being drafted is written, finished and moved by itself, as one that is in no binder is, and may still be added,
changed and taken out; when the binder goes to review the work on what it holds stops where it stands, and it is taken up again when
the binder comes back. The yard, the binder and the leaves are those of ``test_package_folder.py``."""
from datetime import datetime

import pytest

from conftest import M, snapshot_hub
from nova import schema
from nova.hub import Invalid
from nova.schema import DefinitionError
from test_core_is_neutral import NEUTRAL
from test_package_folder import LEAF, LEAF_FLOW, _build, binder, edit, edited, finish, leaf, make, move, ref, runs_of, shelf_of, state, under

OWN = edited('editable = ["drafting"]\n', 'editable = ["drafting"]\nown_workflows = ["drafting"]\n')
SWEEP = """id = "leaf-round"
title = "Look at each leaf"
record = "Leaf"
[trigger]
schedule = "daily 07:00"
for_each = "Leaf"
""" + LEAF_FLOW.split('record = "Leaf"\n', 1)[1]


def put(h, src: str) -> None:
    """The binder's type, as ``src`` says it."""
    h.approve(M(h, "finn"), "type", "Binder", h.propose("type", M(h, "una"), src, "own workflows")["version"])


def _own(h):
    _build(h)
    put(h, OWN)
    una, walked = M(h, "una"), LEAF.replace('layout = "record"\n', 'layout = "record"\nworkflow = { id = "leaf-flow", when = "record.status == \'draft\'" }\n')
    h.approve(M(h, "finn"), "type", "Leaf", h.propose("type", una, walked, "walked while it is a draft")["version"])


@pytest.fixture
def yard(monkeypatch):
    monkeypatch.setenv("NOVA_SECRET", "test-secret")
    return snapshot_hub("package-own-workflows", NEUTRAL, _own)


def test_each_record_is_worked_on_and_moved_by_itself_while_the_package_is_made(yard):
    h = yard
    b = binder(h)
    sec = make(h, "Section", {"title": "Hulls", **under(b)})
    a, inner, other = leaf(h, b), leaf(h, sec, "Wooden hulls"), leaf(h, b, "Not wanted")
    (run,), (deep,) = runs_of(h, a), runs_of(h, inner)                  # each is walked by its own workflow, at any depth
    finish(h, run, "write")
    assert state(h, a) == "final"
    h.engine.stop(M(h, "una"), runs_of(h, other)[0]["id"], "Not wanted", None)
    move(h, other, "withdrawn")                                        # and a person makes its own moves by hand
    assert state(h, other) == "withdrawn"
    edit(h, inner, {"title": "Wooden hulls, rev A"})                   # what is in it may still be changed, taken out and added
    move_out = h.records.read("Leaf", inner["id"])
    edit(h, inner, {**move_out, "owned_by": {"reference": ref(shelf_of(h, b))}, "parent": None})
    assert runs_of(h, inner)[0]["id"] == deep["id"]                    # its work goes on where it was
    assert len(runs_of(h, leaf(h, sec, "Steel hulls"))) == 1
    assert h.package_of(h.records.read("Leaf", a["id"])).governs is False


def test_the_work_stops_where_it_stands_when_the_package_moves_on_and_is_taken_up_again_when_it_is_back(yard):
    h = yard
    b = binder(h)
    a = leaf(h, b)
    (run,) = runs_of(h, a)
    move(h, b, "review")
    assert runs_of(h, a) == [] and state(h, a) == "draft"              # its work waits, and the leaf is where it was
    stopped = h.db.events.find_one({"action": "run.stopped", "run_id": run["id"]})
    assert "is review: the work on what it holds waits while it is" in str(stopped["data"])
    with pytest.raises(Invalid, match="its leaves are not changed while it is"):
        edit(h, a, {"title": "Locked"})
    move(h, b, "drafting")
    (again,) = runs_of(h, a)
    assert again["id"] != run["id"]
    finish(h, again, "write")
    assert state(h, a) == "final"


@pytest.mark.parametrize("said, words", [
    ('["review"]', "'review' is not an editable state"),
    ('["gone"]', "'gone' is not an editable state"),
    ('["drafting", "drafting"]', "a list of lifecycle states, each once"),
    ('"drafting"', "a list of lifecycle states, each once"),
])
def test_only_an_editable_state_may_leave_what_is_below_to_its_own_workflows(said, words):
    src = OWN.replace('own_workflows = ["drafting"]', f"own_workflows = {said}")
    with pytest.raises(DefinitionError) as e:
        schema.parse_all({"Binder": src})
    assert any("package.own_workflows" in p and words in p for p in e.value.problems), e.value.problems


def test_a_kind_may_say_when_what_it_holds_follows_its_own_workflows_and_nothing_else_of_its_parents_package():
    kind = 'id = "Ledger"\nextends = "Binder"\n[package]\nown_workflows = []\n'
    got = schema.parse_all({"Binder": OWN, "Ledger": kind})
    assert got["Binder"].package["own_workflows"] == ["drafting"]
    assert got["Ledger"].package == {**got["Binder"].package, "own_workflows": []}
    with pytest.raises(DefinitionError) as e:
        schema.parse_all({"Binder": OWN, "Ledger": kind + 'locked = ["review"]\n'})
    assert any("package is Binder's" in p for p in e.value.problems)


def test_the_clock_starts_nothing_for_what_a_pattern_holds(yard):
    h = yard
    h.approve_workflow(M(h, "finn"), "leaf-round", h.propose_workflow(M(h, "una"), SWEEP, "a round")["version"])
    b = binder(h)
    held, loose = leaf(h, b), leaf(h, shelf_of(h, b), "Loose")
    rounds = lambda: [r["record"] for r in h.db.runs.find({"workflow_id": "leaf-round"})]  # noqa: E731
    h.engine.tick(datetime(2026, 11, 23, 7, 1))
    assert sorted(rounds()) == sorted([ref(held), ref(loose)])         # a package's own records are asked as any other
    put(h, OWN.replace("[package]\n", "[package]\npattern = true\n"))
    h.engine.tick(datetime(2026, 11, 24, 7, 1))
    assert rounds().count(ref(held)) == 1 and rounds().count(ref(loose)) == 2   # a pattern's are not among the records in use
