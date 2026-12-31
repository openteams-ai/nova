"""A package in a state the workflow it is read by does not have keeps what is in it as it is (#768): kits kept in spaces, with
their notes (all invented)."""
import pytest

from conftest import M
from nova import schema
from nova.hub import Invalid, MoveAsks
from specs import WORKFLOWS, approve, change, draft, follows, lending, space
from test_check_together import in_force

KIT = {"id": "Kit", "extends": "Folder", "owner": ["Space", "Kit"], "scheme": "workshop-service", "key": "KIT", "label": "Kit", "plural": "Kits",
       "title": "{title}", "workflow": {"id": "kit-flow"}, "package": {"contents": ["KitNote"]},
       "field": [{"name": "title", "required": True}, {"name": "parent", "type": "reference", "target": ["Kit"], "rel": "parent"}]}
NOTE = {"id": "KitNote", "label": "Kit note", "plural": "Kit notes", "scheme": "workshop-service", "title": "{words}", "owner": ["Kit"],
        "field": [{"name": "words", "required": True}]}


def flow(fid: str, *states) -> dict:
    """A workflow of ``states`` (``(id, contents)``), each moved by hand to the next."""
    return {"id": fid, "title": fid.replace("-", " ").capitalize(), "record": "Kit", "start": {"to": states[0][0]},
            "state": [{"id": s, "label": s.capitalize(), **({"contents": c} if c else {}), **({"terminal": True} if s == states[-1][0] else {})}
                      for s, c in states],
            "edge": [{"id": f"{a}-{b}", "from": a, "to": b, "label": f"To {b}"} for (a, _), (b, _) in zip(states, states[1:])]}


KITS = flow("kit-flow", ("making", ""), ("packed", "locked"), ("unpacked", "let_go"))
OTHER = flow("other-flow", ("asked", ""), ("done", ""))


@pytest.fixture
def kits(hub):
    lending(hub)
    try:
        in_force(hub, ("type", KIT), ("type", NOTE), ("workflow", KITS), ("workflow", OTHER))
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    return hub


def packed(hub, **space_says):
    """A kit that is packed, with a note in it: ``(space, kit ref, note ref)``."""
    where = space(hub, "Yard", **space_says)
    kit = "Kit/" + hub.create_record(M(hub, "amara"), "Kit", {"title": "Splicing kit", "owned_by": {"reference": where}})["id"]
    note = "KitNote/" + hub.create_record(M(hub, "amara"), "KitNote", {"words": "Two fids", "owned_by": {"reference": kit}})["id"]
    hub.move_record(M(hub, "amara"), kit, "packed")
    return where, kit, note


def held(hub, kit: str, note: str) -> None:
    with pytest.raises(Exception, match="(?i)locked|not changed|stays as it is"):
        hub.update_record(M(hub, "amara"), note, {"words": "Three fids"})
    with pytest.raises(Exception, match="(?i)locked|not added|takes nothing|stays as it is"):
        hub.create_record(M(hub, "amara"), "KitNote", {"words": "A mallet", "owned_by": {"reference": kit}})


def test_a_state_the_workflow_says_nothing_of_is_open_and_one_it_has_not_is_locked(kits):
    hub = kits
    _, kit, note = packed(hub)
    rt = hub.record_type("Kit")
    assert hub.package_hold(rt, "making") == "editable"
    assert hub.package_hold(rt, "mislaid") == "locked" and hub.package_governs(rt, "mislaid")
    held(hub, kit, note)
    ref = kit.split("/")
    rec = hub.records.read(*ref)
    hub.records.update(*ref, {**rec, "status": "mislaid"})           # as no workflow ever had it
    held(hub, kit, note)
    said = hub.package_lock(hub.records.read(*note.split("/", 1)))
    assert "no workflow in force says" in hub.package_lock_words(said, M(hub, "amara"))
    assert "stays as it is" in hub.package_words(M(hub, "amara"), kit, hub.records.read(*ref), hub.type_for(rt, hub.records.read(*ref)))


def test_no_specification_gives_a_package_another_workflow(kits):
    hub = kits
    with pytest.raises(Invalid) as refused:
        draft(hub, WORKFLOWS, workflows=follows(Kit="other-flow"))
    assert any("other-flow" in p for p in refused.value.problems)
    assert draft(hub, WORKFLOWS, workflows=follows(Kit="kit-flow"))   # the one its type names is no other


def test_it_stays_as_held_when_moved_to_a_space_with_another_workflow_specification(kits):
    hub = kits
    _, kit, note = packed(hub)
    other = space(hub, "Dock", workflow_specification=approve(hub, draft(hub, WORKFLOWS, workflows=follows(EquipmentLoan="lend-by-post"))))
    try:
        hub.place(M(hub, "amara"), kit, other)
    except MoveAsks as asked:
        hub.place(M(hub, "amara"), kit, other, agreed=asked.ask["mark"])
    assert other in str(hub.records.read(*kit.split("/"))["owned_by"])
    held(hub, kit, note)


def test_it_stays_as_held_when_its_spaces_workflow_specification_is_changed(kits):
    hub = kits
    spec = approve(hub, draft(hub, WORKFLOWS, workflows=[]))
    _, kit, note = packed(hub, workflow_specification=spec)
    approve(hub, change(hub, spec, workflows=follows(EquipmentLoan="lend-by-post")))
    held(hub, kit, note)


def test_it_stays_as_held_when_a_new_version_of_its_workflow_drops_its_state(kits):
    hub = kits
    _, kit, note = packed(hub)
    in_force(hub, ("workflow", flow("kit-flow", ("making", ""), ("unpacked", "let_go"))))
    held(hub, kit, note)


def test_the_workflow_of_a_packed_kit_is_not_retired(kits):
    hub = kits
    _, kit, note = packed(hub)
    with pytest.raises(Invalid, match="still in use"):
        hub.retire(M(hub, "amara"), "workflow", "kit-flow", "no longer used")
    held(hub, kit, note)


def renamed(hub):
    """A packed kit, and its type then names another workflow, which has no state ``packed``: ``(kit ref, note ref)``."""
    in_force(hub, ("workflow", flow("new-flow", ("making", ""), ("unpacked", "let_go"))))
    _, kit, note = packed(hub)
    try:
        in_force(hub, ("type", {**KIT, "workflow": {"id": "new-flow"}}))
    except Invalid as exc:
        raise AssertionError(exc.problems) from None
    return kit, note


def test_it_stays_as_held_when_its_type_names_a_workflow_without_its_state(kits):
    hub = kits
    held(hub, *renamed(hub))


def test_it_stays_as_held_when_the_workflow_it_followed_is_then_retired(kits):
    hub = kits
    kit, note = renamed(hub)
    try:
        hub.retire(M(hub, "amara"), "workflow", "kit-flow", "no longer used")
        hub.approve_retirement(M(hub, "rana"), "workflow", "kit-flow")
    except Invalid:
        pass                                                          # (a refused retirement changes nothing)
    held(hub, kit, note)
