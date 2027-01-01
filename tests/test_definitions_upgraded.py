"""An upgrade's definitions and the records Nova keeps of them (nova/definition_records.py) are one step, also where everyone is locked
out for it (nova/upgrades.py, nova/lockout.py)."""
import json

import pytest

from conftest import M
from nova import drawing_agent
from nova.definition_records import type_of
from nova.hub import Hub, Invalid, LockOutNeeded
from nova.store import Shut, Store, TooMuch
from test_locked_out import meanwhile, upgraded, waits  # noqa: F401  (three pumps on file; version 2 of their module waits, and changes one record more than fits)
from test_module_kept import _organization, mods  # noqa: F401
from test_upgrade_whole import everything, whole_or_not_at_all


def stand(hub) -> dict:
    """What the records of the module's own types say: where each stands, and by which version."""
    return {r["id"]: (r["data"]["status"], r["data"]["version"])
            for r in hub.db.records.find({"type": type_of("type")}) if r["id"] in ("Pump", "Valve")}


@pytest.mark.integration   # an upgrade with everyone locked out: MongoDB's own copies of whole collections (tests/test_locked_out.py)
def test_the_records_of_an_upgrades_definitions_come_with_them_when_everyone_is_locked_out(waits):  # noqa: F811
    state, hub, _ = waits
    before = everything(hub)
    assert stand(hub) == {"Pump": ("in-force", 1)}
    with pytest.raises(LockOutNeeded, match=r"\(Pumps, Workflow specifications\)"):   # what the organization has is counted and named (the kind that comes with it goes into Standard, as a plain one), not what Nova keeps of the definitions
        upgraded(hub)
    assert everything(hub) == before
    upgraded(hub, lock_out=True)
    hub.sync_modules()
    assert stand(hub) == {"Pump": ("in-force", 2), "Valve": ("in-force", 1)} and not hub.definition_record_problems()


def test_the_records_of_an_upgrades_definitions_are_one_step_with_it(waits, monkeypatch):  # noqa: F811
    state, hub, _ = waits
    monkeypatch.setattr(type(hub), "ONE_STEP", 5)   # the three pumps, the record of the group that comes with them and Standard's line for the new kind, not the definitions' records
    hub = whole_or_not_at_all(state, monkeypatch, upgraded)
    assert stand(hub) == {"Pump": ("in-force", 2), "Valve": ("in-force", 1)} and not hub.definition_record_problems()


def test_what_is_still_being_written_is_nothing_to_an_upgrade(tmp_path, mods):  # noqa: F811
    _, hub = _organization(tmp_path, mods)
    pump = json.loads(hub.db.type_versions.get("Pump@1")["source"])
    hub.retire(M(hub, "lee"), "type", "Pump", "not used here")
    hub.approve_retirement(M(hub, "kai"), "type", "Pump")
    hub.keep_draft(M(hub, "lee"), "type", json.dumps({**pump, "label": "Bilge pump"}))
    assert "type Pump" in hub.module_plan("pump")["stays_retired"]   # as they left it: a draft is nobody's choice yet


@pytest.mark.integration   # an upgrade with everyone locked out: MongoDB's own copies of whole collections (tests/test_locked_out.py)
def test_a_draft_waits_out_the_lock_out_and_nobody_keeps_one_meanwhile(waits, monkeypatch):  # noqa: F811
    state, hub, _ = waits
    lee, pump = M(hub, "lee"), json.loads(hub.db.type_versions.get("Pump@1")["source"])
    n = hub.keep_draft(lee, "type", json.dumps({**pump, "label": "Bilge pump"}))["version"]
    with pytest.raises(LockOutNeeded):   # the draft is not counted, nor in the way
        upgraded(hub)
    served = Hub(state)

    def tries():
        for does in (lambda: served.keep_draft(lee, "type", json.dumps(pump), version=n), lambda: served.send_draft(lee, "type", "Pump", n),
                     lambda: served.drop_draft(lee, "type", "Pump", n)):
            with pytest.raises(Shut):
                does()
    seen = meanwhile(monkeypatch, tries)
    upgraded(hub, lock_out=True)
    hub.sync_modules()
    row = hub.db.type_versions.get(f"Pump@{n}")
    assert seen and row["status"] == "draft" and "Bilge pump" in row["source"] and hub.draft_behind("type", row) == n + 1
    with pytest.raises(Invalid, match="came into force since you last kept this draft"):
        hub.send_draft(lee, "type", "Pump", n)


def test_records_of_a_type_may_be_left_out_of_what_a_transaction_may_write():
    store = Store.__new__(Store)   # (what is counted, without a database)
    store.tallied, store._tally, store.in_transaction, vetoed = {"records"}, None, lambda: True, []
    store.veto = vetoed.append
    with store.at_most(1, but=["TypeDefinition"]) as tally:
        store._tallied("records", ["TypeDefinition/a", "TypeDefinition/b", "Pump/a"])
        assert not tally.over and tally.types == {"Pump"}
        with pytest.raises(TooMuch):
            store._tallied("records", ["Pump/b"])
    assert tally.over and len(vetoed) == 1


def test_an_agent_that_draws_is_offered_what_the_organization_works_on(waits):  # noqa: F811
    _, hub, _ = waits
    offered = [x["type"] for x in drawing_agent.offer(hub, hub.member("kai"), None)]
    assert "Widget" in offered and not set(offered) & set(hub.definition_types())
    assert [x["type"] for x in drawing_agent.offer(hub, hub.member("kai"), None, only=["WorkflowDefinition"])] == ["WorkflowDefinition"]
