"""An upgrade's definitions and the records Nova keeps of them (nova/definition_records.py) are one step, also where everyone is locked
out for it (nova/upgrades.py, nova/lockout.py)."""
import pytest

from nova import drawing_agent
from nova.definition_records import type_of
from nova.hub import LockOutNeeded
from nova.store import Store, TooMuch
from test_locked_out import upgraded, waits  # noqa: F401  (three pumps on file; version 2 of their module waits, and changes one record more than fits)
from test_module_kept import mods  # noqa: F401
from test_upgrade_whole import everything, whole_or_not_at_all


def stand(hub) -> dict:
    """What the records of the module's own types say: where each stands, and by which version."""
    return {r["id"]: (r["data"]["status"], r["data"]["version"])
            for r in hub.db.records.find({"type": type_of("type")}) if r["id"] in ("Pump", "Valve")}


def test_the_records_of_an_upgrades_definitions_come_with_them_when_everyone_is_locked_out(waits):  # noqa: F811
    state, hub, _ = waits
    before = everything(hub)
    assert stand(hub) == {"Pump": ("in-force", 1)}
    with pytest.raises(LockOutNeeded, match=r"\(Pumps\)"):   # what the organization has is counted and named, not what Nova keeps of the definitions
        upgraded(hub)
    assert everything(hub) == before
    upgraded(hub, lock_out=True)
    hub.sync_modules()
    assert stand(hub) == {"Pump": ("in-force", 2), "Valve": ("in-force", 1)} and not hub.definition_record_problems()


def test_the_records_of_an_upgrades_definitions_are_one_step_with_it(waits, monkeypatch):  # noqa: F811
    state, hub, _ = waits
    monkeypatch.setattr(type(hub), "ONE_STEP", 4)   # the three pumps and the record of the group that comes with them, not those of the definitions
    hub = whole_or_not_at_all(state, monkeypatch, upgraded)
    assert stand(hub) == {"Pump": ("in-force", 2), "Valve": ("in-force", 1)} and not hub.definition_record_problems()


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
