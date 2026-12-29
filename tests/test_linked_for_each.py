"""A step's ``for_each = "{{linked.<Type>.<field>}}"`` goes through the records of that type whose reference field
names the run's record, at most 500 of them, and refuses past that in words."""
import pytest

from nova import workflows as wfmod
from nova.hub import Invalid
from tests.conftest import M, item_for, give_workflow_to, set_access

CRATE = '''id = "Crate"
key = "CRT"
scheme = "workshop-service"
[[field]]
name = "name"
'''
PARCEL = '''id = "Parcel"
key = "PRC"
scheme = "workshop-service"
[[field]]
name = "name"
[[field]]
name = "crate"
type = "reference"
target = ["Crate"]
rel = "packed_in"
[[field]]
name = "mark"
'''
MARK_ALL = '''id = "mark-parcels"
title = "Mark the parcels"
record = "Crate"
[start]
to = "packing"
[[edge]]
id = "done"
from = "packing"
to = "sealed"
[[edge.do]]
id = "mark"
title = "Mark each parcel"
action = "record.update"
for_each = "{{linked.Parcel.crate}}"
where = "each_record.name != 'skip'"
[edge.do.params]
ref = "{{each}}"
[edge.do.params.set]
mark = "checked"
[[state]]
id = "packing"
[[state.work]]
id = "pack"
title = "Pack"
kind = "task"
[[state.work.fields]]
name = "ok"
type = "boolean"
[[state]]
id = "sealed"
terminal = true
'''


def _types(hub):
    for src, tid in ((CRATE, "Crate"), (PARCEL, "Parcel")):
        hub.approve(M(hub, "amara"), "type", tid, hub.propose("type", M(hub, "rana"), src)["version"])


def _crate(hub, parcels, *, other=0):
    amara = M(hub, "amara")
    crate = f"Crate/{hub.create_record(amara, 'Crate', {'name': 'C'})['id']}"
    elsewhere = f"Crate/{hub.create_record(amara, 'Crate', {'name': 'D'})['id']}"
    made = [f"Parcel/{hub.create_record(amara, 'Parcel', {'name': n, 'crate': {'reference': crate}})['id']}"
            for n in parcels]
    stray = [f"Parcel/{hub.create_record(amara, 'Parcel', {'name': 'x', 'crate': {'reference': elsewhere}})['id']}"
             for _ in range(other)]
    return crate, made, stray


def _walk(hub, crate):
    hub.approve_workflow(M(hub, "amara"), "mark-parcels",
                         hub.propose_workflow(M(hub, "rana"), MARK_ALL, "mark")["version"])
    give_workflow_to(hub, "mark-parcels", "workshop-technician")
    amara = M(hub, "amara")
    run = hub.engine.start(amara, "mark-parcels", record=crate)
    i = item_for(hub, hub.engine.run(run["id"]), "pack")
    hub.engine.claim(amara, i)
    hub.engine.complete(amara, i, {"ok": True})
    return hub.engine.run(run["id"])


def test_a_step_goes_through_the_records_that_name_the_run_s_record(hub):
    _types(hub)
    crate, made, stray = _crate(hub, ["a", "skip", "b"], other=2)
    run = _walk(hub, crate)
    assert run["status"] == "completed"
    marks = {r: hub.records.read(*r.split("/"))["mark"] if "mark" in hub.records.read(*r.split("/")) else None
             for r in made + stray}
    assert [marks[r] for r in made] == ["checked", None, "checked"]  # where leaves one out
    assert all(marks[r] is None for r in stray)  # another crate's parcels are left alone
    assert run["ctx"]["mark"]["passed_over"] == [made[1]] and len(run["ctx"]["mark"]["each"]) == 2


def test_more_than_the_cap_is_refused_in_words_and_nothing_is_marked(hub, monkeypatch):
    _types(hub)
    monkeypatch.setattr(wfmod, "MAX_EACH", 3)
    crate, made, _ = _crate(hub, ["a", "b", "c", "d"])
    run = _walk(hub, crate)
    step = run["steps"]["mark"]
    assert step["state"] == "failed"
    assert step["error"] == (f"for_each: more than 3 parcels name {crate} in crate; a step goes through 3 records "
                             f"at most, so narrow them first")
    assert all("mark" not in hub.records.read(*r.split("/")) for r in made)


def test_exactly_the_cap_is_gone_through(hub, monkeypatch):
    _types(hub)
    monkeypatch.setattr(wfmod, "MAX_EACH", 3)
    crate, made, _ = _crate(hub, ["a", "b", "c"])
    assert _walk(hub, crate)["status"] == "completed"
    assert all(hub.records.read(*r.split("/"))["mark"] == "checked" for r in made)


def test_a_workflow_names_a_type_and_a_reference_field_it_has(hub):
    _types(hub)
    rana = M(hub, "rana")
    for bad, says in (("{{linked.Nothing.crate}}", "there is no record type 'Nothing'"),
                      ("{{linked.Parcel.name}}", "Parcel has no reference field 'name' (its references: crate)"),
                      ("{{linked.Parcel.nope}}", "Parcel has no reference field 'nope'")):
        with pytest.raises(Invalid) as exc:
            hub.propose_workflow(rana, MARK_ALL.replace("{{linked.Parcel.crate}}", bad), "bad")
        assert any(says in p for p in exc.value.problems), (bad, exc.value.problems)
    task = MARK_ALL.replace('kind = "task"\n', 'kind = "task"\nfor_each = "{{linked.Parcel.crate}}"\n')
    with pytest.raises(Invalid) as exc:
        hub.propose_workflow(rana, task, "bad")
    assert any("for_each over linked records is for automations and waits" in p for p in exc.value.problems)



WAIT_ALL = '''id = "wait-parcels"
title = "Wait for the parcels"
record = "Crate"
[start]
to = "sealing"
[[state]]
id = "sealing"
[[state.work]]
id = "all-marked"
title = "Wait until every parcel is marked"
kind = "wait"
for_each = "{{linked.Parcel.crate}}"
until = "each_record.mark == 'checked'"
[[edge]]
id = "sealed"
from = "sealing"
to = "sealed"
[[state]]
id = "sealed"
terminal = true
'''


def _wait(hub, crate):
    amara = M(hub, "amara")
    hub.approve_workflow(amara, "wait-parcels", hub.propose_workflow(M(hub, "rana"), WAIT_ALL, "wait")["version"])
    set_access(hub, "wait-parcels", start=["workshop-technician"])
    return hub.engine.start(amara, "wait-parcels", record=crate)["id"]


def _mark(hub, ref):
    hub.update_record(M(hub, "amara"), ref, {"mark": "checked"})


def test_a_wait_over_linked_records_waits_until_every_one_holds_and_sees_one_added_meanwhile(hub):
    _types(hub)
    crate, (a, b, c), stray = _crate(hub, ["a", "b", "c"], other=1)
    run = _wait(hub, crate)
    step = lambda: hub.engine.run(run)["steps"]["all-marked"]["state"]  # noqa: E731
    assert step() == "waiting"
    _mark(hub, a)
    _mark(hub, b)
    assert step() == "waiting"  # the third is not marked
    amara = M(hub, "amara")
    d = f"Parcel/{hub.create_record(amara, 'Parcel', {'name': 'd', 'crate': {'reference': crate}})['id']}"
    _mark(hub, c)
    assert step() == "waiting"  # one named the crate while it waited, and it is waited for too
    _mark(hub, d)
    done = hub.engine.run(run)
    assert done["steps"]["all-marked"]["state"] == "done" and done["status"] == "completed"
    assert sorted(done["ctx"]["all-marked"]["waited_for"]) == sorted([a, b, c, d])  # not the other crate's parcel
    assert "mark" not in hub.records.read(*stray[0].split("/"))


def test_a_wait_over_no_linked_records_is_over_at_once(hub):
    _types(hub)
    crate, _, _ = _crate(hub, [])
    done = hub.engine.run(_wait(hub, crate))
    assert done["status"] == "completed" and done["ctx"]["all-marked"]["waited_for"] == []


def test_a_wait_over_more_than_the_cap_fails_in_words_and_asks_for_a_person(hub, monkeypatch):
    _types(hub)
    monkeypatch.setattr(wfmod, "MAX_EACH", 3)
    crate, made, _ = _crate(hub, ["a", "b", "c", "d"])
    run = hub.engine.run(_wait(hub, crate))
    step = run["steps"]["all-marked"]
    assert step["state"] == "failed"
    assert step["error"] == (f"for_each: more than 3 parcels name {crate} in crate; a step goes through 3 records "
                             f"at most, so narrow them first")
    assert run["status"] != "completed"
