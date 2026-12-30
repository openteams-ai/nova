"""5,000 records moved by a mapping (#768), in the time an upgrade has."""
import time

from conftest import M
from nova import state_moves
from specs import held
from test_state_mapping import SENT, TO, proposed
from test_workflow_states import made, yard  # noqa: F401


def test_5000_records_are_moved_in_the_time_an_upgrade_has(yard):
    hub, there, _ = yard
    spaces_ref = held(hub, made(hub, there))["owned_by"]
    who = M(hub, "sam")
    for i in range(4999):
        hub.create_record(who, "Document", {"title": f"Rota {i}", "owned_by": spaces_ref})
    n = proposed(hub, SENT)
    state_moves.say_for_version(hub, M(hub, "rana"), "yard-flow", n, True, TO)
    began = time.perf_counter()
    hub.approve_workflow(M(hub, "amara"), "yard-flow", n)
    took = time.perf_counter() - began
    print(f"\n5000 records moved in {took:.1f} s")
    assert hub.db.events.count({"action": "record.workflow_changed"}) == 5000 and took < 45
