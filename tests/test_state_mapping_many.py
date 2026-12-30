"""5,000 records moved by a mapping (#768), in the time an upgrade has."""
import time
from pathlib import Path

import pytest

from conftest import M
from nova import state_moves
from nova.hub import Invalid
from specs import held
from test_state_mapping import proposed, renamed
from test_workflow_states import OWN, made, yard  # noqa: F401


def cloned(hub, ref: str, n: int) -> None:
    """``n`` more records like ``ref``, written straight to the database: making them one by one would take the time under test."""
    row = hub.db.records.get(ref)
    rows, versions = [], []
    for i in range(n):
        rid = f"{row['data']['id']}x{i}"
        data = {**row["data"], "id": rid, "meta": {**row["data"]["meta"], "versionId": "1", "key": f"CL-{i}"}}
        rows.append({**row, "_id": f"Document/{rid}", "data": data, "version": 1, "key": f"CL-{i}", "kn": i + 100})
        versions.append({"_id": f"Document/{rid}@1", "type": "Document", "id": rid, "version": 1, "data": data, "refs": [],
                         "actor": "sam", "run_id": None, "at": "2026-01-01T00:00:00Z"})
    with hub.db:
        hub.db.records.insert_many(rows)
        hub.db.record_versions.insert_many(versions)


def moved_in(hub, n: int, doc: dict, to: dict) -> float:
    n_ = proposed(hub, doc)
    state_moves.say_for_version(hub, M(hub, "rana"), "yard-flow", n_, True, to)
    began = time.perf_counter()
    hub.approve_workflow(M(hub, "amara"), "yard-flow", n_)
    return time.perf_counter() - began


def test_5000_records_with_no_work_to_start_are_moved_in_the_time_an_upgrade_has(yard):
    hub, there, _ = yard
    one = made(hub, there)
    hub.db.records.set(one, {"data.status": "closed"})
    cloned(hub, one, 4999)
    took = moved_in(hub, 5000, renamed(OWN, "closed", "kept", "Kept"), {"closed": "kept"})
    Path("measured-5000.txt").write_text(f"5000 records, no work: {took:.1f} s\n")
    assert hub.db.events.count({"action": "record.workflow_changed"}) == 5000 and took < 45
    assert hub.track.verify()["ok"]


def test_as_many_as_may_have_work_started_are_moved_and_one_more_is_refused(yard, monkeypatch):
    hub, there, _ = yard
    one = made(hub, there)
    cloned(hub, one, state_moves.MOST_WORK - 1)
    took = moved_in(hub, 300, renamed(OWN, "being-done", "doing", "Doing"), {"being-done": "doing"})
    Path("measured-work.txt").write_text(f"{state_moves.MOST_WORK} records with work: {took:.1f} s\n")
    monkeypatch.setattr(state_moves, "MOST_WORK", 2)
    with pytest.raises(Invalid, match="more than 2"):
        moved_in(hub, 3, OWN, {"doing": "being-done"})
    assert held(hub, one)["status"] == "doing"
