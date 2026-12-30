"""Every change to the definitions in force, not only the approval of a record type (``test_approval_apart.py``), is so for the
thread that makes it until it is committed (``CatalogMixin._definitions_change``): a workflow, a block, an own action, a
retirement, an edit of remarks, a list of who may do what, a module that comes, changes or goes, the organization's overlay. The organization as it runs (``hub.pack``:
its modules, their code, its tables) goes with them.

Each change is stopped at its event on the track, inside its transaction, where the thread that makes it reads every
definition again; what another thread has in memory is then what it had before, and so is everybody's once the change is undone."""
import copy
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from conftest import kept_by_schemes, M
from nova import groups
from nova.hub import Hub
from test_check_together import FLOW, LOAN, in_force
from test_data_location_edits import api, org  # noqa: F401 - the boatyard with agents that read the internet (``api``: what it stands on)
from test_leave_out import modules, write  # noqa: F401 - the invented yard module
from test_model_choices import api  # noqa: F401 - what the boatyard needs: the models' provider, a stand-in
from test_not_used_here import KAI, LEE, _out, _yard
from test_owner_alone_every_approval import block, own_action, workflow
from test_reach_core import AT_FIRST, CLIENT, _in_force
from test_trial_apart import LONG


@pytest.fixture
def other():
    with ThreadPoolExecutor(1) as pool:
        yield pool


def kept(hub) -> dict:
    """What is in memory of the definitions for the thread that asks; nothing is read."""
    plan = hub._defs.get(("reach plan",))
    return {"sealed": {k[:4] for k in hub._sealed_ok if k[3] in ("active", "retired")}, "scoped": plan and plan.scoped,
            "takers": hub._defs.get(("exit takers",)), "runs": runs(hub)}


def runs(hub) -> dict:
    """The organization as it runs, for the thread that asks: its modules with what they bring, by name (one that opens lists those its
    overlay names first, and one that runs those that were there), its code and its tables."""
    p = hub.pack
    return {"modules": sorted((m.id, m.version, sorted(m.type_sources), sorted(m.workflow_sources)) for m in p.modules),
            "actions": sorted(p.actions), "problems": dict(hub.module_problems),
            **{k: copy.deepcopy(getattr(p, k)) for k in ("access", "internet", "left_out", "record_labels")}}


def read_all(hub) -> dict:
    hub.record_types(), hub.workflows(), hub.blocks(), hub.actions(), hub.scoped_types(), hub._taker_lists()
    for kind in ("view", "skill"):
        hub.definitions(kind)
    return kept(hub)


class Lost(Exception):
    pass


def undone_then_made(hub, other, monkeypatch, change, event: str):
    """``change`` is lost at its first ``event``, then made."""
    before, append, told = read_all(hub), hub.track.append, []

    def lost(actor, action, *a, **how):
        got = append(actor, action, *a, **how)
        if action == event:
            told.extend([read_all(hub), other.submit(kept, hub).result(LONG)])
            raise Lost
        return got
    with monkeypatch.context() as at:
        at.setattr(hub.track, "append", lost)
        with pytest.raises(Lost):
            change()
    here, there = told
    assert here != before and there == before
    assert read_all(hub) == before == other.submit(kept, hub).result(LONG)
    change()
    after = read_all(hub)
    assert after != before and other.submit(kept, hub).result(LONG) == after


# ---- approvals and edits

@pytest.mark.parametrize("control", [workflow, block, own_action])
def test_the_approval_of_any_other_definition(hub, other, monkeypatch, control):
    approve, _, event = control(hub, "rana")
    undone_then_made(hub, other, monkeypatch, lambda: approve(M(hub, "amara")), event)


def test_a_retirement(hub, other, monkeypatch):
    _in_force(hub, CLIENT)
    limited = hub.scoped_types()
    hub.retire(M(hub, "rana"), "type", "Client")
    undone_then_made(hub, other, monkeypatch, lambda: hub.approve_retirement(M(hub, "amara"), "type", "Client"), "type.retired")
    assert limited["Client"] and hub.record_type("Client") is None   # and who is kept from its records is as it was, for every thread
    assert hub.scoped_types() == other.submit(hub.scoped_types).result(LONG) == limited


def test_an_edit_that_changes_only_remarks(hub, other, monkeypatch):
    in_force(hub, ("type", LOAN))
    undone_then_made(hub, other, monkeypatch, lambda: hub.propose(
        "type", M(hub, "rana"), json.dumps({**LOAN, "remark": "What the workshop lends."})), "type.remarked")


def test_a_list_of_who_may_take_an_exit(hub, other, monkeypatch):
    in_force(hub, ("type", LOAN), ("workflow", FLOW))
    row = hub.propose_access(M(hub, "rana"), ("workflow", "equipment-loan"), {"exits": {"handed": ["workshop-technician"]}})
    lists = hub.pack.access

    def approve():
        assert hub.pack.access == lists  # the second time too: nothing of the first is left in the running organization
        hub.approve_policy(M(hub, "amara"), "access", row["key"], row["version"])
    undone_then_made(hub, other, monkeypatch, approve, "policy.approved")
    assert hub.exit_groups("equipment-loan", "handed") == ["workshop-technician"]


def test_a_record_type_s_own_copy_of_the_lists_it_shares(hub, other, monkeypatch):
    kept_by_schemes(hub, monkeypatch)
    row, lists = hub.propose_own_access(M(hub, "rana"), "Reading"), hub.pack.access

    def approve():
        assert hub.pack.access == lists
        hub.approve_policy(M(hub, "amara"), "own_access", row["key"], row["version"])
    undone_then_made(hub, other, monkeypatch, approve, "access.changed")
    assert hub.pack.access["schemes"]["reading"] == hub.scheme_lists("reading") and "reading" not in lists["schemes"]


def test_an_address_agents_may_read_that_is_not_approved_after_all(org, other, monkeypatch):  # noqa: F811
    hub, _ = org
    row, append = hub.propose_internet(M(hub, "una"), add=["pypi.org"]), hub.track.append

    def lost(actor, action, *a, **how):
        if action == "policy.approved":
            assert "pypi.org" in hub.pack.internet["allow_domains"]
            assert "pypi.org" not in other.submit(runs, hub).result(LONG)["internet"]["allow_domains"]
            raise Lost
        return append(actor, action, *a, **how)
    with monkeypatch.context() as at:
        at.setattr(hub.track, "append", lost)
        with pytest.raises(Lost):
            hub.approve_policy(M(hub, "finn"), "internet", row["key"], row["version"])
    assert "pypi.org" not in hub.pack.internet["allow_domains"]


def test_what_an_agent_would_read_with_is_tried_by_the_one_that_asks(org, other, monkeypatch):  # noqa: F811
    from nova import web_access
    hub, _ = org
    before, check, told = runs(hub), web_access.check_pack, []

    def tried(pack):
        told.append((runs(hub), other.submit(runs, hub).result(LONG)))
        return check(pack)
    monkeypatch.setattr(web_access, "check_pack", tried)
    hub._check_internet_table("scout-agent", {**before["internet"], "allow_domains": ["pypi.org"]})
    [(here, there)] = told
    assert here["internet"]["allow_domains"] == ["pypi.org"] and there == before == runs(hub)


def test_what_an_upgrade_writes_past_the_rules_for_people_is_its_own_thread_s(hub, other, monkeypatch):
    told = []

    def upgrade(h, actor):
        told.append((bool(h._upgrading), other.submit(lambda: bool(h._upgrading)).result(LONG)))
        return {}
    monkeypatch.setattr(hub.pack, "upgrades", {"fixture.looks": upgrade})
    hub.run_pack_upgrades()
    assert told == [(True, False)] and not hub._upgrading


def test_novas_own_type_kept_in_step_when_a_hub_opens(hub, other, monkeypatch):
    ours = json.loads(groups.group_type_source())
    monkeypatch.setattr(groups, "group_type_source", lambda: json.dumps({**ours, "summary": "In other words."}))
    undone_then_made(hub, other, monkeypatch, hub.keep_groups, "type.upgraded")


def test_what_a_pack_upgrade_does_in_its_batches(hub, other, monkeypatch):
    in_force(hub, ("type", LOAN), ("workflow", FLOW))
    hub.approve_policy(M(hub, "amara"), "access", *(lambda r: (r["key"], r["version"]))(hub.propose_access(
        M(hub, "rana"), ("workflow", "equipment-loan"), {"exits": {"handed": ["workshop-technician"]}})))
    monkeypatch.setattr(hub.pack, "upgrades", {"fixture.lists": lambda h, actor: {
        "lists": h.carry_exit_lists(actor, "equipment-loan", {"returned": "handed"})}})
    undone_then_made(hub, other, monkeypatch, hub.run_pack_upgrades, "access.changed")
    assert hub.exit_groups("equipment-loan", "returned") == ["workshop-technician"]


# ---- modules and the overlay: a crew lists its members, so what comes with it limits who sees what

def crew(d) -> None:
    write(d / "types" / "Crew.json", {
        "id": "Crew", "label": "Crew", "plural": "Crews", "scheme": "yard-data", "title": "{name}", "members": {"field": "people"},
        "field": [{"name": "name", "required": True}, {"name": "people", "type": "member", "list": True}]})


def version(file, key: str, now: str) -> None:
    doc = json.loads(file.read_text())
    doc[key]["version"] = now
    write(file, doc)


def test_a_module_upgrade(tmp_path, modules, other, monkeypatch):  # noqa: F811
    _, _, hub = _yard(tmp_path)
    crew(modules / "yard")
    version(modules / "yard" / "module.json", "module", "2")
    hub.approve_module_code(M(hub, LEE), "yard")
    undone_then_made(hub, other, monkeypatch, lambda: hub.upgrade_module(M(hub, KAI), "yard"), "type.installed")
    assert hub.scoped_types() == {**AT_FIRST, "Crew": "people"}


def crews_waits(tmp_path, modules) -> Hub:  # noqa: F811
    """An organization with a module, crews, that is reviewed and not installed."""
    _, _, hub = _yard(tmp_path)
    write(modules / "crews" / "module.json", {"module": {
        "requires_core": "1.21", "id": "crews", "name": "Crews", "version": "1", "summary": "Who works together.", "requires": ["yard"]}})
    crew(modules / "crews")
    hub.approve_module_code(M(hub, LEE), "crews")
    return hub


def test_a_module_that_comes_and_one_that_goes(tmp_path, modules, other, monkeypatch):  # noqa: F811
    hub = crews_waits(tmp_path, modules)
    undone_then_made(hub, other, monkeypatch, lambda: hub.install_module(M(hub, KAI), "crews"), "type.installed")
    hub.uninstall_module(M(hub, LEE), "crews", "not used")
    undone_then_made(hub, other, monkeypatch, lambda: hub.approve_module_removal(M(hub, KAI), "crews"), "type.retired")
    assert hub.scoped_types() == {**AT_FIRST, "Crew": "people"}   # who is kept from its records is as it was


def test_a_module_that_was_to_go_when_the_commit_is_lost(tmp_path, modules, other, monkeypatch):  # noqa: F811
    hub = crews_waits(tmp_path, modules)
    hub.install_module(M(hub, KAI), "crews")
    hub.uninstall_module(M(hub, LEE), "crews", "not used")
    before, told = runs(hub), []

    def lost(s):
        told.append(other.submit(runs, hub).result(LONG))
        raise Lost
    with monkeypatch.context() as at:
        at.setattr(hub.db, "_commit", lost)
        with pytest.raises(Lost):
            hub.approve_module_removal(M(hub, KAI), "crews")
    assert told == [before] and runs(hub) == before and not hub.sync_modules()
    hub.approve_module_removal(M(hub, KAI), "crews")
    assert "crews" not in {m.id for m in hub.pack.modules} and other.submit(runs, hub).result(LONG) == runs(hub)


def test_a_workflow_that_is_used_here_again(tmp_path, modules, other, monkeypatch):  # noqa: F811
    _, _, hub = _yard(tmp_path)
    _out(hub, "workflow", "yard-survey")
    hub.propose_leave_out(M(hub, LEE), "workflow", "yard-survey", "needed after all")
    undone_then_made(hub, other, monkeypatch, lambda: hub.approve_leave_out(M(hub, KAI), "workflow", "yard-survey"), "workflow.installed")


def test_an_upgrade_of_the_overlay(tmp_path, modules, other, monkeypatch):  # noqa: F811
    root, _, hub = _yard(tmp_path)
    crew(root)
    version(root / "pack.json", "organization", "2")
    write(root / "pack.json", {**json.loads((root / "pack.json").read_text()), "record_labels": {"Job": "Job card"}})
    hub.review_pack(M(hub, LEE))
    undone_then_made(hub, other, monkeypatch, lambda: hub.upgrade_pack(M(hub, KAI)), "type.installed")
    assert hub.scoped_types() == {**AT_FIRST, "Crew": "people"}
